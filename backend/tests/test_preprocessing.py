import io
import json
import os
import subprocess
import threading
import time
import zipfile
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.services.preprocessing import FILE_TYPES, TOOLS, PreprocessingError, file_type_for, get_tool
from app.services.preprocessing import docling as docling_module
from app.services.preprocessing import legacy_office
from app.services.preprocessing.docling import CONTENT_TYPES, DoclingServePreprocessor
from app.services.preprocessing.legacy_office import LEGACY_FORMATS, soffice_path, upgrade_legacy_office
from app.services.preprocessing.llm_markdown import (
    SECTION_CHARS,
    LlmMarkdownPreprocessor,
    preserves_content,
    split_blocks,
)
from app.services.preprocessing.registry import unsupported_message

FLAT_ODF = {
    ".doc": (
        "fodt",
        "doc:MS Word 97",
        """<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.text">
 <office:body><office:text>
  <text:h text:outline-level="1">Legacy Word sample</text:h>
  <text:p>Gradient descent minimises the loss.</text:p>
 </office:text></office:body>
</office:document>""",
    ),
    ".ppt": (
        "fodp",
        "ppt:MS PowerPoint 97",
        """<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
 office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.presentation">
 <office:body><office:presentation>
  <draw:page draw:name="Slide 1">
   <draw:frame svg:x="2cm" svg:y="2cm" svg:width="20cm" svg:height="3cm">
    <draw:text-box><text:p>Legacy PowerPoint sample</text:p></draw:text-box>
   </draw:frame>
  </draw:page>
 </office:presentation></office:body>
</office:document>""",
    ),
    ".xls": (
        "fods",
        "xls:MS Excel 97",
        """<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.spreadsheet">
 <office:body><office:spreadsheet>
  <table:table table:name="Sheet1">
   <table:table-row>
    <table:table-cell office:value-type="string"><text:p>Legacy Excel sample</text:p></table:table-cell>
   </table:table-row>
  </table:table>
 </office:spreadsheet></office:body>
</office:document>""",
    ),
}


class FakeDocling:
    def __init__(self) -> None:
        self.markdown = "# Converted\n\nText that came out of Docling."
        self.states = ["started", "success"]
        self.final_state = ""
        self.result_status = "success"
        self.errors: list[dict] = []
        self.failure_message = ""
        self.result_missing = False
        self.uploads: list[dict] = []
        self.request_headers: list[dict] = []
        self.server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"


def _handler_for(fake: FakeDocling):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _send(self, payload: dict, code: int = 200) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            fake.request_headers.append({key.lower(): value for key, value in self.headers.items()})
            if self.path == "/health":
                return self._send({"status": "ok"})
            if self.path.startswith("/v1/status/poll/task-1"):
                fake.final_state = fake.states.pop(0) if len(fake.states) > 1 else fake.states[0]
                status = {"task_id": "task-1", "task_type": "convert", "task_status": fake.final_state}
                if fake.final_state in ("failure", "skipped") and fake.failure_message:
                    status["error_message"] = fake.failure_message
                return self._send(status)
            if self.path == "/v1/result/task-1":
                if fake.result_missing:
                    return self._send({"detail": "Task result not found."}, 404)
                if fake.final_state in ("failure", "skipped"):
                    return self._send(
                        {"failure": {"category": "conversion", "message": fake.failure_message, "retryable": False,
                                     "phase": "convert", "details": {}}}
                    )
                return self._send(
                    {"document": {"filename": "document.pdf", "md_content": fake.markdown},
                     "status": fake.result_status, "errors": fake.errors, "processing_time": 1.0}
                )
            self._send({"detail": "Not Found"}, 404)

        def do_POST(self) -> None:
            fake.request_headers.append({key.lower(): value for key, value in self.headers.items()})
            if self.path != "/v1/convert/file/async":
                return self._send({"detail": "Not Found"}, 404)
            body = self.rfile.read(int(self.headers["Content-Length"]))
            message = BytesParser(policy=email_policy).parsebytes(
                f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + body
            )
            upload: dict = {"fields": {}, "file": None}
            for part in message.iter_parts():
                if part.get_filename():
                    upload["file"] = {
                        "filename": part.get_filename(),
                        "content_type": part.get_content_type(),
                        "data": part.get_payload(decode=True),
                    }
                else:
                    upload["fields"][part.get_param("name", header="content-disposition")] = part.get_content().strip()
            fake.uploads.append(upload)
            self._send({"task_id": "task-1", "task_status": "pending"})

    return Handler


@pytest.fixture()
def fake_docling(monkeypatch):
    fake = FakeDocling()
    fake.server = ThreadingHTTPServer(("127.0.0.1", 0), _handler_for(fake))
    threading.Thread(target=fake.server.serve_forever, daemon=True).start()
    monkeypatch.setenv("DOCLING_SERVE_URL", fake.url)
    monkeypatch.setattr(docling_module, "POLL_PAUSE_SECONDS", 0)
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


@pytest.fixture()
def docling_offline(monkeypatch):
    monkeypatch.setenv("DOCLING_SERVE_URL", "http://127.0.0.1:9")


@pytest.fixture(scope="session")
def legacy_samples(tmp_path_factory):
    soffice = soffice_path()
    if soffice is None:
        pytest.skip("LibreOffice isn't installed")
    work = tmp_path_factory.mktemp("legacy-samples")
    samples = {}
    for extension, (flat_extension, target, xml) in FLAT_ODF.items():
        source = work / f"sample.{flat_extension}"
        source.write_text(xml, encoding="utf-8")
        subprocess.run(
            [soffice, f"-env:UserInstallation={(work / 'profile').as_uri()}", "--headless",
             "--convert-to", target, "--outdir", str(work), str(source)],
            check=True,
            capture_output=True,
            timeout=180,
            env={**os.environ, "HOME": str(work)},
        )
        samples[extension] = (work / f"sample{extension}").read_bytes()
    return samples


def fake_soffice(tmp_path, script: str) -> str:
    path = tmp_path / "soffice"
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)
    return str(path)


def package_text(data: bytes) -> tuple[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        content_types = package.read("[Content_Types].xml").decode()
        xml = " ".join(
            package.read(name).decode("utf-8", "replace") for name in package.namelist() if name.endswith(".xml")
        )
    return content_types, xml


def upload(client, filename: str, data: bytes, content_type: str = "application/octet-stream"):
    project_id = client.post("/api/projects", json={"title": "Preprocessing"}).json()["id"]
    response = client.post(
        f"/api/projects/{project_id}/documents",
        files={"file": (filename, io.BytesIO(data), content_type)},
    )
    assert response.status_code == 201, response.text
    document_id = response.json()["document"]["id"]
    document = client.get(f"/api/projects/{project_id}/documents/{document_id}").json()
    chunks = client.get(f"/api/projects/{project_id}/documents/{document_id}/chunks").json()
    return document, chunks


def normalize(text: str):
    return LlmMarkdownPreprocessor().convert("notes.md", text.encode(), {})


# ── Registry ──


def test_supported_file_types_and_defaults_match_the_issue():
    defaults = {file_type.id: file_type.default_tool for file_type in FILE_TYPES}
    assert defaults == {
        "pdf": "docling",
        "word": "docling",
        "powerpoint": "docling",
        "excel": "docling",
        "markdown": "llm-markdown",
    }


def test_every_default_tool_can_process_its_file_type():
    for file_type in FILE_TYPES:
        tool = get_tool(file_type.default_tool)
        assert tool is not None and file_type.id in tool.file_types


def test_every_tool_only_claims_known_file_types():
    known = {file_type.id for file_type in FILE_TYPES}
    for tool in TOOLS:
        assert tool.file_types <= known, tool.id


def test_each_extension_maps_to_exactly_one_file_type():
    extensions = [extension for file_type in FILE_TYPES for extension in file_type.extensions]
    assert len(extensions) == len(set(extensions))


@pytest.mark.parametrize(
    "filename,expected",
    [("Lecture 1.PDF", "pdf"), ("brief.docx", "word"), ("brief.DOC", "word"), ("deck.pptx", "powerpoint"),
     ("deck.ppt", "powerpoint"), ("data.xlsx", "excel"), ("data.xls", "excel"),
     ("notes.md", "markdown"), ("notes.markdown", "markdown"), ("notes.txt", "markdown")],
)
def test_file_type_is_detected_from_the_extension(filename, expected):
    assert file_type_for(filename).id == expected


@pytest.mark.parametrize("legacy,modern", [(extension, spec[1]) for extension, spec in LEGACY_FORMATS.items()])
def test_older_formats_share_a_card_with_their_newer_format(legacy, modern):
    assert file_type_for(f"report{legacy}") is file_type_for(f"report{modern}") is not None


def test_unknown_formats_list_what_is_supported():
    message = unsupported_message("archive.zip")
    assert "'.zip' files aren't supported" in message
    assert ".pdf" in message and ".doc" in message and ".md" in message
    assert unsupported_message("README").startswith("Files without an extension")


# ── Settings API ──


def test_preprocessor_settings_require_a_session(client):
    assert client.get("/api/settings/preprocessors").status_code == 401
    assert client.patch("/api/settings/preprocessors/pdf", json={"tool": "docling"}).status_code == 401


def test_new_users_get_the_default_tools(signed_in, docling_offline):
    body = signed_in.get("/api/settings/preprocessors").json()
    by_id = {file_type["id"]: file_type for file_type in body["file_types"]}
    assert list(by_id) == ["pdf", "word", "powerpoint", "excel", "markdown"]
    assert by_id["word"]["extensions"] == [".doc", ".docx"]
    assert all(file_type["selected_tool"] == file_type["default_tool"] for file_type in body["file_types"])
    markdown_tools = [tool["id"] for tool in by_id["markdown"]["tools"]]
    assert markdown_tools[0] == "llm-markdown"
    assert set(markdown_tools) == {"llm-markdown", "docling", "markdown-original"}
    assert [tool["id"] for tool in by_id["pdf"]["tools"]] == ["docling"]


def test_choice_is_saved_for_one_file_type_only(signed_in):
    response = signed_in.patch("/api/settings/preprocessors/markdown", json={"tool": "markdown-original"})
    assert response.status_code == 200
    assert response.json() == {"file_type": "markdown", "selected_tool": "markdown-original"}

    by_id = {item["id"]: item for item in signed_in.get("/api/settings/preprocessors").json()["file_types"]}
    assert by_id["markdown"]["selected_tool"] == "markdown-original"
    assert by_id["pdf"]["selected_tool"] == "docling"


def test_choice_can_be_changed_again(signed_in):
    signed_in.patch("/api/settings/preprocessors/markdown", json={"tool": "markdown-original"})
    signed_in.patch("/api/settings/preprocessors/markdown", json={"tool": "docling"})
    by_id = {item["id"]: item for item in signed_in.get("/api/settings/preprocessors").json()["file_types"]}
    assert by_id["markdown"]["selected_tool"] == "docling"


def test_a_tool_that_cannot_read_the_type_is_rejected(signed_in):
    response = signed_in.patch("/api/settings/preprocessors/pdf", json={"tool": "markdown-original"})
    assert response.status_code == 422
    assert "PDF" in response.json()["detail"]
    assert signed_in.patch("/api/settings/preprocessors/pdf", json={"tool": "mineru"}).status_code == 422
    assert signed_in.patch("/api/settings/preprocessors/pdf", json={"tool": ""}).status_code == 422


def test_unknown_file_type_is_a_404(signed_in):
    assert signed_in.patch("/api/settings/preprocessors/epub", json={"tool": "docling"}).status_code == 404


def test_choices_are_private_to_each_user(signed_in, other_user):
    signed_in.patch("/api/settings/preprocessors/markdown", json={"tool": "markdown-original"})
    other_user()
    by_id = {item["id"]: item for item in signed_in.get("/api/settings/preprocessors").json()["file_types"]}
    assert by_id["markdown"]["selected_tool"] == "llm-markdown"


def test_status_shows_when_docling_is_unreachable(signed_in, docling_offline):
    pdf = signed_in.get("/api/settings/preprocessors").json()["file_types"][0]
    docling = pdf["tools"][0]
    assert docling["available"] is False
    assert "127.0.0.1:9" in docling["status_message"]


def test_status_shows_when_docling_is_running(signed_in, fake_docling):
    pdf = signed_in.get("/api/settings/preprocessors").json()["file_types"][0]
    assert pdf["tools"][0]["available"] is True


# ── LLM Markdown normalization ──


def test_formatting_changes_are_kept(chat_model):
    chat_model.rewrite = lambda text: text.replace("**Background**", "## Background")
    result = normalize("**Background**\n\nPlants turn light into chemical energy.")
    assert result.markdown == "## Background\n\nPlants turn light into chemical energy.\n"
    assert result.notes == []


def test_renumbering_a_list_counts_as_formatting(chat_model):
    chat_model.rewrite = lambda text: text.replace("1. Second", "2. Second").replace("1. Third", "3. Third")
    result = normalize("1. First step\n1. Second step\n1. Third step")
    assert "2. Second step" in result.markdown and result.notes == []


def test_reworded_sections_are_kept_as_written(chat_model):
    chat_model.rewrite = lambda text: text + "\n\nThe model invented this closing sentence."
    result = normalize("# Photosynthesis\n\nPlants turn light into chemical energy.")
    assert "invented" not in result.markdown
    assert "Plants turn light into chemical energy." in result.markdown
    assert "kept as written" in result.notes[0]


def test_sections_that_lose_words_are_kept_as_written(chat_model):
    chat_model.rewrite = lambda text: text.replace(" into chemical energy", "")
    result = normalize("Plants turn light into chemical energy.")
    assert result.markdown == "Plants turn light into chemical energy.\n"


def test_chinese_text_is_compared_character_by_character():
    original = "## 机器学习\n\n监督学习需要标注数据。"
    assert preserves_content(original, original.replace("## ", "### "))
    assert not preserves_content(original, original.replace("标注", ""))


def test_code_blocks_never_reach_the_model_and_come_back_unchanged(chat_model):
    source = "Intro paragraph.\n\n```python\nprint('do not touch')\n```\n\nOutro paragraph."
    result = normalize(source)
    assert chat_model.calls and all("do not touch" not in call for call in chat_model.calls)
    assert "```python\nprint('do not touch')\n```" in result.markdown


def test_a_reply_that_drops_a_code_block_is_rejected(chat_model):
    chat_model.rewrite = lambda text: text.replace("⟦CODE_0⟧", "")
    result = normalize("Intro.\n\n```\nkeep me\n```")
    assert "keep me" in result.markdown


def test_a_reply_that_invents_a_code_fence_is_rejected(chat_model):
    chat_model.rewrite = lambda text: text.replace("Plain prose.", "```\nPlain prose.\n```")
    result = normalize("Plain prose.\n\nSecond paragraph.")
    assert "```" not in result.markdown
    assert "kept as written" in result.notes[0]


def test_a_reply_wrapped_in_a_fence_is_unwrapped(chat_model):
    chat_model.rewrite = lambda text: f"```markdown\n{text}\n```"
    result = normalize("# Title\n\nBody text.")
    assert result.markdown == "# Title\n\nBody text.\n"


def test_front_matter_is_left_alone(chat_model):
    result = normalize("---\ntitle: Week 1\n---\n\n# Notes\n\nBody.")
    assert result.markdown.startswith("---\ntitle: Week 1\n---")
    assert all("title: Week 1" not in call for call in chat_model.calls)


def test_long_documents_are_sent_in_sections(chat_model):
    paragraphs = [f"Paragraph {index} " + "word " * 80 for index in range(40)]
    result = normalize("\n\n".join(paragraphs))
    assert len(chat_model.calls) > 1
    assert all(len(call) <= SECTION_CHARS * 1.1 for call in chat_model.calls)
    assert all(f"Paragraph {index} " in result.markdown for index in range(40))


def test_fences_inside_code_blocks_do_not_end_them():
    blocks = split_blocks("````\n```python\nnested\n```\n````\n\nAfter.")
    assert blocks[0].protected and "nested" in blocks[0].text
    assert blocks[1].text == "After."


def test_model_errors_explain_how_to_recover(chat_model):
    chat_model.error = "Can't reach the chat model at http://localhost:11434."
    with pytest.raises(PreprocessingError, match="Keep original"):
        normalize("Some notes.")


def test_empty_markdown_is_rejected():
    with pytest.raises(PreprocessingError, match="empty"):
        normalize("   \n\n")


# ── Docling ──


def test_docling_converts_through_the_async_api(fake_docling):
    result = DoclingServePreprocessor().convert("Week 1 讲义.pdf", b"%PDF-1.7 fake bytes", {})
    assert result.markdown == fake_docling.markdown
    sent = fake_docling.uploads[0]
    assert sent["fields"] == {"to_formats": "md", "image_export_mode": "placeholder"}
    assert sent["file"] == {"filename": "document.pdf", "content_type": "application/pdf", "data": b"%PDF-1.7 fake bytes"}


def test_docling_reports_its_own_error_message(fake_docling):
    fake_docling.states = ["started", "failure"]
    fake_docling.failure_message = "PDF is encrypted"
    with pytest.raises(PreprocessingError, match="PDF is encrypted"):
        DoclingServePreprocessor().convert("locked.pdf", b"%PDF", {})


def test_docling_failure_is_reported_even_without_a_result(fake_docling):
    fake_docling.states = ["failure"]
    fake_docling.failure_message = "Worker ran out of memory"
    fake_docling.result_missing = True
    with pytest.raises(PreprocessingError, match="Worker ran out of memory"):
        DoclingServePreprocessor().convert("huge.pdf", b"%PDF", {})


def test_document_level_failure_uses_the_error_list(fake_docling):
    fake_docling.result_status = "failure"
    fake_docling.errors = [{"component_type": "document_backend", "module_name": "pdf", "error_message": "Page 3 is corrupt"}]
    with pytest.raises(PreprocessingError, match="Page 3 is corrupt"):
        DoclingServePreprocessor().convert("broken.pdf", b"%PDF", {})


def test_skipped_files_are_failures(fake_docling):
    fake_docling.states = ["skipped"]
    with pytest.raises(PreprocessingError, match="couldn't convert"):
        DoclingServePreprocessor().convert("odd.pdf", b"%PDF", {})


def test_partial_success_task_stops_polling(fake_docling, monkeypatch):
    monkeypatch.setenv("DOCLING_TIMEOUT_SECONDS", "5")
    fake_docling.states = ["started", "partial_success"]
    fake_docling.result_status = "partial_success"
    result = DoclingServePreprocessor().convert("long.pdf", b"%PDF", {})
    assert result.markdown == fake_docling.markdown
    assert "part of the file" in result.notes[0]


def test_docling_output_without_text_is_an_error(fake_docling):
    fake_docling.markdown = "  \n"
    with pytest.raises(PreprocessingError, match="no text"):
        DoclingServePreprocessor().convert("scan.pdf", b"%PDF", {})


def test_docling_partial_success_is_kept_with_a_note(fake_docling):
    fake_docling.result_status = "partial_success"
    result = DoclingServePreprocessor().convert("long.pdf", b"%PDF", {})
    assert result.markdown == fake_docling.markdown
    assert "part of the file" in result.notes[0]


def test_docling_gives_up_after_the_timeout(fake_docling, monkeypatch):
    fake_docling.states = ["started"]
    monkeypatch.setenv("DOCLING_TIMEOUT_SECONDS", "0")
    with pytest.raises(PreprocessingError, match="didn't finish"):
        DoclingServePreprocessor().convert("huge.pdf", b"%PDF", {})


def test_docling_api_key_is_sent_when_configured(fake_docling, monkeypatch):
    monkeypatch.setenv("DOCLING_SERVE_API_KEY", "secret-key")
    DoclingServePreprocessor().convert("doc.pdf", b"%PDF", {})
    assert all(headers.get("x-api-key") == "secret-key" for headers in fake_docling.request_headers)


def test_docling_unreachable_names_the_address(docling_offline):
    with pytest.raises(PreprocessingError, match="isn't reachable at http://127.0.0.1:9"):
        DoclingServePreprocessor().convert("doc.pdf", b"%PDF", {})


# ── Older Office formats ──


@pytest.mark.parametrize(
    "extension,modern,kind,phrase",
    [(".doc", ".docx", "wordprocessingml", "Legacy Word sample"),
     (".ppt", ".pptx", "presentationml", "Legacy PowerPoint sample"),
     (".xls", ".xlsx", "spreadsheetml", "Legacy Excel sample")],
)
def test_older_office_files_are_upgraded_with_libreoffice(legacy_samples, extension, modern, kind, phrase):
    name, data = upgrade_legacy_office(f"Week 1 讲义{extension}", legacy_samples[extension])
    assert name == f"Week 1 讲义{modern}"
    content_types, xml = package_text(data)
    assert kind in content_types
    assert phrase in xml


def test_newer_formats_skip_libreoffice(monkeypatch, tmp_path):
    monkeypatch.setenv("LIBREOFFICE_PATH", fake_soffice(tmp_path, "exit 1"))
    assert upgrade_legacy_office("brief.docx", b"PK") == ("brief.docx", b"PK")
    assert upgrade_legacy_office("lecture.pdf", b"%PDF") == ("lecture.pdf", b"%PDF")


def test_missing_libreoffice_explains_what_to_do(monkeypatch, tmp_path):
    monkeypatch.setenv("LIBREOFFICE_PATH", str(tmp_path / "missing" / "soffice"))
    with pytest.raises(PreprocessingError, match=r"need LibreOffice.*Save the file as \.docx"):
        upgrade_legacy_office("brief.doc", b"\xd0\xcf\x11\xe0")


def test_files_libreoffice_cannot_open_fail_with_a_hint(monkeypatch, tmp_path):
    monkeypatch.setenv("LIBREOFFICE_PATH", fake_soffice(tmp_path, "echo 'Error: source file could not be loaded'; exit 1"))
    with pytest.raises(PreprocessingError, match=r"couldn't open this \.ppt file.*save it as \.pptx"):
        upgrade_legacy_office("deck.ppt", b"not a presentation")


def test_libreoffice_is_stopped_when_it_hangs(monkeypatch, tmp_path):
    monkeypatch.setenv("LIBREOFFICE_PATH", fake_soffice(tmp_path, "sleep 30"))
    monkeypatch.setattr(legacy_office, "CONVERT_TIMEOUT_SECONDS", 1)
    started = time.monotonic()
    with pytest.raises(PreprocessingError, match="took too long"):
        upgrade_legacy_office("data.xls", b"\xd0\xcf\x11\xe0")
    assert time.monotonic() - started < 10


# ── Upload pipeline ──


def test_markdown_uploads_are_normalized_by_default(signed_in, chat_model):
    chat_model.rewrite = lambda text: text.replace("**Week 1**", "# Week 1")
    document, chunks = upload(signed_in, "notes.md", b"**Week 1**\n\nIntro to machine learning.", "text/markdown")
    assert document["status"] == "ready"
    assert chat_model.calls
    assert any("# Week 1" in chunk["content"] for chunk in chunks)


def test_keep_original_skips_the_model(signed_in, chat_model):
    signed_in.patch("/api/settings/preprocessors/markdown", json={"tool": "markdown-original"})
    document, chunks = upload(signed_in, "notes.md", b"**Week 1**\n\nIntro to machine learning.", "text/markdown")
    assert document["status"] == "ready"
    assert chat_model.calls == []
    assert any("**Week 1**" in chunk["content"] for chunk in chunks)


def test_pdf_uploads_go_through_docling(signed_in, fake_docling):
    fake_docling.markdown = "# Lecture 3\n\nGradient descent minimises the loss."
    document, chunks = upload(signed_in, "lecture3.pdf", b"%PDF-1.7 fake", "application/pdf")
    assert document["status"] == "ready"
    assert any("Gradient descent" in chunk["content"] for chunk in chunks)


def test_markdown_can_be_routed_to_docling(signed_in, fake_docling, chat_model):
    signed_in.patch("/api/settings/preprocessors/markdown", json={"tool": "docling"})
    document, _ = upload(signed_in, "notes.md", b"# Notes", "text/markdown")
    assert document["status"] == "ready"
    assert fake_docling.uploads[0]["file"]["filename"] == "document.md"
    assert chat_model.calls == []


def test_unreachable_docling_fails_the_upload_at_preprocessing(signed_in, docling_offline):
    document, _ = upload(signed_in, "lecture.pdf", b"%PDF", "application/pdf")
    assert document["status"] == "failed"
    assert document["processing_stage"] == "preprocessing"
    assert document["error_message"].startswith("Preprocessing failed: The Docling service isn't reachable")


def test_old_word_uploads_reach_the_tool_as_docx(signed_in, fake_docling, legacy_samples):
    document, _ = upload(signed_in, "brief.doc", legacy_samples[".doc"], "application/msword")
    assert document["status"] == "ready"
    sent = fake_docling.uploads[0]["file"]
    assert sent["filename"] == "document.docx"
    assert sent["content_type"] == CONTENT_TYPES[".docx"]
    assert "Legacy Word sample" in package_text(sent["data"])[1]


def test_old_files_fail_clearly_without_libreoffice(signed_in, monkeypatch, tmp_path):
    monkeypatch.setenv("LIBREOFFICE_PATH", str(tmp_path / "missing" / "soffice"))
    document, _ = upload(signed_in, "brief.doc", b"\xd0\xcf\x11\xe0", "application/msword")
    assert document["status"] == "failed"
    assert document["processing_stage"] == "preprocessing"
    assert "Save the file as .docx" in document["error_message"]


def test_model_failure_fails_the_upload_with_guidance(signed_in, chat_model):
    chat_model.error = "Can't reach the chat model at http://localhost:11434."
    document, _ = upload(signed_in, "notes.md", b"# Notes\n\nBody.", "text/markdown")
    assert document["status"] == "failed"
    assert document["processing_stage"] == "preprocessing"
    assert "Keep original" in document["error_message"]

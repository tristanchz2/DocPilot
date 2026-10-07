import json
import os
import time
import urllib.error
import urllib.request
import uuid

from .base import Preprocessor, PreprocessingError, PreprocessResult, ToolStatus

DEFAULT_URL = "http://localhost:5001"
DEFAULT_TIMEOUT_SECONDS = 900
POLL_WAIT_SECONDS = 5
POLL_PAUSE_SECONDS = 1.0

CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
}


def service_url() -> str:
    return (os.environ.get("DOCLING_SERVE_URL") or DEFAULT_URL).strip().rstrip("/")


def timeout_seconds() -> float:
    try:
        return float(os.environ.get("DOCLING_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT_SECONDS)
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS


def _headers(content_type: str | None = None) -> dict:
    headers = {"User-Agent": "KnowledgeHub/1.0", "Accept": "application/json"}
    api_key = os.environ.get("DOCLING_SERVE_API_KEY", "").strip()
    if api_key:
        headers["X-Api-Key"] = api_key
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def _multipart(fields: list[tuple[str, str]], filename: str, data: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = f"----knowledgehub{uuid.uuid4().hex}"
    body = bytearray()
    for name, value in fields:
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    body += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode()
    body += data
    body += f"\r\n--{boundary}--\r\n".encode()
    return bytes(body), f"multipart/form-data; boundary={boundary}"


FINISHED = {"success", "partial_success"}
FAILED = {"failure", "skipped"}


def _state(payload: dict, key: str) -> str:
    return str(payload.get(key, "")).lower()


def _error_detail(payload: dict) -> str:
    failure = payload.get("failure")
    if isinstance(failure, dict) and failure.get("message"):
        return str(failure["message"])
    for error in payload.get("errors") or []:
        if isinstance(error, dict) and error.get("error_message"):
            return str(error["error_message"])
    return str(payload.get("error_message") or "")


class DoclingServePreprocessor(Preprocessor):
    id = "docling"
    label = "Docling"
    description = (
        "IBM's open-source converter. Understands page layout, tables and scanned pages (OCR), "
        "and turns them into Markdown."
    )
    file_types = frozenset({"pdf", "word", "powerpoint", "excel", "markdown"})

    def status(self, user_settings: dict | None) -> ToolStatus:
        request = urllib.request.Request(f"{service_url()}/health", headers=_headers())
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                if response.status == 200:
                    return ToolStatus(available=True)
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        return ToolStatus(available=False, message=f"The Docling service isn't reachable at {service_url()}.")

    def convert(self, filename: str, data: bytes, user_settings: dict | None) -> PreprocessResult:
        extension = os.path.splitext(filename)[1].lower()
        body, content_type = _multipart(
            [("to_formats", "md"), ("image_export_mode", "placeholder")],
            f"document{extension}",
            data,
            CONTENT_TYPES.get(extension, "application/octet-stream"),
        )
        submitted = self._request("POST", "/v1/convert/file/async", body=body, content_type=content_type, timeout=120)
        task_id = submitted.get("task_id")
        if not task_id:
            raise PreprocessingError("Docling didn't accept the file.")

        status = self._wait_for(task_id)
        try:
            result = self._request("GET", f"/v1/result/{task_id}", timeout=120)
        except PreprocessingError:
            if _state(status, "task_status") not in FAILED:
                raise
            result = {}
        return self._to_result(status, result)

    def _wait_for(self, task_id: str) -> dict:
        deadline = time.monotonic() + timeout_seconds()
        while True:
            status = self._request(
                "GET",
                f"/v1/status/poll/{task_id}?wait={POLL_WAIT_SECONDS}",
                timeout=POLL_WAIT_SECONDS + 30,
            )
            if _state(status, "task_status") in FINISHED | FAILED:
                return status
            if time.monotonic() > deadline:
                raise PreprocessingError(f"Docling didn't finish within {int(timeout_seconds() // 60)} minutes.")
            time.sleep(POLL_PAUSE_SECONDS)

    def _to_result(self, status: dict, payload: dict) -> PreprocessResult:
        task_state = _state(status, "task_status")
        document_state = _state(payload, "status")
        if task_state in FAILED or document_state in FAILED or "failure" in payload:
            detail = _error_detail(payload) or _error_detail(status)
            raise PreprocessingError(f"Docling couldn't convert this file.{' ' + detail if detail else ''}")
        markdown = (payload.get("document") or {}).get("md_content") or ""
        if not markdown.strip():
            raise PreprocessingError("Docling found no text in this file.")
        notes = []
        if "partial_success" in (task_state, document_state):
            notes.append("Docling converted only part of the file; some pages or elements were skipped.")
        return PreprocessResult(markdown=markdown, tool=self.id, notes=notes,
                                completeness="partial" if notes else "complete")

    def _request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        content_type: str | None = None,
        timeout: float = 30,
    ) -> dict:
        request = urllib.request.Request(
            f"{service_url()}{path}", data=body, headers=_headers(content_type), method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip()[:300]
            raise PreprocessingError(f"Docling returned HTTP {exc.code}: {detail}") from None
        except urllib.error.URLError as exc:
            raise PreprocessingError(
                f"The Docling service isn't reachable at {service_url()} ({exc.reason})."
            ) from None
        except TimeoutError:
            raise PreprocessingError(f"The Docling service at {service_url()} stopped responding.") from None
        except OSError as exc:
            raise PreprocessingError(f"Lost the connection to the Docling service at {service_url()} ({exc}).") from None
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise PreprocessingError("Docling sent a reply that isn't JSON.") from None

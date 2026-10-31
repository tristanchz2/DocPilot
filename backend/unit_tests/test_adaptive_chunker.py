"""Comprehensive unit tests for the pure-Python adaptive chunker and pipeline integration."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.routers import documents
from app.services.documents import fulltext_service as fulltext
from app.services.rag.chunker import (
     DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    LANG_CHINESE,
    LANG_ENGLISH,
    LANG_GERMAN,
    LANG_MIXED,
    STRATEGY_AUTO,
    STRATEGY_HEADING,
    STRATEGY_HEURISTIC,
    STRATEGY_LEGACY,
    TIER_HEADING,
    TIER_HEURISTIC,
    TIER_LEGACY,
    HeadingHierarchy,
    SplitterConfig,
    approx_token_count,
    chars_for_token_limit,
    detect_language,
    extract_image_refs,
    find_heading_boundaries,
    normalize_line_endings,
    observe_sub_headings,
    profile_document,
    protected_spans,
    restore_text_from_chunks,
    section_breadcrumbs,
    select_strategy,
    split,
    split_by_headings,
    split_parent_child,
    split_text,
    split_text_parent_child,
    split_with_diagnostics,
    unwrap_linked_images,
)
from app.services.rag.chunking_service import chunk_markdown, chunk_markdown_with_chonkie
from app.services.visualization import table_service


class TokenAndLanguageTests(unittest.TestCase):
    def test_approx_token_count_and_language_detection(self):
        self.assertIn(
            approx_token_count("The quick brown fox jumps over the lazy dog.", LANG_ENGLISH),
            range(9, 14),
        )
        self.assertIn(
            approx_token_count("这是一段中文测试内容用于检验分词估算", LANG_CHINESE),
            range(9, 13),
        )
        self.assertEqual(approx_token_count("", LANG_ENGLISH), 0)
        self.assertGreater(approx_token_count("Hello world hello world", "xx"), 0)

        self.assertEqual(
            detect_language("The quick brown fox jumps over the lazy dog."),
            LANG_ENGLISH,
        )
        self.assertEqual(
            detect_language("Der schnelle braune Fuchs springt über den faulen Hund."),
            LANG_GERMAN,
        )
        self.assertEqual(
            detect_language("Das ist ein Test und nicht mit Umlauten."),
            LANG_GERMAN,
        )
        self.assertEqual(detect_language("这是一段中文测试内容"), LANG_CHINESE)
        self.assertEqual(
            detect_language("This 这是 mixed 测试 content with 多语言 inside"),
            LANG_MIXED,
        )
        self.assertEqual(chars_for_token_limit(1000, LANG_ENGLISH), 3600)
        self.assertEqual(chars_for_token_limit(0, LANG_ENGLISH), 0)


class FenceAndProtectedSpanTests(unittest.TestCase):
    def test_heading_scans_respect_code_fences(self):
        cases = [
            ("backticks", "```go", "# Fake\n## Fake sub", "```"),
            ("tildes", "~~~markdown", "# Fake\n## Fake sub", "~~~"),
            ("long_backticks", "````markdown", "```\n# Fake\n## Fake sub", "````"),
            ("long_tildes", "~~~~", "~~~\n# Fake\n## Fake sub", "~~~~~"),
            ("mismatched_closer", "```", "~~~\n# Fake\n## Fake sub", "```"),
            ("closer_with_text", "```", "``` trailing\n# Fake\n## Fake sub", "```"),
            ("indented_closer", "```", "    ```\n# Fake\n## Fake sub", "```"),
            ("indented_fences", "   ~~~go", "# Fake\n## Fake sub", "  ~~~~ \t"),
            ("unclosed", "~~~", "# Fake\n## Fake sub", ""),
        ]
        for name, opener, body, closer in cases:
            with self.subTest(name=name):
                doc = f"# Real\n{opener}\n{body}"
                want_total = 1
                if closer:
                    doc += f"\n{closer}\n# After\n## Real sub"
                    want_total = 3
                p = profile_document(doc)
                self.assertEqual(p.md_heading_total, want_total)
                self.assertTrue(p.has_code)
                bounds = find_heading_boundaries(doc, 1)
                self.assertEqual(bounds[0].line, "# Real")

    def test_invalid_fence_openers_do_not_hide_headings(self):
        for opener in ("``", "~~", "    ```", "\t~~~", "```go `example`", "`~`"):
            with self.subTest(opener=opener):
                doc = f"{opener}\n# Real\n## Real sub"
                p = profile_document(doc)
                self.assertFalse(p.has_code)
                self.assertEqual(p.md_heading_total, 2)

    def test_ocr_stray_bracket_does_not_swallow_document(self):
        parts = ["[公章】\n\n"]
        for i in range(60):
            parts.append(f"这是第{i}段用于测试切分的中文内容，包含常见标点符号。\n\n")
        parts.append("第三段（北京)\n\n[引用](来源)")
        doc = "".join(parts)

        for sp in protected_spans(doc):
            self.assertNotIn("\n", doc[sp.start : sp.end])

        cfg = SplitterConfig(
            chunk_size=128,
            chunk_overlap=0,
            separators=["\n\n", "\n", "。"],
            strategy=STRATEGY_LEGACY,
        )
        chunks = split(doc, cfg)
        self.assertGreater(len(chunks), 2)
        self.assertLessEqual(max(len(c.content) for c in chunks), 256)

    def test_single_line_links_and_images_protected_multiline_unprotected(self):
        for sample in (
            "![alt](http://x/y.png)",
            "[文字](http://x.com)",
            '[link](url "title")',
            "![](resource://abc)",
        ):
            spans = protected_spans(sample)
            self.assertEqual(len(spans), 1)
            self.assertEqual((spans[0].start, spans[0].end), (0, len(sample)))

        self.assertEqual(protected_spans("[link\ntext](http://example.com)"), [])

    def test_unwrap_linked_images_and_extract_image_refs(self):
        md = (
            "Badge: [![Build](https://img.example.com/badge_(v1).svg)](https://ci.example.com) "
            "and ![Arch](https://cdn.example.com/arch_(final).png)"
        )
        unwrapped = unwrap_linked_images(md)
        self.assertNotIn("[![", unwrapped)
        refs = extract_image_refs(md)
        self.assertEqual(len(refs), 2)
        self.assertEqual(refs[0].original_ref, "https://img.example.com/badge_(v1).svg")
        self.assertEqual(refs[1].original_ref, "https://cdn.example.com/arch_(final).png")


class OverlapAndTableHeaderTests(unittest.TestCase):
    def test_semantic_overlap_priority_and_strict_bound(self):
        # Paragraph break (\n\n) should beat sentence end inside the overlap window.
        para1 = "First sentence in paragraph one. Second sentence in paragraph one."
        para2 = "Short bridge paragraph."
        para3 = "Third paragraph with enough text to push past the chunk size limit easily."
        doc = f"{para1}\n\n{para2}\n\n{para3}"

        cfg = SplitterConfig(
            chunk_size=100,
            chunk_overlap=40,
            separators=["\n\n", "\n", ". "],
        )
        chunks = split_text(doc, cfg)
        self.assertGreaterEqual(len(chunks), 2)
        # Overlap between chunk 0 and chunk 1 must start cleanly at para2, <= 40 chars
        self.assertLess(chunks[1].start, chunks[0].end)
        overlap_len = chunks[0].end - chunks[1].start
        self.assertLessEqual(overlap_len, 40)
        self.assertTrue(chunks[1].content.startswith(para2))
        self.assertEqual(restore_text_from_chunks(chunks), doc)

    def test_table_header_tracking_and_lossless_restoration(self):
        doc = (
            "这是文档前言部分的内容。\n\n"
            "| 姓名 | 城市 |\n"
            "| --- | --- |\n"
            "| 张三 | 北京 |\n"
            "| 李四 | 上海 |\n"
            "| 王五 | 广州 |\n"
            "| 赵六 | 深圳 |\n"
            "| 孙七 | 杭州 |\n"
            "| 周八 | 成都 |\n"
            "| 吴九 | 武汉 |\n"
            "| 郑十 | 南京 |\n\n"
            "这是表格之后的文字内容。\n"
            "这里还有更多的普通段落。"
        )
        cfg = SplitterConfig(chunk_size=80, chunk_overlap=10, separators=["\n\n", "\n"])
        chunks = split_text(doc, cfg)
        self.assertGreater(len(chunks), 3)

        table_chunks = [c for c in chunks if "| 张三 |" in c.content or "| 孙七 |" in c.content or "| 郑十 |" in c.content]
        for tc in table_chunks:
            self.assertIn("| 姓名 | 城市 |", tc.content)
            self.assertIn("| --- | --- |", tc.content)

        # Lossless reconstruction strips synthetic headers and skips overlap
        self.assertEqual(restore_text_from_chunks(chunks), doc)

    def test_two_tables_with_different_column_counts_do_not_bleed_headers(self):
        t1_rows = "".join(f"| r{i} | v{i} |\n" for i in range(12))
        t2_rows = "".join(f"| a{i} | b{i} | c{i} |\n" for i in range(12))
        doc = (
            f"| ColA | ColB |\n| --- | --- |\n{t1_rows}\n"
            f"| X | Y | Z |\n| --- | --- | --- |\n{t2_rows}"
        )
        cfg = SplitterConfig(chunk_size=90, chunk_overlap=15, separators=["\n\n", "\n"])
        chunks = split_text(doc, cfg)
        for c in chunks:
            if "| a5 | b5 | c5 |" in c.content:
                self.assertNotIn("| ColA | ColB |", c.content)
                self.assertIn("| X | Y | Z |", c.content)
        self.assertEqual(restore_text_from_chunks(chunks), doc)


class AdaptiveTierAndParentChildTests(unittest.TestCase):
    def test_tier1_heading_breadcrumbs_and_deep_subheadings(self):
        filler = "中文 clause body sentence. " * 25
        for fence in ("~~~", "````"):
            for nl in ("\n", "\r\n"):
                with self.subTest(fence=fence, nl=repr(nl)):
                    doc = (
                        f"# Real\n{filler}\n## Section\n{filler}\n"
                        f"{fence}markdown\n```\n### Fake\n{filler}\n{fence}\n"
                        f"{filler}AFTER_CODE_MARKER\n{filler}\n### Real sub\n{filler}"
                        f"REAL_SUB_MARKER\n{filler}\n## Next\n{filler}\n## Last\n{filler}"
                    ).replace("\n", nl)
                    cfg = SplitterConfig(chunk_size=200, chunk_overlap=20, separators=[". "])
                    chunks = split_by_headings(doc, cfg)
                    self.assertGreaterEqual(len(chunks), 4)
                    seen_code = False
                    seen_sub = False
                    for idx, c in enumerate(chunks):
                        self.assertEqual(c.seq, idx)
                        self.assertEqual(doc[c.start : c.end], c.content)
                        self.assertNotIn("Fake", c.context_header)
                        if "AFTER_CODE_MARKER" in c.content:
                            seen_code = True
                            self.assertEqual(c.context_header, "# Real\n## Section")
                        if "REAL_SUB_MARKER" in c.content:
                            seen_sub = True
                            self.assertEqual(c.context_header, "# Real\n## Section\n### Real sub")
                    self.assertTrue(seen_code and seen_sub)

    def test_tier2_heuristic_srs_and_chapter_splitting_with_overlap(self):
        sections = []
        for i in range(1, 7):
            body = f"The system shall enforce security control {i} across all endpoints. " * 4
            sections.append(f"FR-{i}: Security Requirement {i}\n{body}")
        doc = "\n\n".join(sections)

        chunks, diag = split_with_diagnostics(
            doc,
            SplitterConfig(chunk_size=350, chunk_overlap=60, strategy=STRATEGY_AUTO),
        )
        self.assertEqual(diag.selected_tier, TIER_HEURISTIC)
        self.assertGreaterEqual(len(chunks), 3)
        # Verify strictly monotonic starts and exact source slicing
        for i, c in enumerate(chunks):
            self.assertEqual(doc[c.start : c.end], c.content)
            if i > 0:
                self.assertGreater(c.start, chunks[i - 1].start)
                self.assertGreater(c.end, chunks[i - 1].end)

    def test_parent_child_offsets_with_synthetic_table_headers(self):
        rows = "".join(f"| item_{i} | {i * 10} |\n" for i in range(30))
        doc = f"Intro text.\n\n| Name | Qty |\n| --- | --- |\n{rows}\nOutro text."
        p_cfg = SplitterConfig(chunk_size=180, chunk_overlap=20, strategy=STRATEGY_LEGACY)
        c_cfg = SplitterConfig(chunk_size=70, chunk_overlap=10, strategy=STRATEGY_LEGACY)
        res = split_parent_child(doc, p_cfg, c_cfg)
        self.assertGreater(len(res.children), len(res.parents))
        for ch in res.children:
            c = ch.chunk
            self.assertGreater(c.end, c.start)
            self.assertLessEqual(c.end, len(doc))
            self.assertEqual(c.source_content, doc[c.start : c.end])


class PipelineCompatibilityTests(unittest.TestCase):
    def test_chunk_markdown_service_and_chonkie_alias(self):
        # Short SRS stays 1 chunk under default 512-token budget
        srs = (
            "# Payments SRS\n\n## FR1 - Card payment\n\nPriority: High\n\n"
            "The system shall let a customer pay an order with a credit card.\n\n"
            "## NFR1 - Checkout latency\n\nPriority: Medium\n\n"
            "The system shall confirm a payment within two seconds.\n\n"
            "## BR1 - Refund window\n\nRefunds are allowed only within 14 days of purchase.\n"
        )
        srs_chunks = chunk_markdown_with_chonkie(srs, chunk_size=512)
        self.assertEqual(len(srs_chunks), 1)
        self.assertEqual(srs_chunks[0].context_header, "# Payments SRS")

        # Multi-paragraph document produces semantic overlap by default, none when chunk_overlap=0
        long_md = "\n\n".join(
            f"Paragraph {i}. Artificial intelligence transforms clinical workflows in hospital {i}. "
            f"Doctors review diagnostic imaging faster with decision support tools."
            for i in range(25)
        )
        overlapped = chunk_markdown(long_md, chunk_size=80)
        no_overlap = chunk_markdown(long_md, chunk_size=80, chunk_overlap=0)
        self.assertGreater(len(overlapped), 3)
        self.assertTrue(
            any(
                overlapped[i].start_index < overlapped[i - 1].end_index
                for i in range(1, len(overlapped))
            )
        )
        self.assertTrue(
            all(
                no_overlap[i].start_index >= no_overlap[i - 1].end_index
                for i in range(1, len(no_overlap))
            )
        )

    def test_fulltext_locate_and_validate_with_overlap_and_split_tables(self):
        rows = "\n".join(f"| Item {n} | {n * 3} | {n * 7} |" for n in range(1, 121))
        markdown = f"# Inventory\n\n| Item | Stock | Price |\n|---|---|---|\n{rows}\n"

        chunks = chunk_markdown_with_chonkie(markdown, chunk_size=512)
        self.assertGreater(len(chunks), 1)

        ranges = fulltext.locate_chunks(markdown, chunks)
        self.assertEqual(len(ranges), len(chunks))

        stored_chunks = [
            {
                "id": idx + 1,
                "document_id": 42,
                "project_id": 7,
                "chunk_index": idx,
                "content": c.text,
                "token_count": c.token_count,
                "start_index": c.start_index,
                "end_index": c.end_index,
                "context_header": c.context_header,
            }
            for idx, c in enumerate(chunks)
        ]
        record = {
            "document_id": 42,
            "status": "ready",
            "processing_stage": "completed",
            "completeness": "complete",
            "markdown": markdown,
            "sha256": fulltext.content_hash(markdown),
            "total_chunks": len(chunks),
            "source_ranges": ranges,
        }
        # Should pass validation cleanly despite overlap and synthetic table header on chunk 1+
        fulltext.validate_fulltext(record, stored_chunks)

        # Corrupting chunk content must still fail validation
        tampered = [dict(c) for c in stored_chunks]
        tampered[-1]["content"] = "| Fake | Header | Row |\n|---|---|---|\n" + tampered[-1]["content"]
        with self.assertRaisesRegex(RuntimeError, "invalid"):
            fulltext.validate_fulltext(record, tampered)

        # Table service must reconstruct exact 120-row table without duplicating overlapped rows
        with patch.object(table_service, "get_document_chunks", return_value=stored_chunks):
            tables = table_service.document_tables({"id": 42, "filename": "inventory.md"}, user_id=1)
        self.assertEqual(len(tables), 1)
        self.assertEqual(len(tables[0]["rows"]), 120)
        self.assertEqual(tables[0]["numeric"], ["Stock", "Price"])

    def test_upload_pipeline_embeds_context_header_but_stores_verbatim_content(self):
        raw_chunks = [
            SimpleNamespace(
                text="## Login\nUsers authenticate with MFA.",
                token_count=8,
                start_index=10,
                end_index=47,
                context_header="# Security Spec\n## Login",
            )
        ]
        embedded_inputs: list[list[str]] = []
        saved_payloads: list[list[dict]] = []

        with (
            patch.object(documents, "get_user_settings", return_value={"chat_provider": "ollama", "chat_model": "m"}),
            patch.object(documents.storage_service, "download_file", return_value=b"raw"),
            patch.object(
                documents,
                "run_preprocessing",
                return_value=SimpleNamespace(
                    markdown="# Security Spec\n\n## Login\nUsers authenticate with MFA.",
                    completeness="complete",
                    tool="direct",
                    notes=[],
                ),
            ),
            patch.object(documents, "chunk_markdown_with_chonkie", return_value=raw_chunks),
            patch.object(documents, "check_llm_configured", return_value=(True, "")),
            patch.object(documents, "generate_document_summary", return_value="summary"),
            patch.object(
                documents,
                "generate_embeddings_for_chunks",
                side_effect=lambda texts, _s: embedded_inputs.append(texts) or [[0.1, 0.2]],
            ),
            patch.object(
                documents,
                "save_document_chunks",
                side_effect=lambda _d, _p, payload: saved_payloads.append(payload) or [1],
            ),
            patch.object(documents, "find_project_by_id", return_value={"id": 3, "expert": "basic"}),
            patch.object(documents, "update_project_document_status"),
        ):
            documents._process_document(7, 3, 2, "key", "spec.md", 512)

        self.assertEqual(
            embedded_inputs[0][0],
            "# Security Spec\n## Login\n\n## Login\nUsers authenticate with MFA.",
        )
        self.assertEqual(saved_payloads[0][0]["content"], "## Login\nUsers authenticate with MFA.")
        self.assertEqual(saved_payloads[0][0]["context_header"], "# Security Spec\n## Login")
        self.assertEqual(saved_payloads[0][0]["start_index"], 10)
        self.assertEqual(saved_payloads[0][0]["end_index"], 47)

    def test_upload_pipeline_incorporates_chunk_summaries(self):
        raw_chunks = [
            SimpleNamespace(
                text="## Login\nUsers authenticate with MFA.",
                token_count=8,
                start_index=10,
                end_index=47,
                context_header="# Security Spec\n## Login",
            )
        ]
        embedded_inputs: list[list[str]] = []
        saved_payloads: list[list[dict]] = []

        with (
            patch.object(documents, "get_user_settings", return_value={"chat_provider": "ollama", "chat_model": "m"}),
            patch.object(documents.storage_service, "download_file", return_value=b"raw"),
            patch.object(
                documents,
                "run_preprocessing",
                return_value=SimpleNamespace(
                    markdown="# Security Spec\n\n## Login\nUsers authenticate with MFA.",
                    completeness="complete",
                    tool="direct",
                    notes=[],
                ),
            ),
            patch.object(documents, "chunk_markdown_with_chonkie", return_value=raw_chunks),
            patch.object(documents, "check_llm_configured", return_value=(True, "")),
            patch.object(documents, "generate_document_summary", return_value="Security overview summary"),
            patch.object(
                documents,
                "generate_chunk_summaries",
                return_value=["Specifies user MFA requirements for SSO authentication."],
            ),
            patch.object(
                documents,
                "generate_embeddings_for_chunks",
                side_effect=lambda texts, _s: embedded_inputs.append(texts) or [[0.1, 0.2]],
            ),
            patch.object(
                documents,
                "save_document_chunks",
                side_effect=lambda _d, _p, payload: saved_payloads.append(payload) or [1],
            ),
            patch.object(documents, "find_project_by_id", return_value={"id": 3, "expert": "basic"}),
            patch.object(documents, "update_project_document_status"),
        ):
            documents._process_document(7, 3, 2, "key", "spec.md", 512)

        # 1. Embedding text must include the contextual summary prefix, section header, and chunk content
        self.assertEqual(
            embedded_inputs[0][0],
            "【Context】Specifies user MFA requirements for SSO authentication.\n\n# Security Spec\n## Login\n\n## Login\nUsers authenticate with MFA.",
        )
        # 2. Saved chunk payload must preserve original verbatim content without modification
        self.assertEqual(saved_payloads[0][0]["content"], "## Login\nUsers authenticate with MFA.")
        # 3. Saved chunk payload must store the generated summary
        self.assertEqual(saved_payloads[0][0]["summary"], "Specifies user MFA requirements for SSO authentication.")
        self.assertEqual(saved_payloads[0][0]["context_header"], "# Security Spec\n## Login")


if __name__ == "__main__":
    unittest.main()


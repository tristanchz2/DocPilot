import io


def test_chunking_requires_authentication(client):
    response = client.post("/api/chunking", json={"filename": "doc.md", "content": "# Hello"})
    assert response.status_code == 401


def test_chunking_rejects_non_md_files(signed_in):
    # Non-md file like pdf or txt should be rejected with 400
    response = signed_in.post(
        "/api/chunking",
        json={"filename": "research.pdf", "content": "Sample content"},
    )
    assert response.status_code == 400
    assert "Only Markdown (.md) files are currently supported" in response.json()["detail"]

    response2 = signed_in.post(
        "/api/chunking",
        json={"filename": "data.csv", "content": "a,b,c"},
    )
    assert response2.status_code == 400


def test_chunking_markdown_success(signed_in):
    md_content = """# Machine Learning in Healthcare

Machine learning algorithms analyze large-scale electronic health records.

## Deep Learning Models
Convolutional neural networks are commonly applied to radiology scans.
Recurrent models handle time-series vital measurements.

## Challenges
- Interpretability
- Dataset bias
- Regulatory clearance
"""
    response = signed_in.post(
        "/api/chunking",
        json={"filename": "healthcare.md", "content": md_content, "chunk_size": 256},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["filename"] == "healthcare.md"
    assert data["total_chunks"] >= 1
    assert data["total_characters"] == len(md_content)
    assert len(data["chunks"]) == data["total_chunks"]
    first = data["chunks"][0]
    assert "text" in first
    assert "token_count" in first
    assert first["index"] == 0


def test_chunking_supports_semantic_overlap_and_context_headers(signed_in):
    paragraphs = "\n\n".join(
        f"Paragraph {i}. Distributed consensus protocols replicate state machines reliably across nodes. "
        f"Leader election and log compaction ensure fault tolerance in cluster {i}."
        for i in range(12)
    )
    response = signed_in.post(
        "/api/chunking",
        json={"filename": "consensus.md", "content": paragraphs, "chunk_size": 90},
    )
    assert response.status_code == 200
    chunks = response.json()["chunks"]
    assert len(chunks) >= 3
    assert any(
        chunks[i]["start_index"] < chunks[i - 1]["end_index"]
        for i in range(1, len(chunks))
    )

    no_overlap_resp = signed_in.post(
        "/api/chunking",
        json={
            "filename": "consensus.md",
            "content": paragraphs,
            "chunk_size": 90,
            "chunk_overlap": 0,
        },
    )
    assert no_overlap_resp.status_code == 200
    no_overlap_chunks = no_overlap_resp.json()["chunks"]
    assert all(
        no_overlap_chunks[i]["start_index"] >= no_overlap_chunks[i - 1]["end_index"]
        for i in range(1, len(no_overlap_chunks))
    )


def test_chunking_file_upload(signed_in):
    # Success with .md file upload
    file_bytes = b"# Guide\n\nStep 1: Install dependencies.\n\nStep 2: Run server."
    response = signed_in.post(
        "/api/chunking/file",
        files={"file": ("guide.md", io.BytesIO(file_bytes), "text/markdown")},
    )
    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["total_chunks"] >= 1

    # Rejection with non-md upload
    pdf_bytes = b"%PDF-1.4 sample pdf content"
    bad_response = signed_in.post(
        "/api/chunking/file",
        files={"file": ("report.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert bad_response.status_code == 400
    assert "Only Markdown (.md) files are currently supported" in bad_response.json()["detail"]

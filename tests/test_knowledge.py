import io
import re

import numpy as np
import pytest
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject, DictionaryObject, NameObject,
)

from app.knowledge_embedding import chunk_sections
from app.knowledge_parse import extract, validate_file


def tokenizer(text, **kwargs):
    return {"offset_mapping": [match.span() for match in re.finditer(r"\S+", text)]}


class FixtureEncoder:
    tokenizer = staticmethod(tokenizer)

    def encode(self, texts, **kwargs):
        return np.array([[1.0] + [0.0] * 383 for _ in texts])


def test_markdown_headings_and_overlap():
    sections = extract("runbook.md", b"# Root\n## Payment\none two three four five\n", 1000)
    assert sections[0].heading == "Root / Payment"
    parts = chunk_sections(sections, tokenizer, 3, 1)
    assert [p.text for p in parts] == ["one two three", "three four five"]
    assert all(p.heading == "Root / Payment" for p in parts)


def test_html_ignores_executable_content():
    sections = extract("help.html", b"<h1>Payment</h1><p>Retry carefully</p><script>secret()</script>", 1000)
    assert sections[0].heading == "Payment"
    assert sections[0].text == "Retry carefully"


def test_json_and_text():
    sections = extract("incident.json", b'{"symptom":"timeout","steps":["inspect traces"]}', 1000)
    assert [section.heading for section in sections] == ["symptom", "steps"]
    assert extract("runbook.txt", b"Plain text", 1000)[0].text == "Plain text"


def test_pdf_pages():
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 100 Td (Payment timeout) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    section = extract("runbook.pdf", output.getvalue(), 10000)[0]
    assert section.page == 1 and section.text == "Payment timeout"


@pytest.mark.parametrize("filename,payload,limit", [
    ("../a.md", b"x", 10), ("a.exe", b"x", 10), ("a.pdf", b"x", 10),
    ("a.md", b"\x00", 10), ("a.md", b"long", 2), ("a.md", b"", 10),
])
def test_invalid_upload(filename, payload, limit):
    with pytest.raises(ValueError):
        validate_file(filename, payload, limit)


def test_invalid_github_config_rejected_before_network():
    from app.knowledge_cli import github_file

    with pytest.raises(ValueError):
        github_file(None, "owner/repo", "main", "README.md", 1000)
    with pytest.raises(ValueError):
        github_file(None, "owner/repo", "a" * 40, "../README.md", 1000)


def test_github_private_repository_rejected():
    from app.knowledge_cli import github_file

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"private": True, "visibility": "private"}

    class Client:
        def get(self, url, **kwargs):
            return Response()

    with pytest.raises(ValueError, match="public"):
        github_file(Client(), "owner/repo", "a" * 40, "README.md", 1000)

def test_upload_limits_and_auth(settings):
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from app.main import create_app

    configured = settings.model_copy(update={"kb_max_upload_bytes": 1024,
                                              "telemetry_api_token": SecretStr("fixture-token-123456789012")})
    with TestClient(create_app(configured)) as client:
        url = "/api/v1/documents?source_key=fixture&filename=a.md&license=fixture"
        assert client.post(url, content=b"hello", headers={"Content-Type": "text/plain"}).status_code == 401
        headers = {"Content-Type": "text/plain", "Authorization": "Bearer fixture-token-123456789012"}
        assert client.post(url, content=b"x" * 1025, headers=headers).status_code == 413
        assert client.post(url.replace("a.md", "a.exe"), content=b"x", headers=headers).status_code == 400
        assert client.post(url, content=b"x", headers={**headers, "Content-Type": "application/zip"}).status_code == 415


def test_public_github_file_uses_only_configured_paths():
    from app.knowledge_cli import github_file

    requests = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def raise_for_status(self):
            pass

        def json(self):
            return {"private": False, "visibility": "public"}

        def iter_bytes(self):
            return iter([b"hello", b" world"])

    class Client:
        def get(self, url, **kwargs):
            requests.append(url)
            return Response()

        def stream(self, method, url):
            requests.append(url)
            return Response()

    revision = "a" * 40
    data, url = github_file(Client(), "owner/repo", revision, "docs/a.md", 100)
    assert data == b"hello world"
    assert url == f"https://github.com/owner/repo/blob/{revision}/docs/a.md"
    assert requests == ["https://api.github.com/repos/owner/repo",
                        f"https://raw.githubusercontent.com/owner/repo/{revision}/docs/a.md"]
    with pytest.raises(ValueError, match="limit"):
        github_file(Client(), "owner/repo", revision, "docs/a.md", 5)

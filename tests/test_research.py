import asyncio
import io
import socket
import pytest
from reach_research import ResearchClient, ResearchError, parse_html, parse_text, parse_pdf, validate_public_url
from reach_research.network import PublicResolver


@pytest.mark.parametrize("url", ["http://localhost", "http://127.0.0.1", "http://[::1]", "http://10.2.3.4", "http://169.254.169.254", "http://[::ffff:8.8.8.8]", "http://192.168.1.1", "http://example.com:8080", "https://user:pass@example.com", "file:///etc/passwd", "https://site.internal", "https://example.com\\@localhost", "https://example.com/\n"])
def test_blocked_urls(url):
    with pytest.raises(ResearchError):
        validate_public_url(url)


def test_original_evidence_and_script_removal():
    doc = parse_html('<title>Team</title><script>fake@example.org</script><a href="mailto:ada@example.org">Ada Example</a><a href="/work">Work</a>', source_url="https://example.org/team#top")
    assert doc.source_url == "https://example.org/team"
    assert "fake@example.org" not in doc.text
    assert doc.emails == ("ada@example.org",)
    assert doc.contacts[0].name == "Ada Example"
    assert doc.contacts[0].source_url == doc.source_url
    assert doc.links == ("https://example.org/work",)
    assert len(doc.sha256) == 64
    assert doc.to_dict()["contacts"][0]["email"] == "ada@example.org"


def test_ambiguous_people_are_not_joined():
    doc = parse_html('<article><h2>Ada Example</h2><h2>Lin Example</h2><a href="mailto:info@example.org">Email</a></article>', source_url="https://example.org")
    assert not doc.contacts


def test_text_never_infers_person_identity():
    doc = parse_text("Ada Example\ninfo@example.org", source_url="https://example.org")
    assert doc.emails == ("info@example.org",)
    assert not doc.contacts


def test_truncation_and_input_limit():
    doc = parse_text("x" * 240001, source_url="https://example.org")
    assert doc.truncated and len(doc.text) == 240000
    with pytest.raises(ResearchError):
        parse_text(b"x" * 8000001, source_url="https://example.org")


def test_redirect_checks_private_destination():
    class Client(ResearchClient):
        async def _request(self, url):
            return 302, {"Location": "http://127.0.0.1/"}, b""
    with pytest.raises(ResearchError, match="IP"):
        asyncio.run(Client().fetch("https://example.org"))


def test_final_url_and_response_type():
    class Client(ResearchClient):
        async def _request(self, url):
            if url.endswith("/start"):
                return 302, {"Location": "/final"}, b""
            return 200, {"Content-Type": "text/plain"}, b"Evidence"
    doc = asyncio.run(Client().fetch("https://example.org/start"))
    assert doc.source_url == "https://example.org/final"
    assert doc.text == "Evidence"


@pytest.mark.parametrize("status,headers,body", [(302,{"location":"/"},b""),(200,{"content-type":"image/png"},b"image"),(500,{},b"error"),(200,{"content-type":"text/plain"},b"abcd")])
def test_fetch_failure_limits(status, headers, body):
    class Client(ResearchClient):
        async def _request(self, url):
            return status, headers, body
    with pytest.raises(ResearchError):
        asyncio.run(Client(max_bytes=3).fetch("https://example.org"))


def test_mixed_private_and_public_dns_is_rejected(monkeypatch):
    async def scenario():
        loop = asyncio.get_running_loop()
        async def resolve(*args, **kwargs):
            return [(socket.AF_INET,socket.SOCK_STREAM,6,"",("8.8.8.8",443)),
                    (socket.AF_INET,socket.SOCK_STREAM,6,"",("127.0.0.1",443))]
        monkeypatch.setattr(loop, "getaddrinfo", resolve)
        with pytest.raises(ResearchError, match="private"):
            await PublicResolver().resolve("example.org", 443)
    asyncio.run(scenario())


def test_resolver_returns_vetted_ip_without_second_resolution(monkeypatch):
    async def scenario():
        loop = asyncio.get_running_loop()
        async def resolve(*args, **kwargs):
            return [(socket.AF_INET,socket.SOCK_STREAM,6,"",("8.8.8.8",443))]
        monkeypatch.setattr(loop, "getaddrinfo", resolve)
        found = await PublicResolver().resolve("example.org", 443)
        assert found[0]["host"] == "8.8.8.8"
        assert found[0]["hostname"] == "example.org"
        assert found[0]["flags"] == socket.AI_NUMERICHOST
    asyncio.run(scenario())


def test_pdf_blank_and_encrypted_rejected():
    pypdf = pytest.importorskip("pypdf")
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=100, height=100)
    for encrypted in (False, True):
        if encrypted:
            writer.encrypt("secret")
        buffer = io.BytesIO(); writer.write(buffer)
        with pytest.raises(ResearchError):
            asyncio.run(parse_pdf(buffer.getvalue(), source_url="https://example.org/file.pdf"))


def test_pdf_extracts_text_and_provenance():
    pypdf = pytest.importorskip("pypdf")
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    writer = pypdf.PdfWriter(); page = writer.add_blank_page(width=400, height=400)
    font = DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):writer._add_object(font)})})
    stream = DecodedStreamObject(); stream.set_data(b"BT /F1 12 Tf 20 200 Td (Battery research. contact@example.org) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO(); writer.write(buffer)
    doc = asyncio.run(parse_pdf(buffer.getvalue(), source_url="https://example.org/paper.pdf"))
    assert "Battery research" in doc.text
    assert doc.kind == "pdf" and "contact@example.org" in doc.emails

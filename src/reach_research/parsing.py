"""Offline parsers with explicit source attribution and bounded outputs."""
from __future__ import annotations
import asyncio
import hashlib
import importlib.util
import json
import sys
from dataclasses import dataclass, asdict
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from .contacts import html_contact_evidence, pdf_contact_evidence, published_emails
from .errors import ResearchError
from .network import validate_public_url


@dataclass(frozen=True)
class ContactEvidence:
    email: str
    name: str
    source_url: str
    quote: str
    kind: str
    page_number: int | None = None


@dataclass(frozen=True)
class SourceDocument:
    source_url: str
    title: str
    text: str
    sha256: str
    kind: str
    emails: tuple[str, ...] = ()
    contacts: tuple[ContactEvidence, ...] = ()
    links: tuple[str, ...] = ()
    truncated: bool = False

    def to_dict(self) -> dict:
        """Return JSON-serializable evidence, including source attribution."""
        return asdict(self)


def _input(data, source_url):
    if isinstance(data, str):
        data = data.encode("utf-8")
    if not isinstance(data, bytes):
        raise TypeError("data must be bytes or a string")
    if len(data) > 8_000_000:
        raise ResearchError("Source exceeds the 8 MB input limit")
    return data, validate_public_url(source_url)


def _contacts(evidence, url):
    return tuple(ContactEvidence(m["email"], m.get("label", ""), url,
        m.get("quote", ""), m.get("source_kind", "published"), m.get("page_number"))
        for m in evidence["email_mentions"])


def parse_html(data: bytes | str, *, source_url: str) -> SourceDocument:
    """Parse supplied HTML without fetching resources or executing scripts.

    Names are bound only when the page explicitly associates them with an email.
    Extracted contacts are observed claims, not verified identity or permission
    to contact someone. Visible text is normalized and limited to 240k chars.
    """
    data, url = _input(data, source_url)
    soup = BeautifulSoup(data, "html.parser")
    evidence = html_contact_evidence(soup)
    title = soup.title.get_text(" ", strip=True)[:500] if soup.title else ""
    for tag in soup(["script", "style", "svg", "iframe"]):
        tag.decompose()
    links = []
    for anchor in soup.find_all("a", href=True)[:3000]:
        try:
            link = validate_public_url(urljoin(url, str(anchor["href"])))
            if link not in links:
                links.append(link)
        except ResearchError:
            continue
    text = soup.get_text(" ", strip=True)
    return SourceDocument(url, title, text[:240000], hashlib.sha256(data).hexdigest(), "html",
        tuple(evidence["emails"]), _contacts(evidence, url), tuple(links), len(text) > 240000)


def parse_text(data: bytes | str, *, source_url: str) -> SourceDocument:
    """Parse UTF-8 plain text; no names are inferred from nearby addresses."""
    data, url = _input(data, source_url)
    text = data.decode("utf-8", errors="replace")
    return SourceDocument(url, "", text[:240000], hashlib.sha256(data).hexdigest(), "text",
        tuple(published_emails(text[:240000])), truncated=len(text) > 240000)


async def parse_pdf(data: bytes, *, source_url: str) -> SourceDocument:
    """Extract text PDFs in a timed child process; requires the `pdf` extra.

    Supports Linux/macOS only; at most 40 pages and 240k text characters. Linux
    also applies an address-space limit. Image-only PDFs need a separate OCR
    step. Password-protected PDFs are rejected. Cancellation kills the child.
    """
    data, url = _input(data, source_url)
    if not data.startswith(b"%PDF-"):
        raise ResearchError("Input is not a PDF")
    if sys.platform == "win32":
        raise ResearchError("Bounded PDF extraction requires Linux or macOS")
    if importlib.util.find_spec("pypdf") is None:
        raise ResearchError("PDF extraction needs pip install 'reach-research[pdf]'")
    process = await asyncio.create_subprocess_exec(sys.executable, "-m", "reach_research._pdf",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        output, _ = await asyncio.wait_for(process.communicate(data), timeout=12)
    except BaseException as exc:
        if process.returncode is None:
            process.kill()
            await process.wait()
        if isinstance(exc, TimeoutError):
            raise ResearchError("PDF extraction exceeded 12 seconds") from None
        raise
    if process.returncode or len(output) > 1_500_000:
        raise ResearchError("PDF extraction failed or exceeded its limits")
    try:
        parsed = json.loads(output)
        pages = parsed["text_pages"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ResearchError("PDF parser returned invalid data") from exc
    evidence = pdf_contact_evidence(pages)
    return SourceDocument(url, parsed["title"], "\n\n".join(p["text"] for p in pages),
        hashlib.sha256(data).hexdigest(), "pdf", tuple(evidence["emails"]),
        _contacts(evidence, url), truncated=parsed["truncated"])

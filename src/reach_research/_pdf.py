"""Private bounded PDF subprocess entry point."""
from __future__ import annotations
import io
import json
import sys
PDF_MAX_BYTES = 8_000_000
PDF_MAX_PAGES = 40
PDF_MAX_TEXT = 240_000
def _pdf_child(data: bytes) -> dict:
    from pypdf import PdfReader
    if len(data) > PDF_MAX_BYTES or not data.startswith(b"%PDF-"):
        raise ValueError("PDF input is invalid or exceeds its size limit")
    reader = PdfReader(io.BytesIO(data), strict=True)
    if reader.is_encrypted:
        raise ValueError("Encrypted PDF cannot be read")
    pages, remaining = [], PDF_MAX_TEXT
    total = len(reader.pages)
    for index in range(min(total, PDF_MAX_PAGES)):
        if remaining <= 0:
            break
        page = reader.pages[index]
        stream = page.get_contents()
        if stream and len(stream.get_data()) > 8_000_000:
            raise ValueError("PDF page content exceeds its size limit")
        text = (page.extract_text() or "")[:min(20000, remaining)]
        pages.append({"page_number": index + 1, "text": text})
        remaining -= len(text)
    if not any(p["text"].strip() for p in pages):
        raise ValueError("PDF has no extractable text; scanned documents require OCR")
    title = str((reader.metadata or {}).get("/Title") or "")[:500]
    return {"title": title, "text_pages": pages, "total_pages": total, "truncated": total > len(pages) or remaining <= 0}


def main():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
        if sys.platform.startswith("linux"):
            resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))
        data = sys.stdin.buffer.read(PDF_MAX_BYTES + 1)
        print(json.dumps(_pdf_child(data)))
    except Exception:
        print(json.dumps({"error": "PDF cannot be extracted within its limits"}))
        sys.exit(1)

if __name__ == "__main__":
    main()

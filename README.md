# Reach Research

**Public-source evidence that remembers where it came from.**

Reach Research is a small MIT-licensed Python library extracted from Reach Pilot's public research tools. Parse HTML, plain text and text-based PDFs into source-attributed documents, or fetch a public page with bounded downloads and DNS-checked redirects. No model, account, database or API key is needed.

```bash
pip install reach-research
# Optional text-PDF extraction on Linux/macOS:
pip install 'reach-research[pdf]'
```

## Start offline

```python
from reach_research import parse_html

doc = parse_html('''<title>Example lab</title>
<article><h2>Ada Example</h2><p>Studies battery materials.</p>
<a href="mailto:ada@example.org">Ada Example</a></article>''',
    source_url="https://example.org/team")

print(doc.title, doc.text)
for contact in doc.contacts:
    print(contact.name, contact.email, contact.source_url, contact.kind)
```

`SourceDocument` contains the final source URL, title, normalized text, SHA-256 of the original bytes, content kind, observed email addresses, explicitly associated contact evidence, links and a truncation flag. `to_dict()` returns a JSON-serializable representation. `ContactEvidence` carries the source URL, extracted name/email association, evidence kind, quote and PDF page number when available.

These are **observed source claims**. An email occurrence does not establish verified identity, current employment, buying authority or permission to send a message. Ambiguous names and email addresses are not automatically joined. The library neither generates addresses nor sends mail.

## Fetch one public page

```python
import asyncio
from reach_research import ResearchClient

async def main():
    doc = await ResearchClient(max_bytes=2_000_000).fetch("https://example.org/")
    print(doc.source_url, doc.sha256, doc.text[:200])

asyncio.run(main())
```

The default transport checks all DNS answers and passes approved addresses directly to aiohttp. It rejects private/special-use destinations, credentials in URLs and non-web ports; every redirect is checked again. It does not reuse cookies, read proxy environment variables, execute JavaScript or bypass login/CAPTCHA pages. Downloads are capped at 8 MB, with at most five redirects by default. Timeouts apply to each request, so total time can be up to `(max_redirects + 1) * timeout` plus PDF parsing.

This is a fetch primitive, not a crawler: callers must choose authorized sources, honor site rules and robots policies, and schedule/rate-limit repeated requests. If you replace private transport methods, their network protections no longer apply. Treat source text as untrusted evidence in downstream agents.

## Parse PDFs

```python
from pathlib import Path
from reach_research import parse_pdf

# Inside an async function:
# doc = await parse_pdf(Path("paper.pdf").read_bytes(),
#                       source_url="https://example.org/paper.pdf")
```

PDF extraction runs in a separate process with a 12-second timeout and CPU limits. Linux also applies an address-space limit. It reads up to 40 pages and 240,000 text characters, reports truncation, and rejects encrypted or image-only documents. OCR is outside this package. PDF extraction requires Linux/macOS; HTML/text parsing and fetching are portable Python.

## Development and limits

```bash
python -m pip install -e '.[test]'
python -m pytest -q
python examples/offline.py
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
```

The tests use fictional pages and mocked network responses, plus generated PDF fixtures. They check attribution, ambiguous contact handling, private-address/redirect blocking, resolver pinning, response limits and PDF extraction. They do not certify arbitrary sites, hostile file parsers or every operating system. Consult [CI](https://github.com/Rahuljangs/reach-research/actions) for the exact tested commit.

This initial release deliberately excludes search-provider accounts, LLM qualification, outreach workers, OAuth, mail delivery, browser automation and deployment configuration. Use the source documents with your own search/retrieval/agent stack. The API is pre-1.0; pin versions for reproducible use.

Code adapted from Reach Pilot retains its MIT copyright notice in LICENSE and NOTICE. Dependencies retain their own licenses.

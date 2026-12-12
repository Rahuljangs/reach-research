"""Fictional offline example; no network or account access."""
from reach_research import parse_html

document = parse_html('''<title>Example laboratory</title>
<article><h2>Ada Example</h2><p>Studies battery materials.</p>
<a href="mailto:ada@example.org">Ada Example</a></article>''',
    source_url="https://example.org/team")
assert document.source_url == "https://example.org/team"
assert "ada@example.org" in document.emails
for contact in document.contacts:
    print(contact.name, contact.email, contact.source_url, contact.kind)

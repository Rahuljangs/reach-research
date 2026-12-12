"""Source-attributed public research primitives. No account or model required."""
from .errors import ResearchError
from .network import ResearchClient, validate_public_url
from .parsing import ContactEvidence, SourceDocument, parse_html, parse_text, parse_pdf
from .contacts import published_emails

__all__ = ["ResearchClient", "ResearchError", "ContactEvidence", "SourceDocument",
           "parse_html", "parse_text", "parse_pdf", "published_emails", "validate_public_url"]

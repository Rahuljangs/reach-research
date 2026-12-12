"""Source-bound contact parsing adapted from MIT-licensed Reach Pilot."""
from __future__ import annotations
import re
import json
from urllib.parse import unquote
from bs4 import BeautifulSoup
EMAIL = re.compile(r"(?<![\w.!#$%&'*+/=?^_`{|}~-])([A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63})(?![\w.-])")

PERSON = re.compile(r"(?:[A-ZÀ-ÖØ-Þ][\wÀ-ÿ'’-]+|[A-Z]\.)[ \t]+(?:[A-ZÀ-ÖØ-Þ][\wÀ-ÿ'’-]+|[A-Z]\.)(?:[ \t]+(?:[A-ZÀ-ÖØ-Þ][\wÀ-ÿ'’-]+|[A-Z]\.)){0,3}")

NON_NAMES = {"quantum", "research", "laboratory", "institute", "university", "department", "contact", "email", "principal", "investigator", "professor", "publications", "group", "team", "about", "and"}

def normalize_person_name(value) -> str:
    """Compare names without leading Dr/Prof titles; never rewrite source proof.

    Titles must be complete leading tokens followed by whitespace. Only their
    optional period (including ``Dr .``) is removed; initials, name spelling,
    suffixes, other words and punctuation remain significant.
    """
    normalized = " ".join(str(value or "").casefold().split())
    return re.sub(r"^(?:(?:dr|prof)(?:\s*\.)?\s+)+", "", normalized)


def person_name(value: str) -> str:
    value = " ".join(value.split()).strip(" ,:;")
    value = re.sub(r"^(?:Email|E-mail|Contact)\s+", "", value, flags=re.I)
    plain = re.sub(r"^(?:(?:dr|prof)(?:\s*\.)?\s+)+", "", value, flags=re.I)
    return value if PERSON.fullmatch(plain) and not (set(plain.lower().split()) & NON_NAMES) else ""


def published_emails(text: str) -> list[str]:
    """Decode explicit separators only: no domain completion or name templates."""
    at = r"(?:@|\[\s*at\s*\]|\(\s*at\s*\)|\s+at\s+)"
    dot = r"(?:\[\s*dot\s*\]|\(\s*dot\s*\)|\s+dot\s+)"
    # A literal period followed by prose is punctuation, not another domain
    # component. Only explicit [dot]/(dot)/' dot ' markers absorb whitespace.
    pattern = r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}\s*" + at + r"\s*[A-Za-z0-9-]{1,63}(?:(?:\.[A-Za-z0-9-]{1,63})|(?:\s*" + dot + r"\s*[A-Za-z0-9-]{1,63})){1,10}"
    decoded = []
    for match in re.finditer(pattern, text, flags=re.I):
        value = re.sub(at, "@", match.group(0), flags=re.I)
        value = re.sub(dot, ".", value, flags=re.I)
        value = re.sub(r"\s+", "", value)
        decoded.extend(EMAIL.findall(value))
    return list(dict.fromkeys(e.lower().rstrip(".") for e in EMAIL.findall(text) + decoded))[:200]


def definition_profile_contacts(soup: BeautifulSoup) -> list[dict]:
    """Bind explicit identity/email fields on one bounded public profile.

    Standard definition lists and the observed CWI label/value grid are supported.
    The page heading alone never supplies a name for an arbitrary address.
    """
    def name_parts(value):
        value = " ".join(str(value).split())
        value = re.sub(r"^(?:(?:Dr|Prof)\s*\.?\s+)+", "", value, flags=re.I)
        if not person_name(value):
            return []
        return [part.casefold().rstrip(".") for part in value.split()]

    def identity_matches(heading, declared):
        full, short = name_parts(heading), name_parts(declared)
        if len(full) < 2 or len(full[0]) < 2 or len(full) != len(short) or len(full[-1]) < 2 or short[-1] != full[-1]:
            return False
        return all(a == b or (len(b) == 1 and a.startswith(b)) for a, b in zip(full[:-1], short[:-1]))

    mentions = []
    blocks = soup.select('dl,.page-introduction__data-grid')[:100]
    for block in blocks:
        if block.find_parent(['footer', 'nav', 'aside']) or len(block.get_text()) > 4000:
            continue
        children = [child for child in block.children if getattr(child, 'name', None)]
        if not children or len(children) > 40 or len(children) % 2:
            continue
        pairs = []
        for label, value in zip(children[::2], children[1::2]):
            if block.name == 'dl':
                valid = label.name == 'dt' and value.name == 'dd' and not value.find(['dl', 'dt', 'dd'])
            else:
                valid = 'page-introduction__data-grid-label' in label.get('class', []) and 'page-introduction__data-grid-value' in value.get('class', [])
            if not valid:
                break
            pairs.append((label.get_text(' ', strip=True).strip(' :').casefold(), value))
        else:
            identity = [value for key, value in pairs if key in {'full name', 'name'}]
            email_fields = [value for key, value in pairs if key in {'email', 'e-mail', 'email address', 'e-mail address'}]
            if len(identity) != 1 or len(email_fields) != 1:
                continue
            if any(re.search(r'\b(?:assistant|secretary|secretariat|contact person|administrator|on behalf)\b', key) for key, _ in pairs):
                continue
            scope = None
            for parent in list(block.parents)[:8]:
                if parent.name in {'body', 'html', '[document]'}:
                    break
                if parent.name not in {'main', 'article', 'section'} or len(parent.get_text()) > 12000:
                    continue
                headings = parent.find_all('h1')
                named_headings = [name_parts(h.get_text(' ', strip=True)) for h in parent.select('h1,h2,h3,h4,h5,h6,[itemprop="name"],.person-name,.profile-name,.staff-name')]
                named_headings = [parts for parts in named_headings if parts]
                if len(headings) == 1:
                    heading_parts = name_parts(headings[0].get_text(' ', strip=True))
                    if heading_parts and all(parts == heading_parts for parts in named_headings):
                        scope = headings[0]
                    break
                # A nearer named section belongs to its own person, even when
                # it uses h2 instead of h1. Never borrow another ancestor's name.
                if headings or named_headings:
                    break
            if scope is None:
                continue
            heading = scope.get_text(' ', strip=True)
            declared = identity[0].get_text(' ', strip=True)
            if not identity_matches(heading, declared):
                continue
            addresses = published_emails(block.get_text(' ', strip=True))
            for anchor in block.select('a[href^="mailto:"]')[:30]:
                addresses += published_emails(unquote(str(anchor['href'])[7:].split('?', 1)[0]))
            addresses = list(dict.fromkeys(addresses))
            if len(addresses) != 1:
                continue
            address = addresses[0]
            if re.match(r'^(?:info|hello|contact|enquir(?:y|ies)|inquiries|sales|office|admin|team|research|business|partners|assistant|secretary|support|press|webmaster|no-?reply)@', address):
                continue
            email_field = email_fields[0]
            field_addresses = published_emails(email_field.get_text(' ', strip=True))
            anchors = email_field.select('a[href^="mailto:"]')
            for anchor in anchors:
                field_addresses += published_emails(unquote(str(anchor['href'])[7:].split('?', 1)[0]))
            if set(field_addresses) != {address}:
                continue
            # An explicit assistant/person label inside the email field is not
            # the named profile's address, even when the field label says Email.
            visible = ' '.join(email_field.get_text(' ', strip=True).split()).casefold()
            if visible not in {address, 'email', 'e-mail', 'contact', heading.casefold(), declared.casefold()}:
                continue
            quote = heading + '\n' + block.get_text(' ', strip=True)
            mentions.append({'email': address, 'label': heading, 'source_kind': 'definition_list_profile', 'quote': quote[:4500]})
    return mentions


def html_contact_evidence(soup: BeautifulSoup) -> dict:
    """Names bound to a single person card, explicit label, or JSON-LD Person."""
    mentions, extra, all_emails = [], [], []
    # Noscript is public alternate content. Parse escaped markup without running it.
    for tag in soup.find_all("noscript")[:50]:
        if "<" in tag.get_text():
            tag.replace_with(BeautifulSoup(tag.get_text(), "html.parser"))
    for script in soup.find_all("script", type=re.compile(r"^application/ld\+json$", re.I))[:30]:
        if len(script.get_text()) > 100_000:
            continue
        try:
            root = json.loads(script.get_text())
        except (ValueError, TypeError):
            continue
        queue, inspected = [root], 0
        while queue and inspected < 300:
            item = queue.pop(0)
            inspected += 1
            if isinstance(item, list):
                queue.extend(item[:100])
                continue
            if not isinstance(item, dict):
                continue
            types = item.get("@type", [])
            if isinstance(types, str):
                types = [types]
            if not isinstance(types, list):
                types = []
            if "Person" in types and isinstance(item.get("name"), str):
                name = item["name"].strip()[:200]
                addresses = item.get("email", [])
                addresses = [addresses] if isinstance(addresses, str) else addresses
                for address in addresses[:10] if isinstance(addresses, list) else []:
                    if not isinstance(address, str):
                        continue
                    found = published_emails(address.removeprefix("mailto:"))
                    if len(found) == 1 and name:
                        quote = "Person: " + name + "; Email: " + found[0]
                        affiliation = item.get("worksFor") or item.get("affiliation")
                        if isinstance(affiliation, dict) and isinstance(affiliation.get("name"), str):
                            quote += "; Affiliation: " + affiliation["name"][:300]
                        mentions.append({"email": found[0], "label": name, "source_kind": "jsonld_person", "quote": quote})
                        all_emails += found
                        extra.append(quote)
            queue.extend(v for v in item.values() if isinstance(v, (dict, list)))
    # Remove executable/hidden script text before looking for explicit addresses.
    clean = BeautifulSoup(str(soup), "html.parser")
    for tag in clean(["script", "style", "svg", "iframe"]):
        tag.decompose()
    all_emails += published_emails(clean.get_text(" ", strip=True))

    def names(container):
        result = []
        for heading in container.select('h1,h2,h3,h4,h5,h6,[itemprop="name"],.person-name,.profile-name,.staff-name')[:100]:
            name = person_name(heading.get_text(" ", strip=True))
            if name and normalize_person_name(name) not in {normalize_person_name(existing) for existing in result}:
                result.append(name)
        return result

    for anchor in clean.select('a[href^="mailto:"]')[:300]:
        addresses = published_emails(unquote(str(anchor.get("href", ""))[7:].split("?", 1)[0]))
        all_emails += addresses
        label = person_name(anchor.get_text(" ", strip=True))
        if label and len(addresses) == 1:
            mentions.append({"email": addresses[0], "label": label, "source_kind": "named_mailto", "quote": anchor.get_text(" ", strip=True)[:500]})
    # A smallest enclosing person card may supply the name for an "Email" link
    # or an explicitly obfuscated address. Never bind a multi-person container.
    cards = BeautifulSoup(str(clean), "html.parser")
    for tag in cards(["footer", "nav", "aside"]):
        tag.decompose()
    containers = cards.select('article,li,section,[itemtype$="/Person"],.person,.profile,.staff-card,.person-card')[:500]
    for container in containers:
        people = names(container)
        if len(people) != 1:
            continue
        original = container.get_text(" ", strip=True)
        other_people = {normalize_person_name(person_name(m.group(0))) for segment in container.stripped_strings
                        for m in PERSON.finditer(segment)} - {"", normalize_person_name(people[0])}
        if other_people:
            continue
        addresses = published_emails(original)
        for a in container.select('a[href^="mailto:"]')[:30]:
            addresses += published_emails(unquote(str(a["href"])[7:].split("?", 1)[0]))
        addresses = list(dict.fromkeys(addresses))
        if len(addresses) != 1:
            continue
        address = addresses[0]
        if re.match(r'^(?:info|hello|contact|sales|office|admin|team|support|press|webmaster|no-?reply)@', address):
            continue
        # Preserve the relevant address window even when the source exceeds the
        # main text budget. The heading/name and exact visible evidence stay linked.
        index = original.lower().find(address)
        quote = original[max(0, index - 150):index + 350] if index >= 0 else original[:1500]
        mentions.append({"email": address, "label": people[0], "source_kind": "single_person_card", "quote": quote})
        all_emails.append(address)
    profile_mentions = definition_profile_contacts(clean)
    mentions.extend(profile_mentions)
    all_emails.extend(mention["email"] for mention in profile_mentions)
    unique = {(m["email"], m["label"]): m for m in mentions}
    return {"emails": list(dict.fromkeys(all_emails))[:200], "email_mentions": list(unique.values())[:200], "extra_text": "\n".join(extra)[:12000]}


def pdf_contact_evidence(pages: list[dict]) -> dict:
    emails, mentions = [], []
    for page in pages:
        text = page["text"]
        found = published_emails(text)
        emails += found
        # Direct printed name/address association is safe across whitespace but
        # never across another author's name or an intervening email address.
        for email in found:
            direct = re.compile(r"(" + PERSON.pattern + r")\s*[,;:]?\s*(?:(?:Email|E-mail|Contact)\s*:?\s*)?" + re.escape(email), re.I)
            for match in direct.finditer(text):
                name = person_name(match.group(1))
                if name:
                    mentions.append({"email": email, "label": name, "source_kind": "pdf_name_email", "page_number": page["page_number"], "quote": match.group(0)[:800]})
        if page["page_number"] != 1:
            continue
        author_area = re.split(r"\b(?:Abstract|Introduction)\b", text[:12000], maxsplit=1, flags=re.I)[0]
        markers = {}
        for match in re.finditer(r"(" + PERSON.pattern + r")\s*([*†‡¹²³⁴⁵⁶⁷⁸⁹]|\d{1,2})(?!\d)", author_area):
            name = person_name(match.group(1))
            if name:
                markers.setdefault(match.group(2), set()).add(name)
        for marker, people in markers.items():
            if len(people) != 1:
                continue
            footnote = re.compile(r"(?:^|\n)\s*" + re.escape(marker) + r"\s*(?:(?:Electronic address|Email|E-mail|Contact)\s*:?\s*)?([^\n]{0,350})", re.I)
            matches = [(m, published_emails(m.group(1))) for m in footnote.finditer(text)]
            addresses = {e for _, values in matches for e in values}
            if len(addresses) == 1:
                match = next(m for m, values in matches if values)
                mentions.append({"email": next(iter(addresses)), "label": next(iter(people)), "source_kind": "pdf_author_footnote",
                                 "page_number": 1, "quote": author_area[:1000] + "\n" + match.group(0)[:500]})
    return {"emails": list(dict.fromkeys(emails))[:200], "email_mentions": list({(m["email"], m["label"]): m for m in mentions}.values())[:200]}


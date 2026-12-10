"""Project bounded search evidence into the browser's existing highlight field."""

from html import escape, unescape
import re

from .passages import evidence_rows

TEXT_FIELDS = ("text_full", "llm_image_text")
HIGHLIGHT = {"encoder": "html", "order": "score", "max_analyzed_offset": 1_000_000, "fields": {
    field: {"fragment_size": 240, "number_of_fragments": 2, "no_match_size": 0}
    for field in TEXT_FIELDS}}
SEMANTIC_PASSAGE = {"name": "semantic_passage", "size": 1, "_source": ["text.text_chunk"]}
MARKERS = re.compile(r"</?em>", re.IGNORECASE)
MATCH = re.compile(r"<em>\s*[^<\s]", re.IGNORECASE)
READER_HEADER = re.compile(r"^(?:\*\*)?(?:Alternate )?Page URL:", re.IGNORECASE)
REPLAY_URL = re.compile(r"^https?://web\.archive\.org/web/\S+$", re.IGNORECASE)
MAX_FRAGMENT = 8192
EXCERPT_CHARS = 300


def clean(fragment, *, highlighted=False):
    # Strip generated reader metadata even when Elasticsearch emphasized part of
    # the label or URL. Leave the original escaped body and its markers intact.
    lines = []
    for line in fragment.splitlines():
        plain = unescape(MARKERS.sub("", line)).strip() if highlighted else line.strip()
        if plain and not (READER_HEADER.match(plain) or REPLAY_URL.fullmatch(plain)):
            lines.append(line.strip())
    return "\n".join(lines)


def keyword_excerpt(highlights):
    if not isinstance(highlights, dict):
        return ""
    for field in TEXT_FIELDS:
        fragments = highlights.get(field)
        if not isinstance(fragments, list):
            continue
        for fragment in fragments[:2]:
            if isinstance(fragment, str) and len(fragment) <= MAX_FRAGMENT:
                excerpt = clean(fragment, highlighted=True)
                if MATCH.search(excerpt):
                    return excerpt
    return ""


def project_excerpts(result):
    for hit in result["hits"]["hits"]:
        excerpt = keyword_excerpt(hit.pop("highlight", {}))
        inner_hits = hit.pop("inner_hits", {})
        if not excerpt and inner_hits:
            try:
                passage = evidence_rows({"inner_hits": inner_hits})["passages"].get("semantic", {})
            except ValueError:
                passage = {}
            body = " ".join(clean(passage.get("text_chunk", "")[:MAX_FRAGMENT]).split())
            if len(body) > EXCERPT_CHARS:
                shortened, _, _ = body[:EXCERPT_CHARS + 1].rpartition(" ")
                body = (shortened or body[:EXCERPT_CHARS]) + "…"
            excerpt = escape(body)
        if excerpt:
            hit["highlight"] = {"text_full": [excerpt]}

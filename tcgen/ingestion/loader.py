"""Load requirement documents and split their text into individual requirements."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from tcgen.ingestion.document import extract_document

_ID = r"(?:[A-Za-z][A-Za-z0-9_-]*-\d+(?:\.\d+)*|\d+(?:\.\d+)+)"
_ID_START = re.compile(rf"^\s*({_ID})\s*[:.)\-–]?\s*(.*)$")
_BULLET_START = re.compile(r"^\s*(?:[-*•▪◦]|\(?\d+[.)]|[A-Za-z][.)])\s+(.*)$")
_PAGE_NUMBER = re.compile(r"^\s*(?:page\s+)?\d+(?:\s+of\s+\d+)?\s*$", re.I)
_PAGE_FOOTER = re.compile(r"^.*\bpage\s+\d+(?:\s+of\s+\d+)?\s*$", re.I)
_BOILERPLATE = re.compile(r"^(?:continued|end of (?:the )?(?:sample )?requirements\.?|confidential)$", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")


def load_document(path: str | Path) -> str:
    """Load a UTF-8 text or PDF file, rejecting unsupported and empty documents."""
    return extract_document(path).text


def clean_text(text: str) -> str:
    """Remove common PDF artifacts, normalize whitespace, and reconnect wrapped lines.

    Repeating first/last lines (headers and footers) and standalone page numbers are
    removed. Newlines before IDs, bullets, and headings are retained as boundaries.
    """
    if not text or not text.strip():
        return ""

    page_blocks = text.replace("\r", "\n").split("\f")
    pages = [[re.sub(r"\s+", " ", line).strip() for line in block.splitlines()] for block in page_blocks]
    pages = [[line for line in page if line] for page in pages]

    # Repeated text in page header/footer positions is much more likely to be
    # document furniture than a requirement. Restrict removal to those regions.
    header_counts: Counter[str] = Counter()
    footer_counts: Counter[str] = Counter()
    for page in pages:
        header_counts.update(line.casefold() for line in page[:3])
        footer_counts.update(line.casefold() for line in page[-3:])
    repeating_headers = {line for line, count in header_counts.items() if count > 1}
    repeating_footers = {line for line, count in footer_counts.items() if count > 1}

    cleaned_pages: list[str] = []
    for page in pages:
        if not page:
            continue
        id_positions = [index for index, line in enumerate(page) if _ID_START.match(line)]
        first_id = id_positions[0] if id_positions else None
        kept: list[str] = []
        for index, line in enumerate(page):
            in_header = index < 3
            in_footer = index >= max(0, len(page) - 3)
            if (
                _PAGE_NUMBER.match(line)
                or _PAGE_FOOTER.match(line)
                or _BOILERPLATE.match(line)
                or (in_header and line.casefold() in repeating_headers)
                or (in_footer and line.casefold() in repeating_footers)
            ):
                continue
            # In ID-bearing documents, introductory titles and section headings
            # before the first requirement are not requirements. Keep any actual
            # bullet requirements that happen to precede the first numbered ID.
            if first_id is not None and index < first_id and not _BULLET_START.match(line):
                continue
            if line.isupper() and re.search(r"[A-Z]", line) and len(line) < 100 and not _starts_new_item(line):
                continue
            kept.append(line)
        if kept:
            cleaned_pages.append("\n".join(kept))

    # Reconnect a word hyphenated at a physical line break, then normalize
    # continuation lines without erasing requirement-ID boundaries.
    raw_lines = "\n".join(cleaned_pages).splitlines()
    kept: list[str] = []
    for line in raw_lines:
        if not line:
            continue
        if line.endswith("-") and kept and not _starts_new_item(line):
            kept[-1] = kept[-1][:-1] + line[:-1]
        elif _starts_new_item(line) or not kept:
            kept.append(line)
        else:
            kept[-1] = f"{kept[-1]} {line}".strip()
    return "\n".join(kept)


def _starts_new_item(line: str) -> bool:
    return bool(_ID_START.match(line) or _BULLET_START.match(line))


def split_requirements(text: str) -> list[tuple[str, str]]:
    """Split a cleaned document into (requirement_id, requirement_text) pairs.

    Explicit ID or bullet lines begin a new item, and continuation lines remain attached.
    When the document has no explicit markers, sentence boundaries provide the fallback.
    """
    cleaned = clean_text(text)
    if not cleaned:
        return []

    explicit: list[tuple[str | None, str, bool]] = []
    current_id: str | None = None
    current_parts: list[str] = []
    current_is_bullet = False

    def flush() -> None:
        nonlocal current_id, current_parts, current_is_bullet
        value = " ".join(part.strip() for part in current_parts if part.strip()).strip()
        if value:
            explicit.append((current_id, value, current_is_bullet))
        current_id, current_parts, current_is_bullet = None, [], False

    for raw_line in cleaned.splitlines():
        # PDF column extraction can place two requirement starts on one line.
        # Split only when the second token has an explicit requirement-ID shape.
        lines = re.split(rf"\s+(?=(?:{_ID})\s*[:.)\-–]?\s+)", raw_line)
        for line in lines:
            line = line.strip()
            if not line:
                continue
            id_match = _ID_START.match(line)
            bullet_match = _BULLET_START.match(line)
            if id_match:
                flush()
                current_id = id_match.group(1)
                current_parts = [id_match.group(2)] if id_match.group(2) else []
            elif bullet_match:
                flush()
                current_parts = [bullet_match.group(1)]
                current_is_bullet = True
            elif current_parts:
                current_parts.append(line)
            else:
                current_parts = [line]
    flush()

    # Documents consisting of paragraphs often have no IDs or list markers.
    has_markers = any(req_id is not None for req_id, _, _ in explicit) or bool(
        re.search(r"(?m)^\s*(?:[-*•▪◦]|\(?\d+[.)]|[A-Za-z][.)])\s+", cleaned)
    )
    if not has_markers:
        sentences = [part.strip() for part in _SENTENCE.split(" ".join(cleaned.splitlines()))]
        items = [sentence for sentence in sentences if sentence]
        return [(f"REQ_{index:03d}", item) for index, item in enumerate(items, start=1)]

    results: list[tuple[str, str]] = []
    generated = 1
    has_explicit_ids = any(req_id is not None for req_id, _, _ in explicit)
    for req_id, req_text, is_bullet in explicit:
        if not req_text:
            continue
        if req_id is None:
            # Ignore document preambles and section headings in a numbered
            # specification. Unnumbered bullets remain valid requirements.
            if has_explicit_ids and not is_bullet:
                continue
            req_id = f"REQ_{generated:03d}"
            generated += 1
        results.append((req_id, req_text))
    return results

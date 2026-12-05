"""Clause-aware text chunker and structured table formatter."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.ingestion.pdf_extractor import ExtractedBlock, ExtractedPage, ExtractedTable

TOKEN_RE = re.compile(r"\w+|[^\w\s]")
CLAUSE_RE = re.compile(r"^(?:Clause\s+)?(\d+(?:\.\d+)+)\b[:\s-]*(.*)$", re.IGNORECASE)
SECTION_RE = re.compile(r"^(?:Section|SECTION)\s+(\d+)\b[:\s-]*(.*)$")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

TARGET_MIN_TOKENS = 300
TARGET_MAX_TOKENS = 500
OVERLAP_TOKENS = 50


@dataclass
class ChunkDraft:
    """Prepared chunk ready for embedding and insertion into PostgreSQL."""

    page_start: int
    page_end: int
    clause_no: str | None
    heading_path: str | None
    chunk_type: str  # "text" | "table"
    text: str
    bboxes: list[dict[str, Any]] = field(default_factory=list)


def count_tokens(text: str) -> int:
    """Count word and punctuation tokens deterministically."""
    return len(TOKEN_RE.findall(text))


def detect_clause_heading(text: str) -> tuple[str | None, str | None]:
    """Extract (clause_no, heading_label) if text starts with a clause or section header."""
    stripped = text.strip()
    m_clause = CLAUSE_RE.match(stripped)
    if m_clause:
        clause_no = m_clause.group(1)
        rest = m_clause.group(2).strip()
        # Treat short lines or bold heading leads as heading titles
        heading = f"{clause_no} {rest[:80]}".strip() if rest else clause_no
        return clause_no, heading
    m_sec = SECTION_RE.match(stripped)
    if m_sec:
        sec = f"Section {m_sec.group(1)}"
        rest = m_sec.group(2).strip()
        return None, f"{sec} {rest[:80]}".strip() if rest else sec
    return None, None


def format_table_chunk(
    table: ExtractedTable,
    clause_no: str | None,
    heading_path: str | None,
) -> ChunkDraft:
    """Render one complete table as a single chunk with header + Row: col=val lines."""
    headers = [h if h else f"Col{idx + 1}" for idx, h in enumerate(table.headers)]
    lines: list[str] = []
    if heading_path:
        lines.append(f"Context: {heading_path}")
    lines.append("Cols: " + " | ".join(headers))
    for row in table.rows:
        pairs = []
        for idx, header in enumerate(headers):
            val = row[idx] if idx < len(row) else ""
            pairs.append(f"{header}={val}")
        lines.append("Row: " + " | ".join(pairs))

    return ChunkDraft(
        page_start=table.page,
        page_end=table.page,
        clause_no=clause_no,
        heading_path=heading_path,
        chunk_type="table",
        text="\n".join(lines),
        bboxes=[{"page": table.page, "rects": [table.bbox]}],
    )


def _merge_bboxes(units: list[tuple[str, int, list[float]]]) -> list[dict[str, Any]]:
    """Group block bounding boxes by 1-based page number."""
    by_page: dict[int, list[list[float]]] = {}
    for _txt, page_no, bbox in units:
        rects = by_page.setdefault(page_no, [])
        if bbox not in rects:
            rects.append(bbox)
    return [{"page": p, "rects": rects} for p, rects in sorted(by_page.items())]


def _split_oversized_block(block: ExtractedBlock, max_tokens: int) -> list[tuple[str, int, list[float]]]:
    """Split a single block exceeding max_tokens along sentence or word boundaries."""
    if count_tokens(block.text) <= max_tokens:
        return [(block.text, block.page, block.bbox)]

    sentences = SENTENCE_SPLIT_RE.split(block.text)
    pieces: list[tuple[str, int, list[float]]] = []
    buf: list[str] = []
    buf_tokens = 0
    for sent in sentences:
        sent_tokens = count_tokens(sent)
        if sent_tokens > max_tokens:
            if buf:
                pieces.append((" ".join(buf), block.page, block.bbox))
                buf = []
                buf_tokens = 0
            words = sent.split()
            cur_words: list[str] = []
            for w in words:
                cur_words.append(w)
                if count_tokens(" ".join(cur_words)) >= max_tokens - 20:
                    pieces.append((" ".join(cur_words), block.page, block.bbox))
                    cur_words = []
            if cur_words:
                pieces.append((" ".join(cur_words), block.page, block.bbox))
            continue

        if buf and buf_tokens + sent_tokens > max_tokens:
            pieces.append((" ".join(buf), block.page, block.bbox))
            buf = [sent]
            buf_tokens = sent_tokens
        else:
            buf.append(sent)
            buf_tokens += sent_tokens

    if buf:
        pieces.append((" ".join(buf), block.page, block.bbox))
    return pieces


def _tail_overlap_units(
    units: list[tuple[str, int, list[float]]],
    overlap_tokens: int,
) -> list[tuple[str, int, list[float]]]:
    """Take trailing words/units up to overlap_tokens for intra-clause continuity."""
    if not units or overlap_tokens <= 0:
        return []
    selected: list[tuple[str, int, list[float]]] = []
    total = 0
    for txt, page_no, bbox in reversed(units):
        toks = count_tokens(txt)
        if total + toks <= overlap_tokens:
            selected.insert(0, (txt, page_no, bbox))
            total += toks
        else:
            words = txt.split()
            needed = max(1, int((overlap_tokens - total) * 0.8))
            tail = " ".join(words[-needed:])
            if tail:
                selected.insert(0, (tail, page_no, bbox))
            break
    return selected


def build_chunks(
    pages: list[ExtractedPage],
    min_tokens: int = TARGET_MIN_TOKENS,
    max_tokens: int = TARGET_MAX_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
) -> list[ChunkDraft]:
    """Build clause-respecting text chunks (300-500 tokens) and 1-chunk-per-table items."""
    chunks: list[ChunkDraft] = []
    current_clause: str | None = None
    current_heading: str | None = None
    buffer: list[tuple[str, int, list[float]]] = []
    buffer_tokens = 0

    def flush_buffer(keep_overlap: bool) -> None:
        nonlocal buffer, buffer_tokens
        if not buffer:
            return
        text = "\n".join(u[0] for u in buffer).strip()
        if text:
            pages_used = [u[1] for u in buffer]
            chunks.append(
                ChunkDraft(
                    page_start=min(pages_used),
                    page_end=max(pages_used),
                    clause_no=current_clause,
                    heading_path=current_heading,
                    chunk_type="text",
                    text=text,
                    bboxes=_merge_bboxes(buffer),
                )
            )
        if keep_overlap:
            buffer = _tail_overlap_units(buffer, overlap_tokens)
            buffer_tokens = sum(count_tokens(u[0]) for u in buffer)
        else:
            buffer = []
            buffer_tokens = 0

    for page in pages:
        if page.used_ocr:
            flush_buffer(keep_overlap=False)
        for block in page.blocks:
            # Skip synthetic running page headers like "Title | Page 3"
            if "| Page " in block.text and len(block.text) < 120 and block.bbox[1] < 45:
                continue

            clause_hit, heading_hit = detect_clause_heading(block.text)
            is_new_clause = clause_hit is not None and clause_hit != current_clause
            is_new_section = (
                clause_hit is None
                and heading_hit is not None
                and heading_hit != current_heading
                and len(block.text) < 120
            )
            if is_new_clause or is_new_section:
                # Never cross a clause heading: flush without overlap
                flush_buffer(keep_overlap=False)
                if clause_hit is not None:
                    current_clause = clause_hit
                if heading_hit is not None:
                    current_heading = heading_hit

            for piece_text, piece_page, piece_bbox in _split_oversized_block(block, max_tokens):
                piece_tokens = count_tokens(piece_text)
                if buffer and buffer_tokens + piece_tokens > max_tokens and buffer_tokens >= min_tokens:
                    flush_buffer(keep_overlap=True)
                elif buffer and buffer_tokens + piece_tokens > max_tokens:
                    flush_buffer(keep_overlap=True)

                buffer.append((piece_text, piece_page, piece_bbox))
                buffer_tokens += piece_tokens

        # Emit page tables as dedicated single chunks with current clause/heading context
        for table in page.tables:
            chunks.append(format_table_chunk(table, current_clause, current_heading))

        if page.used_ocr:
            flush_buffer(keep_overlap=False)

    flush_buffer(keep_overlap=False)
    return chunks

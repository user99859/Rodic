"""Citation validation, hallucinated-label stripping, and Markdown-safe sentence checking."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.answering.amendments import PassageContext

CITATION_MARKER_RE = re.compile(r"\[P(\d+)\]")
SENTENCE_SPLIT_RE = re.compile(
    r"(?<!\bNo)(?<!\bNO)(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bCl)(?<!\bSec)(?<!\betc)(?<!\bM/s)(?<=[.!?])\s+(?=[A-Z\[(])"
)
MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+")
MD_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*(?:\[P\d+\])*\s*$")
MD_FENCE_RE = re.compile(r"^\s*```")
NO_ANSWER_TEXT = "I could not find this in the documents."


@dataclass
class ResolvedCitation:
    """Database-grounded citation sent to the client and persisted on Message."""

    label: str
    document_id: int
    doc_group_id: str
    title: str
    page: int
    bboxes: list[dict[str, Any]]
    snippet: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "document_id": self.document_id,
            "doc_group_id": self.doc_group_id,
            "title": self.title,
            "page": self.page,
            "bboxes": self.bboxes,
            "snippet": self.snippet,
        }


@dataclass
class ValidationResult:
    """Sanitized Markdown answer plus resolved citations and diagnostics."""

    answer: str
    citations: list[ResolvedCitation] = field(default_factory=list)
    rejected_labels: list[str] = field(default_factory=list)
    uncited_sentences: int = 0
    is_not_found: bool = False


def _flag_line_sentences(line: str) -> tuple[str, int]:
    """Flag uncited sentences on a prose or bullet line without breaking Markdown."""
    bullet_prefix = ""
    body = line
    m_bullet = re.match(r"^(\s*(?:[-*+]|\d+[.)])\s+)(.*)$", line)
    if m_bullet:
        bullet_prefix, body = m_bullet.group(1), m_bullet.group(2)

    sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(body.strip()) if s.strip()]
    if not sentences:
        return line, 0

    flagged: list[str] = []
    uncited = 0
    for sent in sentences:
        if CITATION_MARKER_RE.search(sent):
            flagged.append(sent)
        else:
            uncited += 1
            flagged.append(f"{sent} [citation missing]")
    return f"{bullet_prefix}{' '.join(flagged)}", uncited


def validate_and_resolve_citations(
    raw_answer: str,
    passages: list[PassageContext],
) -> ValidationResult:
    """Reject unknown [P#] labels, preserve Markdown structure, and resolve DB metadata."""
    cleaned = raw_answer.strip()
    if not cleaned or cleaned.upper().startswith("NOT_FOUND"):
        return ValidationResult(answer=NO_ANSWER_TEXT, is_not_found=True)

    by_label = {p.label: p for p in passages}
    rejected: list[str] = []
    cited_labels_in_order: list[str] = []

    def _replace_marker(match: re.Match[str]) -> str:
        label = f"P{match.group(1)}"
        if label not in by_label:
            if label not in rejected:
                rejected.append(label)
            return ""
        if label not in cited_labels_in_order:
            cited_labels_in_order.append(label)
        return f"[{label}]"

    sanitized = CITATION_MARKER_RE.sub(_replace_marker, cleaned)
    # Clean leftover double spaces per line without collapsing newlines
    cleaned_lines: list[str] = []
    for raw_line in sanitized.splitlines():
        line = re.sub(r"[ \t]{2,}", " ", raw_line)
        line = re.sub(r"[ \t]+([.,;!?])", r"\1", line).rstrip()
        cleaned_lines.append(line)

    # Check if any table block has a citation inside or right after it
    output_lines: list[str] = []
    uncited_count = 0
    in_code_fence = False
    for idx, line in enumerate(cleaned_lines):
        if MD_FENCE_RE.match(line):
            in_code_fence = not in_code_fence
            output_lines.append(line)
            continue
        if in_code_fence or not line.strip() or MD_HEADING_RE.match(line) or MD_TABLE_ROW_RE.match(line):
            output_lines.append(line)
            continue
        # Don't flag a standalone citation-only line like "[P1]"
        if re.fullmatch(r"(?:\[P\d+\]\s*)+", line.strip()):
            output_lines.append(line)
            continue
        flagged_line, missed = _flag_line_sentences(line)
        uncited_count += missed
        output_lines.append(flagged_line)

    final_text = "\n".join(output_lines).strip()
    if not final_text:
        return ValidationResult(
            answer=NO_ANSWER_TEXT,
            rejected_labels=rejected,
            is_not_found=True,
        )

    resolved: list[ResolvedCitation] = []
    for label in cited_labels_in_order:
        p = by_label[label].chunk
        snippet = " ".join(p.text.split())[:240]
        resolved.append(
            ResolvedCitation(
                label=label,
                document_id=p.document_id,
                doc_group_id=p.doc_group_id,
                title=p.title,
                page=p.page_start,
                bboxes=p.bboxes,
                snippet=snippet,
            )
        )

    return ValidationResult(
        answer=final_text,
        citations=resolved,
        rejected_labels=rejected,
        uncited_sentences=uncited_count,
        is_not_found=False,
    )

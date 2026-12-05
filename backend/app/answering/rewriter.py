"""Follow-up query rewriting (last 4 turns) and Hindi query detection."""

from __future__ import annotations

import re

from app.answering.llm import LLMClient

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


def is_hindi_query(text: str) -> bool:
    """Return True if the text contains Devanagari characters."""
    return bool(DEVANAGARI_RE.search(text))


def rewrite_query(
    question: str,
    history_turns: list[tuple[str, str]],
    llm: LLMClient,
) -> tuple[str, bool]:
    """Rewrite follow-up or Hindi queries into a standalone English retrieval query.

    Uses at most the last 4 turns of (role, content) pairs. Returns
    (standalone_english_query, answer_in_hindi).
    """
    clean_q = question.strip()
    hindi = is_hindi_query(clean_q)
    recent = history_turns[-8:]  # up to 4 user+assistant turn pairs

    if not recent and not hindi:
        return clean_q, False

    history_lines = "\n".join(f"{role.capitalize()}: {content}" for role, content in recent)
    if hindi and not recent:
        prompt_user = (
            f"Translate this Hindi engineering question into clear standalone English search terms.\n"
            f"Question: {clean_q}"
        )
    else:
        prompt_user = (
            f"History:\n{history_lines}\n"
            f"Follow-up: {clean_q}"
        )

    messages = [
        {
            "role": "system",
            "content": (
                "You rewrite follow-up questions into standalone English search queries for road "
                "construction specifications. Preserve exact clause numbers, road layers (WMM, DBM, "
                "GSB, BC, Subgrade, Embankment), and return ONLY the rewritten query."
            ),
        },
        {"role": "user", "content": prompt_user},
    ]
    result = llm.complete(messages, temperature=0.0)
    rewritten = result.text.strip().strip('"') or clean_q
    return rewritten, hindi

"""OpenAI-compatible LLM client and deterministic MockLLMClient for tests."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import get_settings
from app.ingestion.chunker import count_tokens


@dataclass
class LLMResult:
    """Completed text response and token accounting from an LLM call."""

    text: str
    tokens_in: int
    tokens_out: int


class LLMClient(Protocol):
    """Protocol shared by OpenAICompatibleLLM and MockLLMClient."""

    def complete(self, messages: list[dict[str, str]], *, temperature: float = 0.0) -> LLMResult:
        """Run a non-streaming chat completion."""

    def stream_complete(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.0,
    ) -> Iterator[tuple[str, int | None, int | None]]:
        """Yield (text_delta, tokens_in_if_known, tokens_out_if_known)."""


def _raise_for_provider_error(resp: httpx.Response, api_key: str = "") -> None:
    if resp.is_success:
        return

    resp.read()
    message = f"LLM provider returned HTTP {resp.status_code}"
    detail: str | None = None
    try:
        data = resp.json()
    except ValueError:
        data = None

    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            detail = error.get("message") or error.get("detail")
        elif isinstance(error, str):
            detail = error
        if not detail:
            detail = data.get("message") or data.get("detail")

    if not isinstance(detail, str) or not detail.strip():
        detail = resp.text.strip()
    if detail:
        if api_key:
            detail = detail.replace(api_key, "[redacted]")
        message = f"{message}: {detail[:500]}"

    raise RuntimeError(message)


class OpenAICompatibleLLM:
    """HTTP client talking to any OpenAI-compatible /chat/completions endpoint."""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def _payload(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        stream: bool,
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
        }
        if not self._is_gemini_35_or_newer():
            payload["temperature"] = temperature
        return payload

    def _is_gemini_35_or_newer(self) -> bool:
        if not self.base_url.startswith("https://generativelanguage.googleapis.com/"):
            return False
        match = re.match(r"^gemini-(\d+)(?:\.(\d+))?", self.model)
        if match is None:
            return False
        version = (int(match.group(1)), int(match.group(2) or 0))
        return version >= (3, 5)

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def complete(self, messages: list[dict[str, str]], *, temperature: float = 0.0) -> LLMResult:
        url = f"{self.base_url}/chat/completions"
        payload = self._payload(messages, temperature=temperature, stream=False)
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, headers=self._headers(), json=payload)
            _raise_for_provider_error(resp, self.api_key)
            data = resp.json()

        text = data["choices"][0]["message"]["content"] or ""
        usage = data.get("usage") or {}
        tok_in = int(usage.get("prompt_tokens") or sum(count_tokens(m["content"]) for m in messages))
        tok_out = int(usage.get("completion_tokens") or count_tokens(text))
        return LLMResult(text=text, tokens_in=tok_in, tokens_out=tok_out)

    def stream_complete(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.0,
    ) -> Iterator[tuple[str, int | None, int | None]]:
        url = f"{self.base_url}/chat/completions"
        payload = self._payload(messages, temperature=temperature, stream=True)
        tok_in: int | None = None
        tok_out: int | None = None
        with httpx.Client(timeout=self.timeout) as client:
            with client.stream("POST", url, headers=self._headers(), json=payload) as resp:
                _raise_for_provider_error(resp, self.api_key)
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    chunk = json.loads(raw)
                    usage = chunk.get("usage")
                    if usage:
                        tok_in = usage.get("prompt_tokens")
                        tok_out = usage.get("completion_tokens")
                    choices = chunk.get("choices") or []
                    if choices:
                        delta = (choices[0].get("delta") or {}).get("content")
                        if delta:
                            yield delta, tok_in, tok_out


class MockLLMClient:
    """Deterministic offline LLM client for pytest and offline evaluation."""

    def __init__(self, canned_answer: str | None = None) -> None:
        self.canned_answer = canned_answer
        self.recorded_prompts: list[list[dict[str, str]]] = []

    def _synthesize(self, messages: list[dict[str, str]]) -> str:
        self.recorded_prompts.append(messages)
        if self.canned_answer is not None:
            return self.canned_answer

        sys_text = messages[0]["content"] if messages else ""
        user_text = messages[-1]["content"] if messages else ""

        # Rewrite / Hindi translation request
        if "rewrite" in sys_text.lower() and "standalone" in sys_text.lower():
            if "translate this hindi" in user_text.lower():
                # Extract Latin domain tokens/clause numbers or map common Hindi road terms
                q_part = user_text.split("Question:", 1)[-1].strip()
                clause_m = re.search(r"\b(\d+(?:\.\d+)+)\b", q_part)
                latin_tokens = re.findall(r"[A-Za-z0-9.+_-]+", q_part)
                if clause_m:
                    return f"What does clause {clause_m.group(1)} say about {' '.join(latin_tokens)}?"
                return " ".join(latin_tokens) or q_part
            history_match = re.search(r"History:\n(.*?)\nFollow-up:\s*(.+)", user_text, re.DOTALL)
            if history_match:
                hist = history_match.group(1).strip()
                follow = history_match.group(2).strip()
                # Replace pronoun/elliptical follow-up like "and for DBM?" using prior topic
                prior_lines = [ln for ln in hist.splitlines() if ln.startswith("User:")]
                prev_q = prior_lines[-1].removeprefix("User:").strip() if prior_lines else ""
                m_target = re.search(r"(?:and\s+(?:for|what about)\s+)(.+?)\??$", follow, re.IGNORECASE)
                if m_target and prev_q:
                    subject = m_target.group(1).strip()
                    if len(subject.split()) >= 3:
                        return f"What is specified for {subject}?"
                    # Swap known layer/topic token if present, else append
                    swapped = re.sub(
                        r"\b(WMM|DBM|GSB|BC|Subgrade|Embankment|M40)\b",
                        subject,
                        prev_q,
                        count=1,
                        flags=re.IGNORECASE,
                    )
                    if swapped != prev_q:
                        return swapped
                    return f"{subject} ({prev_q})"
            return user_text

        # Answer synthesis over <passages>
        block_match = re.search(r"<passages>\n(.*?)\n</passages>", user_text, re.DOTALL)
        passages_block = block_match.group(1) if block_match else ""
        passages_match = re.findall(
            r"\[(P\d+)\]\s+Document:\s*(.+?)\s*\|\s*Page:\s*(\d+).*?\nStatus:\s*(.+?)\n(.*?)(?=\n\[P\d+\]\s+Document:|\Z)",
            passages_block,
            re.DOTALL,
        )
        if not passages_match:
            return "NOT_FOUND"

        q_match = re.search(r"Question:\s*(.+?)(?:\n|$)", user_text)
        question = q_match.group(1).lower() if q_match else ""
        q_words = set(re.findall(r"[a-z0-9]{3,}", question))
        stop = {"what", "when", "where", "which", "does", "the", "and", "for", "with", "from", "say", "about", "how", "are"}
        q_terms = q_words - stop

        # Check lexical support in retrieved passages
        active_passages = [p for p in passages_match if not p[3].startswith("SUPERSEDED")]
        superseded_passages = [p for p in passages_match if p[3].startswith("SUPERSEDED")]

        best = active_passages[0] if active_passages else passages_match[0]
        best_overlap = 0
        for p in active_passages or passages_match:
            p_words = set(re.findall(r"[a-z0-9]{3,}", p[4].lower()))
            overlap = len(q_terms & p_words)
            if overlap > best_overlap:
                best_overlap = overlap
                best = p

        # If question specifies a package (e.g. "package 2" / "pkg-2"), ensure passage mentions it
        pkg_ref = re.search(r"\b(package\s+[12]|pkg-[12])\b", question)
        if pkg_ref:
            pkg_phrase = pkg_ref.group(1).replace("-", " ")
            if not any(pkg_phrase in p[4].lower() or pkg_ref.group(1) in p[4].lower() for p in passages_match):
                return "NOT_FOUND"

        # If almost no query terms match any passage, refuse via NOT_FOUND
        min_needed = 1 if len(q_terms) < 6 else max(2, len(q_terms) // 3)
        if q_terms and best_overlap < min_needed:
            return "NOT_FOUND"

        snippet = " ".join(best[4].split())[:500]
        if superseded_passages and active_passages:
            old_p = superseded_passages[0]
            new_p = active_passages[0]
            new_snip = " ".join(new_p[4].split())[:500]
            if "write the final answer in clear hindi" in sys_text.lower():
                return (
                    f"नवीनतम संशोधित नियम के अनुसार:\n"
                    f"- {new_snip} [{new_p[0]}]\n"
                    f"- यह परिपत्र पुराने खंड ({old_p[3]}) का स्थान लेता है [{old_p[0]}]"
                )
            return (
                f"### Amended Rule\n"
                f"- **Latest rule:** {new_snip} [{new_p[0]}].\n"
                f"- **Superseded clause:** This circular supersedes the earlier clause ({old_p[3]}) [{old_p[0]}]."
            )

        if "write the final answer in clear hindi" in sys_text.lower():
            return f"- परियोजना दस्तावेज़ों के अनुसार: {snippet} [{best[0]}]"
        if "Cols:" in best[4] and "Row:" in best[4]:
            lines = [ln.strip() for ln in best[4].splitlines() if ln.strip()]
            cols_line = next((ln for ln in lines if ln.startswith("Cols:")), "")
            headers = [h.strip() for h in cols_line.removeprefix("Cols:").split("|") if h.strip()]
            row_lines = [ln.removeprefix("Row:").strip() for ln in lines if ln.startswith("Row:")]
            if headers and row_lines:
                md_rows = [
                    "| " + " | ".join(headers) + " |",
                    "| " + " | ".join(["---"] * len(headers)) + " |",
                ]
                for rl in row_lines:
                    vals = [part.split("=", 1)[-1].strip() for part in rl.split("|")]
                    md_rows.append("| " + " | ".join(vals[: len(headers)]) + " |")
                return f"### Table Summary\n" + "\n".join(md_rows) + f"\n\n- Source table [{best[0]}]."
        return f"- {snippet} [{best[0]}]."

    def complete(self, messages: list[dict[str, str]], *, temperature: float = 0.0) -> LLMResult:
        text = self._synthesize(messages)
        tok_in = sum(count_tokens(m["content"]) for m in messages)
        tok_out = count_tokens(text)
        return LLMResult(text=text, tokens_in=tok_in, tokens_out=tok_out)

    def stream_complete(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.0,
    ) -> Iterator[tuple[str, int | None, int | None]]:
        res = self.complete(messages, temperature=temperature)
        words = res.text.split(" ")
        for idx, word in enumerate(words):
            piece = word if idx == 0 else f" {word}"
            is_last = idx == len(words) - 1
            yield piece, (res.tokens_in if is_last else None), (res.tokens_out if is_last else None)


def get_llm_client() -> LLMClient:
    """Return OpenAICompatibleLLM when LLM_API_KEY is configured, else MockLLMClient."""
    settings = get_settings()
    if settings.llm_api_key and settings.llm_api_key != "your-api-key-here":
        return OpenAICompatibleLLM(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model=settings.llm_model,
        )
    return MockLLMClient()

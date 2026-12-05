"""Tests for OpenAI-compatible LLM request compatibility."""

import httpx
import pytest

from app.answering.llm import OpenAICompatibleLLM, _raise_for_provider_error


@pytest.mark.parametrize(
    ("base_url", "model", "includes_temperature"),
    [
        (
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "gemini-3.5-flash-lite",
            False,
        ),
        (
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "gemini-4-hydrogen",
            False,
        ),
        (
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "gemini-3.1-flash-lite",
            True,
        ),
        ("https://api.openai.com/v1", "gemini-4-hydrogen", True),
    ],
)
def test_payload_temperature_compatibility(
    base_url: str,
    model: str,
    includes_temperature: bool,
) -> None:
    client = OpenAICompatibleLLM(base_url, "test-key", model)

    payload = client._payload(
        [{"role": "user", "content": "Hello"}],
        temperature=0.0,
        stream=True,
    )

    assert ("temperature" in payload) is includes_temperature
    assert payload["stream"] is True


def test_provider_http_error_includes_provider_message() -> None:
    response = httpx.Response(
        400,
        json={"error": {"message": "Unsupported model name"}},
        request=httpx.Request("POST", "https://example.test/chat/completions"),
    )

    with pytest.raises(RuntimeError, match="Unsupported model name"):
        _raise_for_provider_error(response)

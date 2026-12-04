"""Gemini adapter (google-genai SDK). Reads GEMINI_API_KEY from the environment."""

from __future__ import annotations

import os
from typing import Any

from .errors import RateLimitError

RETRYABLE_CODES = {429, 500, 503}
# Finish reasons that mean Gemini refused to answer; retrying the same request won't help.
BLOCKED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY"}


def text_or_raise(response: Any) -> str:
    """Return the reply text. An empty reply is retried (Gemini sends these under heavy load),
    unless the reply was blocked, which is a plain error."""
    text = response.text or ""
    if text.strip():
        return text
    feedback = getattr(response, "prompt_feedback", None)
    blocked = getattr(feedback, "block_reason", None) if feedback else None
    candidates = getattr(response, "candidates", None) or []
    finish = getattr(candidates[0], "finish_reason", None) if candidates else None
    finish = getattr(finish, "name", finish)
    if blocked or finish in BLOCKED:
        raise ValueError(f"Gemini blocked the reply (block_reason={blocked}, finish_reason={finish})")
    raise RateLimitError(f"Gemini returned an empty reply (finish_reason={finish})")


def complete(
    prompt: str,
    *,
    config: Any,
    prompt_name: str,
    schema: dict | None = None,
    images: list[tuple[bytes, str]] | None = None,
) -> str:
    from google import genai  # imported lazily so the fake provider needs no SDK setup
    from google.genai import errors, types

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.")

    settings: dict[str, Any] = {
        "temperature": config.temperature,
        "max_output_tokens": config.max_output_tokens,
    }
    if schema is not None:
        settings["response_mime_type"] = "application/json"
        # Gemini accepts a JSON Schema subset; drop meta keys it doesn't need.
        settings["response_json_schema"] = {
            k: v for k, v in schema.items() if k not in ("$schema", "$id", "title")
        }

    contents: list[Any] = [types.Part.from_bytes(data=data, mime_type=mime) for data, mime in images or []]
    contents.append(prompt)

    client = genai.Client(api_key=api_key)
    try:
        response = client.models.generate_content(
            model=config.model,
            contents=contents,
            config=types.GenerateContentConfig(**settings),
        )
    except errors.APIError as exc:
        if exc.code in RETRYABLE_CODES:
            raise RateLimitError(str(exc)) from exc
        raise
    return text_or_raise(response)

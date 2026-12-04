from types import SimpleNamespace as NS

import pytest

from zines.providers import RateLimitError
from zines.providers.gemini import text_or_raise


def reply(text, finish="STOP", blocked=None):
    return NS(text=text, prompt_feedback=NS(block_reason=blocked) if blocked else None,
              candidates=[NS(finish_reason=NS(name=finish))])


def test_text_is_returned():
    assert text_or_raise(reply('{"a": 1}')) == '{"a": 1}'


def test_empty_reply_is_retryable():
    with pytest.raises(RateLimitError):
        text_or_raise(reply(None))


def test_blocked_reply_is_not_retried():
    with pytest.raises(ValueError):
        text_or_raise(reply("", finish="PROHIBITED_CONTENT"))
    with pytest.raises(ValueError):
        text_or_raise(reply(None, blocked="SAFETY"))

# SPDX-License-Identifier: Apache-2.0
"""Spec 058 Phase 1b: output-token ceilings are opt-in (R-8)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from retriva import config
from retriva.config import Settings, max_tokens_kwargs
from retriva.qa import answerer


class _Client:
    """Captures the keyword arguments of chat.completions.create."""
    calls: list = []

    def __init__(self, *a, **k):
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        _Client.calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content="ok", tool_calls=None),
            finish_reason="stop")])


@pytest.fixture(autouse=True)
def fake_client(monkeypatch):
    _Client.calls = []
    monkeypatch.setattr(answerer, "OpenAI", _Client)


def test_defaults_are_unset():
    for name in ("chat_max_tokens", "task_max_tokens", "visual_max_tokens"):
        assert Settings.model_fields[name].default is None, name


def test_env_empty_unset_value_and_zero(monkeypatch):
    monkeypatch.setenv("CHAT_MAX_TOKENS", "")
    assert Settings().chat_max_tokens is None
    monkeypatch.setenv("CHAT_MAX_TOKENS", "8192")
    assert Settings().chat_max_tokens == 8192
    monkeypatch.setenv("CHAT_MAX_TOKENS", "0")
    with pytest.raises(ValueError):
        Settings()


def test_kwargs_helper():
    assert max_tokens_kwargs(None) == {}
    assert max_tokens_kwargs(100) == {"max_tokens": 100}


def test_request_omits_max_tokens_without_a_ceiling(monkeypatch):
    monkeypatch.setattr(config.settings, "chat_max_tokens", None)
    answerer.chat_completion_with_tools(
        [{"role": "user", "content": "x"}], tools=None)
    answerer.ask_question_without_retrieval("x")
    assert all("max_tokens" not in c for c in _Client.calls)


def test_request_carries_the_ceiling_when_set(monkeypatch):
    monkeypatch.setattr(config.settings, "chat_max_tokens", 1234)
    answerer.chat_completion_with_tools(
        [{"role": "user", "content": "x"}], tools=None)
    answerer.ask_question_without_retrieval("x")
    assert [c["max_tokens"] for c in _Client.calls] == [1234, 1234]


def test_task_falls_back_to_chat_then_to_none(monkeypatch):
    monkeypatch.setattr(config.settings, "task_max_tokens", None)
    monkeypatch.setattr(config.settings, "chat_max_tokens", 900)
    answerer.ask_task_question("x")
    monkeypatch.setattr(config.settings, "chat_max_tokens", None)
    answerer.ask_task_question("x")
    assert _Client.calls[0]["max_tokens"] == 900
    assert "max_tokens" not in _Client.calls[1]


def test_truncation_hint_names_the_variable_only_when_set(monkeypatch):
    monkeypatch.setattr(config.settings, "chat_max_tokens", None)
    unset = answerer._empty_reasoning_warning()
    assert "CHAT_MAX_TOKENS" not in unset
    assert "provider" in unset
    monkeypatch.setattr(config.settings, "chat_max_tokens", 512)
    assert "CHAT_MAX_TOKENS (512)" in answerer._empty_reasoning_warning()

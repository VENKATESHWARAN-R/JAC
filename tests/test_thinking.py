"""Thinking / reasoning effort — resolve, menus, control plane, driver settings."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from jac.config import get_settings, reset_settings_cache
from jac.providers.registry import reset_provider_registry_cache
from jac.runtime.control import SessionController
from jac.runtime.events import EventBus
from jac.runtime.thinking import (
    allowed_thinking_efforts,
    model_supports_thinking,
    parse_thinking_effort,
    resolve_thinking_effort,
    resolve_thinking_effort_for,
    set_session_thinking_override,
    thinking_to_model_settings,
)
from jac.workspace import paths


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    user_jac = tmp_path / ".jac"
    user_jac.mkdir()
    monkeypatch.setattr(paths, "USER_CONFIG_FILE", user_jac / "config.yaml")
    project = tmp_path / "proj"
    (project / ".agents").mkdir(parents=True)
    monkeypatch.chdir(project)
    paths.project_root.cache_clear()  # type: ignore[attr-defined]
    paths.find_project_root.cache_clear()  # type: ignore[attr-defined]
    monkeypatch.setenv("JAC_SECRETS__BACKEND", "env-only")
    monkeypatch.delenv("JAC_THINKING_EFFORT", raising=False)
    set_session_thinking_override(None)
    reset_settings_cache()
    reset_provider_registry_cache()
    yield
    set_session_thinking_override(None)
    reset_settings_cache()
    reset_provider_registry_cache()


def test_parse_thinking_effort_tokens() -> None:
    assert parse_thinking_effort("high") == "high"
    assert parse_thinking_effort("OFF") == "off"
    assert parse_thinking_effort("reset") is None
    assert parse_thinking_effort("nope") == "nope"


def test_resolve_precedence_session_beats_profile_beats_settings() -> None:
    set_session_thinking_override("high")
    assert resolve_thinking_effort(profile_effort="low", settings_effort="minimal") == "high"
    set_session_thinking_override(None)
    assert resolve_thinking_effort(profile_effort="low", settings_effort="minimal") == "low"
    assert resolve_thinking_effort(profile_effort=None, settings_effort="minimal") == "minimal"
    assert resolve_thinking_effort() is None


def test_thinking_to_model_settings() -> None:
    assert thinking_to_model_settings(None) is None
    off = thinking_to_model_settings("off")
    assert off is not None and off.get("thinking") is False
    high = thinking_to_model_settings("high")
    assert high is not None and high.get("thinking") == "high"


def test_model_supports_thinking_via_profile() -> None:
    assert model_supports_thinking("anthropic:claude-sonnet-5-5") is True
    assert model_supports_thinking("openai-chat:gpt-4o") is False
    assert model_supports_thinking("ollama:llama3") is False


def test_allowed_efforts_filter_openai_o3() -> None:
    allowed = allowed_thinking_efforts("openai:o3")
    assert "low" in allowed and "medium" in allowed and "high" in allowed
    assert "minimal" not in allowed
    assert "off" not in allowed  # always-on, no none


def test_allowed_efforts_anthropic_includes_off_and_xhigh() -> None:
    allowed = allowed_thinking_efforts("anthropic:claude-sonnet-5-5")
    assert allowed[0] == "off"
    assert "xhigh" in allowed
    assert "max" in allowed


def test_resolve_for_non_thinking_model_returns_none() -> None:
    with pytest.warns(UserWarning, match="does not advertise"):
        assert resolve_thinking_effort_for("openai-chat:gpt-4o", profile_effort="high") is None


def test_controller_set_and_reset_thinking() -> None:
    rt = SimpleNamespace(
        active_profile=None,
        profile_name=None,
        model_id="anthropic:claude-sonnet-5-5",
        driver=SimpleNamespace(gru="G", model_id="anthropic:claude-sonnet-5-5", profile_name=None),
        gru="G",
        persisted_capabilities=[],
        bus=EventBus(),
        a2a_capability=None,
        mcp_capability=None,
        skills_capability=None,
    )
    ctl = SessionController(rt)  # type: ignore[arg-type]
    ok = ctl.set_thinking_effort("high")
    assert ok.ok
    assert ok.data and ok.data["thinking_effort"] == "high"
    assert resolve_thinking_effort() == "high"

    reset = ctl.set_thinking_effort("reset")
    assert reset.ok
    assert resolve_thinking_effort() is None


def test_controller_rejects_unknown_and_unsupported() -> None:
    rt = SimpleNamespace(
        active_profile=None,
        profile_name=None,
        model_id="openai-chat:gpt-4o",
        driver=SimpleNamespace(),
        gru="G",
        persisted_capabilities=[],
        bus=EventBus(),
        a2a_capability=None,
        mcp_capability=None,
        skills_capability=None,
    )
    ctl = SessionController(rt)  # type: ignore[arg-type]
    bad = ctl.set_thinking_effort("high")
    assert bad.ok is False
    assert "does not advertise" in bad.message


def test_settings_thinking_effort_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JAC_THINKING_EFFORT", "medium")
    reset_settings_cache()
    assert get_settings().thinking_effort == "medium"

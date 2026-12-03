"""PAI 2 provider-prefix rewrite (profiles_io)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from jac.profiles_io import (
    _rewrite_pai2_model_id,
    detect_pai2_provider_prefixes,
    migrate_pai2_provider_prefixes,
)
from jac.workspace import paths


def test_rewrite_rules() -> None:
    assert _rewrite_pai2_model_id("google-gla:gemini-2.5") == "google:gemini-2.5"
    assert _rewrite_pai2_model_id("google-vertex:gemini") == "google-cloud:gemini"
    assert _rewrite_pai2_model_id("openai:gpt-4o") == "openai-chat:gpt-4o"
    assert _rewrite_pai2_model_id("anthropic:claude-sonnet-4-5") == "anthropic:claude-sonnet-4-5"
    assert _rewrite_pai2_model_id("gateway/openai:gpt-5") == "gateway/openai:gpt-5"
    assert _rewrite_pai2_model_id("openrouter:openai/gpt-4o") == "openrouter:openai/gpt-4o"


def test_migrate_rewrites_tiers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    user_jac = tmp_path / ".jac"
    user_jac.mkdir()
    cfg = user_jac / "config.yaml"
    monkeypatch.setattr(paths, "USER_CONFIG_FILE", cfg)
    cfg.write_text(
        yaml.safe_dump(
            {
                "profiles": {
                    "legacy": {
                        "tiers": {
                            "medium": ["google-gla:gemini-2.5", "openai:gpt-4o"],
                            "small": ["openai:gpt-4o-mini"],
                        },
                        "active_tier": "medium",
                    },
                    "gateway": {
                        "tiers": {"medium": ["gateway/openai:gpt-5"]},
                        "active_tier": "medium",
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    assert detect_pai2_provider_prefixes() == ["legacy"]
    migrated = migrate_pai2_provider_prefixes()
    assert migrated == ["legacy"]
    assert detect_pai2_provider_prefixes() == []

    data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    assert data["profiles"]["legacy"]["tiers"]["medium"] == [
        "google:gemini-2.5",
        "openai-chat:gpt-4o",
    ]
    assert data["profiles"]["legacy"]["tiers"]["small"] == ["openai-chat:gpt-4o-mini"]
    assert data["profiles"]["gateway"]["tiers"]["medium"] == ["gateway/openai:gpt-5"]
    # Idempotent
    assert migrate_pai2_provider_prefixes() == []

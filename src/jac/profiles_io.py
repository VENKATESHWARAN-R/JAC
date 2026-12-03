"""Profile YAML I/O + pre-D22 schema migration.

Raw read/write of ``~/.jac/config.yaml`` plus the helpers that detect
and rewrite legacy ``model:`` profiles into the tiered schema. The CRUD
layer in :mod:`jac.profiles_crud` builds on top of these.

Kept separate from the schema (:mod:`jac.profiles`) so the model
classes stay import-light, and from the CRUD (:mod:`jac.profiles_crud`)
so YAML / migration logic is a self-contained concern.
"""

from __future__ import annotations

from typing import Any

import yaml

from jac.errors import JacConfigError
from jac.profiles import Profile
from jac.workspace import paths

_CONFIG_HEADER = (
    "# JAC user-level configuration.\n"
    '# See CLAUDE.md "Configuration & workspace" for the layering rules.\n'
    "# Edit by hand or via `jac init`, `jac profiles use NAME`, `jac profiles remove NAME`.\n\n"
)


def _load_raw_config() -> dict[str, Any]:
    if not paths.USER_CONFIG_FILE.is_file():
        return {}
    text = paths.USER_CONFIG_FILE.read_text(encoding="utf-8")
    if not text.strip():
        return {}
    data = yaml.safe_load(text)
    return data if isinstance(data, dict) else {}


def _save_raw_config(data: dict[str, Any]) -> None:
    paths.USER_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump(data, default_flow_style=False, sort_keys=False)
    paths.USER_CONFIG_FILE.write_text(_CONFIG_HEADER + body, encoding="utf-8")


def _is_old_shape(payload: Any) -> bool:
    """A profile is in the pre-D22 shape if it has a top-level ``model:`` and no ``tiers:``."""
    return (
        isinstance(payload, dict)
        and isinstance(payload.get("model"), str)
        and "tiers" not in payload
    )


def detect_old_profiles() -> list[str]:
    """Return the names of profiles still on the pre-D22 ``model:`` schema."""
    raw = _load_raw_config()
    profiles_raw = raw.get("profiles", {}) or {}
    if not isinstance(profiles_raw, dict):
        return []
    return [name for name, payload in profiles_raw.items() if _is_old_shape(payload)]


def migrate_old_profiles() -> list[str]:
    """Rewrite any pre-D22 ``model:`` profiles as ``tiers: {medium: [model]}``.

    Returns the list of profile names that were migrated. Idempotent — running
    twice is a no-op the second time.
    """
    raw = _load_raw_config()
    profiles_raw = raw.get("profiles", {}) or {}
    if not isinstance(profiles_raw, dict):
        return []

    migrated: list[str] = []
    for name, payload in list(profiles_raw.items()):
        if not _is_old_shape(payload):
            continue
        old_model = payload["model"]
        new_payload: dict[str, Any] = {
            "tiers": {"medium": [old_model]},
            "active_tier": "medium",
        }
        if payload.get("env"):
            new_payload["env"] = payload["env"]
        if payload.get("requires_env") is not None:
            new_payload["requires_env"] = payload["requires_env"]
        profiles_raw[name] = new_payload
        migrated.append(name)

    if migrated:
        raw["profiles"] = profiles_raw
        _save_raw_config(raw)
    return migrated


# PAI 2 provider-prefix renames. Applied to every model id in every profile
# tier list. Gateway / openrouter forms that embed a colon after a slash
# (``gateway/openai:gpt-5``) are left alone — the gateway prefix owns them.
_PAI2_PREFIX_REWRITES: tuple[tuple[str, str], ...] = (
    ("google-gla:", "google:"),
    ("google-vertex:", "google-cloud:"),
    ("openai:", "openai-chat:"),
)


def _rewrite_pai2_model_id(model_id: str) -> str:
    """Rewrite one model id for PAI 2 provider prefixes, or return unchanged."""
    if model_id.startswith("gateway/") or model_id.startswith("openrouter:"):
        return model_id
    for old, new in _PAI2_PREFIX_REWRITES:
        if model_id.startswith(old):
            return new + model_id[len(old) :]
    return model_id


def detect_pai2_provider_prefixes() -> list[str]:
    """Return profile names that still use pre-PAI-2 provider prefixes."""
    raw = _load_raw_config()
    profiles_raw = raw.get("profiles", {}) or {}
    if not isinstance(profiles_raw, dict):
        return []
    hit: list[str] = []
    for name, payload in profiles_raw.items():
        if not isinstance(payload, dict):
            continue
        tiers = payload.get("tiers")
        if not isinstance(tiers, dict):
            # Pre-D22 ``model:`` shape — migrate_old_profiles handles it first.
            model = payload.get("model")
            if isinstance(model, str) and _rewrite_pai2_model_id(model) != model:
                hit.append(name)
            continue
        for models in tiers.values():
            if not isinstance(models, list):
                continue
            if any(
                isinstance(m, str) and _rewrite_pai2_model_id(m) != m for m in models
            ):
                hit.append(name)
                break
    return hit


def migrate_pai2_provider_prefixes() -> list[str]:
    """Rewrite stored profile model ids for PAI 2 provider prefixes.

    Idempotent. Returns the list of profile names that changed.
    """
    raw = _load_raw_config()
    profiles_raw = raw.get("profiles", {}) or {}
    if not isinstance(profiles_raw, dict):
        return []

    migrated: list[str] = []
    for name, payload in list(profiles_raw.items()):
        if not isinstance(payload, dict):
            continue
        changed = False
        if isinstance(payload.get("model"), str):
            new_model = _rewrite_pai2_model_id(payload["model"])
            if new_model != payload["model"]:
                payload["model"] = new_model
                changed = True
        tiers = payload.get("tiers")
        if isinstance(tiers, dict):
            new_tiers: dict[str, Any] = {}
            for tier, models in tiers.items():
                if not isinstance(models, list):
                    new_tiers[tier] = models
                    continue
                rewritten = [
                    _rewrite_pai2_model_id(m) if isinstance(m, str) else m for m in models
                ]
                if rewritten != models:
                    changed = True
                new_tiers[tier] = rewritten
            if changed:
                payload["tiers"] = new_tiers
        if changed:
            profiles_raw[name] = payload
            migrated.append(name)

    if migrated:
        raw["profiles"] = profiles_raw
        _save_raw_config(raw)
    return migrated


def profile_to_yaml(profile: Profile) -> str:
    """Serialize a single profile to YAML (just the inner block).

    Field order is preserved (``tiers`` first, then ``active_tier``, then
    optional ``env`` / ``requires_env``) so the round-trip with
    :func:`load_profile_from_yaml` is stable for the editor flow.
    ``env`` and ``requires_env`` are omitted when they're at their defaults
    so the YAML the user opens isn't littered with empty placeholders.
    """
    payload = profile.model_dump(exclude_none=True, exclude_defaults=True)
    return yaml.safe_dump(payload, default_flow_style=False, sort_keys=False)


def load_profile_from_yaml(text: str) -> Profile:
    """Parse + validate YAML into a :class:`Profile`.

    Raises:
        JacConfigError: on YAML syntax errors or schema validation failures.
            The original validator message is surfaced so the user can see
            exactly what went wrong (e.g. ``active_tier 'foo' not defined
            in tiers``).
    """
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise JacConfigError(f"invalid YAML: {exc}") from exc
    if data is None:
        raise JacConfigError("profile YAML is empty")
    if not isinstance(data, dict):
        raise JacConfigError("profile YAML must be a mapping at the top level")
    try:
        return Profile.model_validate(data)
    except Exception as exc:
        raise JacConfigError(f"profile is malformed: {exc}") from exc

"""Thinking / reasoning effort — portable PAI ``ModelSettings.thinking`` control.

Pydantic AI 2 exposes a unified effort scale
(``minimal|low|medium|high|xhigh|max`` plus bool off/on) and maps it per
provider. JAC reuses that scale as-is — no second remapping layer.

Resolution precedence (highest first):

1. session override (``/thinking``, web chip, ``SessionController.set_thinking_effort``)
2. active profile's ``thinking_effort``
3. top-level ``Settings.thinking_effort`` (``JAC_THINKING_EFFORT`` / YAML)
4. unset — leave the provider default alone (do not send ``thinking``)

When the active model reports ``supports_thinking=False`` (via
:func:`pydantic_ai.models.infer_model_profile`), JAC omits the setting so we
don't ship a silent no-op knob. Capability discovery also drives the CLI /
web menus so unsupported levels are hidden where the profile tells us.
"""

from __future__ import annotations

import warnings
from collections.abc import Mapping
from typing import Any, Literal, cast, get_args

from pydantic_ai.models import infer_model_profile
from pydantic_ai.settings import ModelSettings

# Mirror PAI's ThinkingEffort; keep the alias local so JAC config/docs don't
# import PAI TypedDict internals at module load beyond ModelSettings.
ThinkingEffortName = Literal["minimal", "low", "medium", "high", "xhigh", "max"]
"""Named effort levels accepted by pydantic-ai's unified ``thinking`` setting."""

ThinkingEffortValue = ThinkingEffortName | Literal["off"]
"""Config / slash / UI values. ``off`` maps to ``thinking=False``."""

THINKING_EFFORTS: tuple[ThinkingEffortName, ...] = get_args(ThinkingEffortName)
"""Ordered PAI effort names (weakest → strongest)."""

_session_override: ThinkingEffortValue | None = None
"""Per-session override. ``None`` means inherit profile/settings/provider default."""


def get_session_thinking_override() -> ThinkingEffortValue | None:
    """Return the session override, or ``None`` if unset."""
    return _session_override


def set_session_thinking_override(
    effort: ThinkingEffortValue | None,
) -> ThinkingEffortValue | None:
    """Set (or clear with ``None``) the session thinking-effort override.

    Returns the stored value. Does not validate against the active model —
    callers that have a model id should use :func:`parse_thinking_effort` /
    :meth:`SessionController.set_thinking_effort` first.
    """
    global _session_override
    _session_override = effort
    return _session_override


def parse_thinking_effort(raw: str) -> ThinkingEffortValue | None | str:
    """Parse a user string into an effort value.

    Returns:
        - ``None`` for reset/clear tokens (``reset``, ``default``, ``clear``, ``auto``)
        - a :data:`ThinkingEffortValue` for a recognized level / ``off``
        - the original stripped string when unrecognized (caller shows an error)
    """
    s = (raw or "").strip().lower()
    if not s:
        return ""
    if s in {"reset", "default", "clear", "auto", "unset"}:
        return None
    if s in {"off", "false", "none", "disable", "disabled"}:
        return "off"
    if s in {"on", "true", "enable", "enabled"}:
        # "on" without a level → medium as a practical default (PAI's True
        # means "enable with provider default"; medium is the portable middle).
        return "medium"
    if s in THINKING_EFFORTS:
        return s  # type: ignore[return-value]
    return s  # unrecognized — caller errors


def model_thinking_profile(model_id: str) -> Mapping[str, Any]:
    """Return the PAI model profile mapping for ``model_id``, or ``{}`` on failure."""
    if not model_id or model_id == "unknown":
        return {}
    try:
        profile = infer_model_profile(model_id)
    except Exception:
        return {}
    if profile is None:
        return {}
    # ModelProfile is a TypedDict / Mapping — copy the keys we care about into
    # a plain dict so callers can `.get` without fighting TypedDict assignability.
    getter = getattr(profile, "get", None)
    if not callable(getter):
        return {}
    keys = (
        "supports_thinking",
        "thinking_always_enabled",
        "thinking_enabled_by_default",
        "openai_reasoning_efforts",
        "openai_supports_minimal_reasoning_effort",
        "openai_supports_reasoning_effort_none",
        "openai_responses_supports_max_reasoning_effort",
        "anthropic_supports_xhigh_effort",
        "anthropic_supports_max_effort",
        "anthropic_supports_effort",
        "google_supports_thinking_level",
        "google_supports_minimal_thinking_level",
        "google_thinking_levels",
        "supports_mid_conversation_effort",
    )
    return {k: getter(k) for k in keys}


def model_supports_thinking(model_id: str) -> bool:
    """True when the model's PAI profile advertises ``supports_thinking``."""
    return bool(model_thinking_profile(model_id).get("supports_thinking"))


def thinking_always_on(model_id: str) -> bool:
    """True when the model always reasons (``off`` only lowers effort)."""
    return bool(model_thinking_profile(model_id).get("thinking_always_enabled"))


def allowed_thinking_efforts(model_id: str) -> list[str]:
    """Menu of effort labels for ``model_id``, including ``off`` when disableable.

    Empty list means the model has no thinking control (hide the UI). PAI still
    snaps unsupported levels, but we filter using profile hints so the menu
    doesn't offer levels the adapter will just coerce away.
    """
    profile = model_thinking_profile(model_id)
    if not profile.get("supports_thinking"):
        return []

    levels: list[str] = list(THINKING_EFFORTS)

    openai_set = profile.get("openai_reasoning_efforts")
    if openai_set:
        allowed = {str(x) for x in openai_set}
        # OpenAI uses 'none' for off; we keep 'off' separately.
        levels = [lv for lv in levels if lv in allowed]

    if profile.get("openai_supports_minimal_reasoning_effort") is False:
        levels = [lv for lv in levels if lv != "minimal"]
    if profile.get("anthropic_supports_xhigh_effort") is False:
        levels = [lv for lv in levels if lv != "xhigh"]
    if profile.get("anthropic_supports_max_effort") is False:
        levels = [lv for lv in levels if lv != "max"]
    if profile.get("openai_responses_supports_max_reasoning_effort") is False and (
        model_id.startswith("openai:") or model_id.startswith("openai-chat:")
    ):
        # Chat Completions rejects 'max'; Responses may allow it — when the
        # profile says Responses doesn't either, drop max.
        levels = [lv for lv in levels if lv != "max"]

    # Google thinking_level sets (when present) are uppercase enums.
    glevels = profile.get("google_thinking_levels")
    if glevels:
        allowed = {str(x).lower() for x in glevels}
        levels = [lv for lv in levels if lv in allowed]
    elif profile.get("google_supports_minimal_thinking_level") is False:
        levels = [lv for lv in levels if lv != "minimal"]

    menu: list[str] = []
    if not profile.get("thinking_always_enabled") or profile.get(
        "openai_supports_reasoning_effort_none"
    ):
        menu.append("off")
    menu.extend(levels)
    return menu


def resolve_thinking_effort(
    *,
    profile_effort: ThinkingEffortValue | None = None,
    settings_effort: ThinkingEffortValue | None = None,
) -> ThinkingEffortValue | None:
    """Resolve effective effort: session → profile → settings → unset."""
    if _session_override is not None:
        return _session_override
    if profile_effort is not None:
        return profile_effort
    if settings_effort is not None:
        return settings_effort
    return None


def resolve_thinking_effort_for(
    model_id: str,
    *,
    profile_effort: ThinkingEffortValue | None = None,
    settings_effort: ThinkingEffortValue | None = None,
) -> ThinkingEffortValue | None:
    """Resolve effort and drop it when the model can't think.

    Emits a soft warning when a configured effort targets a non-thinking model.
    """
    effort = resolve_thinking_effort(profile_effort=profile_effort, settings_effort=settings_effort)
    if effort is None:
        return None
    if not model_supports_thinking(model_id):
        warnings.warn(
            f"thinking effort {effort!r} ignored — model {model_id!r} does not "
            "advertise supports_thinking in its pydantic-ai profile.",
            stacklevel=2,
        )
        return None
    allowed = allowed_thinking_efforts(model_id)
    if effort == "off" and "off" not in allowed:
        # Always-on model: PAI maps False to lowest effort; keep "off" so the
        # adapter can still lower cost, but warn.
        warnings.warn(
            f"model {model_id!r} always enables thinking; 'off' lowers effort "
            "to the minimum rather than disabling it.",
            stacklevel=2,
        )
        return "off"
    if effort != "off" and allowed and effort not in allowed:
        # Snap to nearest remaining level (prefer stronger when equidistant).
        order = list(THINKING_EFFORTS)
        named: list[ThinkingEffortName] = [
            cast(ThinkingEffortName, lv) for lv in allowed if lv in THINKING_EFFORTS
        ]
        if not named:
            return "off" if "off" in allowed else None
        try:
            idx = order.index(effort)
        except ValueError:
            return named[-1]
        nearest = min(named, key=lambda lv: (abs(order.index(lv) - idx), -order.index(lv)))
        warnings.warn(
            f"thinking effort {effort!r} is not advertised for {model_id!r}; using {nearest!r}.",
            stacklevel=2,
        )
        return nearest
    return effort


def thinking_to_model_settings(effort: ThinkingEffortValue | None) -> ModelSettings | None:
    """Build a PAI ``ModelSettings`` mapping for ``effort``, or ``None`` if unset."""
    if effort is None:
        return None
    if effort == "off":
        return cast(ModelSettings, {"thinking": False})
    return cast(ModelSettings, {"thinking": effort})


def thinking_source_label(
    *,
    profile_effort: ThinkingEffortValue | None = None,
    settings_effort: ThinkingEffortValue | None = None,
) -> str:
    """Human label for where the resolved effort comes from."""
    if _session_override is not None:
        return "session override (/thinking)"
    if profile_effort is not None:
        return "profile thinking_effort"
    if settings_effort is not None:
        return "settings thinking_effort"
    return "provider default (unset)"


def effort_display(effort: ThinkingEffortValue | None) -> str:
    """Short label for status bars / chips."""
    if effort is None:
        return "default"
    return effort

"""AgentCard auto-generation for the A2A guest server (D24).

The A2A spec requires every server to expose an ``AgentCard`` at
``/.well-known/agent-card.json``. fasta2a auto-mounts the route — we
just supply the content. Under fasta2a 2.x / A2A v1 the card lists who
we are (``name``, ``description``, ``version``), where to reach us
(``supported_interfaces``), what we can do (``skills``), how to talk
to us (``capabilities`` — streaming/push/etc.), and how to authenticate
(``security_schemes`` + ``security_requirements``).

The card always carries one generic "coding assistant" skill — the
base offering peers can rely on regardless of local config. When the
host has loaded community-format skills (Phase D / D21), each one is
appended as an additional A2A ``Skill`` entry so peers can discover
what this JAC instance is *especially* good at. Loaded skills are
read at :meth:`A2AServer.start` time; ``/skill reload`` while the
server is running won't refresh the card until the server restarts.

When the server runs with ``--unsafe`` we **omit** security schemes
so clients don't try to send a bearer header the server isn't going
to accept anyway — and so the gap is visible in discovery.

Streaming/push not supported in v1. Card always declares
``streaming: false`` and ``push_notifications: false`` honestly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fasta2a.schema import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    HttpSecurityScheme,
    Skill,
)

from jac import __version__

if TYPE_CHECKING:
    from jac.capabilities.skills import LoadedSkill

_GENERIC_SKILL_ID = "jac-coding-assistant"
_PROTOCOL_VERSION = "1.0"


def build_agent_card(
    *,
    profile_name: str | None,
    base_url: str,
    unsafe: bool,
    description: str | None = None,
    loaded_skills: dict[str, LoadedSkill] | None = None,
) -> AgentCard:
    """Build the AgentCard shape fasta2a 2.x / A2A v1 expects.

    Args:
        profile_name: active profile name; used as part of ``name`` so
            peers can tell ``jac-claude`` apart from ``jac-gateway``.
            ``None`` (raw ``--model`` REPL session) → ``jac``.
        base_url: where the server is bound (``http://host:port`` — no
            trailing slash). Goes into ``supported_interfaces[0].url``.
        unsafe: when ``True``, omit security schemes so peers know
            no bearer is required (matches the actual middleware state).
        description: optional human-readable override; defaults to a
            generic blurb pointing at the active profile.
        loaded_skills: optional mapping of community-format skills (Phase
            D) loaded into this JAC instance. Each one is appended as an
            additional A2A ``Skill`` entry — the generic skill always
            remains as a base advertisement so peers have a stable
            baseline regardless of local skill configuration.

    Returns:
        ``AgentCard`` TypedDict ready for fasta2a's ``FastA2A``
        constructor or its agent-card endpoint serializer.
    """
    name = f"jac-{profile_name}" if profile_name else "jac"
    desc = description or (
        f"JAC guest agent running profile {profile_name!r}. "
        "Read-only coworker for the project this JAC instance is hosting; "
        "answers questions about the codebase via filesystem reads + search."
        if profile_name
        else "JAC guest agent. Read-only coworker for the project this JAC instance is hosting."
    )

    # Skill list = base generic offering + one entry per loaded community
    # skill. Sort loaded ones by name so card output is deterministic;
    # peers (and our tests) appreciate that.
    skills_list: list[Skill] = [_generic_skill(profile_name)]
    if loaded_skills:
        for name_key in sorted(loaded_skills):
            skills_list.append(_loaded_skill_to_a2a(loaded_skills[name_key]))

    # TypedDict keys are snake_case (the FIELD names); pydantic dumps with
    # camelCase on the wire via alias_generator=to_camel. Use snake_case here
    # so validation (which prefers field names) accepts what we produce.
    card: AgentCard = {
        "name": name,
        "description": desc,
        "version": __version__,
        "supported_interfaces": [
            AgentInterface(
                protocol_binding="JSONRPC",
                url=base_url,
                protocol_version=_PROTOCOL_VERSION,
            )
        ],
        "capabilities": AgentCapabilities(
            streaming=False,
            push_notifications=False,
        ),
        "skills": skills_list,
        "default_input_modes": ["application/json", "text/plain"],
        "default_output_modes": ["application/json", "text/plain"],
    }

    if not unsafe:
        # fasta2a 2 / A2A v1: SecurityScheme is a tagged wrapper, not the
        # OpenAPI-style {type, scheme} object from 0.6.x.
        card["security_schemes"] = {
            "bearer": {
                "http_auth_security_scheme": HttpSecurityScheme(
                    scheme="bearer",
                    description=(
                        "Ephemeral token printed at server start; rotated on restart."
                    ),
                )
            }
        }
        card["security_requirements"] = [{"schemes": {"bearer": []}}]

    return card


def card_url(card: AgentCard) -> str:
    """Return the JSON-RPC interface URL from a v1 AgentCard."""
    for iface in card.get("supported_interfaces") or []:
        if isinstance(iface, dict) and iface.get("url"):
            return str(iface["url"])
    return ""


def card_protocol_version(card: AgentCard) -> str:
    """Return the protocol version advertised on the first interface."""
    for iface in card.get("supported_interfaces") or []:
        if isinstance(iface, dict) and iface.get("protocol_version"):
            return str(iface["protocol_version"])
    return _PROTOCOL_VERSION


def _generic_skill(profile_name: str | None) -> Skill:
    """Base generic skill — always present so peers have a stable baseline."""
    label = profile_name or "default"
    return {
        "id": _GENERIC_SKILL_ID,
        "name": "Coding assistant",
        "description": (
            f"Read-only coworker. Answers questions about the project this JAC instance is "
            f"running in (profile: {label}). Capabilities: read files, list directories, "
            "grep, glob pattern matching. No writes, no shell, no web access — strictly "
            "read-only by design."
        ),
        "tags": ["coding", "read-only", "code-search", "code-understanding"],
        "examples": [
            "What does the auth module do?",
            "Find every place that calls `process_payment`.",
            "Summarize the structure of `src/`.",
        ],
        "input_modes": ["application/json", "text/plain"],
        "output_modes": ["application/json", "text/plain"],
    }


def _loaded_skill_to_a2a(skill: LoadedSkill) -> Skill:
    """Project a JAC :class:`LoadedSkill` into the A2A ``Skill`` shape.

    The skill ``id`` is namespaced (``jac-skill-<name>``) so it can't
    collide with the generic skill id. ``tags`` carries the source
    (project/user/package) so peers can spot host-specific overrides;
    ``examples`` lists the required tools, which is the closest the
    community format has to "what kinds of asks does this fit."
    """
    fm = skill.frontmatter
    return {
        "id": f"jac-skill-{fm.name}",
        "name": fm.name,
        "description": fm.description.strip(),
        "tags": [skill.source, *fm.tools_required],
        "examples": list(fm.tools_required),
        "input_modes": ["application/json", "text/plain"],
        "output_modes": ["application/json", "text/plain"],
    }


def card_to_summary(card: AgentCard) -> dict[str, Any]:
    """Human-readable summary for the ``/a2a status`` slash output.

    Pulls just the fields a human cares about — name, url, protocol,
    streaming?, # skills, auth advertised? — for inline rendering. Not
    used on the wire; the wire format is whatever fasta2a serializes.
    """
    caps = card.get("capabilities") or {}
    return {
        "name": card["name"],
        "url": card_url(card),
        "version": card["version"],
        "protocol_version": card_protocol_version(card),
        "streaming": bool(caps.get("streaming")),
        "skills": [s["id"] for s in card.get("skills", [])],
        "auth": "bearer" if card.get("security_schemes") else "none",
    }

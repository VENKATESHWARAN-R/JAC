"""HITL approval flow — bus-driven ``HandleDeferredToolCalls`` capability.

When a tool guarded by :class:`ApprovalRequiredToolset` is called, Pydantic AI
collects the call as a deferred request and hands it to any registered
``HandleDeferredToolCalls`` capability. We use that hook to:

1. Emit an :class:`ApprovalRequest` event onto the bus, one per pending call.
2. Await an :class:`ApprovalResponse` on a per-request future.
3. Build a :class:`DeferredToolResults` with the user's choices.

The renderer is the other end of the channel: it consumes the
:class:`ApprovalRequest` events, prompts the user, and resolves the future.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from pydantic_ai.capabilities import HandleDeferredToolCalls
from pydantic_ai.tools import (
    DeferredToolRequests,
    DeferredToolResults,
    RunContext,
    ToolApproved,
    ToolDenied,
)

from jac.runtime.events import (
    ApprovalRequest,
    ApprovalResponse,
    EventBus,
    ModeAutoDecision,
)
from jac.runtime.modes import approval_override as mode_approval_override
from jac.runtime.modes import deny_message as mode_deny_message
from jac.runtime.modes import get_mode


def _coerce_args(raw: Any) -> dict[str, Any]:
    """Normalize ``ToolCallPart.args`` (which may be ``str`` or ``dict``) to a dict."""
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {"_raw": raw}
        return parsed if isinstance(parsed, dict) else {"_raw": parsed}
    return {}


def _deny_message(response: ApprovalResponse) -> str:
    """Build the tool-result message the model sees on a denial.

    When the user redirected with feedback (D26), the message embeds the
    feedback as a labeled ``user_feedback`` field so the model treats it
    as a structured signal and adapts rather than retrying.
    """
    if response.feedback:
        return (
            "The user declined this tool call and provided feedback. "
            f'user_feedback: "{response.feedback}". '
            "Use this feedback to adjust your approach; do not retry the same call."
        )
    return response.deny_message or "The user declined this tool call."


def make_approval_handler(bus: EventBus) -> HandleDeferredToolCalls[Any]:
    """Build a ``HandleDeferredToolCalls`` capability that asks the user via ``bus``."""

    async def handler(
        ctx: RunContext[Any],
        requests: DeferredToolRequests,
    ) -> DeferredToolResults | None:
        # External-execution calls aren't ours; let the loop bubble them up.
        if not requests.approvals:
            return None

        # Resolve which agent is asking. Imported lazily so this module
        # stays free of a hard dependency on the sub-agent runtime — the
        # approval handler is also used in headless tests that don't load
        # sub_agent.py at all.
        from jac.runtime.sub_agent import get_current_agent_label

        agent_label = get_current_agent_label()

        approvals: dict[str, bool | ToolApproved | ToolDenied] = {}
        for call in requests.approvals:
            # Mode override (D23) runs before any prompt. Plan Mode auto-denies
            # every gated call; Accept-Edits auto-approves file writes/edits.
            # A one-line marker keeps the user informed; no future is awaited.
            override = mode_approval_override(call.tool_name)
            if override is not None:
                await bus.emit(
                    ModeAutoDecision(
                        tool_name=call.tool_name,
                        decision=override,
                        mode=get_mode(),
                        agent_label=agent_label,
                    )
                )
                if override == "allow":
                    approvals[call.tool_call_id] = True
                else:
                    approvals[call.tool_call_id] = ToolDenied(message=mode_deny_message())
                continue

            # PAI 2.71+: validated_args holds post-validation arg dicts keyed
            # by tool_call_id. Prefer them for the approval panel when present.
            validated = getattr(requests, "validated_args", None) or {}
            raw_args = validated.get(call.tool_call_id, call.args)
            args = _coerce_args(raw_args)
            reason = args.get("reason")
            # JAC tools structurally always carry ``reason: str`` (the
            # @jac_tool guard). So an approval call that arrives *without*
            # one is an external MCP tool, which is exempt from the
            # discipline by D28 — surface that explicitly in the panel
            # rather than showing a blank reason line.
            display_reason = (
                reason if isinstance(reason, str) else "(mcp tool — no reason captured)"
            )
            future: asyncio.Future[ApprovalResponse] = asyncio.get_running_loop().create_future()
            await bus.emit(
                ApprovalRequest(
                    tool_call_id=call.tool_call_id,
                    tool_name=call.tool_name,
                    reason=display_reason,
                    args=args,
                    response_future=future,
                    agent_label=agent_label,
                )
            )
            response = await future
            if response.approved:
                approvals[call.tool_call_id] = True
            else:
                approvals[call.tool_call_id] = ToolDenied(message=_deny_message(response))

        return requests.build_results(approvals=approvals)

    return HandleDeferredToolCalls(handler=handler)

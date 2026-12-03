"""``/thinking`` — view or set this session's thinking / reasoning effort.

Uses pydantic-ai's portable effort scale. The active model's PAI profile
decides which levels are offered; unsupported models refuse the set.

- ``/thinking`` — show the resolved effort, source, and allowed levels.
- ``/thinking low|medium|high|…`` — session override (applies next turn).
- ``/thinking off`` — disable (or lower to minimum on always-on models).
- ``/thinking reset`` — drop the session override.
"""

from __future__ import annotations

from jac.cli.slash.context import SlashContext
from jac.cli.slash.registry import register
from jac.cli.slash.result import Handled, SlashResult


@register(
    "thinking",
    summary="View or set this session's thinking / reasoning effort",
    usage="/thinking [off|minimal|low|medium|high|xhigh|max|reset]",
)
def thinking_handler(ctx: SlashContext, args: str) -> SlashResult:
    if ctx.controller is None:
        ctx.console.print(
            "[yellow]no live session controller — start a chat turn first, "
            "or set thinking_effort in config/profile[/yellow]"
        )
        return Handled()

    arg = args.strip()
    if not arg:
        result = ctx.controller.thinking_status()
        ctx.console.print(f"[bold]{result.message}[/bold]")
        data = result.data or {}
        allowed = data.get("allowed") or []
        if not data.get("supports_thinking"):
            ctx.console.print(
                f"[dim]model {ctx.model_id} does not advertise thinking support[/dim]"
            )
        elif allowed:
            ctx.console.print(
                f"[dim]set with [bold]/thinking {'|'.join(allowed)}[/bold] · "
                f"[bold]/thinking reset[/bold] clears the session override[/dim]"
            )
        if data.get("always_on"):
            ctx.console.print(
                "[dim]this model always thinks — [bold]off[/bold] lowers effort "
                "to the minimum rather than disabling it[/dim]"
            )
        return Handled()

    result = ctx.controller.set_thinking_effort(arg)
    if result.ok:
        ctx.console.print(f"[green]✓[/green] {result.message}")
    else:
        ctx.console.print(f"[red]{result.message}[/red]")
    return Handled()

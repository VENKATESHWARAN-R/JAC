# Pydantic AI 2.x migration

> **Status:** in progress (branch `cursor/migrate-pydantic-ai-v2-214e`)  
> **Target:** `pydantic-ai-slim==2.78.0` + `fasta2a[pydantic-ai]>=2.1.1,<3`  
> **Companion research:** Dec 2026 landscape pass (PAI upgrade guide + harness/ACP/MCP/A2A)

## Why now

`uv tool install` / `uv run --from` resolve from `pyproject.toml`, not `uv.lock`.
JAC 0.9.1 pinned `pydantic-ai-slim<2` so fresh installs stay on 1.x. That unblocked
users, but the ecosystem (fasta2a 2.x, MCP client, harness, instrumentation v5)
has moved on. This migration lifts the ceiling deliberately.

JAC is already **conceptually close** to V2 (capabilities-first, deferred HITL,
`MCPToolset`, `input_tokens`, `ToolCallPart` from `messages`). The work is packaging,
provider prefixes, history/HITL edge cases, and a coordinated fasta2a bump — not a
rewrite of the agent core.

## Scope of this PR (ship criterion)

**In**

1. Bump `pydantic-ai-slim` to `>=2.78.0,<3` with extras: drop `fastmcp` → `mcp`; drop unused `cli`.
2. Lift `fasta2a[pydantic-ai]` to `>=2.1.1,<3` (requires PAI ≥2.40); rewrite `AuditingAgentWorker.run_task` against the new streaming choreography; keep the fork-drift guard.
3. Mechanical API fixes: `RetryPromptPart` → `is_retry` / `ToolReturnPart` answers; instrumentation note; explicit `end_strategy='early'` (preserve V1 side-effect semantics).
4. Provider catalog: `google-gla` → `google`, `google-vertex` → `google-cloud`, `openai:` → `openai-chat:` (Chat Completions parity; bare `openai:` is now Responses in PAI 2).
5. Idempotent `jac init` migration rewriting stored profile model ids.
6. Prefer `DeferredToolRequests.validated_args` in the approval UI when present.
7. Docs: changelog, progress, harness-alignment refresh, getting-started.

**Out of this PR** (follow-ups — see roadmap below)

- Adding `pydantic-ai-harness` as a hard dep
- `DetectLoops`, tool-result Spill, ClearToolResults / DeduplicateFileReads
- `jac acp` (stdio) — soften D45 remote gate in a dedicated PR
- Monty YOLO (D43), MCP 2026-07-28 elicitation → HITL, pydantic-evals trajectory suite (D44)
- Rewriting A2A onto official `a2a-sdk`

**Ship criterion:** `just check` green; `jac --help` / import path clean on a lock-less resolve; A2A fork-drift test green; MCP stdio build path still constructs; HITL approval path unit-tested.

## Breaking changes that matter for JAC

| Change | JAC impact | Response |
| --- | --- | --- |
| `fastmcp` extra removed | Install warning / missing MCP | Use `mcp` extra; keep FastMCP `StdioTransport` for TTY-safe stderr redirect |
| fasta2a 2.x `run_task` | Private fork of `AgentWorker.run_task` diverges (streaming, `publish_status`) | Re-implement audit wrapper against `_run_agent` |
| `RetryPromptPart` isinstance | `_close_open_tool_calls` silently misses retries | Use `is_retry(part)` + `ToolReturnPart` tool_call_id |
| `google-gla:` / `google-vertex:` | Catalog + stored profiles | Rename + migrate |
| `openai:` → Responses API | Silent backend flip | Catalog uses `openai-chat:`; migrate stored ids |
| `end_strategy` default `'graceful'` | Side-effect tools may run beside output tools | Set `'early'` on Gru/guest agents |
| Instrumentation v5 aggregated usage | Logfire / future D44 span queries | Document; keep JAC `/tokens` on `RunUsage` fields |

Already aligned: `AbstractCapability`, `HandleDeferredToolCalls`, `ApprovalRequiredToolset`, `ProcessHistory`, `PrepareTools`, `ExternalToolset`, `capture_run_messages`, `model_request`, `.defer_loading()`, `ToolCallPart` from `messages`, `jinja2` declared.

## Provider / config migration

Idempotent rewrite on `jac init` (alongside `migrate_old_profiles`):

| Old prefix | New prefix |
| --- | --- |
| `google-gla:` | `google:` |
| `google-vertex:` | `google-cloud:` |
| `openai:` (not under `gateway/` / `openrouter/`) | `openai-chat:` |

Gateway forms like `gateway/openai:gpt-5` stay as-is (gateway prefix owns the id).

## Packaging

```text
# before (0.9.1)
pydantic-ai-slim[anthropic,cli,duckduckgo,fastmcp,google,logfire,mistral,openai,openrouter,tavily,web-fetch]>=1.98.0,<2
fasta2a[pydantic-ai]>=0.6.1,<0.7

# after
pydantic-ai-slim[anthropic,duckduckgo,mcp,google,logfire,mistral,openai,openrouter,tavily,web-fetch]>=2.78.0,<3
fasta2a[pydantic-ai]>=2.1.1,<3
```

Dropped: `cli` (JAC uses Typer/rich/prompt-toolkit, not PAI's CLI), `fastmcp` (replaced by `mcp`).

Kept: `jinja2` (web templates), direct `httpx` (A2A outbound), provider extras explicit.

## Follow-up roadmap (post-upgrade)

```
PAI 2 + fasta2a 2                    ← this PR
    │
    ├─ Spill tool results + ClearToolResults/Dedup   (cost)
    ├─ DetectLoops                                   (reliability; prefer harness)
    ├─ pydantic-evals trajectory suite (D44)         (quality)
    │
    ├─ jac acp (stdio only)                          (soften D45 remote gate)
    │     └─ later: remote ACP when RFD stabilizes
    │
    ├─ MCP elicitation → HITL (when PAI client ready)
    ├─ A2A Phase H (OIDC/GCP) + v1.0 card/security
    └─ Monty YOLO (D43) + optional ToolBudgets
```

### Adoption policy (refresh)

| Own (keep JAC) | Adopt | Watch |
| --- | --- | --- |
| Sub-agents, skills UX, budgets/`/tokens`, HITL bus, SessionController, A2A guest isolation, CLI/web renderers | PAI core primitives, Monty (not CodeMode), DetectLoops, Spill patterns, pydantic-evals span evaluators, `agent-client-protocol` for ACP | Harness experimental ACP (reference), official `a2a-sdk`, MCP MRTR client, ACP remote transport |

## References

- [Upgrade guide](https://pydantic.dev/docs/ai/upgrade/) · [V1→V2 migration map](https://pydantic.dev/docs/ai/overview/migration/)
- [fasta2a 2.1.1](https://pypi.org/project/fasta2a/2.1.1/) · [Retries / `is_retry`](https://pydantic.dev/docs/ai/retries/)
- [Harness](https://pydantic.dev/docs/ai/harness/) · [ACP v2 preview](https://agentclientprotocol.com/announcements/acp-v2-preview)
- Live tracker: [`docs/progress.md`](../progress.md) · Harness table: [`docs/progress-roadmap.md`](../progress-roadmap.md)

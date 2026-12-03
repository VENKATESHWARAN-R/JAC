# Configuration

> **Audience:** operators tuning profiles, cost guardrails, and secrets.

JAC layers configuration from several sources. **Higher precedence wins.**

| Priority | Source | Examples |
| --- | --- | --- |
| 1 (highest) | CLI flags | `--model`, `--profile` |
| 2 | Environment variables | `JAC_MODEL`, `JAC_SECRETS__BACKEND`, `JAC_COMPACTION__MAX_CONTEXT_TOKENS` |
| 3 | `.env` in current working directory | Provider API keys |
| 4 | Project YAML | `<repo>/.agents/config.yaml` |
| 5 | User YAML | `~/.jac/config.yaml` |
| 6 (lowest) | Package defaults | `src/jac/data/defaults.yaml` (non-required tunables only) |

Required values (model, credentials) have **no code default**. Missing config raises `JacConfigError` with fix instructions.

Nested env keys use `__`: e.g. `JAC_BUDGET__SESSION_TOTAL_TOKENS=500000`.

## Profiles

Profiles live in `~/.jac/config.yaml`:

```yaml
default_profile: claude
secrets:
  backend: keyring
profiles:
  claude:
    active_tier: medium
    tiers:
      small:
        - anthropic:claude-haiku-4-5
      medium:
        - anthropic:claude-sonnet-4-5
      large:
        - anthropic:claude-opus-4-6
    env: {}
```

- **`tiers`** — map of tier name → ordered model list; **first entry is the tier default**.
- **`active_tier`** — which tier Gru uses on REPL start (`JAC_MODEL` = that tier's first model).
- **`env`** — non-secret vars injected on profile activation (e.g. `OLLAMA_BASE_URL`).
- **`requires_env`** — optional explicit list of secret env vars; if omitted, inferred from all tier models via `providers.yaml`.
- **`thinking_effort`** (optional) — default thinking / reasoning effort for this profile: `off` · `minimal` · `low` · `medium` · `high` · `xhigh` · `max`. Uses pydantic-ai's portable `ModelSettings.thinking` scale. Omit to inherit the top-level setting / provider default. Session `/thinking` (CLI) or the web **think** chip overrides this.

### Managing profiles

```bash
jac profiles              # list (marks default)
jac profiles use NAME     # set default_profile
jac profiles edit NAME    # $EDITOR with validate-on-save
jac profiles remove NAME  # removes profile; stored keys kept
```

In the REPL: `/profile` lists; `/profile NAME` switches (rebuilds Gru with env snapshot/rollback on failure).

`/model` switches the concrete model for the session without changing the default profile — see [CLI reference](cli-reference.md).

### Thinking / reasoning effort

JAC reuses pydantic-ai's unified thinking scale (no second remapping layer). Providers map it themselves (Anthropic adaptive effort / budget tokens, OpenAI `reasoning_effort`, Google thinking level/budget, …).

| Layer | How to set |
| --- | --- |
| Session | `/thinking <level>` · web top-bar **think** chip · `SessionController.set_thinking_effort` |
| Profile | `thinking_effort:` under the profile in `config.yaml` |
| Global | top-level `thinking_effort:` in YAML, or `JAC_THINKING_EFFORT=high` |

Precedence (highest first): **session → profile → settings → provider default**. When the active model does not advertise `supports_thinking`, the setting is omitted (and `/thinking` refuses to set). Always-on models still accept `off` as "lowest effort".

### Provider catalog

Shipped: `src/jac/data/providers.yaml`. Optional overlay: `~/.jac/providers.yaml` (bootstrap writes `providers.yaml.example`).

## Secrets

Backend: `secrets.backend` in user YAML (`keyring` | `dotenv` | `env-only`).

```bash
jac keys                  # status for all profiles' required keys
jac keys set ANTHROPIC_API_KEY   # interactive prompt (hidden)
jac keys unset ANTHROPIC_API_KEY
```

Resolution order at runtime: **process environment** → configured backend → fail-first.

`--model PROVIDER:ID` still resolves that provider's keys best-effort without selecting a profile.

Optional feature keys (not fail-first): e.g. `TAVILY_API_KEY` upgrades `web_search` to Tavily when present.

## Compaction (context budget)

Compaction uses a **user-configurable token budget**, not the model's advertised context window (`compaction` in YAML or `JAC_COMPACTION__*`).

Defaults from `defaults.yaml`:

| Key | Default | Meaning |
| --- | --- | --- |
| `strategy` | `auto` | How to stay within budget — `auto` / `sliding` / `manual` (see below) |
| `max_context_tokens` | `256000` | Default budget Gru measures against (256k = 2⁸ thousand; ceiling **512k**) |
| `model_context_tokens` | `{}` | Optional per-model overrides keyed by model id; win over `max_context_tokens` for that model |
| `warn_pct` | `60` | Status bar / warning event |
| `auto_compact_pct` | `70` | Auto-summarize (or, under `sliding`, drop) the oldest history |
| `refuse_pct` | `85` | Block next user turn until space freed (`auto`/`manual` only; `sliding` never refuses) |
| `target_pct_after_compact` | `50` | Target size after compaction |

### Strategies

- **`auto`** (default) — at `auto_compact_pct` the oldest slice is summarized via the profile's **small** tier model and replaced with one synthetic message.
- **`sliding`** — never summarizes (no model call, no cost) and never refuses. At `auto_compact_pct` the oldest turns are *dropped* to fit `target_pct_after_compact`; the status bar shows a red **⚠ ctx overflow** marker while trimming. Cheapest mode; forgets old context rather than compressing it.
- **`manual`** — JAC never compacts on its own (it still warns from `warn_pct`). `/compact` is the only compaction lever; `refuse_pct` still applies.

`/compact` forces a summarizing compaction on demand in any strategy.

Budget resolution precedence (highest first): the `/context <N>` session override → a matching `model_context_tokens` entry → `max_context_tokens`. Any configured budget above the **512k** ceiling is rejected at load; `/context` clamps to it.

Example project override in `<repo>/.agents/config.yaml`:

```yaml
compaction:
  strategy: sliding
  max_context_tokens: 256000
  model_context_tokens:
    anthropic:claude-opus-4-8: 400000
  refuse_pct: 80
```

Dropped slices are archived under `<session>/compacted/<n>.json` for debugging — in every strategy, including `sliding`.

## Token budgets (D25)

All budget knobs are **opt-in** (`null` = disabled). Configure under `budget:` in YAML or via env.

| Key | Env | Measures |
| --- | --- | --- |
| `session_input_tokens` | `JAC_BUDGET__SESSION_INPUT_TOKENS` | Cumulative input tokens this session |
| `session_total_tokens` | `JAC_BUDGET__SESSION_TOTAL_TOKENS` | Input + output this session |
| `project_total_tokens` | `JAC_BUDGET__PROJECT_TOTAL_TOKENS` | Input + output across all sessions in repo (`usage.jsonl` + live session) |

Shared thresholds:

- `warn_pct` (default `80`) — one-time warning event
- `hardstop_pct` (default `100`) — refuse next turn pre-flight

REPL:

- `/budget` — table of limits vs usage
- `/budget extend N` — add tokens to `session_total` for this session only
- `/budget extend project_total 1000000` — extend a specific kind
- `/tokens` — raw counters

Status bar shows `bud:` only when at least one limit is set.

## Cost controls (tool result post-processor)

Large outputs from opted-in tools (today: `run_shell`, `web_search`, `fetch_url`) are routed through the active profile's `small`-tier model and replaced with a summary before they enter Gru's context. Original output is always saved to `<repo>/.agents/cache/tool-results/<session>/<call-id>.txt` so the agent can re-read via `read_file` when needed. See [Cost controls](cost-controls.md) for the full story.

```yaml
cost:
  tool_result_threshold_tokens: 8000
  no_summarize_tools: []         # force-off list (overrides decorator opt-in)
  summarize_tools: []            # force-on list (overrides decorator default)
  sub_agent_bidirectional: true  # D41: ask_main_agent / respond_to_sub_agent (on since v0.4.x)
```

Summarization is skipped (raw passthrough) when no `small` tier is configured, the small model isn't strictly cheaper than the current tier, or the tool didn't opt in. Pricing lookup uses `providers.yaml`.

`sub_agent_bidirectional` is the D41 feature flag — on by default since v0.4.x. Set to `false` if you'd rather sub-agents finalize with what they have than pause to ask the main agent a clarifying question. See [Cost controls → Bidirectional comms](cost-controls.md) for the full semantics, including the 5-round-trip cap and the "finalize with what you have" directive on the 6th ask.

## A2A block (per profile)

Optional `a2a:` section on each profile — see [A2A operator](a2a-operator.md). Defaults: `host: 127.0.0.1`, `port: 8001`, `context_retention_days: 3`, `allow_private_peers: false`.

`allow_private_peers` controls the **outbound SSRF guard**. By default (`false`), `a2a_call` / `a2a_discover` refuse *unconfigured raw URLs* that resolve to private / loopback / link-local addresses (e.g. `169.254.169.254` cloud metadata, `localhost`, RFC-1918 hosts) — the defence against a prompt-injected model being steered at internal services. **Operator-configured named peers under `a2a.peers` are always exempt**, so a `localhost` dev peer works normally once you give it a name. Set `allow_private_peers: true` only on a network where you trust every host the model might reach.

## File layout reference

| File | Purpose |
| --- | --- |
| `~/.jac/config.yaml` | Profiles, default profile, secrets backend |
| `~/.jac/.env` | Secrets if `dotenv` backend |
| `<repo>/.agents/config.yaml` | Project overrides (compaction, budget) |
| `<repo>/.agents/usage.jsonl` | Per-turn token log for project budgets |

A folder counts as a *project* when it has `.git` or `.agents/`. Outside any project, state-writing paths (sessions, `usage.jsonl`, tool-result cache, A2A) fall back to the global user workspace `~/.jac/` instead of creating `.agents/` in place — see [Sessions & memory](sessions-and-memory.md#where-state-lives-projects-vs-the-global-workspace).

Paths are defined in `jac.workspace.paths` — see [Sessions & memory](sessions-and-memory.md) for memory and session paths.

## Environment template

Copy `.env.template` at the repo root for variable names. Common entries:

| Variable | Purpose |
| --- | --- |
| `JAC_MODEL` | Active model override |
| `JAC_SECRETS__BACKEND` | Override secrets backend |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, … | Provider keys |
| `TAVILY_API_KEY` | Optional Tavily web search |
| `LOGFIRE_TOKEN` | Cloud tracing |

Process env always wins over stored secrets.

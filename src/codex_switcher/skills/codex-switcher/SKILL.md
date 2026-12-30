---
name: codex-switcher
description: Configure and run codex-switcher (csw) multi-provider profiles, connectivity and custom prompt tests (csw test / csw_call.py), agent roles, workflows, and isolated Git tasks with test-repair-review loops. Use when the user asks to probe or compare providers/models, check /responses vs /chat/completions compatibility, configure csw agents or workflows, bind provider profiles or fallbacks, run isolated coding/testing/auditing tasks, inspect task status/logs/reports/stats/diffs, or apply reviewed task patches.
---

# codex-switcher (`csw`) Agent & Workflow Skill

Use this skill to configure and operate `codex-switcher` (`csw`) — especially its `agent`, `workflow`, and `task` automation commands.

## Prerequisites & Core Rules

1. **Check local state first** before making changes:
   ```sh
   csw list --json
   csw agent list --project
   csw workflow list --project
   ```
2. **Clean Git repo required**: `csw task run` only runs inside a trusted Git repository that has at least one commit and a clean working tree (`git status --porcelain` empty). Each task runs in its own detached `git worktree` and never edits the user's main checkout directly.
3. **Never embed secrets**: Never put API keys, bearer tokens, or credentials into `prompt`, `argv`, or task JSON configs. Codex roles inherit auth from existing `csw` profiles.
4. **Never auto-apply without user confirmation**: After a task passes, always inspect and show the user `csw task report <id>` and `csw task diff <id>`, and ask for explicit approval before running `csw task apply <id>`.
5. **Validate offline before spending tokens**: Always run `csw agent test <name>`, `csw workflow test <name> [--project]`, and `csw task run --workflow <name> --dry-run` before launching real model tasks.

## Conversational Setup & Onboarding Flow

Remember the role boundary: **the interactive agent talking with the user is the Main Agent (orchestrator)**; roles configured in `csw` are **isolated background/sandboxed worker sub-agents**. Note that `executor: "codex"` is only the underlying CLI driver (`codex exec`) used to call any configured `csw` profile (e.g. `opencode`, `deepseek`, `official`)—it does not replace the user's Main Agent.

When the user asks to set up, design, or configure `csw` agents/workflows for a project, guide them through a short, project-aware conversation and build the roles and workflows right in that conversation:

1. **Inspect the project & local state first (silently)**:
   - Run `csw list --json`, `csw agent list --project`, and `csw workflow list --project`.
   - For every configured profile returned by `csw list --json`, run `csw show <profile> --json` and inspect its `catalog_path` (e.g. `*-models.json`) to discover available `models` and each model's `supported_reasoning_levels` (never print raw API keys).
   - Inspect the repo's structure (single-package vs frontend/backend/monorepo, source dirs, test dirs) and local verification commands (`pyproject.toml`, `package.json`, `go.mod`, `Cargo.toml`, `Makefile`, `tests/`).
   - Never ask the user for facts you can read directly.

2. **Recommend a project-tailored role & workflow plan (DO NOT write configs yet)**:
   - Role names and step counts are **100% customizable** (any names, any number of steps in `workflow.steps`), subject to two rules: all writing roles must precede check/review steps when `repair` is set, and `review: true` roles must be read-only covering all writable paths.
   - Tailor your recommendation to the actual repo using this sizing guide:
     - **Lightweight / small repo (2 roles — 1 model + 1 local check)**:
       - `coder` (`codex`, writes source) + `unit` (`shell`, 0 tokens)
       - Workflow `quick`: `coder → unit` (`repair: coder`)
     - **Standard project (recommended default, 3–4 roles — 2–3 models + 1+ local checks)**:
       - `coder` (`codex`, writes source; add a same-permission `coder-backup` as `fallback` using another provider or another model family)
       - `test-writer` *(optional, `codex` + `--create-only`, adds new test files only; locked after creation so tests cannot be weakened)*
       - `unit` / `lint` (`shell`, 0 tokens; freely split multiple deterministic local checks)
       - `auditor` (`codex`, read-only `read: ["*"]`, `review: true`)
       - Workflow `dev`: `coder → [test-writer] → [lint] → unit → auditor` (`repair: coder`)
     - **Multi-module / full-stack repo (4–5 active roles max)**:
       - Only split writers when directory permissions need hard isolation (e.g., `backend-dev` on `server/*` + `frontend-dev` on `web/*`, or `docs-writer` on `docs/*`). Keep `repair` aligned with the primary code scope (or create separate per-module workflows like `dev-api` / `dev-web`).
     - **Avoid over-splitting (>5 LLM roles)**: Every LLM step starts a fresh `--ephemeral` session (repeating context tokens and latency). Put deterministic checks (lint/typecheck/build/test) into zero-token `shell` roles rather than extra LLM roles.
   - Clarify provider & model options upfront:
     - **Local `shell` checks need 0 providers** (0 tokens).
     - **1 provider is enough** for full `coder` + local checks + auto-repair (+ optional `test-writer`/`auditor` sharing one profile, choosing distinct `model` and `reasoning_effort` values from its catalog).
     - **2+ providers** additionally enable cross-provider `fallback` (auto-switch on `quota`/`429`/`503`) and cross-provider `auditor` review.
   - Present:
     1. A concise list of discovered profiles, their available models, and each model's supported `reasoning_effort` values.
     2. A **concrete draft recommendation table** for THIS repo showing proposed role names, `profile`, specific `model`, `reasoning_effort`, `read`/`write` paths, and `fallback`/`budget`.
     3. A **plain-language explanation of every proposed workflow** (e.g., `verify`, `quick`, `dev`) covering four things for each:
        - **What it does** (the exact step sequence and whether auto-repair runs on failure);
        - **When to use it** (e.g., after Main Agent edits / small bugfix / full new feature);
        - **Cost & speed expectation** (0 tokens vs 1 model + local test vs full multi-role loop);
        - **How to pick & trigger it from the Main Agent** (show 1 concrete natural-language sentence the user can say to the Main Agent, plus note that the Main Agent can also recommend/pick the right workflow automatically and always waits for user confirmation before `apply`).

3. **Wait for explicit user confirmation or adjustments (NEVER write configs before approval)**:
   - Ask the user to approve or tweak any row in 1 short round:
     - Role set & workflows (keep/drop `test-writer`, `auditor`, `coder-backup`, or add/rename roles).
     - Per-role `profile`, `model`, and `reasoning_effort` (must be valid for the selected model).
     - Writable paths, optional `budget`, and `--project` scope (recommended default).
   - **Hard rule**: Do NOT execute `csw agent add/edit` or `csw workflow add/edit` until the user explicitly confirms the final plan (or asks you to proceed with your recommendation).

4. **Build, verify offline, and hand off ready-to-use workflows**:
   - Create/update all confirmed roles (`csw agent add/edit --project`) and workflows (`csw workflow add/edit --project`) immediately once confirmed.
   - Run `csw workflow test <name> --project` and `csw task run --workflow <name> --dry-run` for each workflow created.
   - Reply with a concise final table of created roles & workflows, plus ready-to-use invocation examples:
     - Full workflow: `csw task run --workflow dev [--background] '<goal>'`
     - Quick workflow (if created): `csw task run --workflow quick '<small fix>'`
     - Single role only: `csw task run --agent <role> '<goal>'`
     - Temporary provider swap: `csw task run --workflow dev --bind <role>=<profile> '<goal>'`

5. **After every task run**:
   - For `--background` runs, report the 12-char task ID clearly.
   - When a task completes, summarize `status`, repair `rounds`, modified files, token usage/estimated cost, and key findings from `csw task report <id>` + `csw task diff <id>`.
   - Always ask for explicit user confirmation before running `csw task apply <id>` and `csw task clean <id> --yes`.

## Configuring Roles (`csw agent`)

Configurations are stored locally under `~/.codex/csw-tasks/` (never inside the repo). Pass `--project` for project-scoped roles/workflows; project entries override global ones with the same name.

Inspect project structure and test commands first, then configure roles non-interactively:

```sh
# 1. Implementation role (codex executor)
csw agent add developer --project --config '{
  "profile": "<profile-name>",
  "model": "<optional-model>",
  "read": ["src/*", "README.md"],
  "write": ["src/*"],
  "prompt": "Implement the requested change while keeping existing public interfaces intact.",
  "timeout": 1800,
  "max_retries": 1,
  "fallback": "developer-backup",
  "budget": 300000
}'

# 2. Optional quota/outage fallback role (MUST have identical read/write/create_only permissions)
csw agent add developer-backup --project --config '{
  "profile": "<backup-profile-name>",
  "read": ["src/*", "README.md"],
  "write": ["src/*"],
  "prompt": "Implement the requested change while keeping existing public interfaces intact."
}'

# 3. Optional test-creation role (existing tests are protected; only create_only roles may add new test files)
csw agent add test-writer --project --profile <profile-name> \
  --read 'src/*' --read 'tests/*' --write 'tests/*' --create-only \
  --prompt 'Add focused unit tests for the new behavior.'

# 4. Local test/lint runner (shell executor; --argv MUST be last)
csw agent add unit --project --argv pytest -q

# 5. Read-only auditor role (read MUST cover all writable files)
csw agent add auditor --project --config '{
  "profile": "<review-profile-name>",
  "read": ["*"],
  "prompt": "Review the diff for correctness, regressions, edge cases, and security issues."
}'
```

### Important Role Constraints
- `read` / `write` must be relative `fnmatch` patterns from the repo root (`*` matches across `/`; no `..`, `\`, or absolute paths). Private files (`.env*`, keys, `.git`, `node_modules`), symlinks, and binaries are automatically excluded from model views.
- `shell` roles run in the full candidate worktree, cannot declare `write` or `fallback`, and receive `CSW_PROJECT_ROOT` pointing to the source repo (useful for reusing ignored local dependencies like `node_modules` or `.venv`).
- `fallback` triggers on `quota` (immediately skipping retries) and transient service errors (`429`, `503`, `502`, `504`, `rate limit`, `overloaded`, `unavailable`, `timeout`). It requires identical `read`, `write`, and `create_only` permissions as the primary role.
- `budget` enforces a per-task Token ceiling for that role; add `input_rate` / `output_rate` (per 1M tokens) to estimate cost in `csw task report` and `csw task stats`.

## Composing Workflows (`csw workflow`)

In workflows with `repair`, **all writing steps must come before check/review steps**. Review steps must use `{"agent": "<role>", "review": true}` and a read-only role.

```sh
csw workflow add dev --project --config '{
  "steps": [
    "developer",
    "unit",
    {"agent": "auditor", "review": true}
  ],
  "repair": "developer",
  "max_retries": 3
}'

csw workflow test dev --project
```

For pure local verification without models:
```sh
csw workflow add verify --project --steps lint unit
```

## Running, Monitoring, and Accepting Tasks (`csw task`)

```sh
# Dry-run to inspect the frozen plan and permissions
csw task run --workflow dev --dry-run

# Foreground run (returns JSON summary; exit code 0 when status == "passed")
csw task run --workflow dev 'Task goal and acceptance criteria'

# Background run (returns 12-char task ID immediately)
csw task run --workflow dev --background 'Task goal and acceptance criteria'

# One-off profile override for a single run (does not mutate saved config)
csw task run --workflow dev --bind developer=official 'Task goal'

# One-off read-only analysis without defining an agent
csw task run --profile <profile-name> --read 'src/*.py' 'Summarize module responsibilities'
```

### Monitoring, Recovery & Acceptance
```sh
csw task list                               # List all tasks and statuses
csw task status <id>                        # Current status, active role, latest summary
csw task report <id>                        # Per-step timing, usage, cost, modified files
csw task logs <id>                          # Redacted logs of completed steps
csw task stats --group role --project       # Usage stats (role|profile|model|project|day|month)

csw task cancel <id>                        # Stop a running/queued task (alias: stop)
csw task resume <id> [--background]         # Resume interrupted/cancelled/failed/timeout/environment task
csw task retry <id> [--background]          # Start a fresh task with the same frozen plan on clean HEAD

csw task diff <id>                          # Inspect candidate Git patch
csw task apply <id>                         # Apply passed patch to clean main checkout (ASK USER FIRST)
csw task clean <id> --yes                   # Remove worktree while keeping report and logs
```

## Provider Probing & Custom Prompt Tests

Use these read-only / non-session commands to inspect, probe, or invoke configured providers directly without exposing API keys or creating Codex sessions:

1. **Discover profiles safely (never print raw API keys)**:
   ```sh
   csw list --json
   csw show <profile> --json
   csw doctor <profile> --json
   ```
   If `key_ok` is `false` or `base_url` is missing, skip sending requests to that profile and report why.

2. **Dual-protocol connectivity probe (`csw test`)**:
   ```sh
   csw test --json
   csw test <profile> --json
   csw test <profile> --all-models --json
   ```
   - `csw test` sends pure HTTP requests (`GET /models`, `POST /responses` with `"Reply OK only."`, falling back to `POST /chat/completions`) and never creates Codex sessions.
   - Only pass `--fix` when the user **explicitly asks to modify the default model**.
   - If `responses_ok: false` and `chat_ok: true`, report clearly that the model only supports `/chat/completions` and cannot be used directly with Codex `/responses`.

3. **Custom prompt testing & multi-provider comparison ([csw_call.py](./scripts/csw_call.py))**:
   Resolve the path relative to this skill directory (e.g. `~/.codex/skills/codex-switcher/scripts/csw_call.py` or `src/codex_switcher/skills/codex-switcher/scripts/csw_call.py`):
   ```sh
   # List configured profiles (JSON, masked)
   python3 <skill-dir>/scripts/csw_call.py --list --json

   # Call one profile (default --api auto: tries /responses, falls back to /chat/completions; handles SSE stream retry)
   python3 <skill-dir>/scripts/csw_call.py <profile> \
     --prompt 'Reply only JSON: {"status":"ok"}' \
     --max-tokens 128 \
     --json

   # Override model, system instructions, protocol, timeout, or read prompt from file/stdin
   python3 <skill-dir>/scripts/csw_call.py <profile> \
     --model <model-name> \
     --system "Strict test assistant." \
     --prompt-file /path/to/prompt.txt \
     --api responses \
     --timeout 45 \
     --json

   echo "Explain idempotency in one sentence" | python3 <skill-dir>/scripts/csw_call.py --all --stdin --json
   ```
   - Pure HTTP (supports `experimental_bearer_token`, `env_key`, `http_headers`, SSE parsing, and redacts any echoed key as `***`); creates **no** Codex session and touches **no** Git worktree.
   - Summarize results in a concise table: `profile`, `model`, `api_used` (note `responses -> chat/completions` fallback), `status`, `latency_ms`, and output summary or redacted error.

4. **End-to-end Codex CLI tests (strictly isolated, never pollute shared sessions)**:
   - Prefer `csw task run --profile <profile> --read 'src/*.py' '<goal>'` (uses `--ephemeral` + isolated per-profile `CODEX_HOME` + detached worktree + read-only guard).
   - If you must invoke `csw <profile> exec` directly, **always** pass `--isolated` immediately after `<profile>` (or set `CODEX_SWITCHER_ISOLATED_HOME=1`) and `--ephemeral` when supported, unless the user explicitly asks to persist into their shared `~/.codex` session list.

## Interpreting Statuses & Troubleshooting
- `passed`: All steps and reviews succeeded. Show `report` + `diff` to the user before `apply`.
- `failed` / `changes` / `block`: Check `csw task report <id>` and `csw task logs <id>`. Same failure twice in a row stops the repair loop early.
- `environment`: Local `shell` test failed due to missing dependency/tool (`MODULE_NOT_FOUND`, `ModuleNotFoundError`, `command not found`, disk full). Do not retry with model edits; fix the environment or dependency step first, then `resume`.
- `blocked`: Policy/guard violation (unauthorized write, test overwrite, budget exceeded, dirty/tampered worktree, or modified Profile file). Read `error` in `csw task status <id>` and resolve the root cause.
- `invalid_response`: Codex returned empty output or a review role failed to return valid `{"verdict":"pass"|"changes"|"block","summary":"..."}` JSON.
- Session & cleanup behavior:
  - `csw test` and `csw_call.py` never create or touch Codex sessions.
  - `csw task` runs Codex with `--ephemeral` (so sessions are not persisted to interactive sidebars) and isolated per-profile `CODEX_HOME` for third-party profiles (`official` uses `~/.codex` with `--ephemeral`). Per-step scratch dirs are deleted automatically; task reports, redacted logs, and the detached `git worktree` remain under `~/.codex/csw-tasks/` until `csw task clean <id> --yes` removes the worktree. Always inspect tasks via `csw task logs/report/diff`.

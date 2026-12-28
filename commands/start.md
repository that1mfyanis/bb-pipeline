---
description: Bootstrap the bug bounty pipeline in the current (or named) program folder
agent: build
model: anthropic/claude-opus-4-8
subagent: false
---

<!--
  bb-pipeline /start — bootstrap command (bootstrap decision nodes D-1..D-8,
  see skills/bb-dispatch/SKILL.md §1 for the full table this preflight feeds).

  Install location: this file is read by opencode only from
  ~/.config/opencode/commands/start.md (plural `commands/`; the singular dir
  is legacy and not read). Copy or symlink it there — see README.md Setup,
  step "Install the /start command".

  This is a thin wrapper around lib/preflight.sh, which holds the actual
  D-1..D-8 logic. T3 Code's /start (skills/start/SKILL.md) calls the same
  script via an ordinary Bash tool call — one bootstrap implementation, two
  entry points. See lib/preflight.sh's own header for the argument-safety
  note (it applies most to this opencode path, since `!`shell`` blocks run
  outside the agent's normal permission flow).
-->

## Preflight

!`bash "${BB_PIPELINE_ROOT:-$HOME/Documents/bb-pipeline}/lib/preflight.sh" "${ARGUMENTS:-}"`

## Instructions

Above is the raw bootstrap preflight output (decision nodes D-1 through D-8).
Do not re-run these checks yourself — read the output and act on it directly:

1. Any line reading `EXIT::*` or `FATAL` above means **halt now** and report
   exactly that reason to the user — do not proceed to scope lock or RECON.
2. A `WARN` (missing Burp config, one backend down) means **degrade and
   continue**, but state the degradation explicitly so it lands in
   `.bb/state.json`'s `degradations[]` once bootstrap finishes.
2a. If D-8 shows Burp MCP reachable, **call `output_project_options` over
   Burp MCP yourself and extract `project_options.target.scope.{include,exclude}`
   for the D-5 cross-check** instead of relying only on `lib/parse_burp_scope.py`
   against a static `burp*.json` export in the folder — the live read reflects
   Burp's actual current scope, not a point-in-time file (see
   `config/backends.yaml` `burp.scope_source`). Use the static-file parser only
   when Burp isn't reachable.
3. If D-7 found a prior state file, **ask the user** resume vs. restart before
   touching anything else — a restart re-sends recon traffic at a live target.
4. Otherwise: write `.bb/scope.lock` and `.bb/state.json` from the parsed
   output above (schemas: `$BB_PIPELINE_ROOT/schema/scope.lock.schema.json`,
   `$BB_PIPELINE_ROOT/schema/state.schema.json`), seed Caido's scope from the
   locked allowlist (`caido_create_scope`), surface the locked scope to the
   user for confirmation (**this is G1 — do not skip it**), and only then hand
   off to `skills/bb-dispatch/SKILL.md` to begin Stage 1 (RECON).

Load `$BB_PIPELINE_ROOT/skills/bb-dispatch/SKILL.md` now (Read tool) and
follow it for everything after this point.

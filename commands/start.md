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

  Argument safety: opencode's `!`shell`` blocks run OUTSIDE the agent's normal
  permission flow, and its own docs warn against putting untrusted arguments
  into one. $ARGUMENTS is therefore validated against a strict slug pattern
  INSIDE the shell block below, before it is used to build any path, and the
  block refuses (prints an error marker, builds no path) on a non-match rather
  than ever interpolating an unvalidated value.
-->

## Preflight

!`
set -euo pipefail

# --- resolve BB_PIPELINE_ROOT (this repo) ---------------------------------
if [ -n "${BB_PIPELINE_ROOT:-}" ] && [ -f "${BB_PIPELINE_ROOT}/skills/bb-dispatch/SKILL.md" ]; then
  ROOT="$BB_PIPELINE_ROOT"
else
  ROOT=""
  for guess in "$HOME/Documents/bb-pipeline" "$HOME/bb-pipeline"; do
    if [ -f "$guess/skills/bb-dispatch/SKILL.md" ]; then ROOT="$guess"; break; fi
  done
fi
if [ -z "$ROOT" ]; then
  echo "FATAL: cannot locate bb-pipeline (set \$BB_PIPELINE_ROOT — see README.md Setup)"
  exit 0
fi
echo "BB_PIPELINE_ROOT resolved: $ROOT"

# --- D-1: invocation mode + slug validation -------------------------------
ARG="${ARGUMENTS:-}"
PROGRAMS_ROOT="${BB_PROGRAMS_ROOT:-$HOME/BugBounty/programs}"
if [ -z "$ARG" ]; then
  PROGRAM_DIR="$(pwd)"
  echo "D-1: no_args -> program dir = CWD ($PROGRAM_DIR)"
elif [[ "$ARG" =~ ^[A-Za-z0-9._-]{1,64}$ ]]; then
  PROGRAM_DIR="$PROGRAMS_ROOT/$ARG"
  echo "D-1: with_arg, slug OK -> program dir = $PROGRAM_DIR"
else
  echo "D-1: EXIT::invalid_program_name — argument did not match ^[A-Za-z0-9._-]{1,64}\$, refusing to build a path from it"
  exit 0
fi

# --- D-2: folder resolves ---------------------------------------------------
if [ ! -d "$PROGRAM_DIR" ]; then
  echo "D-2: EXIT::no_program_folder ($PROGRAM_DIR does not exist)"
  echo "  offer: scaffold OVERVIEW.md + scope stub here, then halt for the human to fill them in"
  exit 0
fi
echo "D-2: OK, $PROGRAM_DIR is a directory"

cd "$PROGRAM_DIR"
echo
echo "--- file inventory ---"
ls -la

# --- D-3: required files -----------------------------------------------------
echo
echo "--- D-3: required-file presence ---"
OVERVIEW_OK=0; SCOPE_FILE=""; BURP_FILE=""
[ -f OVERVIEW.md ] && OVERVIEW_OK=1 && echo "OVERVIEW.md: present" || echo "OVERVIEW.md: MISSING (FATAL)"

for pattern in 'scopes*.csv' '*scope*.csv' '*.csv'; do
  f=$(ls -1 $pattern 2>/dev/null | head -1 || true)
  if [ -n "$f" ]; then SCOPE_FILE="$f"; break; fi
done
if [ -n "$SCOPE_FILE" ]; then echo "scope export: present ($SCOPE_FILE)"; else echo "scope export: MISSING (FATAL)"; fi

for pattern in 'burp*.json' '*.burp' '*BurpConfig*.json'; do
  f=$(ls -1 $pattern 2>/dev/null | head -1 || true)
  if [ -n "$f" ]; then BURP_FILE="$f"; break; fi
done
if [ -n "$BURP_FILE" ]; then echo "burp config: present ($BURP_FILE)"; else echo "burp config: absent (WARN — degrade to CSV-only scope)"; fi

# --- D-4: parse scope CSV ----------------------------------------------------
if [ -n "$SCOPE_FILE" ]; then
  echo
  echo "--- D-4: scope parse ($SCOPE_FILE) ---"
  python3 -I "$ROOT/lib/parse_scope_csv.py" "$SCOPE_FILE" 2>&1 | head -c 4000 || echo "scope parse FAILED — see error above (FATAL if allowlist ends up empty)"
fi

# --- D-5: burp scope cross-check --------------------------------------------
if [ -n "$BURP_FILE" ]; then
  echo
  echo "--- D-5: burp config scope ($BURP_FILE) ---"
  python3 -I "$ROOT/lib/parse_burp_scope.py" "$BURP_FILE" 2>&1 | head -c 2000 || echo "burp config parse FAILED — WARN, treat burp config as absent"
fi

# --- D-6: creds presence-only (NEVER contents) -------------------------------
echo
if [ -f creds.txt ]; then echo "D-6: creds.txt: PRESENT (contents withheld — provisional greybox, auth preflight still required)"; else echo "D-6: creds.txt: ABSENT (blackbox)"; fi

# --- D-7: prior state ---------------------------------------------------------
echo
if [ -f .bb/state.json ]; then
  echo "D-7: prior .bb/state.json found:"
  cat .bb/state.json
  echo "  -> ASK the human {resume, restart} — never silently restart"
else
  echo "D-7: no prior .bb/state.json — fresh run"
fi

# --- D-8: backend health --------------------------------------------------------
echo
echo "--- D-8: backend health ---"
curl -s -o /dev/null -m 2 -w "caido  (127.0.0.1:4567): %{http_code}\n" http://127.0.0.1:4567 2>/dev/null || echo "caido  (127.0.0.1:4567): unreachable"
curl -s -o /dev/null -m 2 -w "burp   (127.0.0.1:9876/mcp): %{http_code}\n" http://127.0.0.1:9876/mcp 2>/dev/null || echo "burp   (127.0.0.1:9876/mcp): unreachable"

echo
echo "--- preflight complete, program dir: $PROGRAM_DIR ---"
`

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

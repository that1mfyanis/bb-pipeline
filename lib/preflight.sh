#!/usr/bin/env bash
# bb-pipeline bootstrap preflight (bootstrap decision nodes D-1..D-8).
#
# Shared by BOTH entry points — opencode's commands/start.md (`/start`, via
# its `!`shell`` injection) and T3 Code's skills/start/SKILL.md (`/start`, via
# an ordinary Bash tool call) — so the bootstrap logic exists in exactly one
# place. See skills/bb-dispatch/SKILL.md §1 for the full decision table this
# preflight feeds, and the calling skill's own "Instructions" for what to do
# with this output (halt on EXIT/FATAL, degrade on WARN, ask on D-7, etc).
#
# Usage: preflight.sh [program-name]
#   no arg   -> D-1 no_args mode: program dir = CWD
#   one arg  -> D-1 with_arg mode: validated as a slug, program dir =
#               $BB_PROGRAMS_ROOT/<arg>. Falls back to $ARGUMENTS (opencode's
#               own env-var convention) if no positional arg is given, so
#               both callers work unchanged.
#
# Argument safety: this is validated against a strict slug pattern BEFORE it
# is used to build any path, and the script refuses (prints an error marker,
# builds no path) on a non-match. This matters most when called from
# opencode's `!`shell`` blocks, which run outside the agent's normal
# permission flow — T3 Code's Bash tool reviews every call anyway, but the
# same discipline applies regardless of caller.
set -euo pipefail

# --- resolve BB_PIPELINE_ROOT (this repo) -----------------------------------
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

# --- D-1: invocation mode + slug validation ---------------------------------
ARG="${1:-${ARGUMENTS:-}}"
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

# --- D-2: folder resolves ----------------------------------------------------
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
if [ -n "$BURP_FILE" ]; then echo "burp config: present ($BURP_FILE)"; else echo "burp config: absent (WARN — degrade to CSV-only scope, or use a live Burp MCP read — see D-5 note below)"; fi

# --- D-4: parse scope CSV ----------------------------------------------------
if [ -n "$SCOPE_FILE" ]; then
  echo
  echo "--- D-4: scope parse ($SCOPE_FILE) ---"
  python3 -I "$ROOT/lib/parse_scope_csv.py" "$SCOPE_FILE" 2>&1 | head -c 4000 || echo "scope parse FAILED — see error above (FATAL if allowlist ends up empty)"
fi

# --- D-5: burp scope cross-check (static-file fallback only) ----------------
# The calling skill should prefer a LIVE `output_project_options` call over
# Burp MCP for this cross-check when Burp is reachable (see D-8 below and
# config/backends.yaml `burp.scope_source`) — this script only covers the
# static-file fallback, since it has no MCP access of its own.
if [ -n "$BURP_FILE" ]; then
  echo
  echo "--- D-5: burp config scope, static file ($BURP_FILE) — fallback only, prefer live Burp MCP read if reachable ---"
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
echo "--- D-8: backend health (any HTTP code = reachable; only a connection failure means down) ---"
curl -s -o /dev/null -m 2 -w "caido  (127.0.0.1:4567): %{http_code}\n" http://127.0.0.1:4567 2>/dev/null || echo "caido  (127.0.0.1:4567): unreachable"
curl -s -o /dev/null -m 2 -w "burp   (127.0.0.1:9876/mcp): %{http_code}\n" http://127.0.0.1:9876/mcp 2>/dev/null || echo "burp   (127.0.0.1:9876/mcp): unreachable"

echo
echo "--- preflight complete, program dir: $PROGRAM_DIR ---"

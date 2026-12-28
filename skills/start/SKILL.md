---
name: start
description: Bootstrap entry point for the bb-pipeline bug bounty workflow in T3 Code — run this first, inside a program folder, to lock scope and hand off to bb-dispatch. T3 Code's native equivalent of opencode's /start command (same bootstrap logic, shared lib/preflight.sh script, different invocation mechanism — T3 Code has no shell-injection command file type, so this skill runs the same checks via an ordinary Bash tool call instead).
---

# start — T3 Code bootstrap entry point

This is the `/start` of bb-pipeline for T3 Code specifically. opencode has its
own `commands/start.md`, which runs this exact same preflight via its
`!`shell`` injection mechanic; T3 Code has no equivalent command-file type, so
this skill runs the identical script as an ordinary, permission-reviewed
Bash tool call instead. One bootstrap implementation (`lib/preflight.sh`),
two entry points.

## 1. Resolve the program name, if any

If this skill was invoked with an argument (e.g. the user said "start on
Rockstar" or typed `/start Rockstar`), that text is the program name.
Validate it yourself, before passing it anywhere, against
`^[A-Za-z0-9._-]{1,64}$` — refuse and stop if it doesn't match, exactly as
`lib/preflight.sh` itself would. (T3 Code's Bash tool already reviews every
call, unlike opencode's `!`shell`` blocks, but this discipline costs nothing
and the script enforces it a second time regardless — defense in depth, not
a replacement for it.)

If no argument was given, the program folder is wherever this T3 Code
project/session's working directory already is — the user is expected to
have opened T3 Code rooted at (or `cd`'d into) the program folder before
invoking this.

## 2. Run the shared preflight

Via the Bash tool:

```bash
bash "${BB_PIPELINE_ROOT:-$HOME/Documents/bb-pipeline}/lib/preflight.sh" "<validated-program-name-or-empty>"
```

Read its full output. This runs bootstrap decision nodes D-1 through D-8 —
see `skills/bb-dispatch/SKILL.md` §1 for the table this output feeds.

## 3. Act on the output — do not re-run these checks yourself

1. Any line reading `EXIT::*` or `FATAL` means **halt now** and report
   exactly that reason to the user — do not proceed to scope lock or RECON.
2. A `WARN` (missing Burp config, one backend down) means **degrade and
   continue**, but state the degradation explicitly so it lands in
   `.bb/state.json`'s `degradations[]` once bootstrap finishes.
3. **If D-8 shows Burp MCP reachable, call `output_project_options` over
   Burp MCP yourself** (the `mcp__burp__*` tools, once registered — see
   README.md step 6) **and extract `project_options.target.scope.{include,exclude}`
   for the D-5 cross-check**, instead of relying only on the static-file
   parser the script already ran. The live read reflects Burp's actual
   current scope, not a point-in-time export — see `config/backends.yaml`
   `burp.scope_source`. Use the static-file result only when Burp MCP isn't
   reachable.
4. If D-7 found a prior state file, **ask the user** resume vs. restart
   before touching anything else — a restart re-sends recon traffic at a
   live target.
5. Otherwise: write `.bb/scope.lock` and `.bb/state.json` from the parsed
   output above (schemas: `$BB_PIPELINE_ROOT/schema/scope.lock.schema.json`,
   `$BB_PIPELINE_ROOT/schema/state.schema.json`), seed Caido's scope from the
   locked allowlist (`caido_create_scope`, via the `mcp__caido__*` tools),
   surface the locked scope to the user for confirmation (**this is G1 — do
   not skip it**), and only then hand off to Stage 1 (RECON).

## 4. Hand off

Invoke the `bb-dispatch` skill (Skill tool, `skill: "bb-dispatch"`) now and
follow it for everything after this point — the fixed
`RECON -> HUNT -> REPORT -> VALIDATE` order, the scope gate, model routing,
and the Caido/Burp backend split are all defined there, not duplicated here.

---
name: bb-dispatch
description: Fixed-order bug bounty pipeline orchestrator — bootstrap a program folder, lock scope, recon, hunt (fingerprint the target and route to the right skills based on scope type), report (platform-specific form), then a strict post-draft validation gate. Entry point for every bb-pipeline hunting session, invoked via opencode's `/start` in a program folder. Load this before touching Caido, Burp, or any hunt-* / bb-* skill.
---

# bb-dispatch — bug bounty pipeline orchestrator (v0.3)

One fixed order, every engagement, regardless of scope type:

```
BOOTSTRAP -> SCOPE LOCK (G1) -> RECON -> HUNT -> REPORT -> VALIDATE -> SUBMIT (G4)
```

Don't skip stages, don't reorder them, don't start a later stage before the
current one has produced something concrete to hand off. This file is the
router and the contract; it does not itself send traffic — sends happen
through Caido MCP (`mcp__caido__*`) by default, or Burp MCP where Burp
specifically is needed.

**Runtime:** either opencode (TUI) or T3 Code — both have a working `/start`
backed by the same bootstrap logic (`lib/preflight.sh`), this skill as the
router either way. opencode's `/start` is `commands/start.md` (its own
`!`shell`` injection mechanic); T3 Code's `/start` is the `start` skill
(`skills/start/SKILL.md`, symlinked into `.claude/skills/start/`), which runs
the identical script via an ordinary Bash tool call instead, since T3 Code
has no shell-injection command file type. This skill itself is also readable
directly (Read tool) from any other agent runtime driving the same program
folder — the stage logic doesn't depend on which agent is executing it.

---

## 0. Where everything lives

```
$BB_PIPELINE_ROOT                     # this repo — set once, see README.md Setup
  config/models.yaml                  # model tier map + automatic routing rules
  config/backends.yaml                # Caido vs Burp: real tool names, confirmed-live capabilities
  config/fingerprint.yaml             # HUNT-stage signal -> skill map
  config/evidence.yaml                # evidence manifest requirements per class
  config/report_fields.yaml           # REPORT-stage field mapping per platform
  config/validate_checklist.yaml      # VALIDATE-stage strict gate
  schema/scope.lock.schema.json       # canonical shape of a locked scope
  schema/state.schema.json            # canonical shape of engagement state
  lib/scope_gate.py                   # the scope check every send runs through
  lib/parse_scope_csv.py              # platform CSV export -> scope.lock
  lib/parse_burp_scope.py             # Burp config -> scope cross-check
  skills/<name>/SKILL.md              # the full skill library this pipeline draws on
  lib/preflight.sh                    # shared bootstrap logic (D-1..D-8) — the actual source of truth
  commands/start.md                   # opencode /start command — thin wrapper around lib/preflight.sh
  skills/start/SKILL.md               # T3 Code /start — same wrapper role, via Bash tool instead

${BB_PROGRAMS_ROOT:-~/BugBounty/programs}/<ProgramName>/   # one folder per program, CWD when hunting
  OVERVIEW.md                         # pasted program policy page — REQUIRED
  scopes*.csv  (or <prog>-*.json)     # platform scope export — REQUIRED
  burp*.json  |  *.burp               # Burp project/user config export — optional, WARN if absent
  creds.txt                           # optional — never echoed, never committed, never in a report
  *.apk | *.ipa                       # optional — mobile asset classes
  FORM.md                             # optional — platform submission form notes
  findings/  evidence/                # optional — working dirs
  .bb/                                 # CREATED by bootstrap — scope.lock, state.json, baselines.json,
                                       # quarantine.txt, sends.log, candidates/<id>/
```

Read every config/schema/lib path above relative to `$BB_PIPELINE_ROOT` — never
hardcode an absolute path, since this repo is meant to be cloned anywhere.
Every skill name referenced below (`bb-recon`, `hunt-idor`, etc.) resolves to
`$BB_PIPELINE_ROOT/skills/<name>/SKILL.md`.

Every skill in this list is a plain reference file, not a registered
Skill-tool skill in every runtime — read it directly (Read tool) when a stage
below says to load one, and follow it as instructions for that stage.

---

## 1. Bootstrap — `/start`

`/start` (optionally `/start <ProgramName>`) runs `lib/preflight.sh` — via
opencode's `commands/start.md` or T3 Code's `skills/start/SKILL.md`,
whichever runtime you're in — and hands control to this skill at Stage
"scope lock" once it passes. The full decision table lives in the shared
script; the short version:

| # | Check | On failure |
|---|---|---|
| D-1 | Invocation mode (CWD or named arg, slug-validated) | bad slug -> refuse, never interpolate unvalidated |
| D-2 | Program folder resolves and is a directory | missing -> offer to scaffold a skeleton, halt for the human to fill it |
| D-3 | `OVERVIEW.md` and a scope export are present | missing either -> **FATAL**, halt |
| D-3 | Burp config present | missing -> **WARN**, degrade to CSV-only scope |
| D-4 | Scope parses to a non-empty allowlist (`lib/parse_scope_csv.py`) | empty/garbled -> **FATAL**, never proceed on an empty allowlist |
| D-5 | Burp scope vs. CSV allowlist delta — **prefer a live `output_project_options` call over Burp MCP** (`project_options.target.scope`, see `config/backends.yaml`) when Burp is reachable (D-8); fall back to `lib/parse_burp_scope.py` against a static `burp*.json` export only when Burp isn't running | Burp **broader** -> **FATAL**, requires human reconciliation (Burp would proxy you out-of-scope while you believe you're gated). Burp **narrower** -> WARN, use the intersection. |
| D-6 | `creds.txt` present | present -> provisional greybox, D12 auth preflight still required before any authed test; absent -> blackbox |
| D-7 | Prior `.bb/state.json` | ASK {resume, restart} — **never silently restart**, a restart re-sends recon traffic at a live target |
| D-8 | Caido (`127.0.0.1:4567` or your configured port) / Burp (`127.0.0.1:9876/mcp`) reachable | one down -> WARN, degrade; both down -> **EXIT**, nothing to proxy through |

On success, bootstrap writes `.bb/scope.lock` (schema: `schema/scope.lock.schema.json`)
and `.bb/state.json` (schema: `schema/state.schema.json`), seeds Caido's scope
via `caido_create_scope` from the locked allowlist, and confirms G1 with you
before Stage "RECON" begins.

---

## 2. Stage 0 — scope lock (G1)

This is non-negotiable and load-bearing for every stage after it:

1. The authorized scope is `.bb/scope.lock`, produced at bootstrap from the
   platform export (+ Burp cross-check). Never infer scope from a domain name,
   never widen it because a new host "looks related."
2. **Every automated send, every stage, every backend (Caido or Burp), runs
   through `lib/scope_gate.py` first.** A host not on the allowlist, or a path
   matching a deny-verb without an explicit human-approved exception, is
   refused and logged to `.bb/sends.log` — never silently skipped.
3. Discovered-but-unauthorized hosts (CT logs, CNAME chains, JS bundles, error
   messages) are **report-only**: record them, never probe them, until the
   scope is explicitly re-authorized and re-locked.
4. G1 is a human gate. Bootstrap surfaces the parsed scope for your
   confirmation before RECON starts — this is not something any model tier
   auto-clears (see `config/models.yaml` `never_downgrade`).

---

## 3. Stage 1 — RECON

**Model tier:** `bulk` (see `config/models.yaml`) for the mechanical fan-out
(subdomain sweeps, soft-404 baselining, host classification); the route
decision itself (`wide` vs `deep`) and any ownership call stays judgment.

Load, in this order:

1. **`recon-scope-triage`** — every time, not just for dictionary-word brands.
   "Ownership is guilty-until-proven" is what keeps Stage 2 from burning time
   on namespace-collision noise. A collision -> `.bb/quarantine.txt` (never
   tested, auditable that you saw and declined it).
2. **`bb-recon`** + **`bb-local-toolkit`** — the actual discovery commands and
   this machine's real tool paths/wordlists.
3. **`bb-methodology`** — Phase 0's wide/deep route table: new program /
   wildcard scope / scope update -> wide (full enum sweep); known target /
   >3 days in / hot subdomain -> deep (dork/JS/param/API mapping).
4. **`offensive-osint`**, **`osint-methodology`**, **`web2-recon`** — broader
   OSINT pass when `bb-recon`'s direct commands aren't sufficient alone.
5. **`hunt-subdomain`** — loaded here, not Stage 2, specifically for
   subdomain-takeover candidates (dangling CNAME) found during enumeration.
6. Conditional, only if that asset class is in `.bb/scope.lock`:
   **`apk-redteam-pipeline`** (android) / **`ios-redteam-pipeline`** (ios) /
   **`supply-chain-attack-recon`** (target's own GitHub org in scope).

**On missing tools:** substitute, never silently skip. `httpx` is commonly
available; `subfinder`/`katana`/`nuclei`/`dnsx` often aren't without a Go
toolchain — fall back to crt.sh/certspotter for subdomains, `httpx` for live-
host probing, manual JS-bundle `grep` for endpoint/secret discovery, and say
explicitly which commands were skipped and why.

**Output:** a live-host list with per-host tech-stack signals, feeding
Stage 2's fingerprint directly.

**Exit gate:** `live_hosts` non-empty. Empty -> `ABANDON::no_surface`, don't
proceed to Stage 2 with nothing to test.

---

## 4. Stage 2 — HUNT (the fingerprint)

**Model tier:** `reasoning` drives (skill selection, probe design, escalation
chains, impact assessment — never downgraded); it fans repetitive probing out
to `bulk` for execution/diffing. See `config/models.yaml` `per_task_routing`.

**Human gates in this stage:** G2 (approve every live send before it leaves
the proxy) and G3 (confirm real impact — via the `handoff` sub-stage below
when the agent can't confirm non-intrusively itself).

### 4.1 Soft-404 baseline (mandatory, before any path is "found")

Per host, before treating any probe result as a signal, derive the control
described in `config/fingerprint.yaml` `baseline` (two junk paths, record
status + byte length + body hash, re-derive per host and per path depth). A
later response matching this control is discarded as a soft-404, not promoted
to a finding.

### 4.2 Fingerprint pull + signal routing

Pull per `config/fingerprint.yaml` `pull` (follow redirects, read headers AND
body). Apply every match in `config/fingerprint.yaml` `signal_map` — each
match names the `hunt-*` skill(s) to load plus the `bb-*` class reference
skill fronting it (`class_ref_pairing`). Always load `config/fingerprint.yaml`
`always_on` regardless of fingerprint result — every web target has that
surface (IDOR/authz/ATO/business-logic/CSRF).

If more than 8 `hunt-*` skills match (`load_budget.cap`), load the top 8 by
`tiers` priority and list the rest as `deferred:` — never drop a match
silently. `bb-*` class refs never count against this cap.

A signal matching **"a cloud credential pattern as a LEAKED KEY in a JS
bundle or APK"** (not just a header/origin) escalates immediately to tier 1
priority — treat it as a live credential lead, not a signal to queue.

### 4.3 Auth preflight (before any authenticated test)

If `creds.txt` was present (D-6):

```
GET /api/me  (or program's equivalent)
200 + expected role  -> greybox confirmed, apply session to authz tests
401 | 403             -> blackbox, surface "creds dead" explicitly
MFA challenge          -> blackbox, surface "creds != session" explicitly
```

Never fan out authenticated tests before this passes.

### 4.4 Probe ladder, rotation discipline, escalation

- Detection ladder per probe: error-based -> time-based -> OOB -> boolean.
  No signal on any rung -> `ROTATE::next_endpoint`.
- Blocked by WAF/CSP/403 -> one bypass attempt (`security-arsenal`) -> success
  continues the ladder, failure -> `ROTATE`.
- **Timers** (don't rabbit-hole): 5 min with no surface on a host ->
  `ROTATE::next_host`; 20 min with no progress on an endpoint ->
  `ROTATE::next_endpoint`; 1 hr stuck on a target -> `ROTATE::next_target`.
- On a confirmed primitive, check escalation (`bb-methodology` Phase 4,
  A->B->C): reflected/stored XSS -> cookie theft/forced email change -> ATO;
  IDOR read -> PUT/DELETE same endpoint -> full manipulation; SSRF DNS-only ->
  cloud metadata -> IAM creds -> RCE; open redirect -> OAuth `redirect_uri` ->
  code theft -> ATO; SQLi -> data exfil / `INTO OUTFILE` -> RCE.
- A class that's **chain-required, not standalone-valid** (check
  `triage-validation`'s conditionally-valid table) must have its chain built
  here — reported standalone, it fails VALIDATE even with a clean primitive.

### 4.5 Execution backend

Full tool list and the reasoning behind this routing: `config/backends.yaml`
— read it rather than re-deriving this from memory, since Burp's own MCP
surface was confirmed live and turned out **not** to be what an earlier draft
of this pipeline assumed.

- **Default: Caido MCP** (`mcp__caido__*`) for everything automatable — manual
  probing, sweeps, race pipelines, blind OOB confirmation, scripted/repeatable
  workflows, WebSockets, HTTPQL history search, scope seeding, finding log.
- **Burp MCP** (`mcp__burp__*`), confirmed-live tool surface: raw
  `send_http1_request` / `send_http2_request`, **staging** a crafted request
  into Repeater/Intruder for a human to fire (`create_repeater_tab(_http2)`,
  `send_to_intruder`), passive proxy/WebSocket/Organizer history reads, and
  direct read/write of Burp's own project scope (`output_project_options` /
  `set_project_options`). **There is no Scanner-launch tool and no
  extension-specific tool (JWT editor / Turbo Intruder / Autorize) over
  MCP** — don't route a job to Burp expecting one to exist. Reach for Burp
  specifically for: HTTP/1.1-vs-HTTP/2 differential testing
  (`hunt-http-smuggling`, `hunt-cache-poison`) where its explicit
  protocol-version split is the more direct tool, and for staging a
  borderline-risky send into Repeater instead of sending it directly — the
  human clicking Send in Burp's own UI is a *stronger* G2 than "agent sends,
  human pre-approved." If `http://127.0.0.1:9876/mcp` isn't reachable, say
  so — never silently fall back to Caido for a Burp-specific job.
- **Every send through either backend runs `lib/scope_gate.py` first.**
  Blocked = refused + logged to `.bb/sends.log`, not skipped quietly.
- **G2:** a live/active send (replay against production, a batch sweep, a
  race window, or a Burp Repeater/Intruder staged request) is a
  human-approval checkpoint — surface exactly what's about to be sent and
  wait for a go-ahead (or, on Burp, for the human to actually send it) before
  it leaves the proxy. This is not an autonomous fire-and-continue loop.
- Honor `scope.lock.rules_of_engagement.max_rps` / `automated_scanning` on
  every sweep — a program's rate limit is part of its scope, not a suggestion.

### 4.6 Handoff (G3 — impact confirmation)

When the agent cannot confirm real impact non-intrusively itself (needs a
browser, a second account, an otherwise-intrusive step):

Load **`bb-handoff`** + **`bb-verify`** and emit a task contract:

```
TASK:     one line naming the page/element/payload
WHY:      finding id + confidence + why the agent can't confirm this itself
DO:       <= 5 numbered steps, exact URL / creds-label / payload
REPLY:    "DONE: <specific observation>"  |  "FAIL: <what happened>"
EVIDENCE: screenshot | console output | response body
```

`DONE` + evidence -> proceed to REPORT. `FAIL` -> `KILL::finding`.
Unverifiable -> ask once, then `KILL::finding`. **Never hand off** an
agent-confirmable non-intrusive check, an out-of-scope check, or something
already validated in a prior session — that wastes the human gate on
something that didn't need it.

**Output of Stage 2:** candidates, each with a reproducible request/response
pair and the evidence its class needs (`config/evidence.yaml`). A candidate
missing required evidence is not ready for Stage 3 — go back and get it,
don't draft around its absence.

---

## 5. Stage 3 — REPORT

**Model tier:** `drafting` for prose; `severity_scoring` stays `reasoning` —
a CVSS/severity claim is a judgment call, never a template fill.

Destination platform comes from `OVERVIEW.md` (bootstrap D2). Load the
matching section of `config/report_fields.yaml` for the exact field mapping,
plus the craft chain:

- **`bb-report`** — report anatomy; a triager should be able to reproduce in
  under 60 seconds from your Steps to Reproduce alone.
- **`bb-report-writing-methodology`** — fixed 5-section structure.
- **`bb-impact-statement-writing`** — `[pre-state] can [verb] [resource]
  without [precondition] -> [business impact]`, never "could potentially."
- **`bb-severity-rating-cvss`** — CVSS v3.1 base metrics.
- **`bb-poc-documentation`** — minimal payload, headers, expected response,
  context.
- **`bb-remediation-advice`** — specific, actionable, library-pinned fixes.
- **`evidence-hygiene`** — redaction pass on every attached artifact.
- **`report-writing`** — tone.
- **`ywh-gotchas`** — platform-agnostic overclaim traps, worth checking even
  outside YesWeHack.

If one finding or several: a single standalone bug -> one report; genuinely
separate bugs -> separate reports (don't merge, separate payouts); a true
chain -> one report with every link PoC'd, not just the entry primitive.

Claiming Critical or High -> `config/validate_checklist.yaml`
`multi_tool_reproduction_bar` applies before this draft is considered done:
reproduce with 2 independent stacks, consistent result required.

**If the actual submission form has changed** from what `config/report_fields.yaml`
encodes, say so explicitly — don't guess a new shape, ask for the current form.

**Exit gate:** every field populated, nothing deferred to "before submitting."

---

## 6. Stage 4 — VALIDATE (strict, post-draft)

**Model tier:** `reasoning`, never downgraded. **Deliberate deviation:** this
runs **after** the draft exists, not before report-writing the way
`triage-validation`'s own text assumes — catching finding-validity problems
and draft-quality problems in one pass, against the real text about to go
out, instead of a predictive pass against a bug that hasn't been written yet.

Act as a strict senior triager reviewing someone else's submission — modeled
on `ywh-triage`'s posture (never invent facts, never rewrite the draft; point
at issues, don't author around them) applied via `triage-validation`'s actual
checklist (no H1-specific triage skill exists in the library). Full checklist:
`config/validate_checklist.yaml`.

1. Re-run the **7-Question Gate** against the draft **as written**, not
   against memory of the finding.
2. Run all **4 pre-submission gates** (reality, impact, dedup, quality).
3. Check the claimed class against the **never-submit list** and the
   **conditionally-valid chain table** — a chain-required class reported
   standalone fails here even with a clean 7Q pass on the primitive alone.
4. Run the **Pre-Severity Gate** on any Critical/High claim specifically.

Output **only**:

```
VERDICT: [READY TO SUBMIT | NEEDS FIXES | DO NOT SUBMIT]

## Critical (blocks submission)
- [issue] -> [fix]

## Major (needs fixing)
- [issue] -> [fix]

## Minor (cleanup)
- [issue] -> [fix]

## What's good
- [keep]
```

- `READY_TO_SUBMIT` -> **G4**, human reads/rewrites/submits.
- `NEEDS_FIXES` -> back to Stage 3, patch, **re-run Stage 4 on the patched
  draft** — no self-certifying a fix without a second pass.
- `DO_NOT_SUBMIT` on a scope/rules-of-engagement failure or a never-submit
  class -> `KILL::finding`, permanent, never a rewrite of the same claim.
  On chain-required-but-missing or insufficient-proof -> back to Stage 2.
  On severity overclaim -> back to Stage 3 to downgrade and re-draft.

---

## 7. Post-submission (optional)

Load **`bb-escalation-dispute-templates`** on: closed-not-applicable-but-real,
severity downgraded, duplicate claimed (dispute only if your evidence
predates theirs), or you can no longer reproduce it on recheck (self-retract
— append to a retractions record, never silently drop a prior claim).

If a paid/closed finding seeds a new hypothesis on the same host or feature
(the chain-back line), return to Stage 2 with that new signal rather than
starting the next target cold. Otherwise, next target -> Stage 1.

---

## 8. Human gates (non-delegable)

| Gate | Blocks | Mechanism |
|---|---|---|
| **G1** scope lock | Stage 1 (RECON) | bootstrap confirmation of `.bb/scope.lock` |
| **G2** live send | every send leaving the proxy | surfaced before any Caido/Burp active send |
| **G3** impact confirm | Stage 3 (REPORT) | the `handoff` sub-stage's task contract |
| **G4** submit | actual submission | you read, rewrite, submit — never automated |

No model tier — not even `reasoning` — auto-clears any of these. See
`config/models.yaml` `never_downgrade`.

---

## 9. Audit invariants

- Every send has a `.bb/sends.log` row with its scope decision.
- No send without a scope-gate ALLOW.
- No authenticated test before the §4.3 preflight passes.
- No Critical/High claim without the 2-tool reproduction bar.
- No submission without a `READY_TO_SUBMIT` verdict and G4.
- No silent restart over existing `.bb/state.json`.
- No creds in any shell block, prompt, log, or report artifact.
- Quarantined assets (`recon-scope-triage` collisions) are recorded in
  `.bb/quarantine.txt`, never tested.
- Retractions are appended, never deleted.

---

## Related Skills & Chains

- **`bb-methodology`** — Stage 0/1 mode-confirmation and mindset underneath
  this dispatch; this skill is the concrete router its Phase 1-3 defer to.
- **`recon-scope-triage`** — the ownership gate inside Stage 1.
- **`bb-verify`** — the evidence manifest Stage 2's output must satisfy.
- **`evidence-hygiene`** — redaction discipline for Stage 3's attachments.
- **`triage-validation`** / **`ywh-triage`** — Stage 4's checklist and
  verdict-format model, respectively.
- If `bb-methodology` Part 0 resolves the engagement type as **not** bug
  bounty (red team / pentest / WAPT / internal audit) — this is the wrong
  pipeline for that engagement; it does not route to one here.

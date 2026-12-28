# bb-pipeline

A reusable bug bounty hunting pipeline: a fixed `RECON -> HUNT -> REPORT ->
VALIDATE` order, a scope gate that every automated send runs through, model
tiers that route cheap bulk work away from the reasoning model automatically,
and a skill library that gets picked per target instead of loaded wholesale.

The orchestrator is `skills/bb-dispatch/SKILL.md`. Runtime is T3 Code or
opencode — both have a working `/start` inside a program folder, backed by
the same bootstrap script. See that file for the full pipeline contract —
this README only covers getting it installed.

## Setup

### 1. Get this repo

```bash
git clone https://github.com/that1mfyanis/bb-pipeline.git ~/Documents/bb-pipeline
```

Set `BB_PIPELINE_ROOT` so `/start` and every skill in here can find the rest
of the repo regardless of where you cloned it (add this to your shell rc):

```bash
export BB_PIPELINE_ROOT="$HOME/Documents/bb-pipeline"
```

### 2. Install the skills

All skills this pipeline uses live in `skills/` in this repo, already
filtered down from the full `~/.config/opencode/skills` library to the ones
`bb-dispatch` actually routes to. opencode only reads skills from
`~/.config/opencode/skills`, so symlink them in:

```bash
mkdir -p ~/.config/opencode/skills
for d in "$BB_PIPELINE_ROOT"/skills/*/; do
  name="$(basename "$d")"
  ln -sfn "$BB_PIPELINE_ROOT/skills/$name" "$HOME/.config/opencode/skills/$name"
done
```

**This does need one symlinking step — correcting an earlier mistake in this
README.** `.claude/skills/{bb-dispatch,start}/` inside this repo only make
those two skills visible to a T3 Code project rooted at *this* repo — **not**
to a brand-new conversation opened elsewhere (e.g. in a program folder),
which was the actual bug a real run of this pipeline turned up. Claude Code's
real global, per-user skill location is `~/.claude/skills/<name>/` (confirmed
via `claude plugin --help`: `init|new` "Scaffold[s] a new plugin at
`~/.claude/skills/<name>/` (auto-loads next session as `<name>@skills-dir`)")
— sibling to, not inside, `~/.claude/skills/synced/` (that one is the
account-sync cache for skills installed from claude.ai; don't hand-edit it).
Symlink both there:

```bash
ln -sfn "$BB_PIPELINE_ROOT/skills/bb-dispatch" "$HOME/.claude/skills/bb-dispatch"
ln -sfn "$BB_PIPELINE_ROOT/skills/start" "$HOME/.claude/skills/start"
```

This activates on your **next** T3 Code session (not the one you ran this
in) — open a fresh conversation anywhere and `/start` (or `/bb-dispatch`)
should now be available regardless of working directory. The other ~85
`hunt-*`/`bb-*` skills still don't need this — they're read directly via
their path under `$BB_PIPELINE_ROOT/skills/` whenever `bb-dispatch` says to
load one (see `skills/bb-dispatch/SKILL.md` §0), which was always by design,
not a missing step.

### 3. Install the `/start` command

`/start` works the same way in **either** runtime — one bootstrap script
(`lib/preflight.sh`), two thin entry points. Pick the one you actually hunt
from (or set up both):

**T3 Code** — nothing to install. `skills/start/SKILL.md` is already
symlinked into `.claude/skills/start/` in this repo, so it's live the moment
you open a T3 Code project rooted at (or with its working directory set to)
your program folder — see `skills/bb-dispatch/SKILL.md` §0 for the required
`OVERVIEW.md` / scope export / Burp config layout. From inside that project:

```
/start
```

(or `/start <ProgramName>` if your project's CWD isn't already the program
folder — it resolves `$BB_PROGRAMS_ROOT/<ProgramName>`, default
`~/BugBounty/programs/<ProgramName>`.)

**opencode** — reads commands only from `~/.config/opencode/commands/`
(plural; the singular `command/` is legacy and ignored):

```bash
mkdir -p ~/.config/opencode/commands
ln -sfn "$BB_PIPELINE_ROOT/commands/start.md" "$HOME/.config/opencode/commands/start.md"
```

```bash
cd ~/BugBounty/programs/<ProgramName>
opencode
# then inside opencode:
/start
```

### 4. Install Caido

Caido is the default execution backend (`mcp__caido__*` tools) — Replay,
Automate, batch sends, race pipelines, OOB, WebSockets, HTTPQL history search.

Download the desktop app for your platform from **https://caido.io/download**
(or `https://github.com/caido/caido/releases` for a specific build), install
it, and launch it once so it has a project and is listening locally.

### 5. Install caido-mcp-server

This is what actually exposes Caido to an agent. Repo:
**https://github.com/c0tton-fluff/caido-mcp-server** — requires Caido 0.57+
(0.59+ for race pipelines/WS replay, 0.60+ for native OOB callbacks).

Easiest path — the install script:

```bash
curl -fsSL https://raw.githubusercontent.com/c0tton-fluff/caido-mcp-server/main/install.sh | bash
```

Or with a Go toolchain (1.25+) already installed:

```bash
go install github.com/c0tton-fluff/caido-mcp-server/v4/cmd/caido-mcp-server@latest
```

Or a prebuilt binary from the repo's **Releases** page (macOS/Linux/Windows,
amd64/arm64) — put it on your `PATH`.

**Get an access token** (expires ~7 days; refresh by repeating this): in
Caido's own UI, open devtools (`Ctrl+Shift+I`) and in the Console run:

```js
JSON.parse(localStorage.CAIDO_AUTHENTICATION).accessToken
```

(Alternative to a manual token: `CAIDO_URL=http://127.0.0.1:8080 caido-mcp-server login`
opens a browser OAuth flow and saves/refreshes the token itself under
`~/.caido-mcp/tokens/` — no copy-pasting needed. `CAIDO_URL` must match
exactly however you reach Caido — `localhost` and `127.0.0.1` are cached as
different credentials.)

**Wire it into opencode** (`~/.config/opencode/opencode.json`):

```json
{
  "mcp": {
    "caido": {
      "type": "local",
      "command": ["caido-mcp-server", "serve"],
      "enabled": true,
      "environment": {
        "CAIDO_URL": "http://127.0.0.1:8080",
        "CAIDO_ACCESS_TOKEN": "<your-access-token>"
      }
    }
  }
}
```

Use whatever host:port Caido's API is actually reachable on — check Caido's
own settings, or the port whatever launches it (e.g. `caido-cli --listen`)
was given, if it's not the default 8080.

For a read-only connection (`--read-only`) or scope-enforced connection
(`--enforce-scope`), add the flag to `args`. Note this pipeline's own scope
gate (`lib/scope_gate.py`) does **not** depend on these flags — it enforces
scope itself regardless of how the MCP server is started.

For T3 Code / Claude Code, register the same server with
`t3_mcp_server_update` (or your client's MCP config) pointed at the same
`caido-mcp-server serve` command and env.

### 6. (Optional) Burp MCP, alongside Caido

Recent Burp Suite versions ship their own MCP server (confirmed on this
setup: it identifies itself as `{name: "burp-suite", version: "1.1.2"}` over
MCP, listening at `http://127.0.0.1:9876/mcp` the moment Burp itself is
running — no extension install, no separate binary to fetch, unlike Caido's
step 5). Check your own Burp version's settings for the toggle/port if it
isn't already listening.

**Its real tool surface is raw request sending, Repeater/Intruder *staging*
for a human to drive, passive history reads, and direct read/write of Burp's
own project scope — it does *not* expose Scanner or any installed extension
over MCP.** See `config/backends.yaml` for the confirmed tool list and why
`bb-dispatch` routes specific jobs to it anyway (HTTP/1-vs-HTTP/2 differential
testing, and staging a risky send for a human to fire themselves in Burp's
own UI).

Add it as a second `mcp` entry, in whichever client you're driving the
pipeline from:

```json
{
  "mcp": {
    "burp": {
      "type": "remote",
      "url": "http://127.0.0.1:9876/mcp",
      "oauth": false
    }
  }
}
```

For T3 Code / Claude Code, register it the same way with
`t3_mcp_server_update` (`{"url": "http://127.0.0.1:9876/mcp"}`).

---

That's the full setup. Everything else — the stage order, the scope-gate
algorithm, the model routing, the fingerprint signal map, the report/validate
checklists — is documented in `skills/bb-dispatch/SKILL.md` and the
`config/`/`schema/`/`lib/` files it reads.

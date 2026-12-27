#!/usr/bin/env python3
"""
bb-pipeline scope gate — the one mechanical check every automated send runs
through, on every backend (Caido, Burp), at every stage.

This is deliberately dumb and deterministic: ownership/validity judgment lives
in the skills (recon-scope-triage, bb-dispatch); this file only answers
"does scope.lock allow this exact request," and refuses on anything it can't
prove. It never widens scope, never infers relation, never skips silently.

Usage:
    scope_gate.py <program_dir> <url> [--verb <http_verb>] [--rps-check]

Exit code 0  -> ALLOW
Exit code 1  -> BLOCK (reason printed to stderr)
Exit code 2  -> usage / scope.lock missing or unparsable (treat as BLOCK)

Designed to be called from a skill via Bash, or imported as a library from
another Python helper (see parse_scope_csv.py, parse_burp_scope.py).
"""
import ipaddress
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443}

# Verbs that look read-only in an endpoint name but mutate state. Deny-by-verb
# runs BEFORE the allowlist check — an allowed host does not excuse a write
# verb the engagement didn't ask for. This list is intentionally conservative;
# extend it per-program in scope.lock's rules_of_engagement if needed, never
# by editing this file mid-engagement.
DENY_VERBS = [
    "refund", "settle", "payout", "transfer", "adjust", "disburse",
    "create", "update", "delete", "rotate", "reset", "send", "initiate",
    "generate", "process",
]


class ScopeGateError(Exception):
    pass


def load_scope_lock(program_dir: Path) -> dict:
    path = program_dir / ".bb" / "scope.lock"
    if not path.exists():
        raise ScopeGateError(f"no scope.lock at {path} — bootstrap (/start) has not locked scope yet")
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise ScopeGateError(f"scope.lock at {path} is not valid JSON: {e}")


def normalize_host(host: str) -> str:
    return host.lower().rstrip(".")


def host_matches(host: str, pattern: str, kind: str) -> bool:
    host = normalize_host(host)
    if kind == "exact":
        return host == normalize_host(pattern)
    if kind == "wildcard":
        # "*.example.com" matches "a.example.com" and "a.b.example.com".
        # The apex "example.com" matches ONLY if it is itself a separate
        # allowlist entry — a wildcard pattern never implicitly covers its apex.
        suffix = normalize_host(pattern.lstrip("*."))
        return host != suffix and host.endswith("." + suffix)
    if kind == "cidr":
        try:
            # Caller is expected to pass a resolved IP as `host` for cidr checks.
            return ipaddress.ip_address(host) in ipaddress.ip_network(pattern, strict=False)
        except ValueError:
            return False
    if kind in ("app_id", "repo"):
        return host == pattern
    return False


def verb_in_path(path: str) -> str | None:
    path_l = path.lower()
    for verb in DENY_VERBS:
        if re.search(rf"/{verb}([/?_-]|$)", path_l):
            return verb
    return None


def check(program_dir: Path, url: str, verb_override: str | None = None) -> tuple[bool, str]:
    """Returns (allowed, reason)."""
    scope = load_scope_lock(program_dir)
    parts = urlsplit(url)
    host = normalize_host(parts.hostname or "")
    scheme = parts.scheme or "https"
    port = parts.port or DEFAULT_PORTS.get(scheme, 443)
    path = parts.path or "/"

    if not host:
        return False, f"could not parse a host out of {url!r}"

    # 1. Exclusions beat the allowlist, always.
    for ex in scope.get("exclusions", []):
        if host_matches(host, ex["pattern"], ex["kind"]):
            return False, f"host {host} matches exclusion {ex['pattern']} ({ex.get('reason', 'no reason recorded')})"

    # 2. Deny-by-verb runs before the allowlist — an allowed host never excuses
    #    a mutating verb the engagement didn't authorize.
    matched_verb = verb_in_path(path)
    if matched_verb and not verb_override:
        return False, f"path {path!r} matches deny-verb {matched_verb!r} — this needs an explicit human-approved exception, not an automated send"

    # 3. Allowlist match required.
    allow_entry = None
    for entry in scope.get("allowlist", []):
        if host_matches(host, entry["pattern"], entry["kind"]):
            allow_entry = entry
            break
    if not allow_entry:
        return False, f"host {host} is not on the locked allowlist — refusing (discovered-but-unauthorized hosts are report-only, never probed)"

    # 4. Rules of engagement.
    roe = scope.get("rules_of_engagement", {})
    if roe.get("automated_scanning") == "prohibited":
        return False, "rules_of_engagement.automated_scanning is 'prohibited' for this program"

    return True, f"allowed by {allow_entry['pattern']} ({allow_entry.get('asset_type', 'web')})"


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    program_dir = Path(sys.argv[1]).expanduser().resolve()
    url = sys.argv[2]
    verb_override = "--verb" in sys.argv

    try:
        allowed, reason = check(program_dir, url, verb_override=verb_override if verb_override else None)
    except ScopeGateError as e:
        print(f"BLOCK (scope.lock error): {e}", file=sys.stderr)
        return 2

    if allowed:
        print(f"ALLOW: {reason}")
        return 0
    print(f"BLOCK: {reason}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

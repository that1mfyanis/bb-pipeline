#!/usr/bin/env python3
"""
bb-pipeline Burp scope parser — extracts Burp's own target scope (include +
exclude) from a project/user config export, for bootstrap D-5's cross-check
against the platform's scope CSV.

Why this exists: Burp's proxy will happily forward traffic to anything in its
*own* scope config, regardless of what the platform actually authorized. If
Burp's scope is broader than the platform export, a human driving Burp
manually could proxy into an out-of-scope host while believing the pipeline
has them gated. D-5 in commands/start.md treats that specific case as FATAL
and halts for human reconciliation — this script only extracts the data,
it doesn't make that call itself.

This is the FALLBACK path, used only when Burp MCP isn't reachable. When it
is, prefer calling `output_project_options` over Burp MCP live and reading
`project_options.target.scope.{include,exclude}` directly — confirmed, live,
against a running Burp instance (serverInfo: {name: burp-suite, version:
1.1.2}) on 2026-12-28, that this is exactly the path this script's first
candidate tuple already matches. See config/backends.yaml `burp.scope_source`.
The per-item shape of include/exclude entries was NOT confirmed that way
(both arrays were empty on the instance tested) — this parser stays tolerant
of both the classic {enabled, protocol, host, port, file} object shape and a
plain string/regex entry, rather than assuming one.

Burp config file naming is NOT an existing convention in this user's program
folders at time of writing — `burp*.json` / `*.burp` is this pipeline's
proposed convention, established here. A missing burp config degrades to
"scope from CSV alone" (WARN, not FATAL) — see bootstrap D-3.

Usage:
    parse_burp_scope.py <burp_config_path>

Prints {"include": [...], "exclude": [...]} as JSON to stdout, each entry
shaped {protocol, host, port, file}, matching Burp's own scope item shape.
"""
import json
import sys
from pathlib import Path


def extract_scope_items(raw: dict) -> dict:
    """
    Burp's exported project/user config nests scope at
    project_options.target.scope.{include,exclude}[], each item shaped
    {enabled, protocol, host, port, file}. Tolerate minor shape drift
    (e.g. a flatter export) by searching a couple of likely paths.
    """
    candidates = [
        ("project_options", "target", "scope"),
        ("target", "scope"),
        ("scope",),
    ]
    scope_node = None
    for path in candidates:
        node = raw
        ok = True
        for key in path:
            if isinstance(node, dict) and key in node:
                node = node[key]
            else:
                ok = False
                break
        if ok and isinstance(node, dict) and ("include" in node or "exclude" in node):
            scope_node = node
            break

    if scope_node is None:
        raise ValueError(
            "could not find a target.scope.{include,exclude} node in this Burp "
            "config — check it's a project/user config export with scope defined, "
            "not a bare options file"
        )

    def normalize(items):
        out = []
        for item in items or []:
            if isinstance(item, dict) and item.get("enabled", True) is False:
                continue  # a disabled scope rule in Burp's UI doesn't apply
            out.append({
                "protocol": (item.get("protocol") or "any") if isinstance(item, dict) else "any",
                "host": item.get("host", "") if isinstance(item, dict) else str(item),
                "port": item.get("port", "") if isinstance(item, dict) else "",
                "file": item.get("file", "") if isinstance(item, dict) else "",
            })
        return out

    return {
        "include": normalize(scope_node.get("include")),
        "exclude": normalize(scope_node.get("exclude")),
    }


def diff_against_csv_allowlist(burp_include: list[dict], csv_allow_hosts: set[str]) -> list[str]:
    """
    Returns hosts Burp would permit that the CSV allowlist does not cover —
    the delta bootstrap D-5 treats as FATAL (burp_broader).
    """
    broader = []
    for item in burp_include:
        host = (item.get("host") or "").lower().lstrip("^").rstrip("$")
        if not host:
            continue
        covered = any(
            host == csv_host or host.endswith("." + csv_host.lstrip("*."))
            for csv_host in csv_allow_hosts
        )
        if not covered:
            broader.append(host)
    return broader


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    path = Path(sys.argv[1]).expanduser().resolve()
    if not path.exists():
        print(f"no such file: {path}", file=sys.stderr)
        return 2
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        print(f"not valid JSON: {e}", file=sys.stderr)
        return 2
    try:
        scope = extract_scope_items(raw)
    except ValueError as e:
        print(f"parse error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(scope, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

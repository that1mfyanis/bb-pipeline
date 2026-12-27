#!/usr/bin/env python3
"""
bb-pipeline scope CSV parser — turns a platform scope export into the
canonical scope.lock shape (schema/scope.lock.schema.json).

Real exports are NOT named `scopes.csv` — they're timestamped, e.g.
`scopes_for_rockstargames_at_2026-12-27_15_32_18_UTC.csv`. The bootstrap
command globs `scopes*.csv` (fallback `*.csv`) and hands the matched file to
this script; it does not assume a fixed filename.

Column names vary by platform export; this parser is tolerant and matches on
a set of known aliases per logical column rather than requiring an exact
header. If a required logical column can't be matched, it fails loudly rather
than guessing.

Usage:
    parse_scope_csv.py <csv_path> [--program NAME] [--platform hackerone|bugcrowd|intigriti|none]

Prints the allowlist/exclusions portion of scope.lock as JSON to stdout.
Bootstrap (commands/start.md) merges this with the burp-config cross-check
and rules_of_engagement from OVERVIEW.md to produce the final scope.lock.
"""
import csv
import ipaddress
import json
import re
import sys
from pathlib import Path

COLUMN_ALIASES = {
    "identifier": ["identifier", "target", "asset", "scope", "domain", "url", "in_scope_asset"],
    "asset_type": ["asset_type", "type", "category"],
    "eligible_for_bounty": ["eligible_for_bounty", "bounty_eligible", "reward_eligible"],
    "eligible_for_submission": ["eligible_for_submission", "in_scope", "is_in_scope", "submittable"],
    "instruction": ["instruction", "instructions", "description", "notes"],
    "max_severity": ["max_severity", "severity_cap", "max_severity_level"],
}

ASSET_TYPE_MAP = {
    "URL": "web", "WILDCARD": "web", "DOMAIN": "web", "WEB_APPLICATION": "web",
    "GOOGLE_PLAY_APP_ID": "android", "APK": "android", "ANDROID": "android",
    "APPLE_STORE_APP_ID": "ios", "IPA": "ios", "IOS": "ios",
    "SOURCE_CODE": "source", "GITHUB": "source",
    "CIDR": "network", "IP_ADDRESS": "network",
    "HARDWARE": "other", "OTHER": "other",
}

TRUE_STRINGS = {"true", "yes", "1", "y", "eligible", "in scope", "in_scope"}
FALSE_STRINGS = {"false", "no", "0", "n", "not eligible", "out of scope", "out_of_scope"}


def to_bool(value: str, default: bool) -> bool:
    v = (value or "").strip().lower()
    if v in TRUE_STRINGS:
        return True
    if v in FALSE_STRINGS:
        return False
    return default


def classify_kind(identifier: str) -> str:
    ident = identifier.strip()
    if ident.startswith("*."):
        return "wildcard"
    try:
        ipaddress.ip_network(ident, strict=False)
        return "cidr"
    except ValueError:
        pass
    if re.match(r"^[A-Za-z0-9_.\-]+\.[A-Za-z]{2,}$", ident) or "." not in ident:
        # bare domain-looking string or an app id / package name — exact match
        return "exact"
    return "exact"


def guess_asset_type(raw_type: str, identifier: str) -> str:
    if raw_type:
        mapped = ASSET_TYPE_MAP.get(raw_type.strip().upper())
        if mapped:
            return mapped
    if re.search(r"\.apk$|play\.google\.com", identifier, re.I):
        return "android"
    if re.search(r"\.ipa$|apps\.apple\.com", identifier, re.I):
        return "ios"
    if "github.com" in identifier.lower():
        return "source"
    return "web"


def find_column(header: list[str], logical_name: str) -> str | None:
    header_lower = {h.lower().strip(): h for h in header}
    for alias in COLUMN_ALIASES[logical_name]:
        if alias in header_lower:
            return header_lower[alias]
    return None


def parse(csv_path: Path) -> dict:
    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        if not header:
            raise ValueError(f"{csv_path} has no header row — cannot parse")

        col = {name: find_column(header, name) for name in COLUMN_ALIASES}
        if not col["identifier"]:
            raise ValueError(
                f"{csv_path} header {header!r} has no column matching any of "
                f"{COLUMN_ALIASES['identifier']} — cannot locate the asset identifier column"
            )

        allowlist, exclusions = [], []
        for row in reader:
            identifier = (row.get(col["identifier"]) or "").strip()
            if not identifier:
                continue
            raw_type = row.get(col["asset_type"]) if col["asset_type"] else ""
            asset_type = guess_asset_type(raw_type or "", identifier)
            kind = classify_kind(identifier)
            eligible_submission = to_bool(row.get(col["eligible_for_submission"]) if col["eligible_for_submission"] else "", default=True)
            eligible_bounty = to_bool(row.get(col["eligible_for_bounty"]) if col["eligible_for_bounty"] else "", default=eligible_submission)
            instruction = (row.get(col["instruction"]) if col["instruction"] else "") or ""
            max_sev = (row.get(col["max_severity"]) if col["max_severity"] else "") or "critical"

            entry = {
                "pattern": identifier,
                "kind": kind,
                "asset_type": asset_type,
                "max_severity": max_sev.strip().lower() if max_sev.strip().lower() in
                    {"critical", "high", "medium", "low", "none"} else "critical",
                "bounty_eligible": eligible_bounty,
                "instruction": instruction,
            }

            if eligible_submission:
                allowlist.append(entry)
            else:
                exclusions.append({
                    "pattern": identifier, "kind": kind,
                    "reason": "eligible_for_submission=false in scope export",
                    "source": "csv",
                })

        return {"allowlist": allowlist, "exclusions": exclusions}


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    csv_path = Path(sys.argv[1]).expanduser().resolve()
    if not csv_path.exists():
        print(f"no such file: {csv_path}", file=sys.stderr)
        return 2
    try:
        result = parse(csv_path)
    except ValueError as e:
        print(f"parse error: {e}", file=sys.stderr)
        return 2

    if not result["allowlist"]:
        print("parse error: resulting allowlist is empty — refusing to produce an unusable scope.lock", file=sys.stderr)
        return 2

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

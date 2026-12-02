#!/usr/bin/env python3
"""FIPS image build checks with allowlists. Run inside the Go build stage of Dockerfile.fips.

govulncheck <allowlist> <binary label> <govulncheck -format json output>
    Go standard-library findings always fail, because a Go bump fixes them.
    Third-party findings fail unless the allowlist has the binary label and the advisory ID.
    Allowlist entries that no longer match only print a note: the vulnerability database changes
    without a PR, and that alone should not turn the build red.

crypto-deps <allowlist> <file with one package path per line>
    Any package not on the allowlist fails, and so does any allowlist entry that no longer matches,
    so the list stays exactly what the binary contains.

Allowlist lines: the key (govulncheck: binary label and advisory ID; crypto-deps: package path),
then a one-line reason. Blank lines and lines starting with # are ignored.

Tests: test_check_allowlist.py, run by Dockerfile.fips before the checks.
"""
import json
import sys


def read_allowlist(path, key_fields):
    entries = {}
    with open(path) as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, key_fields)
            if len(parts) <= key_fields:
                sys.exit(f"FAIL: {path}:{n}: no reason given: {line}")
            entries[tuple(parts[:key_fields])] = parts[key_fields]
    return entries


def read_json_stream(path):
    # govulncheck -format json writes a stream of JSON objects, not one array
    decoder = json.JSONDecoder()
    with open(path) as f:
        text = f.read()
    pos = 0
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos == len(text):
            return
        obj, pos = decoder.raw_decode(text, pos)
        yield obj


def check_govulncheck(allowlist_path, label, json_path):
    allowlist = {k[1]: v for k, v in read_allowlist(allowlist_path, 2).items() if k[0] == label}
    messages = list(read_json_stream(json_path))
    if not any("config" in m for m in messages):
        sys.exit(f"FAIL: {json_path} is not govulncheck JSON output")
    summaries = {m["osv"]["id"]: m["osv"].get("summary", "") for m in messages if "osv" in m}
    # binary mode reports the same advisory at module, package and symbol level; keep one row per advisory and module.
    # One advisory can cover both a third-party module and the standard library (GO-2026-6603: golang.org/x/net and
    # net/http), and an allowlisted third-party row must not hide the standard-library one
    findings = {}
    for m in messages:
        if "finding" in m:
            finding = m["finding"]
            frame = finding["trace"][0]
            key = (finding["osv"], frame.get("module", "?"))
            findings.setdefault(key, (frame, finding.get("fixed_version", "none")))
    advisories = {osv for osv, _ in findings}

    failed = False
    print(f"== {label}: {len(advisories)} advisories")
    for (osv, module), (frame, fixed) in sorted(findings.items()):
        if module in ("stdlib", "toolchain"):
            status, failed = "FAIL (Go standard library)", True
        elif osv in allowlist:
            status = "allowed: " + allowlist[osv]
        else:
            status, failed = "FAIL (not on the allowlist)", True
        print(f"{osv}  {module}@{frame.get('version', '?')}  fixed in {fixed}  {summaries.get(osv, '')}")
        print(f"    {status}")
    for osv in sorted(set(allowlist) - advisories):
        print(f"NOTE: allowlist entry {label} {osv} no longer matches a finding; remove it")
    return failed


def check_crypto_deps(allowlist_path, deps_path):
    allowlist = {k[0]: v for k, v in read_allowlist(allowlist_path, 1).items()}
    with open(deps_path) as f:
        deps = {line.strip() for line in f if line.strip()}
    new = sorted(deps - set(allowlist))
    stale = sorted(set(allowlist) - deps)
    print(f"== crypto outside the Go standard library: {len(deps)} packages, {len(allowlist)} on the allowlist")
    for package in new:
        print(f"FAIL: {package} is not on the allowlist")
    for package in stale:
        print(f"FAIL: allowlist entry {package} is no longer a dependency; remove it")
    return bool(new or stale)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "govulncheck":
        sys.exit(1 if check_govulncheck(*sys.argv[2:]) else 0)
    if len(sys.argv) == 4 and sys.argv[1] == "crypto-deps":
        sys.exit(1 if check_crypto_deps(*sys.argv[2:]) else 0)
    sys.exit(__doc__)

#!/usr/bin/env python3
"""FIPS image build checks with allowlists. Run inside the Go build stage of Dockerfile.fips.

govulncheck <allowlist> <binary label>=<govulncheck -format json output> [<binary label>=<output> ...]
    Pass every binary in one call, so the labels on the command line are the only valid ones: an allowlist entry
    with any other label fails, and so does a label given twice.
    Go standard-library findings always fail, because a Go bump fixes them.
    Third-party findings fail unless the allowlist has the binary label, the advisory ID and the module: one
    advisory can cover several modules, and each one needs its own entry. An entry whose module isn't a third-party
    module path (no dot in its first part, like stdlib, toolchain or a line without the module) fails.
    In binary mode, govulncheck v1.10.0 sometimes files a package's findings under a parent module instead of the
    module that holds the package (golang/go#83376; GO-2026-6974: go.opentelemetry.io/otel/trace packages under
    go.opentelemetry.io/otel, in some runs and not others). When the binary's module list (govulncheck's SBOM
    message) shows the package's module inside the given module, and the advisory lists that module, the finding is
    checked under it, with a note. Any other finding is checked under the module govulncheck gave.
    An allowlist entry that no longer matches a finding fails too, as in crypto-deps: if the database later widened
    that advisory, the old reason would let the new finding in without a review.

crypto-deps <allowlist> <file with one package path per line>
    Any package not on the allowlist fails, and so does any allowlist entry that no longer matches,
    so the list stays exactly what the binary contains.

opentofu-version <OpenTofu version being built> <allowlist> [<allowlist> ...]
    Each allowlist must have the line "# Reviewed for OpenTofu v<version>" with the version being built. The
    reasons hold for one OpenTofu version only, so a bump fails here until someone rechecks them.

Allowlist lines: the key (govulncheck: binary label, advisory ID and module; crypto-deps: package path),
then a one-line reason. Blank lines and lines starting with # are ignored. A key listed twice fails.

Tests: test_check_allowlist.py, run by Dockerfile.fips before the checks.
"""
import json
import os
import re
import sys

REVIEWED_FOR = re.compile(r"^# Reviewed for OpenTofu v(\S+)$")


def read_allowlist(path, key_fields, check_key=None):
    """check_key(key) returns an error message for a key that can't be on this list, or None."""
    entries = {}
    first_line = {}
    with open(path) as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, key_fields)
            if len(parts) <= key_fields:
                sys.exit(f"FAIL: {path}:{n}: no reason given: {line}")
            key = tuple(parts[:key_fields])
            error = check_key(key) if check_key else None
            if error:
                sys.exit(f"FAIL: {path}:{n}: {error}: {line}")
            if key in entries:
                sys.exit(f"FAIL: {path}:{n}: duplicate of line {first_line[key]}: {line}")
            first_line[key] = n
            entries[key] = parts[key_fields]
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
        try:
            obj, pos = decoder.raw_decode(text, pos)
        except json.JSONDecodeError as e:
            sys.exit(f"FAIL: {path} is not complete govulncheck JSON output: {e}")
        yield obj


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def third_party_module(key):
    module = key[2]
    if "." not in module.split("/")[0]:
        return (f"{module} is not a third-party module path. Lines are <binary> <advisory ID> <module> <reason>, and "
                f"Go standard-library findings can't be allowed")
    return None


def check_govulncheck(allowlist_path, scans):
    entries = read_allowlist(allowlist_path, 3, third_party_module)
    labels = [label for label, _ in scans]
    repeated = sorted({label for label in labels if labels.count(label) > 1})
    if repeated:
        sys.exit(f"FAIL: binary label given more than once: {', '.join(repeated)}; each binary needs its own label")
    failed = False
    for label, osv, module in sorted(entries):
        if label not in labels:
            print(f"FAIL: allowlist entry {label} {osv} {module}: {label} matches no binary ({', '.join(labels)})")
            failed = True
    for label, json_path in scans:
        allowlist = {(osv, module): reason for (entry_label, osv, module), reason in entries.items()
                     if entry_label == label}
        if check_scan(label, allowlist, json_path):
            failed = True
    return failed


def check_scan(label, allowlist, json_path):
    messages = list(read_json_stream(json_path))
    configs = [m["config"] for m in messages if "config" in m]
    if not configs:
        sys.exit(f"FAIL: {json_path} is not govulncheck JSON output")
    db_date = configs[0].get("db_last_modified", "unknown")[:10]
    binary_modules = {m["path"]: m.get("version", "?") for msg in messages if "SBOM" in msg
                      for m in msg["SBOM"].get("modules", []) if m.get("path")}
    summaries, listed = {}, {}
    for m in messages:
        if "osv" in m:
            osv = m["osv"]
            summaries[osv["id"]] = osv.get("summary", "")
            listed[osv["id"]] = {a.get("package", {}).get("name") for a in osv.get("affected", [])}
    # binary mode reports the same advisory at module, package and symbol level; keep one row per advisory and module.
    # One advisory can cover both a third-party module and the standard library (GO-2026-6603: golang.org/x/net and
    # net/http), and an allowlisted third-party row must not hide the standard-library one
    findings = {}
    moved = set()
    for m in messages:
        if "finding" in m:
            finding = m["finding"]
            osv = finding["osv"]
            frame = finding["trace"][0]
            module = frame.get("module", "?")
            owner = moved_to(module, frame.get("package", ""), listed.get(osv, set()), binary_modules)
            if owner:
                # the fixed version of a moved finding is the given module's, so it shows as ? unless a finding filed
                # under the right module gives it
                moved.add((osv, module, owner))
                findings.setdefault((osv, owner), (binary_modules[owner], None))
            elif (osv, module) not in findings or findings[(osv, module)][1] is None:
                findings[(osv, module)] = (frame.get("version", "?"), finding.get("fixed_version") or "none")
    advisories = {osv for osv, _ in findings}

    failed = False
    print(f"== {label}: {plural(len(advisories), 'advisory', 'advisories')}, "
          f"{plural(len(findings), 'row', 'rows')} (one per advisory and module) (vulnerability database {db_date})")
    for (osv, module), (version, fixed) in sorted(findings.items()):
        if module in ("stdlib", "toolchain"):
            status, failed = "FAIL (Go standard library)", True
        elif (osv, module) in allowlist:
            status = "allowed: " + allowlist[(osv, module)]
        else:
            status, failed = "FAIL (not on the allowlist)", True
        print(f"{osv}  {module}@{version}  fixed in {fixed or '?'}  {summaries.get(osv, '')}")
        print(f"    {status}")
    for osv, module, owner in sorted(moved):
        print(f"NOTE: govulncheck filed {osv} findings in {owner} under its parent module {module}; checked under "
              f"{owner}")
    for osv, module in sorted(set(allowlist) - set(findings)):
        print(f"FAIL: allowlist entry {label} {osv} {module} no longer matches a finding; remove it")
        failed = True
    return failed


def moved_to(module, package, listed_modules, binary_modules):
    """The module that holds package in the binary, when govulncheck filed the finding under a parent of that module
    and the advisory lists that module, or None. Never a standard-library finding: stdlib is no module's parent."""
    holders = [m for m in binary_modules if package == m or package.startswith(m + "/")]
    owner = max(holders, key=len) if holders else None
    if owner and owner.startswith(module + "/") and owner in listed_modules:
        return owner
    return None


def check_crypto_deps(allowlist_path, deps_path):
    allowlist = {k[0]: v for k, v in read_allowlist(allowlist_path, 1).items()}
    with open(deps_path) as f:
        deps = {line.strip() for line in f if line.strip()}
    new = sorted(deps - set(allowlist))
    stale = sorted(set(allowlist) - deps)
    print(f"== OpenTofu crypto outside the Go standard library: {len(deps)} packages, {len(allowlist)} on the allowlist")
    for package in new:
        print(f"FAIL: {package} is not on the allowlist")
    for package in stale:
        print(f"FAIL: allowlist entry {package} is no longer a dependency; remove it")
    return bool(new or stale)


def check_opentofu_version(version, allowlist_paths):
    failed = False
    for path in allowlist_paths:
        with open(path) as f:
            reviewed = [m.group(1) for m in map(REVIEWED_FOR.match, f.read().splitlines()) if m]
        if len(reviewed) != 1:
            print(f'FAIL: {path} needs exactly one line "# Reviewed for OpenTofu v<version>", found {len(reviewed)}')
            failed = True
        elif reviewed[0] != version:
            print(f"FAIL: {path} was reviewed for OpenTofu v{reviewed[0]}, but the build is for v{version}. Rerun "
                  f"govulncheck in source mode on the new tag, recheck every reason in the list, recheck the crypto "
                  f"modules named in Dockerfile.fips's crypto step, then update the Reviewed line")
            failed = True
    if not failed:
        print(f"== Reviewed for OpenTofu v{version}: {', '.join(os.path.basename(p) for p in allowlist_paths)}")
    return failed


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "govulncheck":
        scans = [tuple(arg.split("=", 1)) for arg in sys.argv[3:]]
        if all(len(scan) == 2 and all(scan) for scan in scans):
            sys.exit(1 if check_govulncheck(sys.argv[2], scans) else 0)
    if len(sys.argv) == 4 and sys.argv[1] == "crypto-deps":
        sys.exit(1 if check_crypto_deps(*sys.argv[2:]) else 0)
    if len(sys.argv) >= 4 and sys.argv[1] == "opentofu-version":
        sys.exit(1 if check_opentofu_version(sys.argv[2], sys.argv[3:]) else 0)
    sys.exit(__doc__)

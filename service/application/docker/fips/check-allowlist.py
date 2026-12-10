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

fips-modules <record> <package list> <base image root> <go build info>
    The image must have exactly the FIPS modules in the record (fips-modules.toml): each OS module's packages at the
    recorded version, and the module version its library reports; no package that holds one of Red Hat's FIPS
    modules missing from the record; each Go binary built with the recorded Go module for the recorded architecture,
    and no Go binary missing from the record. Package list: one
    "<name> <version>-<release>.<arch>" line per package. Base image root: a folder holding the OS modules' libraries
    at their paths in the image. Go build info: go version -m output for the Go binaries. A module version that
    differs from the version on its certificate is printed as a NOTE; it doesn't fail.

jar-native <allowlist> <jar> <report>
    Every native library in the jar and the archives nested in it must be on the allowlist, and every allowlist
    entry must match one. A nested archive is a zip of any name (.jar, .zip, .war); other archive formats aren't
    opened. A native library is an entry named .so, .so.<n>, .dylib, .jnilib, .dll or .a, or an ELF file of any
    name. Its key is the file name without the lib prefix, version and extension, so the builds of one library
    for every OS and CPU, and its version bumps, share one entry. The report lists every native entry.

Allowlist lines: the key (govulncheck: binary label, advisory ID and module; crypto-deps: package path; jar-native:
library), then a one-line reason. Blank lines and lines starting with # are ignored. A key listed twice fails.

Tests: test_check_allowlist.py, run by Dockerfile.fips before the checks.
"""
import io
import json
import os
import re
import sys
import tomllib
import zipfile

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


# OS module: its library reports its version as <x.y.z>-<16 hex digits>, the form CMVP certificates and Red Hat's FIPS
# status page give. Go module: the binaries' GOFIPS140 build setting names the module version, v1.0.0-c2097c7c for
# v1.0.0
COMMON_KEYS = {"name": str, "cmvp": int, "certified_version": str, "version": str, "used_by": str}
OS_MODULE_KEYS = {**COMMON_KEYS, "library": str, "packages": dict}
GO_MODULE_KEYS = {**COMMON_KEYS, "gofips140": str, "binaries": list, "arch": str}
MODULE_VERSION = re.compile(rb"\b[0-9]+\.[0-9]+\.[0-9]+-[0-9a-f]{16}\b")
# The packages that hold Red Hat's RHEL 9 FIPS modules in a container image, as on
# https://access.redhat.com/compliance/fips (the kernel's module is the host's). Each one in the image must be in the
# record, so a base image that adds one can't skip the check.
RED_HAT_MODULE_PACKAGES = {"nss-softokn", "nss-softokn-freebl", "openssl-fips-provider", "openssl-fips-provider-so",
                           "gnutls", "nettle", "libgcrypt"}
GO_BUILD_INFO_HEADER = re.compile(r"^(\S+): go\S*( .*)?$")


def read_module_record(path):
    with open(path, "rb") as f:
        try:
            modules = tomllib.load(f).get("module")
        except tomllib.TOMLDecodeError as e:
            sys.exit(f"FAIL: {path} is not valid TOML: {e}")
    if not modules or not isinstance(modules, list):
        sys.exit(f"FAIL: {path} has no [[module]] entries")
    for n, module in enumerate(modules, 1):
        keys = OS_MODULE_KEYS if "library" in module else GO_MODULE_KEYS
        wrong = sorted(k for k in set(keys) | set(module) if not isinstance(module.get(k), keys.get(k, type(None))))
        if wrong:
            sys.exit(f"FAIL: {path}: module {n} ({module.get('name', 'no name')}): missing, unknown or wrong type: "
                     f"{', '.join(wrong)}. An OS module has {', '.join(OS_MODULE_KEYS)}; the Go module has "
                     f"{', '.join(GO_MODULE_KEYS)}")
        if keys is GO_MODULE_KEYS and module["gofips140"].split("-")[0] != module["version"]:
            sys.exit(f"FAIL: {path}: module {n} ({module['name']}): gofips140 {module['gofips140']} is not a build of "
                     f"version {module['version']}")
    return modules


def read_go_build_info(path):
    """go version -m output: binary label (the file name without _v<version>) to its build settings."""
    binaries = {}
    settings = None
    with open(path) as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line:
                continue
            # every unindented line starts a binary, so one binary's settings can't be read as another's
            header = GO_BUILD_INFO_HEADER.match(line)
            if not line[0].isspace() and not header:
                sys.exit(f"FAIL: {path}:{n}: not a go version -m binary line: {line}")
            if header:
                label = os.path.basename(header.group(1)).split("_v")[0]
                if label in binaries:
                    sys.exit(f"FAIL: {path}: two Go binaries named {label}")
                settings = binaries[label] = {}
                continue
            fields = line.strip().split("\t")
            if settings is not None and len(fields) == 2 and fields[0] == "build" and "=" in fields[1]:
                key, value = fields[1].split("=", 1)
                settings[key] = value
    if not binaries:
        sys.exit(f"FAIL: {path} is not go version -m output")
    return binaries


def check_fips_modules(record_path, packages_path, root, build_info_path):
    modules = read_module_record(record_path)
    installed = {}
    with open(packages_path) as f:
        for line in f:
            fields = line.split()
            if len(fields) == 2:
                installed.setdefault(fields[0], []).append(fields[1])
    if not installed:
        sys.exit(f"FAIL: {packages_path} lists no packages")
    go_binaries = read_go_build_info(build_info_path)

    failures, notes, recorded_binaries, recorded_packages = [], [], set(), set()
    for module in modules:
        name, version = module["name"], module["version"]
        where = f"{name} (CMVP #{module['cmvp']})"
        if "library" in module:
            for package, expected in sorted(module["packages"].items()):
                recorded_packages.add(package)
                found = installed.get(package)
                if not found:
                    failures.append(f"{where}: package {package} is not in the image")
                elif found != [expected]:
                    failures.append(f"{where}: the image has {package} {', '.join(found)}, the record says {expected}")
            try:
                with open(os.path.join(root, module["library"].lstrip("/")), "rb") as f:
                    reported = sorted({v.decode() for v in MODULE_VERSION.findall(f.read())})
            except OSError:
                failures.append(f"{where}: {module['library']} is not in the image")
            else:
                if reported != [version]:
                    failures.append(f"{where}: {module['library']} reports module version "
                                    f"{', '.join(reported) or '(none found)'}, the record says {version}")
        else:
            for binary in module["binaries"]:
                recorded_binaries.add(binary)
                settings = go_binaries.get(binary)
                if settings is None:
                    failures.append(f"{where}: Go binary {binary} is not in the image")
                    continue
                for key, expected in (("GOFIPS140", module["gofips140"]), ("GOARCH", module["arch"])):
                    if settings.get(key) != expected:
                        failures.append(f"{where}: {binary} is built with {key}={settings.get(key, '(not set)')}, "
                                        f"the record says {expected}")
        if version != module["certified_version"]:
            notes.append(f"{name}: the image has module version {version}; CMVP #{module['cmvp']} lists "
                         f"{module['certified_version']}")
    for package in sorted((RED_HAT_MODULE_PACKAGES & set(installed)) - recorded_packages):
        failures.append(f"package {package} holds a Red Hat FIPS module and is not in the record; add it to its "
                        f"module's packages")
    for binary in sorted(set(go_binaries) - recorded_binaries):
        failures.append(f"Go binary {binary} is not in the record; add it to its Go module's binaries")

    record = os.path.basename(record_path)
    print(f"== FIPS modules: {plural(len(modules), 'module', 'modules')} in {record}, "
          f"{'the image differs, see below' if failures else 'all match the image'}")
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        print(f"FAIL: check each change against the module's CMVP certificate, then update {record}")
    for note in notes:
        print(f"NOTE: {note}")
    return bool(failures)


NATIVE_NAME = re.compile(r"\.(so(\.[0-9]+)*|dylib|jnilib|dll|a)$")
ELF_MAGIC = b"\x7fELF"
ZIP_MAGIC = b"PK\x03\x04"


def native_entries(jar, path, counts):
    """Yields the path (outer jar first) of every native entry in jar and the archives nested in it."""
    for info in jar.infolist():
        if info.is_dir():
            continue
        where = path + [info.filename]
        with jar.open(info) as f:
            magic = f.read(4)
        # a nested archive by content, not name: a .zip or .war holds native libraries as well as a .jar does
        if magic == ZIP_MAGIC or info.filename.lower().endswith(".jar"):
            counts["archives"] += 1
            try:
                nested = zipfile.ZipFile(io.BytesIO(jar.read(info)))
            except zipfile.BadZipFile:
                sys.exit(f"FAIL: {' > '.join(where)} is not a jar or zip")
            with nested:
                yield from native_entries(nested, where, counts)
        elif NATIVE_NAME.search(info.filename) or magic == ELF_MAGIC:
            yield where


def library_name(entry):
    """libzstd-jni-1.5.6-4.so -> zstd-jni; libsnappyjava.jnilib and snappyjava.dll -> snappyjava."""
    name = NATIVE_NAME.sub("", entry.rsplit("/", 1)[-1]).removeprefix("lib")
    return re.sub(r"-[0-9]+(\.[0-9]+)*(-[0-9]+)?$", "", name)


def check_jar_native(allowlist_path, jar_path, report_path):
    allowlist = {k[0]: v for k, v in read_allowlist(allowlist_path, 1).items()}
    counts = {"archives": 0}
    found = {}
    try:
        jar = zipfile.ZipFile(jar_path)
    except (OSError, zipfile.BadZipFile) as e:
        sys.exit(f"FAIL: can't read {jar_path} as a jar: {e}")
    with jar:
        for where in native_entries(jar, [os.path.basename(jar_path)], counts):
            found.setdefault(library_name(where[-1]), []).append(" > ".join(where))
    with open(report_path, "w") as f:
        for library, entries in sorted(found.items()):
            f.write(f"{library}: {'allowed: ' + allowlist[library] if library in allowlist else 'NOT ALLOWED'}\n")
            f.writelines(f"    {entry}\n" for entry in sorted(entries))
    new = sorted(set(found) - set(allowlist))
    stale = sorted(set(allowlist) - set(found))
    archives = plural(counts["archives"], "archive", "archives")
    print(f"== Native libraries in {os.path.basename(jar_path)} and the {archives} in it: "
          f"{plural(len(found), 'library', 'libraries')} ({plural(sum(map(len, found.values())), 'entry', 'entries')}), "
          f"{len(allowlist)} on the allowlist")
    for library in new:
        more = len(found[library]) - 1
        print(f"FAIL: native library {library} is not on the allowlist: {found[library][0]}"
              f"{f' and {more} more' if more else ''}")
    for library in stale:
        print(f"FAIL: allowlist entry {library} matches no native library in the jar; remove it")
    return bool(new or stale)


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "govulncheck":
        scans = [tuple(arg.split("=", 1)) for arg in sys.argv[3:]]
        if all(len(scan) == 2 and all(scan) for scan in scans):
            sys.exit(1 if check_govulncheck(sys.argv[2], scans) else 0)
    if len(sys.argv) == 4 and sys.argv[1] == "crypto-deps":
        sys.exit(1 if check_crypto_deps(*sys.argv[2:]) else 0)
    if len(sys.argv) >= 4 and sys.argv[1] == "opentofu-version":
        sys.exit(1 if check_opentofu_version(sys.argv[2], sys.argv[3:]) else 0)
    if len(sys.argv) == 6 and sys.argv[1] == "fips-modules":
        sys.exit(1 if check_fips_modules(*sys.argv[2:]) else 0)
    if len(sys.argv) == 5 and sys.argv[1] == "jar-native":
        sys.exit(1 if check_jar_native(*sys.argv[2:]) else 0)
    sys.exit(__doc__)

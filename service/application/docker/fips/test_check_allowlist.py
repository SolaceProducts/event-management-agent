#!/usr/bin/env python3
"""Tests for check-allowlist.py. Run by Dockerfile.fips before the checks, or by hand:
python3 -m unittest discover -s service/application/docker/fips

Each test writes small inputs to a temp folder and runs the script as the Dockerfile does, so the exit code is what
is tested. The govulncheck inputs have the shape of real govulncheck v1.10.0 -format json output: a stream of JSON
objects, with each advisory reported again at module, package and symbol level.
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

CHECKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "check-allowlist.py")


def finding(osv, module, version, fixed, package=None, function=None):
    frame = {"version": version}
    if module:
        frame["module"] = module
    if package:
        frame["package"] = package
    if function:
        frame["function"] = function
    result = {"osv": osv, "trace": [frame]}
    if fixed is not None:
        result["fixed_version"] = fixed
    return {"finding": result}


def scan(*findings, affected=None, modules=None, sbom=True):
    """A govulncheck JSON stream: config, the binary's module list (unless sbom is False), one osv message per
    advisory, then the findings. affected maps an advisory ID to the modules it lists; by default it lists the modules
    of its findings. modules maps module path to version; by default the binary has the third-party modules of the
    findings. As in real output, the module list starts with the main module and ends with stdlib."""
    frames = [f["finding"]["trace"][0] for f in findings]
    if modules is None:
        modules = {fr["module"]: fr["version"] for fr in frames if fr.get("module") not in (None, "stdlib", "toolchain")}
    modules = {"github.com/opentofu/opentofu": "v1.13.10", **modules, "stdlib": "go1.27.4"}
    messages = [{"config": {"protocol_version": "v1.0.0", "scanner_name": "govulncheck", "scan_mode": "binary",
                            "db_last_modified": "2026-11-24T15:56:00Z"}}]
    if sbom:
        messages.append({"SBOM": {"go_version": "go1.27.4",
                                  "modules": [{"path": m, "version": v} for m, v in modules.items()],
                                  "roots": ["github.com/opentofu/opentofu"]}})
    for osv in sorted({f["finding"]["osv"] for f in findings}):
        listed = (affected or {}).get(osv) or sorted({f["finding"]["trace"][0].get("module") for f in findings
                                                      if f["finding"]["osv"] == osv} - {None})
        messages.append({"osv": {"id": osv, "summary": "summary of " + osv,
                                 "affected": [{"package": {"name": m, "ecosystem": "Go"}} for m in listed]}})
    messages.extend(findings)
    return "\n".join(json.dumps(m, indent=2) for m in messages) + "\n"


X_NET_HTML = [
    finding("GO-2026-6860", "golang.org/x/net", "v0.57.0", "v0.62.0"),
    finding("GO-2026-6860", "golang.org/x/net", "v0.57.0", "v0.62.0", "golang.org/x/net/html"),
    finding("GO-2026-6860", "golang.org/x/net", "v0.57.0", "v0.62.0", "golang.org/x/net/html", "Parse"),
]
ZSTD = [finding("GO-2026-6865", "github.com/klauspost/compress", "v1.19.2", "v1.20.2")]
OTEL = "go.opentelemetry.io/otel"
OTEL_6974 = {"GO-2026-6974": [OTEL + "/sdk", OTEL + "/sdk/log", OTEL + "/trace"]}
# the otel modules in the tofu binary, as govulncheck's SBOM message lists them
OTEL_MODULES = {OTEL: "v1.45.0", OTEL + "/sdk": "v1.45.0", OTEL + "/sdk/log": "v0.21.0", OTEL + "/trace": "v1.45.0"}

VULN_ALLOWLIST = """\
# comment and blank lines are ignored

# Reviewed for OpenTofu v1.13.10
tofu GO-2026-6860 golang.org/x/net Not called: tofu doesn't import golang.org/x/net/html
"""

CRYPTO_DEPS = "golang.org/x/crypto/ssh\ngolang.org/x/crypto/bcrypt\n"
CRYPTO_ALLOWLIST = """\
# comment and blank lines are ignored

golang.org/x/crypto/ssh SSH provisioner connections; Event Portal's config has no provisioner
golang.org/x/crypto/bcrypt The bcrypt() function; Event Portal's config calls no functions
"""

NSS_MODULE = """\
[[module]]
name = "Red Hat Enterprise Linux 9 NSS Cryptographic Module"
cmvp = 5022
certified_version = "3.90.0-4408e3bb8a34af3a"
version = "3.124.0-2ae07630ada8a097"
used_by = "Java"
library = "/usr/lib64/libsoftokn3.so"
packages = { nss-softokn = "3.124.0-5.el9_6.x86_64", nss-softokn-freebl = "3.124.0-5.el9_6.x86_64" }
"""
GO_MODULE = """\
[[module]]
name = "Go Cryptographic Module"
cmvp = 5247
certified_version = "v1.0.0"
version = "v1.0.0"
used_by = "config push"
gofips140 = "v1.0.0-c2097c7c"
binaries = ["tofu", "terraform-provider-solacebroker"]
arch = "amd64"
"""
MODULE_RECORD = "# comment\n" + NSS_MODULE + "\n" + GO_MODULE
PACKAGES = """\
glibc 2.34-231.el9_9.x86_64
nss-softokn 3.124.0-5.el9_6.x86_64
nss-softokn-freebl 3.124.0-5.el9_6.x86_64
"""
# the module version string sits among other strings in the library, as in the real one
SOFTOKN = b"\x7fELF\x00NSS Internal Crypto Services\x00Red Hat Enterprise Linux 9 nss 3.124.0-2ae07630ada8a097\x00"


def go_build_info(fips=("v1.0.0-c2097c7c", "v1.0.0-c2097c7c"), arch="amd64", extra=""):
    """go version -m output for tofu and the provider, as Dockerfile.fips writes it."""
    return (f"/out/bin/terraform-provider-solacebroker_v1.4.1: go1.27.4\n"
            f"\tpath\tgithub.com/solaceproducts/terraform-provider-solacebroker\n"
            f"\tbuild\t-ldflags=\"-s -w\"\n\tbuild\tGOARCH={arch}\n\tbuild\tGOFIPS140={fips[0]}\n"
            f"/out/bin/tofu: go1.27.4\n\tpath\tgithub.com/opentofu/opentofu/cmd/tofu\n"
            f"\tdep\tgolang.org/x/crypto\tv0.50.0\th1:abc=\n\tbuild\tGOARCH={arch}\n\tbuild\tGOFIPS140={fips[1]}\n"
            + extra)


JAR_ALLOWLIST = """\
# comment and blank lines are ignored

zstd-jni Zstandard compression for the Kafka client
netty_transport_native_epoll_x86_64 Netty's Linux socket transport
"""
APP_JAR = {
    "BOOT-INF/classes/App.class": b"\xca\xfe\xba\xbe",
    "BOOT-INF/lib/zstd-jni-1.5.6-4.jar": {"linux/amd64/libzstd-jni-1.5.6-4.so": b"\x7fELF",
                                          "darwin/aarch64/libzstd-jni-1.5.6-4.dylib": b"\xcf\xfa\xed\xfe"},
    # a plugin jar holds its dependencies' files directly, and a jar of its own
    "BOOT-INF/lib/kafka-plugin.jar": {"win/amd64/libzstd-jni-1.5.6-4.dll": b"MZ",
                                      "lib/netty-epoll.jar": {
                                          "META-INF/native/libnetty_transport_native_epoll_x86_64.so": b"\x7fELF"}},
}


def jar_bytes(entries):
    """A jar (zip) of entries: name to bytes, or to a dict for a nested jar."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as jar:
        for name, content in entries.items():
            jar.writestr(name, jar_bytes(content) if isinstance(content, dict) else content)
    return buffer.getvalue()


class CheckAllowlistTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def run_checker(self, *args):
        result = subprocess.run([sys.executable, CHECKER, *args], capture_output=True, text=True)
        return result.returncode, result.stdout + result.stderr

    def crypto(self, allowlist, deps):
        return self.run_checker("crypto-deps", self.write("allowlist", allowlist), self.write("deps", deps))

    def vuln(self, allowlist, json_text, label="tofu"):
        return self.vulns(allowlist, {label: json_text})

    def vulns(self, allowlist, scans):
        """One checker call for several binaries, as Dockerfile.fips does: scans maps binary label to JSON text."""
        args = [f"{label}={self.write(label + '.json', text)}" for label, text in scans.items()]
        return self.run_checker("govulncheck", self.write("allowlist", allowlist), *args)

    # crypto-deps

    def test_crypto_exact_match_passes(self):
        rc, out = self.crypto(CRYPTO_ALLOWLIST, CRYPTO_DEPS)
        self.assertEqual(rc, 0, out)

    def test_crypto_new_package_fails(self):
        rc, out = self.crypto(CRYPTO_ALLOWLIST, CRYPTO_DEPS + "golang.org/x/crypto/nacl/box\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("golang.org/x/crypto/nacl/box is not on the allowlist", out)

    def test_crypto_package_gone_fails(self):
        rc, out = self.crypto(CRYPTO_ALLOWLIST, "golang.org/x/crypto/ssh\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("golang.org/x/crypto/bcrypt is no longer a dependency", out)

    def test_crypto_empty_package_list_fails(self):
        # an empty go list output must not pass: every entry is then stale
        rc, out = self.crypto(CRYPTO_ALLOWLIST, "")
        self.assertEqual(rc, 1, out)

    def test_crypto_duplicate_entry_fails(self):
        rc, out = self.crypto(CRYPTO_ALLOWLIST + "golang.org/x/crypto/ssh listed twice\n", CRYPTO_DEPS)
        self.assertEqual(rc, 1, out)
        self.assertIn("duplicate of line 3", out)

    def test_crypto_entry_without_reason_fails(self):
        rc, out = self.crypto(CRYPTO_ALLOWLIST + "golang.org/x/crypto/nacl/box\n", CRYPTO_DEPS + "golang.org/x/crypto/nacl/box\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("no reason given", out)

    # govulncheck

    def test_vuln_listed_finding_passes(self):
        rc, out = self.vuln(VULN_ALLOWLIST, scan(*X_NET_HTML))
        self.assertEqual(rc, 0, out)
        self.assertIn("1 advisory, 1 row (", out)  # module, package and symbol level count once
        self.assertIn("(vulnerability database 2026-11-24)", out)
        self.assertIn("allowed: Not called", out)

    def test_vuln_unlisted_finding_fails(self):
        rc, out = self.vuln(VULN_ALLOWLIST, scan(*X_NET_HTML, *ZSTD))
        self.assertEqual(rc, 1, out)
        self.assertIn("GO-2026-6865", out)
        self.assertIn("FAIL (not on the allowlist)", out)

    def test_vuln_listed_for_other_binary_fails(self):
        rc, out = self.vulns(VULN_ALLOWLIST, {"tofu": scan(), "terraform-provider-solacebroker": scan(*X_NET_HTML)})
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL (not on the allowlist)", out)
        self.assertIn("FAIL: allowlist entry tofu GO-2026-6860 golang.org/x/net no longer matches", out)

    def test_vuln_two_binaries_pass(self):
        rc, out = self.vulns(VULN_ALLOWLIST, {"tofu": scan(*X_NET_HTML), "terraform-provider-solacebroker": scan()})
        self.assertEqual(rc, 0, out)
        self.assertIn("== tofu: 1 advisory", out)
        self.assertIn("== terraform-provider-solacebroker: 0 advisories", out)

    def test_vuln_label_matching_no_binary_fails(self):
        # a typo in the label must not leave the entry unchecked
        allowlist = VULN_ALLOWLIST + "opentofu GO-2026-6865 github.com/klauspost/compress label typo\n"
        rc, out = self.vulns(allowlist, {"tofu": scan(*X_NET_HTML), "terraform-provider-solacebroker": scan()})
        self.assertEqual(rc, 1, out)
        self.assertIn("opentofu matches no binary (tofu, terraform-provider-solacebroker)", out)

    def test_vuln_duplicate_entry_fails(self):
        rc, out = self.vuln(VULN_ALLOWLIST + "tofu GO-2026-6860 golang.org/x/net listed twice\n", scan(*X_NET_HTML))
        self.assertEqual(rc, 1, out)
        self.assertIn("duplicate of line 4", out)

    def test_vuln_standard_library_finding_fails(self):
        for module in ("stdlib", "toolchain"):
            with self.subTest(module=module):
                rc, out = self.vuln(VULN_ALLOWLIST, scan(finding("GO-2026-9999", module, "v1.27.4", "v1.27.5")))
                self.assertEqual(rc, 1, out)
                self.assertIn("FAIL (Go standard library)", out)

    def test_vuln_entry_without_a_module_path_fails(self):
        # stdlib and toolchain can't be allowed, ? would match a finding without a module, and Not is a line in the
        # old format without the module column
        for line in ("tofu GO-2026-9999 stdlib listed on purpose", "tofu GO-2026-9999 toolchain listed on purpose",
                     "tofu GO-2026-9999 ? no module", "tofu GO-2026-6860 Not called: old format"):
            with self.subTest(line=line):
                module = line.split()[2]
                rc, out = self.vuln(VULN_ALLOWLIST + line + "\n", scan(*X_NET_HTML))
                self.assertEqual(rc, 1, out)
                self.assertIn(f"allowlist:5: {module} is not a third-party module path", out)
                self.assertIn(line, out)

    def test_vuln_finding_without_a_module_fails(self):
        rc, out = self.vuln(VULN_ALLOWLIST, scan(*X_NET_HTML, finding("GO-2026-9999", None, "v1", "")))
        self.assertEqual(rc, 1, out)
        self.assertIn("GO-2026-9999  ?@v1", out)
        self.assertIn("FAIL (not on the allowlist)", out)

    def test_vuln_finding_filed_under_a_parent_module_is_checked_under_its_own_module(self):
        # govulncheck v1.10.0 sometimes files GO-2026-6974's otel/trace and otel/sdk/log packages under the root otel
        # module, which the advisory doesn't list, without a fixed version (golang/go#83376)
        misfiled = [finding("GO-2026-6974", OTEL, "v1.45.0", None, OTEL + "/trace", "Start"),
                    finding("GO-2026-6974", OTEL, "v1.45.0", None, OTEL + "/sdk/log/internal/attrnorm", "Truncate")]
        right = [finding("GO-2026-6974", OTEL + "/sdk", "v1.45.0", "v1.47.0"),
                 finding("GO-2026-6974", OTEL + "/trace", "v1.45.0", "v1.47.0")]
        entries = "".join(f"tofu GO-2026-6974 {OTEL}/{m} tracing is off\n" for m in ("sdk", "sdk/log", "trace"))
        for order in (misfiled + right, right + misfiled):
            with self.subTest(first=order[0]["finding"]["trace"][0]["module"]):
                rc, out = self.vuln(VULN_ALLOWLIST + entries,
                                    scan(*X_NET_HTML, *order, affected=OTEL_6974, modules=OTEL_MODULES))
                self.assertEqual(rc, 0, out)
                self.assertIn("== tofu: 2 advisories, 4 rows (", out)
                self.assertNotIn(f"{OTEL}@", out)
                self.assertIn(f"GO-2026-6974  {OTEL}/trace@v1.45.0  fixed in v1.47.0", out)
                self.assertIn(f"GO-2026-6974  {OTEL}/sdk/log@v0.21.0  fixed in ?", out)
                self.assertIn(f"NOTE: govulncheck filed GO-2026-6974 findings in {OTEL}/trace under its parent module "
                              f"{OTEL}; checked under {OTEL}/trace", out)
        # the moved finding needs its own module's entry
        rc, out = self.vuln(VULN_ALLOWLIST + entries.replace("/sdk/log ", "/sdk/metric "),
                            scan(*X_NET_HTML, *misfiled, *right, affected=OTEL_6974, modules=OTEL_MODULES))
        self.assertEqual(rc, 1, out)
        self.assertIn(f"GO-2026-6974  {OTEL}/sdk/log@v0.21.0  fixed in ?  summary of GO-2026-6974\n"
                      "    FAIL (not on the allowlist)", out)

    def test_vuln_finding_filed_under_a_listed_parent_module_is_checked_under_its_own_module(self):
        # govulncheck also files otel/sdk/log packages under otel/sdk, which the advisory lists too: the otel/sdk entry
        # must not pass them
        misfiled = finding("GO-2026-6974", OTEL + "/sdk", "v1.45.0", "v1.47.0", OTEL + "/sdk/log/internal/attrnorm",
                           "Truncate")
        allowlist = VULN_ALLOWLIST + f"tofu GO-2026-6974 {OTEL}/sdk tracing is off\n"
        rc, out = self.vuln(allowlist, scan(*X_NET_HTML, misfiled, affected=OTEL_6974, modules=OTEL_MODULES))
        self.assertEqual(rc, 1, out)
        self.assertIn(f"GO-2026-6974  {OTEL}/sdk/log@v0.21.0  fixed in ?  summary of GO-2026-6974\n"
                      "    FAIL (not on the allowlist)", out)
        self.assertIn(f"NOTE: govulncheck filed GO-2026-6974 findings in {OTEL}/sdk/log under its parent module "
                      f"{OTEL}/sdk", out)

    def test_vuln_finding_is_moved_only_to_the_module_that_holds_it_in_the_binary(self):
        # the package path alone can't tell where one module ends and the next begins
        cases = {
            # a /v2 module is a separate module: its finding must not pass on the v1 entry
            "major version": (finding("GO-2026-9001", "example.com/foo/v2", "v2.1.0", "v2.2.0", "example.com/foo/v2/x"),
                              ["example.com/foo"], {"example.com/foo": "v1.4.0", "example.com/foo/v2": "v2.1.0"},
                              "example.com/foo"),
            # otel/sdk/log is its own module: when the advisory lists only otel/sdk, the otel/sdk entry must not pass it
            "nested module": (finding("GO-2026-9001", OTEL, "v1.45.0", None, OTEL + "/sdk/log/internal/attrnorm"),
                              [OTEL + "/sdk"], OTEL_MODULES, OTEL + "/sdk"),
            # a finding without a module, or under a module that doesn't hold its package, stays where it is
            "no module": (finding("GO-2026-9001", None, "v1.45.0", None, OTEL + "/trace"),
                          [OTEL + "/trace"], OTEL_MODULES, OTEL + "/trace"),
            "unrelated module": (finding("GO-2026-9001", "example.com/bar", "v1.0.0", None, OTEL + "/trace"),
                                 [OTEL + "/trace"], {**OTEL_MODULES, "example.com/bar": "v1.0.0"}, OTEL + "/trace"),
            # tofu replaces hashicorp/hcl/v2 with opentofu/hcl/v2: govulncheck files the finding and lists the module
            # under the replacement, but the package keeps the original path, which looks like it's in hashicorp/hcl
            "replaced module": (finding("GO-2026-9001", "github.com/opentofu/hcl/v2", "v2.20.2", None,
                                        "github.com/hashicorp/hcl/v2/hclsyntax"),
                                ["github.com/hashicorp/hcl", "github.com/opentofu/hcl/v2"],
                                {"github.com/hashicorp/hcl": "v1.0.1-vault-7", "github.com/opentofu/hcl/v2": "v2.20.2"},
                                "github.com/hashicorp/hcl"),
        }
        for name, (stray, listed, modules, entry) in cases.items():
            with self.subTest(name):
                allowlist = VULN_ALLOWLIST + f"tofu GO-2026-9001 {entry} listed for {entry}\n"
                rc, out = self.vuln(allowlist, scan(*X_NET_HTML, stray, affected={"GO-2026-9001": listed},
                                                    modules=modules))
                self.assertEqual(rc, 1, out)
                self.assertIn("FAIL (not on the allowlist)", out)
                self.assertNotIn("NOTE: govulncheck filed", out)
                self.assertIn(f"FAIL: allowlist entry tofu GO-2026-9001 {entry} no longer matches", out)

    def test_vuln_finding_is_not_moved_without_the_binary_module_list(self):
        # without govulncheck's SBOM message nothing shows which module holds a package, so a misfiled finding stays
        # under the module govulncheck gave and fails
        misfiled = finding("GO-2026-6974", OTEL, "v1.45.0", None, OTEL + "/trace", "Start")
        allowlist = VULN_ALLOWLIST + f"tofu GO-2026-6974 {OTEL}/trace tracing is off\n"
        rc, out = self.vuln(allowlist, scan(*X_NET_HTML, misfiled, affected=OTEL_6974, sbom=False))
        self.assertEqual(rc, 1, out)
        self.assertIn(f"GO-2026-6974  {OTEL}@v1.45.0  fixed in none  summary of GO-2026-6974\n"
                      "    FAIL (not on the allowlist)", out)
        self.assertNotIn("NOTE: govulncheck filed", out)
        self.assertIn(f"FAIL: allowlist entry tofu GO-2026-6974 {OTEL}/trace no longer matches", out)

    def test_vuln_standard_library_finding_is_never_moved(self):
        # standard-library findings always fail, even when the advisory doesn't list stdlib and the package path looks
        # like a listed module's
        stdlib = finding("GO-2026-6603", "stdlib", "v1.27.1", "v1.27.2", "golang.org/x/net/http2")
        allowlist = VULN_ALLOWLIST + "tofu GO-2026-6603 golang.org/x/net listed for golang.org/x/net\n"
        rc, out = self.vuln(allowlist, scan(*X_NET_HTML, stdlib, affected={"GO-2026-6603": ["golang.org/x/net"]},
                                            modules={"golang.org/x/net": "v0.57.0"}))
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL (Go standard library)", out)

    def test_vuln_finding_of_an_unlisted_module_stays(self):
        # otel/baggage is in the root otel module, and a module-level finding has no package to move by
        for package in (OTEL + "/baggage", None):
            with self.subTest(package=package):
                stray = finding("GO-2026-6974", OTEL, "v1.45.0", None, package, "Parse" if package else None)
                rc, out = self.vuln(VULN_ALLOWLIST, scan(*X_NET_HTML, stray, affected=OTEL_6974, modules=OTEL_MODULES))
                self.assertEqual(rc, 1, out)
                self.assertIn(f"GO-2026-6974  {OTEL}@v1.45.0  fixed in none", out)
                self.assertIn("FAIL (not on the allowlist)", out)
                self.assertNotIn("NOTE: govulncheck filed", out)

    def test_vuln_standard_library_finding_fails_when_advisory_also_listed_for_third_party(self):
        # GO-2026-6603 covers golang.org/x/net and net/http; the listed x/net row must not hide the stdlib row
        x_net = finding("GO-2026-6603", "golang.org/x/net", "v0.57.0", "v0.60.0", "golang.org/x/net/http2")
        stdlib = finding("GO-2026-6603", "stdlib", "v1.27.1", "v1.27.2", "net/http")
        allowlist = VULN_ALLOWLIST + "tofu GO-2026-6603 golang.org/x/net listed for golang.org/x/net\n"
        for order in ([x_net, stdlib], [stdlib, x_net]):
            with self.subTest(first=order[0]["finding"]["trace"][0]["module"]):
                rc, out = self.vuln(allowlist, scan(*X_NET_HTML, *order))
                self.assertEqual(rc, 1, out)
                self.assertIn("2 advisories", out)
                self.assertIn("allowed: listed for golang.org/x/net", out)
                self.assertIn("FAIL (Go standard library)", out)

    def test_vuln_entry_for_one_module_fails_another_module(self):
        # GO-2026-6974 covers three otel modules: an entry for one of them must not pass the others
        sdk = finding("GO-2026-6974", "go.opentelemetry.io/otel/sdk", "v1.45.0", "v1.47.0")
        trace = finding("GO-2026-6974", "go.opentelemetry.io/otel/trace", "v1.45.0", "v1.47.0")
        allowlist = VULN_ALLOWLIST + "tofu GO-2026-6974 go.opentelemetry.io/otel/sdk tracing is off\n"
        rc, out = self.vuln(allowlist, scan(*X_NET_HTML, sdk, trace))
        self.assertEqual(rc, 1, out)
        self.assertIn("== tofu: 2 advisories, 3 rows (one per advisory and module)", out)
        self.assertIn("GO-2026-6974  go.opentelemetry.io/otel/sdk@v1.45.0  fixed in v1.47.0  summary of GO-2026-6974\n"
                      "    allowed: tracing is off", out)
        self.assertIn("GO-2026-6974  go.opentelemetry.io/otel/trace@v1.45.0  fixed in v1.47.0  summary of GO-2026-6974\n"
                      "    FAIL (not on the allowlist)", out)

    def test_vuln_entry_for_a_module_no_longer_hit_fails(self):
        allowlist = VULN_ALLOWLIST + "tofu GO-2026-6860 golang.org/x/text the advisory moved to another module\n"
        rc, out = self.vuln(allowlist, scan(*X_NET_HTML))
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL: allowlist entry tofu GO-2026-6860 golang.org/x/text no longer matches", out)

    def test_vuln_same_label_twice_fails(self):
        # two binaries reducing to the same label would check one scan twice and the other never
        args = [f"tofu={self.write('a.json', scan(*X_NET_HTML))}", f"tofu={self.write('b.json', scan(*ZSTD))}"]
        rc, out = self.run_checker("govulncheck", self.write("allowlist", VULN_ALLOWLIST), *args)
        self.assertEqual(rc, 1, out)
        self.assertIn("binary label given more than once: tofu", out)

    def test_vuln_stale_entry_fails(self):
        rc, out = self.vuln(VULN_ALLOWLIST + "tofu GO-2099-0001 golang.org/x/net an advisory that no longer shows up\n",
                            scan(*X_NET_HTML))
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL: allowlist entry tofu GO-2099-0001 golang.org/x/net no longer matches", out)

    def test_vuln_clean_binary_passes(self):
        rc, out = self.vuln("", scan(), label="terraform-provider-solacebroker")
        self.assertEqual(rc, 0, out)
        self.assertIn("0 advisories", out)

    def test_vuln_not_govulncheck_output_fails(self):
        rc, out = self.vuln(VULN_ALLOWLIST, '{"something": "else"}\n')
        self.assertEqual(rc, 1, out)
        self.assertIn("is not govulncheck JSON output", out)

    def test_vuln_empty_output_fails(self):
        rc, out = self.vuln(VULN_ALLOWLIST, "")
        self.assertEqual(rc, 1, out)

    def test_vuln_truncated_output_fails(self):
        # a stream cut mid-object, as from a scan that was killed; the findings before the cut would otherwise pass
        text = scan(*X_NET_HTML)
        rc, out = self.vuln(VULN_ALLOWLIST, text[:text.rindex('"function"')])
        self.assertEqual(rc, 1, out)
        self.assertIn("is not complete govulncheck JSON output", out)

    def test_vuln_entry_without_reason_fails(self):
        rc, out = self.vuln(VULN_ALLOWLIST + "tofu GO-2026-6865 github.com/klauspost/compress\n", scan(*X_NET_HTML, *ZSTD))
        self.assertEqual(rc, 1, out)
        self.assertIn("no reason given", out)

    # opentofu-version

    def opentofu_version(self, version, *allowlists):
        paths = [self.write(f"allowlist{i}", text) for i, text in enumerate(allowlists)]
        return self.run_checker("opentofu-version", version, *paths)

    def test_opentofu_version_matches_passes(self):
        rc, out = self.opentofu_version("1.13.10", VULN_ALLOWLIST, "# Reviewed for OpenTofu v1.13.10\n" + CRYPTO_ALLOWLIST)
        self.assertEqual(rc, 0, out)
        self.assertIn("== Reviewed for OpenTofu v1.13.10: allowlist0, allowlist1", out)

    def test_opentofu_version_bump_fails(self):
        rc, out = self.opentofu_version("1.14.0", VULN_ALLOWLIST)
        self.assertEqual(rc, 1, out)
        self.assertIn("was reviewed for OpenTofu v1.13.10, but the build is for v1.14.0", out)

    def test_opentofu_version_one_list_not_updated_fails(self):
        rc, out = self.opentofu_version("1.14.0", VULN_ALLOWLIST.replace("v1.13.10", "v1.14.0"),
                                        "# Reviewed for OpenTofu v1.13.10\n" + CRYPTO_ALLOWLIST)
        self.assertEqual(rc, 1, out)
        self.assertIn("allowlist1 was reviewed for OpenTofu v1.13.10", out)
        self.assertNotIn("allowlist0 was reviewed", out)

    def test_opentofu_version_line_missing_or_repeated_fails(self):
        for text in (CRYPTO_ALLOWLIST, "# Reviewed for OpenTofu v1.13.10\n" + VULN_ALLOWLIST,
                     VULN_ALLOWLIST.replace("# Reviewed for OpenTofu v1.13.10", "# OpenTofu v1.13.10")):
            with self.subTest(text=text.splitlines()[:3]):
                rc, out = self.opentofu_version("1.13.10", text)
                self.assertEqual(rc, 1, out)
                self.assertIn('needs exactly one line "# Reviewed for OpenTofu v<version>"', out)

    # fips-modules

    def fips_modules(self, record=MODULE_RECORD, packages=PACKAGES, softokn=SOFTOKN, build_info=None):
        root = tempfile.mkdtemp(dir=self.tmp.name)
        if softokn is not None:
            os.makedirs(os.path.join(root, "usr/lib64"))
            with open(os.path.join(root, "usr/lib64/libsoftokn3.so"), "wb") as f:
                f.write(softokn)
        return self.run_checker("fips-modules", self.write("record.toml", record), self.write("packages", packages),
                                root, self.write("buildinfo", go_build_info() if build_info is None else build_info))

    def test_modules_match_passes(self):
        rc, out = self.fips_modules()
        self.assertEqual(rc, 0, out)
        self.assertIn("== FIPS modules: 2 modules in record.toml, all match the image", out)

    def test_modules_version_not_on_certificate_is_a_note(self):
        rc, out = self.fips_modules()
        self.assertEqual(rc, 0, out)
        self.assertIn("NOTE: Red Hat Enterprise Linux 9 NSS Cryptographic Module: the image has module version "
                      "3.124.0-2ae07630ada8a097; CMVP #5022 lists 3.90.0-4408e3bb8a34af3a", out)
        self.assertNotIn("NOTE: Go", out)

    def test_modules_package_bump_fails(self):
        rc, out = self.fips_modules(packages=PACKAGES.replace("freebl 3.124.0-5", "freebl 3.124.0-6"))
        self.assertEqual(rc, 1, out)
        self.assertIn("the image has nss-softokn-freebl 3.124.0-6.el9_6.x86_64, the record says 3.124.0-5.el9_6.x86_64",
                      out)
        self.assertIn("FAIL: check each change against the module's CMVP certificate, then update record.toml", out)

    def test_modules_package_missing_fails(self):
        rc, out = self.fips_modules(packages=PACKAGES.replace("nss-softokn-freebl", "other"))
        self.assertEqual(rc, 1, out)
        self.assertIn("package nss-softokn-freebl is not in the image", out)

    def test_modules_unrecorded_red_hat_module_package_fails(self):
        extra = "libgcrypt 1.10.0-13.el9_8.x86_64\ngnutls-utils 3.8.10-9.el9_8.x86_64\n"
        rc, out = self.fips_modules(packages=PACKAGES + extra)
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL: package libgcrypt holds a Red Hat FIPS module and is not in the record", out)
        # only the packages that hold a module
        self.assertNotIn("gnutls-utils", out)

    def test_modules_package_installed_twice_fails(self):
        rc, out = self.fips_modules(packages=PACKAGES + "nss-softokn 3.125.0-1.el9_8.x86_64\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("the image has nss-softokn 3.124.0-5.el9_6.x86_64, 3.125.0-1.el9_8.x86_64", out)

    def test_modules_library_reports_other_version_fails(self):
        rc, out = self.fips_modules(softokn=SOFTOKN.replace(b"3.124.0-2ae07630ada8a097", b"3.124.0-0123456789abcdef"))
        self.assertEqual(rc, 1, out)
        self.assertIn("/usr/lib64/libsoftokn3.so reports module version 3.124.0-0123456789abcdef, the record says "
                      "3.124.0-2ae07630ada8a097", out)

    def test_modules_library_without_version_or_missing_fails(self):
        for softokn, message in ((b"\x7fELF", "reports module version (none found)"),
                                 (None, "/usr/lib64/libsoftokn3.so is not in the image")):
            with self.subTest(message=message):
                rc, out = self.fips_modules(softokn=softokn)
                self.assertEqual(rc, 1, out)
                self.assertIn(message, out)

    def test_modules_go_binary_with_other_module_or_arch_fails(self):
        for build_info, message in (
                (go_build_info(fips=("v1.0.0-c2097c7c", "v1.26.0")), "tofu is built with GOFIPS140=v1.26.0"),
                (go_build_info(fips=("", "v1.0.0-c2097c7c")).replace("\tbuild\tGOFIPS140=\n", ""),
                 "terraform-provider-solacebroker is built with GOFIPS140=(not set)"),
                (go_build_info(arch="arm64"), "tofu is built with GOARCH=arm64, the record says amd64")):
            with self.subTest(message=message):
                rc, out = self.fips_modules(build_info=build_info)
                self.assertEqual(rc, 1, out)
                self.assertIn(message, out)

    def test_modules_go_binary_not_in_record_fails(self):
        for header in ("/out/bin/other: go1.27.4", "/out/bin/other: go1.27.4 X:jsonv2"):
            with self.subTest(header=header):
                rc, out = self.fips_modules(build_info=go_build_info(extra=header + "\n\tbuild\tGOARCH=amd64\n"))
                self.assertEqual(rc, 1, out)
                self.assertIn("Go binary other is not in the record", out)
                # the other binary's settings are its own, not tofu's
                self.assertNotIn("tofu is built with", out)

    def test_modules_unknown_build_info_line_fails(self):
        rc, out = self.fips_modules(build_info=go_build_info(extra="/out/bin/other: not a Go binary\n"))
        self.assertEqual(rc, 1, out)
        self.assertIn("buildinfo:11: not a go version -m binary line: /out/bin/other: not a Go binary", out)

    def test_modules_recorded_go_binary_missing_fails(self):
        rc, out = self.fips_modules(record=MODULE_RECORD.replace('"tofu", ', '"tofu", "helper", '))
        self.assertEqual(rc, 1, out)
        self.assertIn("Go binary helper is not in the image", out)

    def test_modules_record_errors_fail(self):
        for record, message in (
                (NSS_MODULE.replace('used_by = "Java"\n', ""), "missing, unknown or wrong type: used_by"),
                (NSS_MODULE + 'arch = "amd64"\n', "missing, unknown or wrong type: arch"),
                (NSS_MODULE.replace("cmvp = 5022", 'cmvp = "5022"'), "missing, unknown or wrong type: cmvp"),
                (GO_MODULE.replace('gofips140 = "v1.0.0-', 'gofips140 = "v1.26.0-'), "is not a build of version v1.0.0"),
                ("# no modules\n", "has no [[module]] entries"),
                (NSS_MODULE.replace(" = 5022", " 5022"), "is not valid TOML")):
            with self.subTest(message=message):
                rc, out = self.fips_modules(record=record)
                self.assertEqual(rc, 1, out)
                self.assertIn(message, out)

    def test_modules_empty_inputs_fail(self):
        for kwargs, message in (({"packages": ""}, "lists no packages"),
                                ({"build_info": ""}, "is not go version -m output")):
            with self.subTest(message=message):
                rc, out = self.fips_modules(**kwargs)
                self.assertEqual(rc, 1, out)
                self.assertIn(message, out)

    # jar-native

    def jar_native(self, allowlist=JAR_ALLOWLIST, entries=None):
        jar = os.path.join(self.tmp.name, "app.jar")
        with open(jar, "wb") as f:
            f.write(jar_bytes(APP_JAR if entries is None else entries))
        self.report = os.path.join(self.tmp.name, "report.txt")
        return self.run_checker("jar-native", self.write("allowlist", allowlist), jar, self.report)

    def test_jar_allowed_libraries_pass(self):
        rc, out = self.jar_native()
        self.assertEqual(rc, 0, out)
        # every OS build of zstd-jni counts as one library; nested jars at every level are opened
        self.assertIn("== Native libraries in app.jar and the 3 archives in it: 2 libraries (4 entries), 2 on the "
                      "allowlist", out)
        with open(self.report) as f:
            report = f.read()
        self.assertIn("zstd-jni: allowed: Zstandard compression for the Kafka client\n", report)
        self.assertIn("    app.jar > BOOT-INF/lib/kafka-plugin.jar > lib/netty-epoll.jar > "
                      "META-INF/native/libnetty_transport_native_epoll_x86_64.so\n", report)

    def test_jar_library_version_bump_passes(self):
        bumped = {**APP_JAR, "BOOT-INF/lib/zstd-jni-1.5.7-1.jar": {"linux/amd64/libzstd-jni-1.5.7-1.so": b"\x7fELF"}}
        rc, out = self.jar_native(entries=bumped)
        self.assertEqual(rc, 0, out)

    def test_jar_new_library_fails(self):
        entries = {**APP_JAR, "BOOT-INF/lib/netty-tcnative.jar": {
            "META-INF/native/libnetty_tcnative_linux_x86_64.so": b"\x7fELF"}}
        rc, out = self.jar_native(entries=entries)
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL: native library netty_tcnative_linux_x86_64 is not on the allowlist: app.jar > "
                      "BOOT-INF/lib/netty-tcnative.jar > META-INF/native/libnetty_tcnative_linux_x86_64.so", out)

    def test_jar_elf_file_with_any_name_is_found(self):
        entries = {**APP_JAR, "BOOT-INF/lib/solclientj.jar": {"native/solclient.bin": b"\x7fELF\x02\x01"}}
        rc, out = self.jar_native(entries=entries)
        self.assertEqual(rc, 1, out)
        self.assertIn("native library solclient.bin is not on the allowlist", out)

    def test_jar_zip_of_any_name_is_opened(self):
        for name in ("BOOT-INF/lib/natives.zip", "BOOT-INF/lib/data.bin", "BOOT-INF/lib/NATIVE.JAR"):
            with self.subTest(name=name):
                entries = {**APP_JAR, name: {"linux/libcrypto.so.3": b"\x7fELF"}}
                rc, out = self.jar_native(entries=entries)
                self.assertEqual(rc, 1, out)
                self.assertIn(f"FAIL: native library crypto is not on the allowlist: app.jar > {name} > "
                              f"linux/libcrypto.so.3", out)

    def test_jar_stale_entry_fails(self):
        rc, out = self.jar_native(allowlist=JAR_ALLOWLIST + "snappyjava Snappy compression\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL: allowlist entry snappyjava matches no native library in the jar; remove it", out)

    def test_jar_entry_without_reason_fails(self):
        rc, out = self.jar_native(allowlist=JAR_ALLOWLIST + "snappyjava\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("no reason given", out)

    def test_jar_that_is_not_a_jar_fails(self):
        rc, out = self.jar_native(entries={"BOOT-INF/lib/broken.jar": b"not a zip"})
        self.assertEqual(rc, 1, out)
        self.assertIn("app.jar > BOOT-INF/lib/broken.jar is not a jar or zip", out)
        rc, out = self.run_checker("jar-native", self.write("allowlist", JAR_ALLOWLIST), self.write("app.jar", "text"),
                                   self.write("report.txt", ""))
        self.assertEqual(rc, 1, out)
        self.assertIn("can't read", out)

    # usage

    def test_wrong_arguments_fail(self):
        allowlist = self.write("allowlist", VULN_ALLOWLIST)
        for args in (["crypto-deps"], ["govulncheck", allowlist], ["govulncheck", allowlist, "tofu"],
                     ["govulncheck", allowlist, "=scan.json"], ["govulncheck", allowlist, "tofu="],
                     ["opentofu-version", "1.13.10"], ["fips-modules", "record", "packages", "root"],
                     ["jar-native", allowlist, "app.jar"]):
            with self.subTest(args=args[2:]):
                rc, out = self.run_checker(*args)
                self.assertNotEqual(rc, 0, out)
                self.assertIn("govulncheck <allowlist> <binary label>=", out)  # the usage text


if __name__ == "__main__":
    unittest.main()

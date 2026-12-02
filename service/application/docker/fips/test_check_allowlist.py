#!/usr/bin/env python3
"""Tests for check-allowlist.py. Run by Dockerfile.fips before the checks, or by hand:
python3 -m unittest discover -s service/application/docker/fips

Each test writes small inputs to a temp folder and runs the script as the Dockerfile does, so the exit code is what
is tested. The govulncheck inputs have the shape of real govulncheck v1.10.0 -format json output: a stream of JSON
objects, with each advisory reported again at module, package and symbol level.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

CHECKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "check-allowlist.py")


def finding(osv, module, version, fixed, package=None, function=None):
    frame = {"module": module, "version": version}
    if package:
        frame["package"] = package
    if function:
        frame["function"] = function
    return {"finding": {"osv": osv, "fixed_version": fixed, "trace": [frame]}}


def scan(*findings):
    """A govulncheck JSON stream: config first, one osv message per advisory, then the findings."""
    messages = [{"config": {"protocol_version": "v1.0.0", "scanner_name": "govulncheck", "scan_mode": "binary",
                            "db_last_modified": "2026-11-24T15:56:00Z"}}]
    for osv in sorted({f["finding"]["osv"] for f in findings}):
        messages.append({"osv": {"id": osv, "summary": "summary of " + osv}})
    messages.extend(findings)
    return "\n".join(json.dumps(m, indent=2) for m in messages) + "\n"


X_NET_HTML = [
    finding("GO-2026-6860", "golang.org/x/net", "v0.57.0", "v0.62.0"),
    finding("GO-2026-6860", "golang.org/x/net", "v0.57.0", "v0.62.0", "golang.org/x/net/html"),
    finding("GO-2026-6860", "golang.org/x/net", "v0.57.0", "v0.62.0", "golang.org/x/net/html", "Parse"),
]
ZSTD = [finding("GO-2026-6865", "github.com/klauspost/compress", "v1.19.2", "v1.20.2")]

VULN_ALLOWLIST = """\
# comment and blank lines are ignored

tofu GO-2026-6860 Not called: tofu doesn't import golang.org/x/net/html
"""

CRYPTO_DEPS = "golang.org/x/crypto/ssh\ngolang.org/x/crypto/bcrypt\n"
CRYPTO_ALLOWLIST = """\
# comment and blank lines are ignored

golang.org/x/crypto/ssh SSH provisioner connections; EMA's config has no provisioner
golang.org/x/crypto/bcrypt The bcrypt() function; EMA's config calls no functions
"""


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
        self.assertIn("1 advisories", out)  # module, package and symbol level count once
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
        self.assertIn("NOTE: allowlist entry tofu GO-2026-6860 no longer matches", out)

    def test_vuln_two_binaries_pass(self):
        rc, out = self.vulns(VULN_ALLOWLIST, {"tofu": scan(*X_NET_HTML), "terraform-provider-solacebroker": scan()})
        self.assertEqual(rc, 0, out)
        self.assertIn("== tofu: 1 advisories", out)
        self.assertIn("== terraform-provider-solacebroker: 0 advisories", out)

    def test_vuln_label_matching_no_binary_fails(self):
        # a typo in the label must not leave the entry unchecked
        allowlist = VULN_ALLOWLIST + "opentofu GO-2026-6865 label typo\n"
        rc, out = self.vulns(allowlist, {"tofu": scan(*X_NET_HTML), "terraform-provider-solacebroker": scan()})
        self.assertEqual(rc, 1, out)
        self.assertIn("opentofu matches no binary (tofu, terraform-provider-solacebroker)", out)

    def test_vuln_duplicate_entry_fails(self):
        rc, out = self.vuln(VULN_ALLOWLIST + "tofu GO-2026-6860 listed twice\n", scan(*X_NET_HTML))
        self.assertEqual(rc, 1, out)
        self.assertIn("duplicate of line 3", out)

    def test_vuln_standard_library_finding_fails_even_if_listed(self):
        for module in ("stdlib", "toolchain"):
            with self.subTest(module=module):
                allowlist = VULN_ALLOWLIST + "tofu GO-2026-9999 listed on purpose\n"
                rc, out = self.vuln(allowlist, scan(finding("GO-2026-9999", module, "v1.27.4", "v1.27.5")))
                self.assertEqual(rc, 1, out)
                self.assertIn("FAIL (Go standard library)", out)

    def test_vuln_standard_library_finding_fails_when_advisory_also_listed_for_third_party(self):
        # GO-2026-6603 covers golang.org/x/net and net/http; the listed x/net row must not hide the stdlib row
        x_net = finding("GO-2026-6603", "golang.org/x/net", "v0.57.0", "v0.60.0", "golang.org/x/net/http2")
        stdlib = finding("GO-2026-6603", "stdlib", "v1.27.1", "v1.27.2", "net/http")
        allowlist = VULN_ALLOWLIST + "tofu GO-2026-6603 listed for golang.org/x/net\n"
        for order in ([x_net, stdlib], [stdlib, x_net]):
            with self.subTest(first=order[0]["finding"]["trace"][0]["module"]):
                rc, out = self.vuln(allowlist, scan(*X_NET_HTML, *order))
                self.assertEqual(rc, 1, out)
                self.assertIn("2 advisories", out)
                self.assertIn("allowed: listed for golang.org/x/net", out)
                self.assertIn("FAIL (Go standard library)", out)

    def test_vuln_stale_entry_is_a_note_only(self):
        rc, out = self.vuln(VULN_ALLOWLIST + "tofu GO-2099-0001 an advisory that no longer shows up\n", scan(*X_NET_HTML))
        self.assertEqual(rc, 0, out)
        self.assertIn("NOTE: allowlist entry tofu GO-2099-0001 no longer matches", out)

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

    def test_vuln_entry_without_reason_fails(self):
        rc, out = self.vuln(VULN_ALLOWLIST + "tofu GO-2026-6865\n", scan(*X_NET_HTML, *ZSTD))
        self.assertEqual(rc, 1, out)
        self.assertIn("no reason given", out)

    # usage

    def test_wrong_arguments_fail(self):
        allowlist = self.write("allowlist", VULN_ALLOWLIST)
        for args in (["crypto-deps"], ["govulncheck", allowlist], ["govulncheck", allowlist, "tofu"],
                     ["govulncheck", allowlist, "=scan.json"], ["govulncheck", allowlist, "tofu="]):
            with self.subTest(args=args[2:]):
                rc, out = self.run_checker(*args)
                self.assertNotEqual(rc, 0, out)
                self.assertIn("govulncheck <allowlist> <binary label>=", out)  # the usage text


if __name__ == "__main__":
    unittest.main()

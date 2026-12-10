#!/usr/bin/env bash
# Prints the FIPS checks' part of a job summary, in Markdown. Used by build-fips-image.yaml and
# publish-fips-image.yaml, so both show the same lines.
# Usage:
#   ./fips-check-summary.sh build <build log> <build step outcome>
#   ./fips-check-summary.sh check-payload <output dir of check-payload.sh> <check-payload step outcome>
set -uo pipefail

case "${1:-}" in
  build)
    log="$2" outcome="$3"
    # the FIPS checks' own lines from the build log, without BuildKit's "#<step> <seconds> " prefix, plus the
    # names of failed checker tests and unittest's FAILED line. A failed test's other "test| " lines are the
    # checker's sample output, which has FAIL: lines of its own
    checks=$(sed -E 's/^#[0-9]+ [0-9.]+ //' "$log" 2>/dev/null |
      grep -E '^(== |GO-[0-9]+-[0-9]+ |    (allowed|FAIL)|NOTE: |FAIL: |test\| ((FAIL|ERROR): \S+ \(|FAILED \())' || true)
    case "$outcome" in
      success) echo "FIPS checks passed" ;;
      failure)
        if grep -q FAIL <<< "$checks"; then echo "A FIPS check failed, see below"
        else echo "The build failed, but not in a FIPS check: see the Build FIPS Image log"; fi ;;
      *) echo "Image not built: an earlier step failed" ;;
    esac
    echo '```'
    echo "${checks:-(no FIPS check output)}"
    echo '```'
    ;;
  check-payload)
    out="$2" outcome="$3"
    report="$out/report.txt"
    version=$(cat "$out/version.txt" 2>/dev/null)
    echo "### check-payload${version:+ $version}"
    case "$outcome" in
      success) echo "Passed" ;;
      failure)
        if [ -s "$report" ]; then echo "Failed, see below and the check-payload log"
        else echo "Did not finish, see the check-payload log"; fi ;;
      *) echo "Not run" ;;
    esac
    if [ -s "$report" ]; then
      echo '```'
      cat "$report"
      echo '```'
    fi
    ;;
  *)
    echo "usage: fips-check-summary.sh build <log> <outcome> | check-payload <dir> <outcome>" >&2
    exit 2 ;;
esac

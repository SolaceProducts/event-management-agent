#!/usr/bin/env bash
# Checks that a built FIPS image starts: Java, the bundled OpenTofu and the Solace provider. Also checks that its
# packages are the base image's and its FIPS module packages unchanged, which the build's FIPS module check relies on,
# and that Java gets the image's FIPS settings.
# Used by build-fips-image.yaml (every main build) and publish-fips-image.yaml (every release).
# Usage: ./check-fips-image.sh <image>
set -euo pipefail

IMAGE="${1:?usage: check-fips-image.sh <image>}"
DIR="$(dirname "$0")"

docker run --rm --entrypoint sh "$IMAGE" -c 'java -version && ls -l /opt/ema/terraform /opt/ema/fips'
# The FIPS module check in the build read the base image's packages and libraries. That holds only if the final stage
# adds, updates and removes no package and changes no file of a FIPS module's packages.
base_image=$(sed -n 's/^ARG BASE_IMAGE=//p' "$DIR/Dockerfile.fips")
qf='%{NAME} %{VERSION}-%{RELEASE}.%{ARCH}\n'
base_packages=$(docker run --rm --entrypoint rpm "$base_image" -qa --qf "$qf" | sort)
image_packages=$(docker run --rm --entrypoint rpm "$IMAGE" -qa --qf "$qf" | sort)
diff <(echo "$base_packages") <(echo "$image_packages") ||
  { echo "FAIL: the image's packages (>) differ from the base image's (<), which the FIPS module check read"; exit 1; }
packages=$(python3 -c 'import sys, tomllib
modules = tomllib.load(open(sys.argv[1], "rb"))["module"]
print(" ".join(sorted(p for m in modules for p in m.get("packages", {}))))' "$DIR/fips/fips-modules.toml")
# shellcheck disable=SC2086 # one argument per package
docker run --rm --user 0 --entrypoint rpm "$IMAGE" -V $packages ||
  { echo "FAIL: files of these FIPS module packages changed in the image (rpm -V above): $packages"; exit 1; }
echo "Packages same as the base image's; FIPS module packages unchanged: $packages"
# GODEBUG=fips140=only: any crypto outside the Go FIPS module fails. Start OpenTofu, then the provider
# (through .terraformrc dev_overrides) by reading its schema.
docker run --rm --entrypoint sh -e GODEBUG=fips140=only "$IMAGE" -c '
  set -e
  tofu version
  cd "$(mktemp -d)"
  printf "terraform {\n  required_providers {\n    solacebroker = { source = \"registry.terraform.io/solaceproducts/solacebroker\" }\n  }\n}\n" > main.tf
  tofu providers schema -json > /dev/null
  echo "provider started"'
# Java FIPS settings. Not in FIPS mode here, so this checks the settings Java reads on any node, not FIPS mode or strict
# mode (the build checks the strict-mode file). It runs the image's own start command; -version in JAVA_OPTS makes Java
# print its settings and stop before EMA starts.
out=$(docker run --rm -e JAVA_OPTS="-XshowSettings:all -XX:+PrintFlagsFinal -version" "$IMAGE" 2>&1) ||
  { printf '%s\n' "$out"; echo "FAIL: Java didn't start through the image's start command"; exit 1; }
failed=0
grep -qE '^ +jdk\.tls\.namedGroups = secp256r1,secp384r1$' <<< "$out" ||
  { echo "FAIL: jdk.tls.namedGroups is not secp256r1,secp384r1"; failed=1; }
grep -qE '^ +double MaxRAMPercentage += 70\.0+ ' <<< "$out" ||
  { echo "FAIL: MaxRAMPercentage is not 70"; failed=1; }
# the FIPS crypto policy disables ChaCha20, so Java offers no ChaCha20 suite if it reads the policy
grep -q 'TLS_AES_256_GCM_SHA384' <<< "$out" || { echo "FAIL: no TLS cipher suite list in Java's output"; failed=1; }
if grep -q 'CHACHA20' <<< "$out"; then echo "FAIL: Java offers ChaCha20, so the FIPS crypto policy is not in effect"; failed=1; fi
[ "$failed" = 0 ] || { printf '%s\n' "$out"; exit 1; }
echo "Java FIPS settings OK"

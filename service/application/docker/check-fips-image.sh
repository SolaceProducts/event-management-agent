#!/usr/bin/env bash
# Checks that a built FIPS image starts: Java, the bundled OpenTofu and the Solace provider. Also checks that its
# packages are the base image's and its FIPS module packages unchanged, which the build's FIPS module check relies on,
# and that Java gets the image's FIPS settings.
# Used by build-fips-image.yaml (PRs that change the image, every main build, daily). A release promotes the image a
# main build checked; it doesn't run this again.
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
# Java FIPS settings that Java reads on any node (the next check runs Java in FIPS mode). Through the image's own start
# command; -version in JAVA_OPTS makes Java print its settings and stop before EMA starts.
out=$(docker run --rm -e JAVA_OPTS="-XshowSettings:all -XX:+PrintFlagsFinal -version" "$IMAGE" 2>&1) ||
  { printf '%s\n' "$out"; echo "FAIL: Java didn't start through the image's start command"; exit 1; }
failed=0
grep -qE '^ +jdk\.tls\.namedGroups = secp256r1,secp384r1$' <<< "$out" ||
  { echo "FAIL: jdk.tls.namedGroups is not secp256r1,secp384r1"; failed=1; }
grep -qE '^ +double MaxRAMPercentage += 60\.0+ ' <<< "$out" ||
  { echo "FAIL: MaxRAMPercentage is not 60"; failed=1; }
# the FIPS crypto policy disables ChaCha20, so Java offers no ChaCha20 suite if it reads the policy
grep -q 'TLS_AES_256_GCM_SHA384' <<< "$out" || { echo "FAIL: no TLS cipher suite list in Java's output"; failed=1; }
if grep -q 'CHACHA20' <<< "$out"; then echo "FAIL: Java offers ChaCha20, so the FIPS crypto policy is not in effect"; failed=1; fi
[ "$failed" = 0 ] || { printf '%s\n' "$out"; exit 1; }
echo "Java FIPS settings OK"

# Java in FIPS mode. Red Hat OpenJDK switches to FIPS mode when /proc/sys/crypto/fips_enabled is 1, so a file holding 1
# mounted over it does that on a non-FIPS machine. Docker's runtime (runc) refuses mounts inside /proc; Podman with
# crun allows them. In strict mode Java must have the SunPKCS11-FIPS provider (a bad disabledMechanisms block drops it
# without an error) without MD5, DES or RC4; the permissive switch brings MD5 back.
# The mount needs a kernel that has /proc/sys/crypto. GitHub's hosted runners don't, and nothing else works there:
# without the file, Java ignores -D__redhat_fips__=true, and NSS refuses to start its FIPS module if Java's FIPS
# settings are loaded directly. So on such a machine this check is skipped with a NOTE; it runs on a Podman machine
# with that directory (Podman Desktop's VM has it) and a FIPS node runs it for real.
podman image exists "$IMAGE" || docker save "$IMAGE" | podman load -q
proc_crypto=$(podman run --rm --entrypoint sh "$IMAGE" -c '[ -e /proc/sys/crypto/fips_enabled ] && echo yes || echo no') ||
  true # the case below fails on anything but yes or no; podman's own errors go to the log
case "$proc_crypto" in
  no) echo "NOTE: Java in FIPS mode not checked: this machine's kernel has no /proc/sys/crypto/fips_enabled"; exit 0 ;;
  yes) ;;
  *) echo "FAIL: couldn't check for /proc/sys/crypto/fips_enabled in a container (got '$proc_crypto'; see above)"; exit 1 ;;
esac
fips_enabled=$(mktemp)
echo 1 > "$fips_enabled"
chmod 644 "$fips_enabled" # the image's user must read it, or Java sees no FIPS mode
pkcs11_fips() { # JAVA_OPTS -> the services of Java's SunPKCS11-FIPS provider in FIPS mode; Java's output if it fails
  local out
  out=$(podman run --rm -v "$fips_enabled:/proc/sys/crypto/fips_enabled:ro" \
    -e JAVA_OPTS="$1 -XshowSettings:security:providers -version" "$IMAGE" 2>&1) ||
    { printf '%s\n' "$out"; echo "FAIL: Java didn't start in FIPS mode"; return 1; }
  awk '/Provider name:/ { p = /SunPKCS11-FIPS$/ } p' <<< "$out"
}
strict=$(pkcs11_fips "") || { printf '%s\n' "$strict"; exit 1; }
[ -n "$strict" ] ||
  { echo "FAIL: Java in FIPS mode has no SunPKCS11-FIPS provider: check disabledMechanisms in SunPKCS11-FIPS.cfg"; exit 1; }
if grep -E 'MessageDigest\.MD5$|Cipher\.(DES|ARCFOUR)' <<< "$strict"; then
  echo "FAIL: in strict mode, SunPKCS11-FIPS offers the algorithms above"; exit 1
fi
permissive=$(pkcs11_fips "-Djava.security.properties=/usr/lib/jvm/java-25-openjdk/conf/security/redhat/permissive.properties") ||
  { printf '%s\n' "$permissive"; exit 1; }
grep -qE 'MessageDigest\.MD5$' <<< "$permissive" ||
  { printf '%s\n' "$permissive"; echo "FAIL: the permissive switch doesn't bring MD5 back to SunPKCS11-FIPS"; exit 1; }
echo "Java in FIPS mode OK: SunPKCS11-FIPS without MD5, DES and RC4; the permissive switch brings MD5 back"

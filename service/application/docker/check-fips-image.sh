#!/usr/bin/env bash
# Checks that a built FIPS image starts: Java, the bundled OpenTofu and the Solace provider. Also checks that its
# packages are the base image's and its FIPS module packages unchanged, which the build's FIPS module check relies on.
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

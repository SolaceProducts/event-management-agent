#!/usr/bin/env bash
# Checks that a built FIPS image starts: Java, the bundled OpenTofu and the Solace provider.
# Used by build-fips-image.yaml (every main build) and publish-fips-image.yaml (every release).
# Usage: ./check-fips-image.sh <image>
set -euo pipefail

IMAGE="${1:?usage: check-fips-image.sh <image>}"

docker run --rm --entrypoint sh "$IMAGE" -c 'java -version && ls -l /opt/ema/terraform /opt/ema/fips'
# GODEBUG=fips140=only: any crypto outside the Go FIPS module fails. Start OpenTofu, then the provider
# (through .terraformrc dev_overrides) by reading its schema.
docker run --rm --entrypoint sh -e GODEBUG=fips140=only "$IMAGE" -c '
  set -e
  tofu version
  cd "$(mktemp -d)"
  printf "terraform {\n  required_providers {\n    solacebroker = { source = \"registry.terraform.io/solaceproducts/solacebroker\" }\n  }\n}\n" > main.tf
  tofu providers schema -json > /dev/null
  echo "provider started"'

#!/usr/bin/env bash
# Scans a built FIPS image with Red Hat's check-payload: every binary must use FIPS crypto; warnings fail too.
# Used by build-fips-image.yaml (PRs that change the image, every main build, daily). A release promotes the image a
# main build checked; it doesn't run this again.
# Builds check-payload with the Go image from Dockerfile.fips and runs the scan in its base image.
# Usage: ./check-payload.sh <image> <output dir>; the report is <output dir>/report.txt
set -euo pipefail

CHECK_PAYLOAD_VERSION=0.4.3
CHECK_PAYLOAD_COMMIT=627fa8313853b7bf1a0ad1dc5af2f10a13b48b55

IMAGE="${1:?usage: check-payload.sh <image> <output dir>}"
OUT="${2:?usage: check-payload.sh <image> <output dir>}"
DOCKERFILE="$(dirname "$0")/Dockerfile.fips"

go_image=$(sed -n 's/^ARG GO_IMAGE=//p' "$DOCKERFILE")
base_image=$(sed -n 's/^ARG BASE_IMAGE=//p' "$DOCKERFILE")
mkdir -p "$OUT"
echo "$CHECK_PAYLOAD_VERSION" > "$OUT/version.txt"
docker run --rm -v "$OUT:/out" -e GOBIN=/out -e CGO_ENABLED=0 "$go_image" \
  go install -ldflags "-X main.Commit=${CHECK_PAYLOAD_VERSION}" \
  "github.com/openshift/check-payload@${CHECK_PAYLOAD_COMMIT}"
docker export -o "$OUT/image.tar" "$(docker create "$IMAGE")"
docker run --rm --user 0 --entrypoint sh -v "$OUT:/cp" "$base_image" -c '
  mkdir /image && tar -x -f /cp/image.tar -C /image &&
  /cp/check-payload scan local --path /image --fail-on-warnings --output-file /cp/report.txt'

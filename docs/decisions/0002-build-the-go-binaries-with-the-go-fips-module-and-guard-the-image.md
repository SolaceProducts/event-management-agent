---
status: "proposed"
date: 2026-12-18
---

# Build the Go binaries with the Go FIPS module at pinned versions, and guard the FIPS image in its own build

## Context and Problem Statement

Config push runs OpenTofu and the Solace broker provider. Both are Go binaries, and on a FIPS node their crypto has to go through the Go Cryptographic Module ([CMVP #5247](https://csrc.nist.gov/projects/cryptographic-module-validation-program/certificate/5247)). The Java part of the image is covered in [0001](0001-fips-image-on-red-hat-openjdk-25-runtime-with-strict-mode.md).

* **OpenTofu.** OpenTofu publishes no FIPS build, so EMA has to build it.
* **The provider.** [terraform-provider-solacebroker](https://github.com/SolaceProducts/terraform-provider-solacebroker) publishes a FIPS-capable build with each release.

The image also has to stay compliant as its base image, Go, OpenTofu, the provider and EMA's dependencies change.

How should EMA build its Go binaries, and how does it keep the FIPS image compliant from one release to the next?

## Considered Options

* Build OpenTofu from its release tag with the Go FIPS module (`GOFIPS140`) and upstream Go; take the provider's FIPS release; pin and check every version in the image build
* Build both with Red Hat's `go-toolset`, which turns on `GOFIPS140` by default
* Build both with CGO and OpenSSL (`GOEXPERIMENT=systemcrypto`) against the image's OpenSSL FIPS provider
* Build the provider in EMA too

## Decision Outcome

Chosen option: "Build OpenTofu from its release tag with the Go FIPS module and upstream Go; take the provider's FIPS release; pin and check every version in the image build". It needs no CGO and no dependency on the image's OpenSSL. It is also how the provider builds its FIPS release, so both binaries carry the same module, built and checked the same way.

### The binaries

* **OpenTofu** is built from its release tag. The build refuses the tag unless it points to a pinned commit (`TOFU_VERSION` and `TOFU_COMMIT`). It uses the same flags as OpenTofu's release builds, plus `GOFIPS140`, with `CGO_ENABLED=0`.
* **The provider** is the provider's FIPS release zip for `linux/amd64` (`SOLACE_PROVIDER_VERSION`). The build checks three things: `SHA256SUMS` is signed by the pinned key fingerprint, the zip matches `SHA256SUMS`, and the zip matches a pinned SHA-256.
* **The Go FIPS module is pinned by its full value,** `GOFIPS140=v1.0.0-c2097c7c`, not the short name `v1.0.0`, and the build checks it exactly. `v1.0.0` is a name that Go maps to a snapshot, so a prefix check would accept a different snapshot if a later Go release mapped the name differently.
* **Go is on the latest patch of a supported Go version** (now 1.27.5), pinned as `GO_IMAGE` and `GO_VERSION` and bumped by PR. OpenTofu and the provider don't have to be on the same Go version.
* **Every binary is checked** with `go version -m`, which must show exactly that `GOFIPS140`, `CGO_ENABLED=0` and that Go version. The build fails otherwise. The build info is kept in the image at `/opt/ema/fips/buildinfo-gofips.txt`.

### Known vulnerabilities and crypto outside the module

* **`govulncheck -mode=binary` runs on both binaries**, as the provider's release runs it on the provider:
  * a Go standard-library finding always fails the build; the fix is a Go bump;
  * a third-party finding fails unless `fips/govulncheck-allowlist.txt` lists it, per module, with a reason;
  * an allowlist entry that matches no finding fails too;
  * the vulnerability database is never taken from a build cache.
* **OpenTofu's crypto outside the Go standard library** doesn't go through the Go FIPS module. Each such package must be on `fips/opentofu-crypto-allowlist.txt` with a reason, and a listed package that is gone fails too.
* **An OpenTofu bump fails** until both allowlists are rechecked for the new version.
* **When it runs.** The FIPS image build runs on every push to `main` and once a day. It runs on a PR only when the PR changes `service/application/docker/**`, a `pom.xml` under `service/`, or the workflow itself. A PR that changes only Java source doesn't run it, so its jar check first runs on `main`. The daily run is there because the vulnerability database changes without a PR. A release ships an image that `main` built and checked; it doesn't rebuild ([0003](0003-publish-the-fips-image-with-every-ema-release-by-promoting-the-main-build.md)).

### check-payload

Red Hat's [check-payload](https://github.com/openshift/check-payload) checks that every binary in the image uses FIPS crypto.

* `check-payload.sh` builds check-payload from a pinned release and commit (0.4.3).
* It runs `scan local --fail-on-warnings` on the built image's exported filesystem in every FIPS image build, so a warning fails as well as an error.
* There is no exceptions file: today the image passes with check-payload's built-in configuration.
* check-payload's Java check (`scan java-image`) needs a FIPS host, so it doesn't run in CI. `check-fips-image.sh` has a substitute that simulates `fips_enabled=1`. It needs a kernel with `/proc/sys/crypto`, which GitHub's hosted runners don't have, so it doesn't run in CI either ([0001](0001-fips-image-on-red-hat-openjdk-25-runtime-with-strict-mode.md)).

### Checks against drift

Each of these fails the FIPS image build. `service/application/docker/fips/README.md` lists every check and what to do when one fails.

* **FIPS modules.** `fips/fips-modules.toml` records every FIPS module in the image: the four Red Hat modules (NSS, OpenSSL FIPS provider, gnutls, libgcrypt) and the Go module, each with its CMVP certificate, the certified version, the version in the image, and the exact package versions or the binaries' `GOFIPS140` and `GOARCH`. The build fails on any difference, and on a package holding a Red Hat FIPS module that isn't recorded.
* **Content.** check-payload's rules. Also: the image's packages must be the base image's; every native library in the app jar and the archives nested in it must be on `fips/jar-native-allowlist.txt`; and OpenTofu's crypto packages must be on their allowlist.
* **Enforcement.** Both Go binaries start under `GODEBUG=fips140=only`. `check-fips-image.sh` also has a Java control: with `fips_enabled` simulated, Java refuses MD5, DES and RC4, and the permissive switch brings MD5 back. It needs `/proc/sys/crypto`, so it is skipped on GitHub's hosted runners.

### Consequences

* Good, because a Go, OpenTofu, provider, base image or dependency bump that changes the image's crypto fails the build until someone reviews it and updates a file in `fips/`.
* Good, because both binaries carry the same Go FIPS module as the provider's own FIPS build, checked the same way.
* Good, because a new Go advisory fails the daily build within a day, before the next release needs the image.
* Bad, because a new Go standard-library advisory can stop a release until Go is bumped, even when EMA's own code didn't change. The FIPS build on `main` failed from 2026-12-11 to 2026-12-15 on Go 1.27.4 standard-library advisories, until Go 1.27.5 (#366).
* Bad, because the allowlists are files to maintain. Each OpenTofu bump means rechecking both lists by hand.
* Bad, because EMA depends on the provider's release cadence for the provider's Go version and its fixes.

### Why not the alternatives

* **Red Hat's `go-toolset`.** It passes check-payload, because it turns on `GOFIPS140` by default. But its Go version follows RHEL's schedule, not the latest patch of a supported version, so it lags the fixes `govulncheck` asks for. It also differs from how the provider is built.
* **CGO and OpenSSL.** The binaries would depend on the image's OpenSSL FIPS provider. That is a second crypto path to keep validated, when EMA's Java already uses NSS. It also needs CGO and a cross-compiler for each target.
* **Building the provider in EMA.** The provider already builds, signs and publishes a FIPS build. A second build of the same code would be a second thing to keep in step.

## More Information

* Build: `service/application/docker/Dockerfile.fips`, `check-fips-image.sh`, `check-payload.sh`, `fips/` (record, allowlists, checker and its tests), `.github/workflows/build-fips-image.yaml`.
* PRs: #354 (FIPS image build), #366 (Go 1.27.5).
* The provider's FIPS build: "Dependencies and the FIPS-Capable Build" in its [CONTRIBUTING.md](https://github.com/SolaceProducts/terraform-provider-solacebroker/blob/main/CONTRIBUTING.md).
* Related: [0001](0001-fips-image-on-red-hat-openjdk-25-runtime-with-strict-mode.md) and [0003](0003-publish-the-fips-image-with-every-ema-release-by-promoting-the-main-build.md).

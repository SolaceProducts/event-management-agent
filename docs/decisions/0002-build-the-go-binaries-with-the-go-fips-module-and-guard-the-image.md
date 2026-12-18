---
status: "accepted"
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

* Build OpenTofu from its release tag with the Go FIPS module and upstream Go; take the provider's FIPS release; pin and check every version in the image build
* Build both with Red Hat's `go-toolset`, which turns on `GOFIPS140` by default
* Build both with CGO and OpenSSL (`GOEXPERIMENT=systemcrypto`) against the image's OpenSSL FIPS provider
* Build the provider in EMA too

## Decision Outcome

Chosen option: "Build OpenTofu from its release tag with the Go FIPS module and upstream Go; take the provider's FIPS release; pin and check every version in the image build". It needs no CGO and no dependency on the image's OpenSSL. It is also how the provider builds its FIPS release, so both binaries carry the same module, built the same way.

`service/application/docker/Dockerfile.fips` has the current pins. `service/application/docker/fips/README.md` lists every check and what it catches, and what to do when the most common ones fail.

### The binaries

* **OpenTofu** is built from its release tag with the Go FIPS module (`GOFIPS140`) and `CGO_ENABLED=0`, with the same flags as OpenTofu's release builds. The build refuses the tag unless it points to a pinned commit.
* **The provider** is the provider's FIPS release zip for `linux/amd64`. The build checks that `SHA256SUMS` is signed by a pinned key, that the zip matches `SHA256SUMS`, and that the zip matches a pinned SHA-256.
* **The Go FIPS module is pinned by its full value** (`v1.0.0-<snapshot>`), not the short name `v1.0.0`, and the build checks it exactly. `v1.0.0` is a name that Go maps to a snapshot, so a prefix check would accept a different snapshot if a later Go release mapped the name differently.
* **Each binary is on the latest patch of a supported Go version**, and the two don't have to match. OpenTofu's Go is pinned in `Dockerfile.fips` and bumped by PR; the provider is on the Go its release was built with. `govulncheck` (below) keeps either from staying on a Go with a known standard-library advisory, as it does in the provider's release. The image build still requires the provider to be on OpenTofu's pinned Go version, so for now a Go bump also waits for a provider release; dropping that check for the provider is a follow-up change.
* **Every binary is checked** with `go version -m`, which must show exactly the pinned `GOFIPS140` and `CGO_ENABLED=0`, and for OpenTofu the pinned Go version. The build info is kept in the image under `/opt/ema/fips/`.

### Known vulnerabilities and crypto outside the module

* **`govulncheck -mode=binary` runs on both binaries**, as the provider's release runs it on the provider. A Go standard-library finding always fails the build; the fix is a Go bump, which for the provider means a provider release. A third-party finding fails unless `fips/govulncheck-allowlist.txt` lists it, per module, with a reason, and an allowlist entry that matches no finding fails too.
* **OpenTofu's crypto outside the Go standard library** doesn't go through the Go FIPS module. The build finds it by a path rule ("crypto" in the package path, plus a few named modules), and each package the rule finds must be on `fips/opentofu-crypto-allowlist.txt` with a reason. A listed package that is gone fails too.
* **An OpenTofu bump fails** until both allowlists are rechecked for the new version.

### Guards on the image

* **[check-payload](https://github.com/openshift/check-payload).** Red Hat's tool checks that every binary in the image uses FIPS crypto. It runs on every FIPS image build with warnings treated as failures, and with its built-in configuration, no exceptions file. Its Java check needs a FIPS host, so it doesn't run in CI ([0001](0001-fips-image-on-red-hat-openjdk-25-runtime-with-strict-mode.md) has the substitute and its limits).
* **FIPS modules.** `fips/fips-modules.toml` records every FIPS module in the image, the four Red Hat modules and the Go module, each with its CMVP certificate, the certified version and the version in the image. The build fails when the image doesn't match the record, and on a package from a known set of Red Hat FIPS module packages that isn't recorded. When a module's version differs from its certified version, it prints a NOTE instead ([0001](0001-fips-image-on-red-hat-openjdk-25-runtime-with-strict-mode.md)).
* **Content.** The image's packages must be the base image's, and every native library in the app jar and the archives nested in it must be on `fips/jar-native-allowlist.txt`.
* **Enforcement.** Both Go binaries must start under `GODEBUG=fips140=only`.

### When it runs

The FIPS image build runs on a PR only when the PR changes `service/application/docker/**`, a `pom.xml` under `service/`, or the workflow itself. It runs on every push to `main` except one that changes only Markdown files or `.gitignore`, and it can be run by hand. A PR that changes only Java source doesn't run it, so its jar check first runs on `main`.

It also runs once a day, because the vulnerability database changes without a PR. In CI each run downloads the vulnerability database fresh rather than taking it from a build cache. The daily run pushes nothing, so a failure there is a warning, not a gate. A release ships the image that the release commit's build on `main` built and checked, and doesn't rebuild it ([0003](0003-publish-the-fips-image-with-every-ema-release-by-promoting-the-main-build.md)).

### Consequences

* Good, because a Go, OpenTofu, provider, base image or dependency bump that changes the image's crypto fails the build until someone reviews it and updates a file in `fips/`.
* Good, because OpenTofu carries the same Go FIPS module as the provider's FIPS build, and the image build checks both binaries' module and CGO setting the same way. The crypto path rule runs only on OpenTofu; the provider's release runs it on the provider.
* Good, because a new Go advisory shows up in the daily run within a day, and fails the next build on `main`.
* Bad, because an advisory published after the release commit's build on `main` doesn't stop that release. The release's readiness check doesn't run `govulncheck`, and the daily failure only warns.
* Bad, because a new Go standard-library advisory fails the build on `main`, and so blocks a release, until Go is bumped, even when EMA's own code didn't change. [#366](https://github.com/SolaceProducts/event-management-agent/pull/366) was one such bump: Go for OpenTofu and a provider release on the same Go, together with allowlist updates for third-party advisories.
* Bad, because the OpenTofu crypto check finds crypto by path. Crypto in a module whose path doesn't match the rule isn't caught.
* Bad, because the FIPS module check knows a fixed set of Red Hat package names. A module shipped under a new package name would pass.
* Bad, because the allowlists are files to maintain. Each OpenTofu bump means rechecking both lists by hand.
* Good, because OpenTofu's Go and the provider's Go can move independently, once the image build stops requiring them to match.
* Bad, because EMA depends on the provider's release cadence for the provider's Go version: a standard-library advisory in the provider fails EMA's build until the provider releases on a fixed Go.
* Bad, because `govulncheck` reports an old Go in the provider only once an advisory affects code in the provider binary. Nothing checks that the provider's Go version is still supported.

### Why not the alternatives

* **Red Hat's `go-toolset`.** It passes check-payload, because it turns on `GOFIPS140` by default. But its Go version follows RHEL's schedule, not the latest patch of a supported version, so it lags the fixes `govulncheck` asks for. It also differs from how the provider is built.
* **CGO and OpenSSL.** The binaries would depend on the image's OpenSSL FIPS provider. That is a second crypto path to keep validated, when EMA's Java already uses NSS. It also needs CGO and a cross-compiler for each target.
* **Building the provider in EMA.** The provider already builds, signs and publishes a FIPS build. A second build of the same code would be a second thing to keep in step.

## More Information

* Build: `service/application/docker/Dockerfile.fips`, `check-fips-image.sh`, `check-payload.sh`, `fips/` (record, allowlists, checker and its tests), `.github/workflows/build-fips-image.yaml`.
* PRs: [#354](https://github.com/SolaceProducts/event-management-agent/pull/354) (FIPS image build), [#366](https://github.com/SolaceProducts/event-management-agent/pull/366) (Go bump).
* The provider's FIPS build: "Dependencies and the FIPS-Capable Build" in its [CONTRIBUTING.md](https://github.com/SolaceProducts/terraform-provider-solacebroker/blob/main/CONTRIBUTING.md).
* Related: [0001](0001-fips-image-on-red-hat-openjdk-25-runtime-with-strict-mode.md) and [0003](0003-publish-the-fips-image-with-every-ema-release-by-promoting-the-main-build.md).

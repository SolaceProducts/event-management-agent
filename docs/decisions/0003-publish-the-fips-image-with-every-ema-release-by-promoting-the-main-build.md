---
status: "accepted"
date: 2026-12-18
---

# Publish the FIPS image with every EMA release, by promoting the image `main` built and scanned

## Context and Problem Statement

[#354](https://github.com/SolaceProducts/event-management-agent/pull/354) built and checked the FIPS image on every PR and on `main`, but pushed it nowhere. Every EMA version needs an `event-management-agent-fips` image.

Three things constrained how it is released:

* **Same code, same version.** The regular and FIPS images come from the same code base and the same `app.jar`, and the packaging for both lives in this repo.
* **Name.** `-fips` goes in the image's repository name, not in the version tag, and the FIPS and regular images have the same version: `event-management-agent-fips:X.Y.Z` next to `event-management-agent:X.Y.Z`.
* **Gates.** Every EMA release already passes a readiness check (FOSSA, Prisma, SonarQube and a vulnerability gate) and a `prod` approval, and promotes the image `main` built rather than rebuilding it. The FIPS image needs the same.

How should the FIPS image be released?

## Considered Options

* One EMA release ships both images, each built and scanned on `main`, gated by its own readiness check and promoted by retag
* A separate FIPS release pipeline with its own registries, promoted dev → stage → prod
* Rebuild the FIPS image at release time

## Decision Outcome

Chosen option: "One EMA release ships both images, each built and scanned on `main`, gated by its own readiness check and promoted by retag". The FIPS image goes through the same gates as the regular image, and the image that ships is the exact image that was checked and scanned.

The FIPS image has its own path inside the EMA release: its own build, its own scans, its own readiness check, its own ECR repository and its own publish job. It is built once and promoted by retag, never rebuilt.

1. **Build.** A push to `main` runs `build-fips-image.yaml`, which builds `Dockerfile.fips` and runs the FIPS checks and check-payload ([0002](0002-build-the-go-binaries-with-the-go-fips-module-and-guard-the-image.md)). Only once they pass is the image scanned and pushed to ECR, tagged with the version and commit. The FOSSA scan, into the FIPS image's own FOSSA project, runs alongside as its own job.
2. **Release readiness.** `release.yaml` runs `fips_readiness` next to the regular readiness check. It is the same reusable check, for the FIPS image: FOSSA, Prisma and the vulnerability gate, each with the FIPS image's own project. SonarQube scans the source, so only the regular check runs it. The check scans the FIPS image built from the release commit, and fails if that commit has none. The release needs both checks, so a block on either image stops the whole release before anything is tagged.
3. **Publish.** `publish_fips` runs in the `prod` environment, behind its approval. It retags the digest that `fips_readiness` scanned as `event-management-agent-fips:X.Y.Z` in ECR, the same version as the regular release. It never overwrites a published tag, and it authenticates to AWS with OIDC, so it needs no stored AWS keys. It is its own job, so a failure leaves the regular release in place, and "Re-run failed jobs" on the release run promotes the same scanned image.
4. **Helm chart.** `publish-helm-chart.yaml` then pushes chart `X.Y.Z` of `event-management-agent-fips` to `oci://ghcr.io/solaceproducts/charts`.

Copying the published image to other registries is not part of the release. `publish-to-dockerhub.yaml`, for example, is run by hand for each image.

EMA 1.9.13 was the first release to ship the FIPS image this way.

### Consequences

* Good, because the FIPS image ships with every EMA release, at the same version, with no extra release to run.
* Good, because the image that ships is the one the FIPS checks, check-payload, FOSSA and Prisma passed, by digest. A rebuild could pick up a different base image or vulnerability database.
* Good, because the FIPS jobs need no stored AWS keys.
* Good, because a failed FIPS publish never undoes or blocks the regular image once the release is tagged.
* Bad, because a block on the FIPS image stops the regular release too. Scan suppressions are kept per image, so they have to be kept in step on both.
* Bad, because the release depends on the FIPS build on `main` having passed for the release commit. A Go advisory that breaks that build ([0002](0002-build-the-go-binaries-with-the-go-fips-module-and-guard-the-image.md)) blocks the release until it is fixed.
* Bad, because a push to `main` that changes only Markdown files or `.gitignore` builds neither image. Until both builds are run by hand on `main`, or a later commit builds them, a release from that commit fails both readiness checks.
* Neutral, because there is no separate staging registry. The image moves from `main` to a release tag in one ECR repository, as the regular image does.

### Why not the alternatives

* **A separate FIPS release pipeline, dev → stage → prod, with its own registries.** It means a second release to run and keep in step with the regular one, for an image built from the same commit and jar. The FIPS image would also have lost the regular release's gates unless they were copied.
* **Rebuilding at release.** The shipped image would not be the one that was scanned, and the release would depend on the base image, the Go toolchain and the vulnerability database on release day.

## More Information

* Workflows: `.github/workflows/build-fips-image.yaml`, `release.yaml` (`fips_readiness`, `publish_fips`, `publish_helm_chart`), `release-readiness-check.yaml`, `publish-fips-image.yaml`, `publish-helm-chart.yaml`; FOSSA configuration `.github/workflow-config-fips.json`.
* PRs: [#354](https://github.com/SolaceProducts/event-management-agent/pull/354) (FIPS image build), [#361](https://github.com/SolaceProducts/event-management-agent/pull/361) (publish with every release), [#362](https://github.com/SolaceProducts/event-management-agent/pull/362) (Helm chart), [#368](https://github.com/SolaceProducts/event-management-agent/pull/368) (FIPS build scans and readiness check).
* Related: [0001](0001-fips-image-on-red-hat-openjdk-25-runtime-with-strict-mode.md) and [0002](0002-build-the-go-binaries-with-the-go-fips-module-and-guard-the-image.md).

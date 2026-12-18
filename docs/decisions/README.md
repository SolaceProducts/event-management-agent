# Decision log

Architecture decisions for the event management agent, in a format based on [MADR](https://adr.github.io/madr/) 4.0.0.

## Index

| ADR | Status | Title |
| --- | --- | --- |
| [0001](0001-fips-image-on-red-hat-openjdk-25-runtime-with-strict-mode.md) | accepted | Build the FIPS image on Red Hat's UBI 9 OpenJDK 25 runtime image, in strict mode, with TLS limited to P-256 and P-384 |
| [0002](0002-build-the-go-binaries-with-the-go-fips-module-and-guard-the-image.md) | accepted | Build the Go binaries with the Go FIPS module at pinned versions, and guard the FIPS image in its own build |
| [0003](0003-publish-the-fips-image-with-every-ema-release-by-promoting-the-main-build.md) | accepted | Publish the FIPS image with every EMA release, by promoting the image `main` built and scanned |

## Conventions

- **File name**: `NNNN-kebab-case-title.md`, four digits.
- **Numbering**: take the next free number. Never renumber, reuse or delete.
- **Metadata**: keep `status` and `date`. Status is `proposed`, `rejected`, `accepted`, `deprecated` or `superseded by NNNN-…`.
- **Superseding**: write a new ADR, then set the old one's status to `superseded by NNNN-<slug>`. Do not edit an accepted decision's substance.
- **Scope**: an ADR records a choice with its alternatives and consequences, not current versions or settings, which go stale. How the FIPS image's checks work today is in [`service/application/docker/fips/README.md`](../../service/application/docker/fips/README.md).
- **Links**: link PRs by full URL; a bare `#123` doesn't link in a Markdown file.
- **This repository is public**: link only to public sources. Leave out people's names, internal links and ticket links, and internal systems and products; describe an internal system by what it does, even where a workflow names it.
- **Docs-only merges**: a push to `main` that changes only Markdown files builds no image, so a release from it fails its readiness checks until the builds are run by hand ([0003](0003-publish-the-fips-image-with-every-ema-release-by-promoting-the-main-build.md)).

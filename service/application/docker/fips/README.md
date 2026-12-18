# FIPS image checks

The FIPS image (`../Dockerfile.fips`) is built so that its cryptography runs in FIPS 140-3 modules. This folder holds the record of those modules and the allowlists the build checks the image against. The build fails when the image stops matching them, so a dependency, base image or Go bump that changes the image's crypto can't get in without a reviewed change to a file here.

## The FIPS modules

[`fips-modules.toml`](fips-modules.toml) lists each module in the image: its CMVP certificate, the module version the certificate covers, the module version in the image, the packages or Go binaries that carry it, and what uses it.

| Module | Used by |
| --- | --- |
| Red Hat Enterprise Linux 9 NSS Cryptographic Module | Java: in FIPS mode, Red Hat OpenJDK's `SunPKCS11-FIPS` provider does the JVM's crypto through it |
| Go Cryptographic Module | OpenTofu and the Solace broker provider, which run config push |
| Red Hat Enterprise Linux 9 OpenSSL FIPS Provider | The operating system's OpenSSL in FIPS mode; EMA doesn't use it |
| Red Hat Enterprise Linux 9 gnutls | Operating system libraries (`cups-libs`, `glib2`, `gnupg2`); EMA doesn't use it |
| Red Hat Enterprise Linux 9 libgcrypt | Operating system libraries (`gnupg2`, `systemd-libs`); EMA doesn't use it |

The image keeps a copy of the record at `/opt/ema/fips/fips-modules.toml`.

## What the build checks

Each check fails the build. All run in `Dockerfile.fips` unless the table says otherwise; the scripts in `..` run after the build, on every PR that changes the image, on every build of `main` and daily. A release promotes an image a build of `main` checked and doesn't run them again. On GitHub's hosted runners, `check-fips-image.sh` skips its Java in FIPS mode check with a NOTE.

| Check | Fails when | File |
| --- | --- | --- |
| Go module | A Go binary isn't built with the Go module, Go version and `CGO_ENABLED=0` set in `Dockerfile.fips` | `Dockerfile.fips` |
| FIPS modules | A module's package or reported version differs from the record, or a package that holds one of Red Hat's FIPS modules or a Go binary isn't in it | `fips-modules.toml` |
| OpenTofu crypto outside the Go module | OpenTofu compiles in a crypto package that isn't on the list, or a listed one is gone | `opentofu-crypto-allowlist.txt` |
| Known Go vulnerabilities | `govulncheck` finds a vulnerability that isn't on the list, or a listed one no longer matches | `govulncheck-allowlist.txt` |
| Native code in the app jar | The app jar, or a jar or zip nested in it, has a native library that isn't on the list, or a listed one is gone | `jar-native-allowlist.txt` |
| Image packages | The built image's packages differ from the base image's, which the FIPS modules check read, or a file of a module's package changed (`rpm -V`) | `check-fips-image.sh` |
| OS release, OpenSSL use and Go builds | Red Hat's `check-payload` finds a problem in the built image | `check-payload.sh` |
| Go binaries start in FIPS-only mode | `tofu` or the provider fails to start with `GODEBUG=fips140=only` | `check-fips-image.sh` |
| Java settings | Java, started through the image's start command, doesn't get the TLS group limit or the heap setting, or offers ChaCha20 (the FIPS crypto policy isn't in effect) | `check-fips-image.sh` |
| Java in FIPS mode | With `fips_enabled` simulated, Java has no `SunPKCS11-FIPS` provider (a bad strict-mode block drops it), offers MD5, DES or RC4 (strict mode isn't in effect), or the permissive switch doesn't bring MD5 back. Skipped with a NOTE on a machine whose kernel has no `/proc/sys/crypto`, such as GitHub's hosted runners | `check-fips-image.sh` |

`check-allowlist.py` runs the list and record checks; its tests (`test_check_allowlist.py`) run first in every build.

The image keeps what the checks read in `/opt/ema/fips/`: the Go build info (`buildinfo-gofips.txt`), the `govulncheck` result, OpenTofu's crypto packages and every native entry in the jar (`jar-native-libs.txt`).

## What the build doesn't check

- **Module versions against certificates.** The record holds both versions, and the build prints a NOTE when they differ, but doesn't fail. Today the four Red Hat modules in the image report versions other than the ones their certificates cover: see `version` and `certified_version` in `fips-modules.toml`.
- **Certificate status.** A certificate can become Historical with no change to this repo; nothing here watches for that.
- **Java's FIPS behaviour on a real FIPS node.** Red Hat OpenJDK enters FIPS mode only when `/proc/sys/crypto/fips_enabled` is 1. `check-fips-image.sh` mounts a file holding 1 there, which puts Java in FIPS mode, but the host stays a regular one, and no TLS connection is made. EMA's TLS connections in FIPS mode are tested only on a FIPS cluster.
- **What a native library does.** The jar check knows libraries by file name. A library on the list that started doing crypto under the same name would pass.
- **Native libraries in other archive formats.** The jar check opens nested jars and zips, of any name, but not other formats such as tar or gzip.
- **The kernel's crypto module.** A container uses the host's kernel, so its FIPS module is the host's, not the image's.
- **Settings outside the image.** OpenTofu inherits the container's environment: a `TF_ENCRYPTION` setting turns on OpenTofu code that `opentofu-crypto-allowlist.txt` describes as unused.

## When a check fails

- **FIPS modules**, usually after a base image or Go bump: look up the new module version on [Red Hat's FIPS status page](https://access.redhat.com/compliance/fips) or the [Go FIPS 140-3 page](https://go.dev/doc/security/fips140) and the module's CMVP certificate. Update `version` and `packages` (and `cmvp` and `certified_version` if a newer certificate covers it) in `fips-modules.toml`, and say in the PR what you checked. A base image that brings in another of Red Hat's FIPS modules needs a new `[[module]]` entry for it.
- **Image packages**: the final stage of `Dockerfile.fips` must not install, update or remove packages, or change a module's files. Take package changes from a newer base image tag instead.
- **Native code in the jar**, usually after a dependency bump: find what brought the library in (`mvn dependency:tree`). Add it with a reason only if it does no crypto; a library with its own crypto (OpenSSL, BoringSSL, `netty-tcnative`) has to be kept out of the jar instead.
- **OpenTofu lists**: see the header of each list.

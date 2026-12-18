---
status: "accepted"
date: 2026-12-18
---

# Build the FIPS image on Red Hat's UBI 9 OpenJDK 25 runtime image, in strict mode, with TLS limited to P-256 and P-384

## Context and Problem Statement

On a FIPS cluster, all of EMA's crypto has to go through a FIPS 140-3 validated module. That covers three things:

* the JVM: TLS to Event Portal (SMF) and to the customer's brokers (SEMP), and the custom-CA trust store;
* OpenTofu and the Solace broker provider, the Go binaries that run config push ([0002](0002-build-the-go-binaries-with-the-go-fips-module-and-guard-the-image.md));
* the operating system's libraries.

The regular image's JDK providers are not a validated module.

What should EMA's FIPS image be built on, and which Java FIPS settings must it ship with?

## Considered Options

* Red Hat's `ubi9/openjdk-25-runtime` image, pinned by its build tag
* `ubi9/ubi-minimal` with `java-25-openjdk-headless` installed from the UBI repositories
* The regular image, with the BouncyCastle FIPS provider registered as the JCE provider
* UBI 10

## Decision Outcome

Chosen option: "Red Hat's `ubi9/openjdk-25-runtime` image, pinned by its build tag". It ships the same Red Hat JDK and the same NSS module as a `ubi-minimal` image with the JDK installed. Because the final stage installs no packages, the image's packages are exactly the base image's. That is what lets the build check the image's FIPS modules against a reviewed record ([0002](0002-build-the-go-binaries-with-the-go-fips-module-and-guard-the-image.md)).

The image is `service/application/docker/Dockerfile.fips`. It runs the same `app.jar` as the regular image. `Dockerfile.fips` and `service/application/docker/fips/README.md` have the current values and checks.

* **Base image.** `registry.access.redhat.com/ubi9/openjdk-25-runtime`, pinned to a Red Hat build tag (version and release), so the JDK and the operating system packages change only by PR. The final stage adds, updates and removes no package, and the build fails if the image's packages differ from the base image's.
* **FIPS mode comes from the node.** On a node with `/proc/sys/crypto/fips_enabled=1`, Red Hat OpenJDK puts `SunPKCS11-FIPS` (NSS) first. On any other node it runs as a regular JDK, and the deployment is not FIPS.
* **The FIPS crypto policy is set in the image**, with `update-crypto-policies --set FIPS`. Java reads its disabled algorithms from this policy on any node.
* **Strict mode is on by default.** The image appends a `disabledMechanisms` list (MD2, MD5, DES, 3DES, RC2 and RC4) to the JDK's `SunPKCS11-FIPS.cfg`, so in FIPS mode Java's FIPS provider no longer offers those algorithms. The unmodified configuration is kept, and a `java.security.properties` override in `JAVA_OPTS` switches back to it (permissive mode).
* **TLS key exchange is limited to P-256 and P-384**, with `-Djdk.tls.namedGroups=secp256r1,secp384r1` in the entrypoint, before `$JAVA_OPTS`. The base image's Java 25 offers `X25519MLKEM768` first by default, and it can't generate that in FIPS mode. Java then fails every TLS connection instead of falling back to P-256. A customer can still override the setting in `JAVA_OPTS`.
* **Arbitrary UIDs.** The image runs as `emauser` with primary group 0, and the directories it writes are writable by group 0, so OpenShift's arbitrary UID (always group 0) can write.
* **amd64 only.** The image is built and published for `linux/amd64`.
* **Memory.** The entrypoint sets the heap to a share of the container's memory limit (`-XX:MaxRAMPercentage`), larger than Java's default. The rest of the container's memory is for Java's other memory and for OpenTofu and the provider, one pair at a time during a config push.

### Confirmation

* **On a FIPS node.** The image ran on a node with `fips_enabled=1` and `SunPKCS11-FIPS` first, against a FIPS broker. Four full runs (startup, scan, config push) passed: baseline, a JFR `jdk.SecurityProviderService` inventory, the RHEL FIPS crypto policy, and strict mode. This run found the `X25519MLKEM768` failure above. It also found that reactor-netty loaded a native QUIC library, which EMA doesn't use; it is now excluded from the jar (`service/plugin/pom.xml`).
* **End to end in strict mode.** On FIPS nodes, a Discovery Scan completed and a config push configured the broker, using the provider's FIPS build. A packet capture in the EMA pod showed every one of EMA's connections on TLS 1.3, `TLS_AES_256_GCM_SHA384` and P-256: no TLS 1.2, no non-GCM suite and no X25519.
* **Why TLS 1.3.** A FIPS broker accepts TLS 1.2 only with the extended master secret, and Red Hat OpenJDK in FIPS mode doesn't send it. So every Java client has to offer TLS 1.3. On EMA's side that meant a code change to its SEMP client ([#352](https://github.com/SolaceProducts/event-management-agent/pull/352)), which the regular image uses too.
* **Custom CAs.** A trust bundle with more than one CA, for brokers on different CAs, needed `EMA_CA_BUNDLE` ([#344](https://github.com/SolaceProducts/event-management-agent/pull/344)), also used by the regular image.
* **Every build.** `check-fips-image.sh` starts Java through the image's start command and checks the settings Java reads on any node: the TLS group limit and the heap setting are in effect, and ChaCha20 is not offered (the crypto policy).
* **Not in CI.** The same script can also simulate `fips_enabled=1` and check that `SunPKCS11-FIPS` is present, that it doesn't offer MD5, DES or RC4, and that the permissive switch brings MD5 back. That needs a kernel with `/proc/sys/crypto`. GitHub's hosted runners don't have one, so in CI the check is skipped with a NOTE. It runs on a Podman machine that has the directory, and for real on a FIPS node.

### Consequences

* Good, because FIPS mode needs no change to EMA's crypto code, only the two TLS changes above, which the regular image uses too.
* Good, because the image installs no packages. The FIPS module record and the package check read the base image, so a base image bump that changes a module fails the build until someone reviews it.
* Good, because strict mode is on in what ships. A non-approved algorithm fails on a FIPS node instead of working silently. EMA boots, scans and pushes in strict mode, so a FIPS deployment needs no permissive switch.
* Bad, because CI can't check Java in FIPS mode. A strict-mode block that makes Java drop its FIPS provider would pass CI, and would show up only on a Podman machine with `/proc/sys/crypto` or on a FIPS node.
* Bad, because there are two Dockerfiles to keep in step. A change to the regular image's runtime has to be made in `Dockerfile.fips` too, and nothing checks that.
* Bad, because the image is FIPS only on a FIPS node, and says nothing on any other node. Nothing in EMA refuses to start on a node that isn't in FIPS mode.
* Bad, because the image's Red Hat FIPS modules follow the base image, so their versions can differ from the versions their certificates cover. The build prints a NOTE when they differ.
* Bad, because `jdk.tls.namedGroups` turns off the post-quantum hybrid group for Java in this image on every node, not only on FIPS nodes.
* Bad, because a customer's `JAVA_OPTS` can undo the TLS group limit or switch strict mode off.
* Neutral, because the base image's own user (UID 185) and launcher (`run-java.sh`) are not used: the image sets its own user and entrypoint. Its catalog entry lists amd64 only, which is the only architecture EMA builds.

### Why not the alternatives

* **`ubi9/ubi-minimal` with the JDK installed.** It would give the same JDK and NSS. But the image would install packages, so the FIPS module record would have to be read from the built image rather than from the base image.
* **BouncyCastle FIPS on the regular image.** EMA's TLS, keystores and trust store would have to go through `bc-fips` in approved mode. That is a code change across EMA, and it does nothing for the Go binaries.
* **UBI 10.** It gives the JVM nothing UBI 9 lacks. It had no validated NSS module yet and needs an x86-64-v3 CPU.

## More Information

* Image: `service/application/docker/Dockerfile.fips`; checks: `check-fips-image.sh`, `fips/README.md`.
* PRs: [#344](https://github.com/SolaceProducts/event-management-agent/pull/344) (`EMA_CA_BUNDLE`), [#352](https://github.com/SolaceProducts/event-management-agent/pull/352) (TLS 1.3 for SEMP), [#354](https://github.com/SolaceProducts/event-management-agent/pull/354) (FIPS image build), [#364](https://github.com/SolaceProducts/event-management-agent/pull/364) (crypto policy, strict mode, TLS groups and heap).
* Related: [0002](0002-build-the-go-binaries-with-the-go-fips-module-and-guard-the-image.md) and [0003](0003-publish-the-fips-image-with-every-ema-release-by-promoting-the-main-build.md).

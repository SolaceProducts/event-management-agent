# FIPS Event Management Agent Helm chart

This chart installs a self-managed FIPS Event Management Agent (EMA) in your own Kubernetes or OpenShift cluster. It is for environments where EMA must run in FIPS mode.

The FIPS EMA image (`event-management-agent-fips`, from EMA 1.9.13) has every FIPS setting built in: the Java FIPS settings, strict mode, and Go FIPS mode for the config push tools. You don't add any FIPS settings. You provide the cluster, the connection file, your CA certificates and the event broker passwords.

The chart creates one Deployment with one pod. It creates no Service: EMA only makes outgoing connections.

This README covers EMA connected to Event Portal. For standalone mode, see the [EMA README](https://github.com/SolaceProducts/event-management-agent#running-the-event-management-agent-in-standalone-mode).

## Before you start

- Nodes in FIPS mode for EMA (`/proc/sys/crypto/fips_enabled` is `1`). The Java in the image switches to FIPS mode only on such a node. If the cluster also has other nodes, keep EMA on the FIPS ones with `nodeSelector`.
- Credentials for `registry.solace.com` with access to the FIPS images' path, `solace/home-cloud-control-plane-fips/`. Air-gapped installations mirror the EMA image into their own registry and set `image.repository`.
- Helm 3, and `kubectl` (or `oc` on OpenShift).

## 1. Create the EMA in Event Portal

Create a self-managed EMA, add the event brokers it should manage, and download the connection file.

The connection file contains the password EMA uses to log in to Event Portal's event broker, so the chart reads it from a Secret, not a ConfigMap. For each managed event broker, the file refers to its SEMP password through an environment variable such as `${mybroker_SOLACE_SEMP_PASSWORD}`. You list these names in step 4.

## 2. Build the CA bundle

Put every CA certificate EMA needs into one PEM file:

- the CA that signed the certificate of the event broker in the connection file (the one EMA uses to talk to Event Portal);
- the CA that signed each managed event broker's SEMP certificate;
- any intermediate CA certificates that an event broker doesn't send in its TLS handshake.

Rules:

- **Every name EMA connects to must be in the server certificate's SAN.** EMA checks the host name; keep that check on.
- **Keep the bundle to the CAs EMA needs.** A large bundle, such as a full public-roots file, can be too big for `kubectl apply`. If you need a large one, use `kubectl create secret` (below) or `kubectl apply --server-side`.
- **EMA reads the bundle only at startup.** After a CA change, update the Secret and restart the pod.

## 3. Create the Secrets

```sh
NS=ema
kubectl create namespace "$NS"

kubectl -n "$NS" create secret docker-registry solace-registry \
  --docker-server=registry.solace.com --docker-username=<username> --docker-password=<password>

kubectl -n "$NS" create secret generic ema-config \
  --from-file=ema.yml=./<downloaded-connection-file>.yml

kubectl -n "$NS" create secret generic ema-ca \
  --from-file=ca-bundle.pem=./ca-bundle.pem

# one key per managed event broker: the name from ${<name>_SOLACE_SEMP_PASSWORD} in the connection file
kubectl -n "$NS" create secret generic ema-semp \
  --from-literal=mybroker=<SEMP password>
```

On OpenShift, use `oc` with the same arguments.

The chart reads these Secrets by name; it never holds a password itself, so no password ends up in the Helm release history. The names above are the chart's defaults. If you use other names, set them in step 4.

## 4. Install

Write a values file, `ema-values.yaml`:

```yaml
# image:
#   tag: "1.9.13"   # only to run another FIPS EMA version than the chart's (1.9.13 or later)

sempPasswords:
  brokers:          # one entry per ${<name>_SOLACE_SEMP_PASSWORD} in the connection file
    - mybroker

# if the cluster also has nodes that are not in FIPS mode:
# nodeSelector:
#   <label of your FIPS nodes>: "<value>"
```

The chart is published on GitHub Packages. Each chart version installs one EMA version, its `appVersion`. The [package page](https://github.com/orgs/SolaceProducts/packages?repo_name=event-management-agent) lists the chart versions; `helm show chart` shows the EMA version of one:

```sh
CHART=oci://ghcr.io/solaceproducts/charts/event-management-agent-fips
CHART_VERSION=<chart version>
helm show chart "$CHART" --version "$CHART_VERSION"
```

Then install it:

```sh
helm install ema "$CHART" --version "$CHART_VERSION" --namespace ema -f ema-values.yaml
```

Without internet access on the install host, run `helm pull "$CHART" --version "$CHART_VERSION"` on another machine, copy the `.tgz` file over, and install that file: `helm install ema ./event-management-agent-fips-<chart version>.tgz --namespace ema -f ema-values.yaml`.

The release name (`ema` here) is also the name of the Deployment.

You don't need `JAVA_OPTS`, a `command:` or any FIPS flags: the image has them. Don't set `jdk.tls.namedGroups` yourself.

### OpenShift

OpenShift assigns the user ID, and its default security rules reject a fixed one. Add this to `ema-values.yaml`:

```yaml
podSecurityContext:
  runAsUser: null
  runAsGroup: null
```

The image runs under any user ID.

## 5. Check that it works

1. The rollout finishes: `kubectl -n ema rollout status deployment/ema`. The pod is `Running` and ready, with no restarts.
2. FIPS mode is on: `kubectl -n ema exec deploy/ema -- cat /proc/sys/crypto/fips_enabled` prints `1`.
3. The EMA log (`kubectl -n ema logs deploy/ema`) shows that it built its trust store from the bundle: `Built trust store … from EMA_CA_BUNDLE=/ca/ca-bundle.pem with N certificate(s)`, where N is the number of CAs in the bundle.
4. The EMA log shows that it connected to the event broker in the connection file.
5. In Event Portal, run a scan of a managed event broker and check that it finishes.
6. If you use config push, push a small change and check that it shows up on the event broker.

## Settings

The values you're most likely to set. `values.yaml` lists them all, with comments.

| Value | Default | What it is |
| --- | --- | --- |
| `image.repository` | `registry.solace.com/solace/home-cloud-control-plane-fips/event-management-agent-fips` | Change it if you mirror the image |
| `image.tag` | the chart's `appVersion` | The FIPS EMA version |
| `imagePullSecrets` | `[{name: solace-registry}]` | Secret with the registry credentials |
| `connectionFile.secretName`, `.key` | `ema-config`, `ema.yml` | Secret with the connection file |
| `caBundle.secretName`, `.key` | `ema-ca`, `ca-bundle.pem` | Secret with the CA bundle; the chart sets `EMA_CA_BUNDLE` |
| `sempPasswords.secretName` | `ema-semp` | Secret with the SEMP passwords |
| `sempPasswords.brokers` | `[]` | For each name, EMA gets `<name>_SOLACE_SEMP_PASSWORD` from key `<name>` |
| `extraEnv`, `extraEnvFrom` | `[]` | Other environment variables, for example a proxy password |
| `port` | `8180` | Must match `server.port` in the connection file; the health checks use it |
| `probes.enabled` | `true` | Startup, liveness and readiness checks on `/actuator/health` |
| `resources` | 250m CPU and 1Gi memory requested, 2Gi memory limit | |
| `nodeSelector`, `tolerations`, `affinity` | none | Keep EMA on nodes in FIPS mode |
| `podSecurityContext` | non-root, user 1000, group 0 | On OpenShift, see above |

The chart always runs one pod and replaces it with `Recreate`: two pods of the same EMA must never run at once.

## Upgrades and changes

- **New EMA version:** find the chart version that installs it (step 4) and run `helm upgrade ema "$CHART" --version <chart version> -n ema -f ema-values.yaml`. If you set `image.tag`, change it too. The old pod stops before the new one starts.
- **CA change:** update the `ema-ca` Secret, then `kubectl -n ema rollout restart deployment/ema`.
- **New managed event broker:** download the new connection file from Event Portal and update `ema-config`. Add the event broker's SEMP password to `ema-semp` and its name to `sempPasswords.brokers`, then `helm upgrade`. If only Secrets changed, restart the pod instead.
- **Moving from a regular EMA to FIPS EMA:** don't carry over the old trust settings (`SSL_CERT_FILE`, a trust store in `JAVA_OPTS`, `CUSTOM_CA_CERTS_PRESENT`). If they stay, config push can keep using the old trust file while scans use the new bundle.
- **Remove EMA:** `helm uninstall ema -n ema`. The Secrets stay; delete them yourself.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Pod stays `Pending` | No node matches `nodeSelector`, or the requested CPU and memory don't fit | Check the node labels and `resources` |
| `ErrImagePull` or `ImagePullBackOff` | Missing or wrong registry credentials, or no access to the FIPS path | Check the `solace-registry` Secret and your access |
| `CreateContainerConfigError`: `couldn't find key … in Secret ema/ema-semp` | A name in `sempPasswords.brokers` has no key in the `ema-semp` Secret | Add the key, or fix the name |
| Pod stays in `ContainerCreating`; `kubectl -n ema describe pod` shows `FailedMount … secret "…" not found` | The connection file or CA bundle Secret doesn't exist, or has another name | Create it, or set `connectionFile.secretName` or `caBundle.secretName` |
| `CrashLoopBackOff`, and the log ends with `All hosts in the host list … are not resolvable` | EMA can't reach the event broker in the connection file | Check DNS and the network path from the cluster to that event broker |
| `CrashLoopBackOff`, and the log shows `Cannot start: EMA_CA_BUNDLE=… is not a PEM certificate bundle` (or `holds no certificates`) | The file in the `ema-ca` Secret isn't a PEM file of CA certificates | Fix the file and recreate the Secret |
| `PKIX path building failed` | The CA for that server is missing from the bundle | Add the CA, update the Secret, restart the pod |
| `No subject alternative DNS name matching … found` | EMA connects to a name that isn't in the server certificate's SAN | Reissue the certificate with that name, or connect to a name that is in the SAN |
| Every TLS connection fails: `Could not generate keypair for algorithm: X25519MLKEM768` | The Java TLS group limit is missing or overridden: the regular image, or a Java option that sets `jdk.tls.namedGroups` | Use the FIPS image, 1.9.13 or later, and don't set `jdk.tls.namedGroups` yourself |
| Config push fails with `Invalid provider configuration` | Certificate checking is turned off for the event broker (for example `SOLACEBROKER_INSECURE_SKIP_VERIFY=true`); the FIPS config push tools refuse that | Turn the check back on and add the event broker's CA to the bundle |
| Scan and config push fail for one event broker with a login error | Its SEMP password variable is missing or misnamed | Make the name in `sempPasswords.brokers` match the connection file exactly |
| Secret rejected: `metadata.annotations: Too long` | CA bundle too big for client-side `kubectl apply` | Use `kubectl create secret` or `kubectl apply --server-side`, or trim the bundle |

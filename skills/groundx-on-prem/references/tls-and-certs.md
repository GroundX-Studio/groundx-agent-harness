# TLS, Certificates, and Custom CAs

This file documents **how TLS and certificates fit into a GroundX deployment**: ingress TLS, backing-service TLS, OpenShift Route TLS, and the inert cluster-wide schema field.

The chart **does not** own the TLS authoring lifecycle. It exposes per-Ingress TLS references and selected backing-service trust values, but no cluster-wide certificate. Chart 0.2.7 has no general CA-bundle mount; the 0.2.8 chart line and later can mount one private CA bundle into every GroundX application workload (§ 3.2). This file describes the prereqs the deployer is responsible for.

For backing-service-specific TLS details (DB root CAs, OpenSearch certs), route to `services-prereqs.md` and `values-yaml.md` § 4. For the Secret-handling patterns that hold TLS material, route to `credentials.md` § 8.

## 1. TLS surfaces

A GroundX deployment touches TLS in four distinct ways. The same `tls` word means different things at each surface.

| Surface | What it protects | Who provisions the cert | Field path |
| --- | --- | --- | --- |
| **1. Ingress TLS** | External-client → cluster traffic. The TLS terminates at the ingress controller (ALB / NGINX / AKS AGIC). | Deployer (or cert-manager) provisions the cert Secret. The Ingress controller references it. | `<microservice>.ingress.tls[]` per chart-ingress block. |
| **2. Cluster-wide / in-cluster TLS** | Service-to-service inside the cluster. | Chart 0.2.7 has no supported cluster-wide TLS switch. Use a service mesh or another customer-controlled network layer. | `cluster.tls.existingSecret` is accepted by the schema but does not change rendered resources or mount a Secret. |
| **3. Backing-service TLS** | The application's outbound connection to the relational DB / OpenSearch / Redis / Kafka / object store. The cert lives outside the chart (in the backing service). | The backing-service operator or cloud provider (AWS RDS, Azure Database for MySQL, AWS OpenSearch). | `db.existing.rootCerts` / `db.rootCerts` / per-service equivalents. |
| **4. OpenShift Route TLS** | External traffic via OpenShift `Route` resources instead of standard `Ingress`. The chart auto-terminates at edge with `insecureEdgeTerminationPolicy: Redirect`. | OpenShift's certificate-management story (typically OpenShift's auto-managed router cert, optionally cert-manager). | Implicit — set `<microservice>.serviceType: Route` and the chart emits the Route with TLS termination. |

These are independent. A deployment can run cert-manager-issued ingress TLS, mTLS-disabled in-cluster, RDS-managed DB TLS, and have no Routes (non-OpenShift cluster). Or it can run pure OpenShift Routes everywhere. Pick the pattern per surface.

Security posture note: the chart supports the TLS surfaces above, but does not make
mutual TLS a native API requirement. If a customer requires mTLS, enforce it at the
ingress, service mesh, API gateway, Kafka/backing-service client configuration, or other
customer-controlled network layer.

## 2. Surface 1 — Ingress TLS

Every chart-managed Ingress (`groundx`, `layout.api`, `layoutWebhook`, `ranker.api`, `summary.api`, `extract.api`, `workspace.api`, `file`) supports the standard Kubernetes Ingress TLS shape:

```yaml
groundx:
  ingress:
    enabled: true
    ingressClassName: alb           # or nginx, azure-application-gateway, etc.
    hostName: api.mycorp.example.com
    tls:
      - hosts: [api.mycorp.example.com]
        secretName: groundx-tls-cert
```

The `secretName` references a `kubernetes.io/tls` Secret that **must already exist** in the GroundX namespace before the chart installs (or before the Ingress is reconciled).

### 2.1 Pattern A — cert-manager + Let's Encrypt (in-cluster ACME)

Most deployments. cert-manager is installed cluster-wide once and issues per-ingress certs from an `Issuer` or `ClusterIssuer`.

Setup outline:

1. Install cert-manager: `helm install cert-manager jetstack/cert-manager -n cert-manager --create-namespace`.
2. Create a `ClusterIssuer` for Let's Encrypt (HTTP-01 or DNS-01 solver).
3. Annotate the chart's `Ingress` to trigger cert-manager:
   ```yaml
   groundx:
     ingress:
       enabled: true
       annotations:
         cert-manager.io/cluster-issuer: letsencrypt-prod
       hostName: api.mycorp.example.com
       tls:
         - hosts: [api.mycorp.example.com]
           secretName: groundx-tls-cert    # cert-manager creates this
   ```
4. cert-manager watches the Ingress, requests a cert from Let's Encrypt, creates the `groundx-tls-cert` Secret. Rotation is automatic at the configured cert lifecycle.

### 2.2 Pattern B — cert-manager + private CA / corporate PKI

Same as Pattern A, but the `ClusterIssuer` points at a corporate CA (Vault PKI, Smallstep, HashiCorp Boundary, etc.) instead of Let's Encrypt. Useful for internal deployments where Let's Encrypt isn't reachable.

### 2.3 Pattern C — manually-issued static cert

For air-gapped deployments or one-off TLS:

```sh
kubectl create secret tls groundx-tls-cert \
  --cert=path/to/cert.crt --key=path/to/cert.key \
  -n eyelevel
```

Then reference it in `<microservice>.ingress.tls` as in § 2. Rotation is manual: re-`create` (or `apply` with `--dry-run=client -o yaml`) when the cert expires.

### 2.4 Pattern D — TLS terminated at the LoadBalancer

When using cloud-provider TLS termination (ACM cert on an AWS ALB, Application Gateway listener on AKS), the chart's Ingress doesn't manage the cert — the cloud provider does. Use the ingress controller's annotations to attach the cloud cert:

```yaml
groundx:
  ingress:
    enabled: true
    ingressClassName: alb
    annotations:
      alb.ingress.kubernetes.io/certificate-arn: arn:aws:acm:<region>:<account>:certificate/<id>
      alb.ingress.kubernetes.io/listen-ports: '[{"HTTPS":443}]'
      alb.ingress.kubernetes.io/scheme: internet-facing
```

No `tls:` block needed in this case; the ACM cert is attached at the AWS layer.

## 3. Surface 2: Cluster-wide / in-cluster TLS

Chart 0.2.7 accepts `cluster.tls.existingSecret` in the schema, but no template reads it. No workload mounts the named Secret, and setting it does not change rendered resources.

Do not use this field to satisfy an in-cluster TLS requirement. Enforce service-to-service TLS with a service mesh, API gateway, or another customer-controlled network layer. Configure ingress and backing-service trust through their supported fields in §§ 2 and 4.

### 3.2 Custom CA bundle

If the cluster uses a custom CA that issues *external* certs (e.g., a corporate Vault PKI), GroundX pods may need to trust that CA for outbound calls (to backing services, LLM endpoints, etc.). The chart does not have a single `customCABundle` field — instead:

- For DB outbound TLS: set `db.existing.rootCerts` to the PEM bundle (see § 4.1).
- For other outbound destinations on chart 0.2.7: chart 0.2.7 has no general CA-bundle mount. Use certificates already trusted by the workload image, a service mesh or proxy, or a reviewed chart change.
- For other outbound destinations on the 0.2.8 chart line and later: set `fileAccess.caSecretName` to the name of a Secret whose key `ca.crt` holds a complete PEM bundle, meaning the public root CAs plus your private CA. The key sits under `fileAccess` but does not need file access enabled. The chart mounts the bundle at `/var/run/groundx/file-access/ca.crt` and sets `SSL_CERT_FILE` to that path in every GroundX application workload, including the metrics server and the database migration Job, with file access on or off. From the 0.3.0 chart, every workload that gets the CA also gets `REQUESTS_CA_BUNDLE` set to the same path, so Python `requests` clients, including summary-inference's page-image fetch, trust only that bundle. Create the Secret in the chart namespace before the install or upgrade that sets the value. A missing Secret or `ca.crt` key makes the install or upgrade fail. On a fresh install the pods do not start. On an upgrade the pre-upgrade schema-migration Job mounts the Secret first, so its pod is expected not to start, the upgrade fails at that hook, and the running pods stay on the previous revision. The `ca.crt` key must hold the complete bundle, not only the private CA: some clients in the GroundX Python services trust only that file once `SSL_CERT_FILE` is set, so a private-CA-only bundle breaks LLM calls (httpx 0.28.1) and public S3 uploads (minio 7.2.20). That behavior was observed in the extract image, not in a chart deployment (GX-130 ticket comment, 2026-10-26). The GroundX Go services load it as their system trust. Do not assume every Python client in the GroundX workers honors `SSL_CERT_FILE`. The `ai-server` Redis clients do (§ 4.3); test every other Python connection before relying on it.

Start from a public root bundle, such as `/etc/ssl/certs/ca-certificates.crt` copied from a GroundX Go image or your OS's Mozilla-derived bundle. Append your CA's PEM to a copy of it named `ca-bundle.pem`, then create the Secret:

```sh
kubectl create secret generic <ca-secret-name> --from-file=ca.crt=ca-bundle.pem -n <namespace>
```

To tell whether a chart has this behavior, render the metrics Deployment with file access off and count `SSL_CERT_FILE`:

```sh
helm template probe <chart> --set fileAccess.enabled=false --set fileAccess.caSecretName=probe-ca --set metrics.enabled=true --show-only templates/app/metrics.yaml | grep -c SSL_CERT_FILE
```

A count of 1 means the chart has this behavior. A count of 0, or a render error, means it does not; chart 0.2.7 rejects the key. Checking only that the chart accepts the key is not enough: 0.2.8 charts built before this behavior accept `fileAccess.caSecretName` but mount it only when file access is enabled, and never in the metrics Deployment. Pipe the render straight into `grep`, because it includes the chart-generated `metrics-tls` private key; do not save or print it.

To tell whether a chart also sets `REQUESTS_CA_BUNDLE`, render the same way and count it:

```sh
helm template probe <chart> --set fileAccess.enabled=false --set fileAccess.caSecretName=probe-ca --set metrics.enabled=true --show-only templates/app/metrics.yaml | grep -c REQUESTS_CA_BUNDLE
```

A count of 1 means the chart sets it; the `SSL_CERT_FILE` probe alone does not show this. A count of 0 means self-hosted summaries with page images fail against a private CA, and the document's summary stage reads `unavailable`. Pipe the render straight into `grep` here too.

### 3.3 Ask which CA issued each operator-run endpoint

For each TLS endpoint the operator runs or manages, ask whether its certificate comes from a public CA or a private CA. An external Redis set through `cache.existing` with `ssl: true`, through the ranker-only override `ranker.cache` with `ssl: true`, or a separate metrics Redis through `cache.metrics.existing` with `ssl: true` comes first; an external OpenSearch, an external MinIO and an off-cluster summary engine `baseUrl` follow the same flow. The database is not part of this flow: its CA goes in `db.existing.rootCerts` (§ 4.1). Do not guess the answer from the hostname.

**Public CA:** nothing to add to the bundle.

**Private CA:** ask the operator for the CA certificate file. It holds the certificate only; never ask for or accept a private key. On the 0.2.8 chart line and later, add the operator's CA to a complete bundle built as in § 3.2 (the public roots plus the private CA), save it as the key `ca.crt` of the Secret named by `fileAccess.caSecretName`, and do that after the render probe in § 3.2 passes. Creating or changing that Secret changes the cluster, so show the command and run it only after the operator approves.

**The install already sets `fileAccess.caSecretName`:** append the CA to the existing bundle; never replace it. `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` replace the image's default bundle for every client that reads them, so a bundle that loses the public roots or an earlier private CA breaks the connections it used to cover.

```sh
kubectl get secret <ca-secret-name> -n <namespace> -o jsonpath='{.data.ca\.crt}' | base64 -d > ca-bundle.pem
```

Append the operator's CA file to the end of `ca-bundle.pem` on a new line, and confirm the file still holds every certificate it held before. Then write the bundle back through a patch file, because a complete bundle is larger than the 128 KB that Linux allows for one command-line argument. The file holds `{"data":{"ca.crt":"<base64 of ca-bundle.pem on one line>"}}`; for example, `printf '{"data":{"ca.crt":"%s"}}' "$(base64 < ca-bundle.pem | tr -d '\n')" > ca-patch.json` writes it (`printf` is a shell builtin, so the limit does not apply to it). Patch the Secret from that file:

```sh
kubectl patch secret <ca-secret-name> -n <namespace> --type merge --patch-file ca-patch.json
```

Then restart every GroundX application pod (§ 6). Updating the Secret and restarting the pods change the cluster: show both commands and run them only after the operator approves.

**No CA file:** say so and stop that step. Ask the operator to get the CA certificate from whoever issued the endpoint's certificate. Never generate a CA or a server certificate for an endpoint the harness does not run, and never offer to turn certificate verification off, skip it for one endpoint, or change an endpoint's `ssl` setting to get past a certificate error. A CA does not fix an expired certificate or one issued for a different hostname; the endpoint owner must replace it (§ 4).

## 4. Surface 3 — Backing-service TLS

The chart connects to five backing services. Each has its own TLS story.

Any operator-supplied TLS endpoint (an external Redis set through `cache.existing` with `ssl: true` (or `ranker.cache` or `cache.metrics.existing` with `ssl: true`), an external OpenSearch at `search.existing.url`, or a summary engine `baseUrl` that points off-cluster) must present a certificate that the container's system CA bundle trusts, issued for the exact hostname in the configured address: GroundX services that verify these connections reject a self-signed, privately issued, expired, or mismatched certificate, and chart 0.2.7 has no field that adds a CA to that bundle (§ 3.2). On the 0.2.8 chart line and later, `fileAccess.caSecretName` replaces that bundle with a complete bundle you supply, so a private CA you add to it is trusted (§ 3.2).

Bundled in-chart Redis and MinIO connect without TLS inside the cluster, and services with public-CA certificates are already trusted, so neither needs a CA. Customer ingest, crawl and callback URLs are checked the same way by services that verify them. A CA in the bundle does not fix an expired or wrong-hostname certificate; the endpoint owner must replace it. For who must act before upgrading, see `upgrades.md` § 2.1.

### 4.1 Relational DB (MySQL / RDS / Azure Database)

When the DB is external (Mode 1 / Mode 3) and requires TLS:

```yaml
db:
  existing:
    ro: <rds-endpoint>.<region>.rds.amazonaws.com
    rw: <rds-endpoint>.<region>.rds.amazonaws.com
    port: 3306
    rootCerts: |
      -----BEGIN CERTIFICATE-----
      <root CA PEM bundle>
      -----END CERTIFICATE-----
```

**When required:** AWS RDS / Azure Database for MySQL with `require_secure_transport=ON`, or an RDS Proxy with Require Transport Layer Security on. Without `rootCerts`, GroundX connects without TLS, and a server with `require_secure_transport=ON` or a proxy that requires TLS rejects the connection.

**Where to get the cert:**
- AWS RDS, direct connection: the RDS CA bundle (global-bundle.pem, or the bundle for your Region) from [Using SSL/TLS with RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.SSL.html).
- AWS RDS Proxy: the Amazon Trust Services root CAs, all in one PEM, per [RDS Proxy concepts, TLS/SSL](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/rds-proxy.howitworks.html). See `services-prereqs.md` § 3.2 for the rest of the RDS Proxy setup.
- Azure Database for MySQL: download the DigiCert Global Root G2 PEM (canonical in `values.aks.yaml` of the upstream repo).
- Google Cloud SQL: download from the Cloud SQL instance's "Connections" tab.

For bundled in-cluster Percona (Mode 2), the chart's `db.rootCerts` top-level field accepts a TLS root CA used to verify the bundled DB's cert. This is rarely needed for Mode 2 because the chart's DB cert is trusted by chart-managed pods automatically.

### 4.2 OpenSearch / Retrieval DB

When OpenSearch is external (Mode 1 / Mode 3) and uses HTTPS:

- The chart connects via `search.existing.url` (HTTPS URL).
- Chart 0.2.7 has no OpenSearch CA-bundle field or general Secret-file mount. On chart 0.2.7, a self-signed or private-CA endpoint therefore needs trust supplied outside the current values surface, such as the workload image, a service mesh or proxy, or a reviewed chart change. On the 0.2.8 chart line and later, add its CA to the bundle in `fileAccess.caSecretName` (§ 3.2).
- For AWS OpenSearch managed, the public AWS root CA is already trusted by the chart's pods; no additional setup needed.

When the chart deploys OpenSearch (the `opensearch/opensearch` Helm release), the first chart release after 0.2.9 runs it on operator-supplied certificates; 0.2.9 and earlier run the image's demo security configuration:

- **Chart-deployed OpenSearch:** the operator supplies the certificates. Secret `opensearch-tls` holds `ca.crt`, `node.crt` and `node.key`; the node certificate has subject `CN=opensearch-node` and the subject alternative name `<serviceName>-cluster-master.<namespace>.svc.cluster.local` (default `opensearch-cluster-master.<namespace>.svc.cluster.local`). The admin certificate has subject `CN=gx-opensearch-admin` and stays with the operator. GroundX trusts this OpenSearch through the `ca.crt` in `opensearch-tls`: from the first chart release after 0.2.9 the chart mounts only that key into the GroundX services, so there is no separate CA step. `search.caSecretName` names a different Secret whose `ca.crt` is that CA, for OpenSearch only. Both need `groundx` and `process` images from that release; images from 0.2.8 to 0.2.9 ignore them and check OpenSearch against the `fileAccess.caSecretName` bundle (§ 3.2), so while you run them add the CA that signed `node.crt` to that bundle. Install steps: `services-operators.md` section 5.1.
- **Retired Terraform application installer (`terraform/groundx-operator`):** retired on November 4, 2025 and not a supported install path; install GroundX with the Helm chart. Only `terraform/aws/` (AWS infrastructure provisioning) remains supported. The legacy code left in the repository installs OpenSearch on the image's demo security configuration, and these steps do not apply to it.

### 4.3 Cache / Redis

When Redis is external (Mode 1 / Mode 3) with TLS:

```yaml
cache:
  metrics:
    enabled: false
  existing:
    addr: <redis-endpoint>.example.com
    port: 6380
    ssl: true
```

`cache.existing.ssl: true` triggers the application's TLS dial. The ranker-only override `ranker.cache` (read when `ranker.cache.addr` is set, for the ranker's broker and result store) has its own `ssl`: set `ranker.cache.ssl: true` for a TLS ranker cache, and the same CA flow applies. Chart 0.2.7 has no CA-bundle mount for Redis (§ 3.2), so a self-signed or private-CA Redis certificate cannot be trusted through values. On the 0.2.8 chart line and later, add the Redis CA to the bundle in `fileAccess.caSecretName` (§ 3.2); ask which kind of CA issued the certificate first (§ 3.3).

From the 0.2.8 chart line, the `ai-server` layout, ranker and summary services, both the APIs and the workers, verify the certificate chain and host name of a `rediss://` Redis, for both the broker and the result store, whether it is set through `cache.existing` or, for the ranker, through `ranker.cache`. Trust comes from the system default locations, so the `SSL_CERT_FILE` that `fileAccess.caSecretName` sets reaches these clients and no other chart field is needed. An untrusted, mismatched or expired certificate fails with `certificate verify failed` and nothing is queued, and no setting turns the verification off. The `ai-server` API and Celery worker pods stay Ready even when they cannot connect, so after an upgrade check the layout, ranker and summary logs for `certificate verify failed`, and the `workspace-*` pod logs too when the selected workspace runner image verifies the Redis certificate. The `ai-server` status client of a separate metrics Redis (`cache.metrics.existing` with `ssl: true`) also verifies the certificate, through the default of the Redis client library (redis-py 6.x in the 0.2.8 images, which also checks the host name), so a private CA there needs the same bundle. Plain `redis://` connections, including the bundled Redis, are unchanged. A workspace runner image built with Redis certificate verification verifies a `rediss://` broker and result backend the same way and reads the same `SSL_CERT_FILE`, and it stops at startup when a `workspace.celeryBrokerUrl` or `workspace.celeryResultBackend` URL carries an `ssl_*` option in its query. Earlier workspace runner and `extract` images did not verify, and which images carry verification depends on the release, so check the `extract` and workspace runner images selected for the release before describing the connection as verified end to end.

With only `cache.existing` set, the metrics server's Redis session still points at the bundled `cache-metrics` host without TLS, and the chart does not deploy that host (`cache.metrics.enabled` defaults to `true`). For one shared external Redis, set `cache.metrics.enabled: false`: the metrics server then inherits the `cache.existing` address, port, cluster mode and TLS setting, and `cache.password` and `cache.username`. To keep a separate metrics entry, set `cache.metrics.existing` with `addr`, `port`, `isCluster` and `ssl`, and set `cache.metrics.password`, plus `cache.metrics.username` for an ACL user, when Redis requires authentication. While `cache.metrics.enabled` is `true`, the metrics session takes credentials only from `cache.metrics.password` and `cache.metrics.username`, not from `cache.password` or `cache.username`.

Chart 0.2.7 renders an existing Redis in cluster mode unless `cache.existing.isCluster: false` is set. In cluster mode, services that verify the connection check each node at the endpoint the cluster announces, not only at `cache.existing.addr`: every node endpoint announced as a hostname must be a hostname the certificate covers, and a cluster that announces bare IP addresses passes certificate verification only if the certificate carries a matching IP subject alternative name (IP SAN) for each announced node.

For AWS ElastiCache or Azure Cache for Redis without cluster mode (`cache.existing.isCluster: false`), the public CA is already trusted once the operator confirms the certificate comes from it (§ 3.3). Verification against ElastiCache was not tested in either mode, and for cluster mode whether the node endpoints it announces pass this check has not been verified, so run a connection test before upgrading and before relying on it.

### 4.4 Kafka / Stream

When Kafka is external with TLS:

```yaml
stream:
  existing:
    domain: <kafka-broker>.example.com
    port: 9093
```

The chart's Kafka client connects to the configured broker and port, but chart 0.2.7 has no Kafka keystore, truststore, or general Secret-file mount. Private-CA TLS, mTLS, and SASL/SCRAM therefore require an application-supported environment contract verified separately, a service mesh or proxy, or a reviewed chart change.

For SQS (the alternative queue backend), TLS is implicit (HTTPS endpoint).

### 4.5 Object store (S3 / MinIO)

S3 (Mode 3) uses HTTPS by default; the public AWS root CA is trusted by the chart's pods. No deployer action needed.

For external MinIO (Mode 1) with self-signed / custom-CA TLS, chart 0.2.7 has no CA-bundle mount either (§ 3.2), so the certificate cannot be trusted through values. On the 0.2.8 chart line and later, add its CA to the bundle in `fileAccess.caSecretName` (§ 3.2), then test uploads and reads, because not every Python client is known to honor `SSL_CERT_FILE`.

For the in-cluster MinIO AIStor store (Mode 2), traffic stays inside the cluster, and the AIStor values turn TLS off (`services-operators.md` § 4.2).

## 5. Surface 4 — OpenShift Route TLS

On OpenShift, set `<microservice>.serviceType: Route` and the chart emits a `Route` resource with TLS termination:

```yaml
spec:
  tls:
    insecureEdgeTerminationPolicy: Redirect
    termination: edge
```

(Source: `src/groundx/templates/_helpers/elements/interface.tpl` line 61.)

**Edge termination:** the OpenShift router terminates TLS at the edge and routes plain HTTP to the chart's pods inside the cluster. The router uses OpenShift's default wildcard cert unless the Route specifies its own.

**Override the cert:** to use a custom cert per Route, the deployer adds the cert fields to the Route resource via OpenShift's `oc patch route` after install. The chart does not expose per-microservice Route cert overrides in values.yaml.

**Redirect HTTP → HTTPS:** baked in via `insecureEdgeTerminationPolicy: Redirect`. Clients that hit the HTTP endpoint get a 302 to HTTPS.

## 6. Rotation

| Surface | Rotation source | Procedure |
| --- | --- | --- |
| Ingress TLS (cert-manager) | Automatic | cert-manager re-issues before expiry; updates the Secret in place. Ingress controllers (NGINX, ALB) pick up the new cert automatically. No pod restart needed. |
| Ingress TLS (manual) | Deployer | `kubectl create secret tls --dry-run=client -o yaml ... | kubectl apply -f -` to replace the Secret. Ingress controller picks up. |
| Cluster-wide TLS | Customer-controlled network layer | Follow the service mesh or gateway rotation procedure. `cluster.tls.existingSecret` does not mount or rotate certificates. |
| DB rootCerts | AWS / Azure / GCP (per-provider rotation) | When the cloud provider rotates the root CA (rare, on multi-year cadence), update `db.existing.rootCerts` in values.yaml and re-apply: `helm upgrade --install groundx ./src/groundx -f values.<env>.yaml`. Restart application pods. |
| OpenShift Route cert | OpenShift router | OpenShift manages the router's wildcard cert. Per-Route certs are deployer-managed. |
| Private CA bundle (`fileAccess.caSecretName`, 0.2.8 chart line and later) | Operator | Update `ca.crt` in the Secret, then restart every GroundX application pod, metrics included. Go loads the bundle once per process, and no chart template watches the Secret, so pods do not restart on their own. |
| OpenSearch certificates | Operator | Same CA (node certificate renewal): update `opensearch-tls` and restart `opensearch-cluster-master`. New CA: first put both the old and the new CA in the `ca.crt` GroundX trusts for OpenSearch: `opensearch-tls`, or the `search.caSecretName` Secret when it is set (the `fileAccess.caSecretName` bundle with images from 0.2.8 to 0.2.9). Restart `groundx` and then `process`. Then update `opensearch-tls` with a node certificate the new CA signed, keeping both CAs in its `ca.crt`, and restart `opensearch-cluster-master`. Issue a new operator admin certificate with the same subject (`CN=gx-opensearch-admin`) from the new CA before you remove the old one. Finally remove the old CA, restart `opensearch-cluster-master` if you changed `opensearch-tls`, then restart `groundx` and then `process`; from the bundle, only once nothing else trusted through it, such as Redis or object storage, still uses it. Mounted Secrets refresh only eventually, and the search client is built at startup, so a restart is what makes each pod reread the files. |
| Backing-service CA bundles | Operator or cloud provider | Update the supported per-service trust value or the customer-controlled trust layer, then roll affected application pods when that mechanism loads trust at startup. |

Ingress-controller-managed Secret rotation follows the controller's behavior. Application trust material supplied through values or a customer-controlled mount generally requires rolling the affected pods unless that mechanism documents live reload.

## 7. Common mistakes

| Mistake | What goes wrong | Fix |
| --- | --- | --- |
| Set `cluster.tls.existingSecret` expecting cluster-wide TLS | The value is accepted but has no rendered effect, leaving the requirement unmet. | Configure a service mesh or another customer-controlled TLS layer. |
| Use Let's Encrypt with HTTP-01 solver on an internal-only LoadBalancer | ACME challenge can't reach the LB; cert issuance fails. | Switch to DNS-01 solver, or use a private CA via cert-manager. |
| Forget `db.existing.rootCerts` on RDS with `require_secure_transport=ON`, or on an RDS Proxy that requires TLS | GroundX connects without TLS and the server or proxy rejects it, so app pods fail to connect to DB | Set `db.existing.rootCerts` to the RDS CA bundle for direct RDS, or to the Amazon Trust Services root CAs for RDS Proxy (see § 4.1). |
| Rotate application trust material without reloading affected pods | Pods can continue using the old trust state | Follow the supplying mechanism's reload procedure; roll the affected deployment when it loads trust only at startup. |
| Mix Ingress TLS + LoadBalancer TLS termination | TLS double-termination or hostname mismatch | Pick one: either chart `Ingress` with cert references, or cloud LB with ACM/Key Vault cert. Don't both. |
| Use a wildcard cert with an Ingress that requires SAN matching | TLS handshake fails | Ensure the cert's SAN list includes the chart's exact hostname. |
| OpenShift Route with custom cert never gets applied | The cert override has to be done via `oc patch route` post-install — the chart doesn't render it. | Apply the Route cert manually after `helm install`. |
| Forget to set `cache.existing.ssl: true` on TLS-enabled external Redis | Connection fails on TLS handshake | Set `cache.existing.ssl: true`. |

## 8. What this file does not cover

- **Generic cert-manager / Let's Encrypt setup** → consult upstream cert-manager documentation. This file only describes how the chart integrates.
- **Field-level reference for the inert `cluster.tls.existingSecret`, `<microservice>.ingress.tls[]`, and `db.existing.rootCerts`** → `values-yaml.md` § 3 (cluster), § 4.2 (db), § 5.10 (common ingress shape).
- **Secret-handling patterns that hold TLS material** (Sealed Secrets, ESO, SOPS) → `credentials.md` § 5–§ 8.
- **OpenShift Route quirks beyond TLS** → `openshift.md`.
- **NetworkPolicy authoring (which traffic to allow)** → `troubleshooting.md` and `architecture.md` § 4.
- **Architectural rationale for TLS at the trust-boundary level** → `groundx-architecture/references/identity-and-trust.md` § 6.

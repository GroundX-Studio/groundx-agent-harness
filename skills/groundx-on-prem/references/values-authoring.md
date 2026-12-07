# values.yaml Authoring — Discovery Questionnaire

This file is the **first-entry workflow for producing a values.yaml**. The agent runs the discovery questionnaire below *before* emitting any chart configuration. Every question pins one or more fields the agent will set; every answer narrows the next set of questions; the exit gate at the end gates emission until every question has an answer.

For the field reference the questionnaire pins fields *into*, route to `values-yaml.md`. For the install ordering that consumes the produced values.yaml, route to `install-flow.md`. For backing-service decision logic per question, route to `services-prereqs.md`.

## 1. Workflow contract

**Before producing any values.yaml**, the agent:

1. Walks every question group in § 3 with the user (or with the requesting agent).
2. Records every answer. Marks any question that cannot be answered as "blocking" and asks the user to resolve before continuing.
3. After every question has an answer, runs the validation gate in § 5.
4. Only then emits values.yaml using the field shapes documented in `values-yaml.md`.
5. Emits the file in two parts: a main `values.<env>.yaml` and a `values.<env>.secret.yaml` companion (or refers credentials to a Kubernetes Secret per § 8 of `values-yaml.md`).

**Misuse cases to refuse:**

- "Generate a values.yaml for an AWS EKS deployment" with no further context → refuse; ask the questionnaire.
- "Fill in the defaults and let the deployer override later" → refuse; chart defaults assume context the agent cannot guess (mode, GPU availability, summary engine, backing-service modes).
- "Copy values.customer.yaml and change the names" → refuse unless the requesting agent has explicitly confirmed an archetype match (§ 4); customer-specific values files are not canonical templates.

Customer-specific upstream values files are internal verification aids only. Do not surface those file names in user-facing output unless the user explicitly asks about upstream source files; use the sanitized templates in `examples/` for external examples.

## 2. How to use this file

The questionnaire in § 3 is **canonical**. Walk every group in order — earlier answers narrow the option space for later ones (e.g., "no GPU available" forces "external summary engine" in § 3.4).

The archetypes in § 4 are **worked examples**, not shortcuts. When a deployment matches an archetype exactly, the agent can collapse several questions by referencing the archetype's pre-canned answers — but the agent must still confirm each answer with the user, not assume it.

Per-question annotation in § 3 shows: the answer's implication, the exact values.yaml fields it pins, cross-field constraints, gotchas. Match the level of detail to the question — never skip the implication just because the question seems obvious.

## 3. The questionnaire

### 3.1 Target platform

**Q:** Where is GroundX going to run?

| Option | Implication | Fields pinned |
| --- | --- | --- |
| AWS EKS | Cloud-managed equivalents available; AWS Load Balancer Controller for ingress; IRSA for workload identity; EFS or EBS CSI for storage. | `cluster.type: eks`. Often paired with `serviceAccount.name` bound to an IAM role. |
| Azure AKS | Azure-managed equivalents available; Application Gateway Ingress Controller (AGIC) or NGINX for ingress; Workload Identity for workload identity; Azure Files (RWX) or managed disks (RWO) for storage. The NVIDIA GPU Operator needs `runtimeClass: nvidia-container-runtime` on AKS. | `cluster.type: aks`. |
| Google GKE | GCP-managed equivalents available; GKE-native ingress; Workload Identity Federation for workload identity. | `cluster.type: gke`. |
| Red Hat OpenShift | OpenShift Route for ingress (not standard `Ingress` resource); OpenShift Container Storage or external CSI for storage; SCC constraints affect Chainguard image fit. | `cluster.type: openshift`. Often paired with `serviceType: Route` on exposed microservices. |
| Generic Kubernetes (on-prem) | Deployer-supplied ingress controller; deployer-supplied StorageClass; no workload-identity defaults; usually paired with operator-deployed-dedicated backing services. | `cluster.type: ""` or unset. |
| Minikube / kind (dev) | Single-node; everything bundled; GPU usually unavailable; ingress via `minikube tunnel` or NodePort. | `cluster.type: minikube`. |
| Air-gapped on-prem | Same as generic Kubernetes plus image-registry mirroring, getting the model weights on-cluster, and an NVIDIA GPU Operator offline install. **Model-weight mirroring is not the same shape as image mirroring:** the fetch host is hardcoded and there is **no values-based source override**, so the options are pre-seeding the model-cache PVC (follow `references/air-gapped.md` § 6.5 for the Gemma 4 upgrade), intercepting `upload.groundx.ai` with internal DNS and trusted TLS, or patching the chart. | `cluster.type: ""` plus `cluster.imagePullSecrets` for mirror, plus per-microservice `image` overrides. Nothing configures the weight source. |

**Cross-field implications:** Platform choice cascades into § 3.7 (security: Chainguard images often paired with OpenShift / on-prem), § 3.8 (identity: IRSA only on EKS, Workload Identity on AKS / GKE), and § 3.11 (node-group scheme: defaults assume EKS-style labels).

**Gotchas:** On AKS, the NVIDIA GPU Operator chart needs `runtimeClass: nvidia-container-runtime` instead of the default `nvidia`. On OpenShift, anyuid / privileged SCCs may be needed for non-Chainguard images.

### 3.2 Deployment mode

**Q:** Is this a full GroundX deployment, or ingest-only?

| Option | Implication | Fields pinned |
| --- | --- | --- |
| Full platform | Default. Ingest + retrieval / RAG. All microservices deploy. | `mode: "all"` (or omit). |
| Ingest-only | Upstream ingest pipeline only; no retrieval. The retrieval DB (OpenSearch) is **not required**; many microservices can be disabled. Common for benchmarking, sizing runs, or upstream-only deployments that hand off to a separate retrieval cluster. | `mode: ingest`. Often paired with `search.enabled: false` and many `<microservice>.enabled: false`. From the first chart release after 0.2.7, no search password needs to be set in `mode: ingest` and the chart renders none (published 0.2.7 and earlier still render the defaults). |

**Cross-field implications:** `mode: ingest` collapses § 3.5.4 (retrieval DB) — that question becomes optional. It does not, by itself, disable extraction or workspace.

### 3.3 GPU availability + budget

**Q:** Are NVIDIA GPUs available in the target cluster?

| Option | Implication | Fields pinned |
| --- | --- | --- |
| Yes, 24 GB+ per GPU available, multiple GPUs | Self-hosted summary stack is viable: the default summary values need a 48 GB GPU, and a 24 GB card runs one copy with the values in `cluster-requirements.md` § 2.3. Layout, ranker, and summary inference all run on GPU. | No specific field; informs § 3.4. |
| Yes, smaller GPUs (e.g., T4 16 GB) | Self-hosted summary stack is **not** viable at the default values, which are sized for a 48 GB GPU; the single-copy values were tested only on a 24 GB card. Layout and ranker can still run. | Forces § 3.4 to "external LLM". |
| No GPUs available | Forces all inference to external services. Significant cost-and-trust-boundary implications. | Forces § 3.4 to "external LLM"; `summary.api.enabled: false`, `summary.inference.enabled: false`. layout must be moved to CPU via the **two-part** change in § 3.11 (`layout.inference.deviceType: cpu` **plus** retargeting off `eyelevel-gpu-layout`) — `deviceType` alone leaves the pod on the GPU node group, and performance is degraded. `ranker.inference` is not architecturally supported on CPU for production. |

**Cross-field implications:** No GPUs → forced external summary + degraded layout + unsupported ranker. The agent should surface this trade-off explicitly to the user before continuing.

**Host RAM, not just VRAM.** A GPU node also needs host RAM above a per-group floor (ranker 30 GB, layout 12 GB, summary 30 GB — `cluster-requirements.md` § 2.3); size the instance for both, not VRAM alone.

**Gotchas:** `cluster.hasMig` is accepted by the schema in chart 0.2.7 but does not change rendered resources or scheduling. Configure MIG profiles through the NVIDIA operator, then set workload resource keys and placement explicitly. Spot instances are not recommended for the inference tier because pre-emption loses in-flight work.

### 3.4 Summary engine choice

**Q:** Where does summary generation run?

| Option | Implication | Fields pinned |
| --- | --- | --- |
| Self-hosted (Gemma 4 E4B, default) | Requires GPU per § 3.3. The default values need a 48 GB GPU; a 24 GB card runs one copy with the `cluster-requirements.md` § 2.3 values. No document content leaves the cluster on summary generation. | `summary.api.enabled: true`, `summary.inference.enabled: true`, `summary.inference.model.name`, `summary.inference.deviceUtilize`. |
| External — OpenAI | Document content leaves cluster on every summary call. Outbound API key required. Allow egress to `api.openai.com`. | `summary.api.enabled: false`, `summary.inference.enabled: false`, `summary.existing.serviceType: openai`, `summary.existing.apiKey`, `engines.default.engineId`. |
| External — OpenAI-base64 | Same as OpenAI but base64-encodes image data in-request vs URL. Use when the model endpoint can't reach the cluster's storage. | `summary.existing.serviceType: openai-base64`, `engines.default.engineId`. |
| External — Azure OpenAI | Same trust-boundary implications as OpenAI; Azure-hosted endpoint. | `summary.existing.serviceType: azure`, `summary.existing.url`, `summary.existing.apiKey`, `engines.default.engineId`. |
| External — DeepInfra (or any other OpenAI-compatible endpoint) | On chart 0.2.7 any `serviceType` other than `eyelevel` makes the engine external; the URL is required because the runtime has no built-in endpoint for `deep-infra`. | `summary.existing.serviceType: deep-infra` (passes through to runtime), `summary.existing.url` (**required**), `summary.existing.apiKey`, `engines.default.engineId`. See `references/engines.md` § 3.5. |
| ⚠ Not an external option: `serviceType: eyelevel` | `eyelevel` is the chart's *default* `summary.existing.serviceType` — it triggers self-hosted, not external. Don't pick this expecting an EyeLevel-hosted endpoint. | See `references/engines.md` § 3.6. |

**Cross-field implications:** On chart 0.2.7 every external option needs `engines.default.engineId`, or the render fails. External summary removes the need for the `eyelevel-gpu-summary` node group entirely. Document content crossing the cluster boundary is a trust-boundary event — note for the user. See `groundx-architecture/references/summary-service.md` § 6 for the full trust framing.

**Gotchas:** Test with the chart-default model first; switch engine afterward. Different engines have different output shape and latency profiles — answer-quality is not guaranteed equivalent across engines.

### 3.5 Backing services — one decision per service

For each of the five backing services, ask: existing in-house, chart-deployed dedicated, or cloud-managed equivalent? See `services-prereqs.md` § 2 for the three-mode decision rubric.

#### 3.5.1 Object Store (file)

| Option | Fields pinned |
| --- | --- |
| Existing customer-managed (in-house S3-compatible) | `file.enabled: false`, `file.bucketName`, `file.existing.url`, `file.existing.serviceType: minio` (or `s3` if S3-compatible, or `s4` for S4 at `http://<s4-service>.<namespace>.svc.cluster.local:7480` on a new install, with `file.existing.region` left unset; an existing MinIO store moving to S4 keeps its current URL — see `service-substitution.md` § 4.3.1). Credentials via `file.username` / `file.password` or `cluster.secrets`-referenced Secret. |
| Chart-deployed dedicated (MinIO AIStor) | `file.enabled: true`, `file.bucketName`, `file.username` / `file.password`. The AIStor operator and object store must be installed before GroundX (see `services-operators.md` § 4). **Mode 2 constraint:** `file.username` / `file.password` must equal the object store's root credentials in Secret `minio-tenant-env-configuration` (documented in `services-operators.md` § 4, not restated here). |
| Cloud-managed (AWS S3 / equivalent) | `file.enabled: false`, `file.bucketName`, `file.existing.url`, `file.existing.region`, `file.existing.serviceType: s3`. Credentials via `file.username` / `file.password`, `cluster.secrets`-referenced Secret, or IRSA on `serviceAccount.name`. |

**Cross-field implications:** S3 on EKS strongly prefers IRSA over inline keys. Mode-1 in-house S3-compatible at non-default port → set `file.existing.port`.

#### 3.5.2 Process Metadata DB (db)

| Option | Fields pinned |
| --- | --- |
| Existing customer-managed (in-house MySQL) | `db.enabled: false`, `db.dbName`, `db.existing.ro` / `db.existing.rw` / `db.existing.port`, `db.username` / `db.password`, `db.privilegedUsername` / `db.privilegedPassword`. If TLS, `db.existing.rootCerts`. |
| Chart-deployed dedicated (Percona operator) | `db.enabled: true`, `db.dbName`, `db.privilegedUsername`, `db.privilegedPassword`. Percona operator must be pre-installed. **Mode 2 constraint:** `db.privilegedUsername` / `db.privilegedPassword` must equal the Percona operator's seeded root username/password (documented in `services-operators.md` § 3) — these are dev-only seed defaults; override both sides for production. |
| Cloud-managed (AWS RDS / Azure Database for MySQL) | `db.enabled: false`, `db.dbName`, `db.existing.ro`/`rw`/`port`, credentials + `db.existing.rootCerts` (required when `require_secure_transport=ON`). |

**Gotchas:** RDS / Azure Database for MySQL with `require_secure_transport=ON` requires `db.existing.rootCerts`. See `values.aks.yaml` for the canonical DigiCert root CA example.

For AWS RDS through RDS Proxy (both endpoints, the proxy CA, the pre-created app user, and pool sizing), see `services-prereqs.md` § 3.2.

#### 3.5.3 Cache (Redis)

| Option | Fields pinned |
| --- | --- |
| Existing customer-managed | `cache.enabled: false`, `cache.existing.{addr, port, isCluster, ssl}`, `cache.metrics.enabled: false`. Add `cache.password` (plus `cache.username` for an ACL user) when Redis requires authentication. |
| Chart-deployed dedicated | `cache.enabled: true`. Optional persistence via `cache.persistence.{enabled, capacity}`. |
| Cloud-managed (AWS ElastiCache / Azure Cache for Redis) | Same shape as existing customer-managed, including `cache.metrics.enabled: false`; `cache.existing.addr` points at the cloud endpoint. |

**Cross-field implications:** `cache.metrics.enabled` defaults to `true`, and with only `cache.existing` set the metrics server then points at a `cache-metrics` host the chart does not deploy. With `cache.metrics.enabled: false`, the metrics server inherits the `cache.existing` address, port, cluster mode and TLS setting, and `cache.password` and `cache.username`. For a separate metrics Redis instead, keep `cache.metrics.enabled: true`, set `cache.metrics.existing.{addr, port, isCluster, ssl}`, and set `cache.metrics.password` (plus `cache.metrics.username` for an ACL user) when that Redis requires authentication. While `cache.metrics.enabled` is `true`, the metrics server does not use `cache.password` or `cache.username`. See `tls-and-certs.md` § 4.3. For an existing Redis with `ssl: true`, ask whether its certificate comes from a public or a private CA before emitting values (`tls-and-certs.md` § 3.3).

#### 3.5.4 Retrieval DB (OpenSearch) — skip if `mode: ingest`

| Option | Fields pinned |
| --- | --- |
| Existing customer-managed | `search.enabled: false`, `search.existing.url`, `search.indexName`, `search.{username, password, privilegedUsername, privilegedPassword}`. Both `search.password` and `search.privilegedPassword` are required inputs from the first chart release after 0.2.7 whenever `mode` is not `ingest`, supplied by values or by the cluster credentials Secret (`SEARCH_PASSWORD`, `SEARCH_INIT_PASSWORD` in `eyelevel-secret-credentials`, listed in `cluster.secrets`); that release has no default for either (published 0.2.7 and earlier still ship the public default, so set both in values there; the Secret route does not apply on those versions), and `search.privilegedPassword` (or `SEARCH_INIT_PASSWORD`) must equal the OpenSearch admin password. |
| Chart-deployed dedicated (`opensearch/opensearch` Helm release) | `search.enabled: true`, `search.indexName`, `search.password`, `search.privilegedPassword`. The separate `opensearch/opensearch` Helm release is installed first (`services-operators.md` § 5); there is no OpenSearch operator. **Both passwords are required inputs from the first chart release after 0.2.7** whenever `mode` is not `ingest`, supplied by values or by the cluster credentials Secret (`SEARCH_PASSWORD`, `SEARCH_INIT_PASSWORD` in `eyelevel-secret-credentials`, listed in `cluster.secrets`), and are chosen by the operator; that release has no default for either, while published 0.2.7 and earlier still ship the public default, so set both in values there (the Secret route does not apply on those versions: the shipped default is non-empty and a set values key wins over the Secret). **Mode 2 constraint:** `search.privilegedPassword` (or `SEARCH_INIT_PASSWORD`) must equal the OpenSearch admin password. From the first chart release after 0.2.9, the operator supplies its bcrypt hash in Secret `opensearch-internal-users` when installing OpenSearch (published 0.2.9 and earlier keep `tag: latest`, run the image's demo security configuration and set the admin password as that release's README shows); the certificates, the hash flow and the install block are in `services-operators.md` § 5.1, not repeated here. From that release, GroundX trusts this OpenSearch through the CA in `opensearch-tls`, with no separate CA setting (`tls-and-certs.md` § 4.2). `search.password` is a separate application credential and is not an OpenSearch seed value: the GroundX API provisions `search.username` with `search.password` at startup, authenticating with `search.privilegedUsername` / `search.privilegedPassword`; if the admin password does not match, the API cannot create the user and crash-loops with an unauthorized error on a first install or after `search.password` changes. Set each in values (normally the secret companion values file, `credentials.md` Pattern 2 or the SOPS pattern, not the main reviewed or committed values file) or in `eyelevel-secret-credentials`; values win, so leave the values key empty when the Secret supplies it. A Secret-delivered password is not render-validated, so never put a published default in it. The Secret route needs the `groundx` and `process` images that the same chart release deploys by default (both log in to OpenSearch: the API to search, the indexing worker to write the index; a `groundx.image` or `process.image` override must cover both images, built from that chart release or later, and for a tag that is not a version number (such as `chainguard` or a mirrored tag) confirm with the image provider that both images read `SEARCH_PASSWORD` / `SEARCH_INIT_PASSWORD`, or set `search.password` and `search.privilegedPassword` in values instead), and is direct-helm only (the Terraform operator still takes values). **Upgrading an existing install:** OpenSearch reads the admin password hash from `opensearch-internal-users` only to initialize an empty volume, so supplying a new admin value or hash later does not change the password of an existing OpenSearch. From that release the chart also rejects a published default for either key. Set `search.privilegedPassword` to the current admin password and `search.password` to the current application password, unless either is a published default, which that release rejects: rotate the admin password off the default first (backup-based route) and choose a new application password. Then rotate. Rotate the application password by changing `search.password` and upgrading (or, for `SEARCH_PASSWORD`, updating the Secret and restarting `groundx` and then `process`); the GroundX API re-creates its user. The OpenSearch `admin` user is reserved, so the security REST API refuses to change it (403 "Resource 'admin' is reserved", checked 2026-09-30 on the seed image); rotate the admin password with the backup-based route (verified 2026-09-30 on the seed image: the backup keeps REST-created users, the new admin password returns 200 and the old one 401, and this persists after a restart). Inside the OpenSearch pod, take `securityadmin.sh -backup` first, set the new `hash.sh` hash as the `admin` hash in the backed-up `internal_users.yml`, delete the image's six demo users (`anomalyadmin`, `kibanaserver`, `kibanaro`, `logstash`, `readall`, `snapshotrestore`) because their password hashes are published (required whether or not you rotate the admin password), keep every other stored user, and upload that file with `securityadmin.sh -t internalusers`, authenticating with the operator admin certificate (trusted only after the OpenSearch release is upgraded to operator-supplied certificates); the application user and any user you created are kept. Then set `search.privilegedPassword` to the new value and upgrade, and confirm by logging in as `admin`: the new password must succeed and the old one must be rejected. See the chart guide `docs/upgrades.md` ("Upgrading existing OpenSearch"). |
| Cloud-managed (AWS OpenSearch managed) | Existing customer-managed shape; `search.existing.url` points at managed endpoint. |

**Cross-field implications:** Skipped entirely when `mode: ingest`. Pinned by § 3.2.

#### 3.5.5 Queue (Kafka or SQS)

| Option | Fields pinned |
| --- | --- |
| Existing customer-managed Kafka | `stream.enabled: false`, `stream.existing.{domain, port}`. Per-topic `stream.topics.<name>.type: kafka` + `topic` + `groupId`. |
| Chart-deployed dedicated Kafka (Strimzi) | `stream.enabled: true`. Strimzi operator must be pre-installed. |
| Cloud-managed (AWS SQS) | `stream.enabled: false`. Per-topic `stream.topics.<name>.type: sqs` + `url` + `region`. AWS creds via `stream.{key, secret}` or per-topic, or via IRSA on `serviceAccount.name`. Visibility timeout must be 10+ minutes per queue. |

**Cross-field implications:** Mixing Kafka + SQS across topics is supported. Five canonical topics: `preProcess`, `process`, `summary`, `update`, `upload`.

### 3.6 Capability toggles

#### 3.6.1 Extraction microservices

**Q:** Will this deployment run schema-first extraction workflows?

| Option | Fields pinned |
| --- | --- |
| No (default) | `extract.enabled: false`. Extract microservices do not render. |
| Yes | `extract.enabled: true`, `cluster.preProcessors: [{processorId: 13, type: extract}]`. Configure `extract.agent.{serviceType, apiKey or existingSecret/secretName, modelId}`. If Google Drive output, `extract.save.{driveId, templateId, gcpCredentials or existingSecret/secretName}`. If callback, `extract.callbackUrl` + `extract.callbackApiKey`. |

**Cross-field implications:** Extract activation per document is gated by the workflow API request carrying an extraction YAML — see `groundx-architecture/references/extraction-architecture.md`. Pair with `groundx-extraction-workflows/` for the YAML authoring loop.

#### 3.6.2 Workspace runner subsystem

**Q:** Will this deployment manage developer / customer-facing UI projects (git-clone, edit, publish loop)?

| Option | Fields pinned |
| --- | --- |
| No (default) | `workspace.enabled: false`. GroundX Workspace facade endpoints return errors. |
| Yes — GitHub | `workspace.enabled: true`, `workspace.gitProvider: github`, `workspace.token` *or* `workspace.existingSecret` + `WORKSPACE_RUNNER_TOKEN` in the referenced Secret. If GitHub App, `workspace.github.{appId, installationId, privateKeyPem or privateKeySecret}`. `workspace.managedRepoOwner`. ReadWriteMany PVC for `workspace.pvc`. `workspace.publishDryRun: true` until ready to push for real. |
| Yes — GitLab | Same shape, `workspace.gitProvider: gitlab`, `workspace.gitlab.{apiBaseUrl, token, tokenSecret}`. |

**Cross-field implications:** The workspace runner emits outbound traffic to GitHub / GitLab on publish. Network policy must allow that egress. RWX storage class strongly preferred for the workspace PVC.

#### 3.6.3 OCR mode

**Q:** Tesseract (default, in-cluster, no egress) or Google Cloud Vision (per-call egress to GCP)?

| Option | Fields pinned |
| --- | --- |
| Tesseract (default) | No fields pinned. `layout.ocr.type` left unset. |
| Google Cloud Vision | `layout.ocr.type: google`, `layout.ocr.project: <gcp-project>`, and the service-account JSON key file supplied either as `layout.ocr.credentials: files/ocr/credentials.json` (a path to a chart-packaged JSON file the deployer adds at install time; chart materializes a Secret from it) or — on chart 0.2.7 — as a pre-created Secret via the top-level `google.existingSecret` value (leave `layout.ocr.credentials` unset), mounted at `/app/credentials.json`. See `references/ocr-mode.md` for the full setup. |

**Cross-field implications:** GCV crosses the cluster trust boundary on every OCR call. Allow egress to `vision.googleapis.com`.

### 3.7 Security & compliance

**Q:** Are there FedRAMP / SOC2-stringent / air-gapped / custom-CA constraints?

| Option | Fields pinned |
| --- | --- |
| None — standard deployment | No fields pinned beyond the chart defaults. |
| FedRAMP / SOC2-stringent (Chainguard images) | `imageType: chainguard`. Pods run as UID `65532`. Storage classes must permit non-root file ownership. `cluster.imagePullSecrets: [<chainguard-pull-secret>]`. `busybox.image` overridden to a Chainguard variant (from chart 0.3.0 the image must include `flock`). |
| Air-gapped | Image registry mirroring: every microservice `image` field overridden to point at the in-network mirror; `busybox.image` overridden (from chart 0.3.0 the image must include `flock`); NVIDIA GPU Operator and ingress controller charts also overridden. The weights are a separate problem — model-weight mirroring has **no values.yaml override** to re-point (unlike the image fields above), so it is handled out-of-band via the options in `references/air-gapped.md` § 6.5. |
| Custom CA / TLS | Configure each supported surface: `<microservice>.ingress.tls[]` for ingress, `db.existing.rootCerts` for DB trust, and the backing service's own TLS fields. On the 0.2.8 chart line and later, `fileAccess.caSecretName` names a pre-created Secret whose `ca.crt` holds a complete bundle (public roots plus the private CA) for every other outbound endpoint; confirm the chart with the render probe in `tls-and-certs.md` § 3.2, and ask for each operator-run TLS endpoint whether its certificate comes from a public or a private CA (`tls-and-certs.md` § 3.3). `cluster.tls.existingSecret` is accepted by the schema but does not change rendered resources or mount a Secret. |

**Cross-field implications:** Chainguard + air-gapped often paired (FedRAMP). Custom CA can stack on either.

### 3.8 Identity

**Q:** How should the cluster authenticate to cloud services (AWS, Azure, GCP)?

| Option | Fields pinned |
| --- | --- |
| Workload identity (IRSA on EKS, Workload Identity on AKS / GKE) | `serviceAccount.name: <pre-provisioned-sa>`. The ServiceAccount is annotated externally with the IAM role / Workload Identity binding. Credentials in `file.*`, `db.*`, `stream.*` left unset. |
| Static keys in Kubernetes Secret | Pre-install the Secret via the `groundx-secret` prereq chart. `cluster.secrets: [<secret-name>]`. The chart injects its keys as environment variables through `envFrom`. |
| Inline in values.yaml | Credentials directly in `db.{username, password}`, `file.{username, password}`, `stream.{key, secret}`, etc. — typically in a `values.<env>.secret.yaml` companion kept out of version control. |
| Mixed | Common: IRSA for cloud services + Kubernetes-Secret-referenced for tokens (workspace runner, LLM API keys) + inline for low-sensitivity DB credentials. |

**Cross-field implications:** § 3.8 mode affects every backing service in § 3.5, the summary engine in § 3.4, the workspace runner in § 3.6.2, and the extract pipeline in § 3.6.1. Pick the strongest pattern the deployment can support.

### 3.9 HPA + observability

**Q:** Will this deployment use Horizontal Pod Autoscaling?

| Option | Fields pinned |
| --- | --- |
| No (default, fixed replicas) | `cluster.hpa: false`. Per-microservice `replicas.desired` used directly. |
| Yes | `cluster.hpa: true`, `metrics.enabled: true` (required — HPA scales against metrics). Per-microservice `replicas.{min, max, hpa, threshold, throughput}` tuned. Per-microservice `throughput.services.*` targets set. |

**Q:** Is there an existing Prometheus stack that should scrape GroundX?

| Option | Fields pinned |
| --- | --- |
| No | Do not apply a ServiceMonitor. This does not remove the metrics Deployment's ServiceAccount requirement: set `metrics.serviceMonitor.enabled: true` so the chart may create the account, unless the resolved name identifies one that already exists — it resolves from `metrics.serviceAccount.name`, then the global `serviceAccount.name`, then the default `metrics`. The canonical prerequisite chart creates `s3-sqs-worker`, not `metrics`. |
| Yes | Install kube-prometheus-stack or an equivalent operator, then inspect and apply the separate upstream `monitoring/service-monitor.yaml` manifest. The chart **does not render** that resource. Set `metrics.serviceMonitor.enabled: true` only when the main chart should be allowed to create a missing metrics `ServiceAccount`; the misleadingly named flag controls ServiceAccount creation, not Prometheus registration. |
| Already running a separate metrics collector | Do **not** disable the chart's metrics microservice for this reason — it is the `external.metrics.k8s.io` HPA adapter, not a duplicate of a general collector. Keep `metrics.enabled: true` whenever HPA is on. `metrics.useExisting: true` does **not** skip it (it only reuses an existing `metrics-tls` Secret); `metrics.enabled: false` is the only switch that removes the microservice, and it leaves HPA with no signal. |

**Cross-field implications:** Enabling HPA without metrics yields autoscalers with no signal — the chart will create HPAs but they have nothing to act on.

### 3.10 License + admin bootstrap

**Q:** Has a license key been procured?

If yes → set `licenseKey: <key>` in the secret companion file (or `cluster.secrets`-referenced Secret with `GROUNDX_LICENSE_KEY`).

**Q:** Should a bootstrap admin user be created at install time?

| Option | Fields pinned |
| --- | --- |
| No | `admin: {}` (empty). Admin users created via the management API after install. |
| Yes | `admin.{apiKey, email, password, username}` — provide at least one. Treat as credentials (secret companion or `cluster.secrets`-referenced). |

### 3.11 Node-group scheme

**Required: enumerate before asking.** Before accepting any answer, run `kubectl get nodes -L eyelevel_node` against the target cluster and diff the returned label values against the five expected values below. Do not rely on the operator's self-report alone — a bring-your-own cluster (no Phase-1 Terraform, see `references/install-flow.md § 1`) cannot be assumed to already carry the chart-default node groups.

The chart defaults expect five node-group label values applied to the cluster's nodes under the label key **`eyelevel_node`**:
- `eyelevel-cpu-only` — general CPU work
- `eyelevel-cpu-memory` — memory-heavy CPU work (e.g., `pre-process`)
- `eyelevel-gpu-layout` — layout-inference GPUs
- `eyelevel-gpu-ranker` — ranker-inference GPUs
- `eyelevel-gpu-summary` — summary-inference GPUs (only when self-hosted summary)

After running `kubectl get nodes -L eyelevel_node`, reconcile the actual output against the deployment's required node groups (driven by § 3.2 mode and § 3.4 summary engine) before pinning any of these options:

| Option | Fields pinned |
| --- | --- |
| Matches chart defaults — all required groups present in the `kubectl get nodes -L eyelevel_node` output | No fields pinned. `cluster.nodeLabels` left at defaults. |
| Different label values, same five categories — confirmed present via enumeration | `cluster.nodeLabels.{cpuOnly, cpuMemory, gpuLayout, gpuRanker, gpuSummary}` overridden. |
| Different label key entirely | Per-microservice `affinity` block override (set under each microservice) — it replaces the chart's `nodeAffinity` outright. A `nodeSelector` override alone is **not** sufficient: the chart adds it alongside its required node affinity rather than replacing it, so the pod still demands `eyelevel_node`. The chart key `eyelevel_node` itself is not configurable through values.yaml. |
| Fewer node groups (e.g., one GPU pool for everything) | Override all five `cluster.nodeLabels.*` to the same value. Acceptable for dev / small deployments; not recommended for production because GPU scaling axes collapse. |

**When one or more required node groups are absent from the enumeration output** (e.g., a deployment needs `eyelevel-gpu-layout` + `eyelevel-gpu-summary` but only `eyelevel-cpu-only` and `eyelevel-gpu-ranker` exist), do **not** accept the matching option or emit a values.yaml that targets the missing group — pods for that microservice would schedule against a non-existent node group and stay `Pending` indefinitely. Instead, surface the gap to the operator and propose an adjustment: degrade the affected microservice (for layout, the two-part CPU change below — `deviceType` alone is **not** sufficient), switch to an external engine (e.g., external summary via `summary.existing.*`), retarget the microservice with its `node:` field to a group that does exist, or have the operator add the missing node groups before proceeding.

**Moving `layout-inference` to CPU — both parts are required.** `deviceType: cpu` is what removes the GPU: the layout helper drops `nvidia.com/gpu` from the rendered `limits` and `requests` when it is set. It does **not** move the pod. The Deployment still carries `eyelevel-gpu-layout` affinity and tolerations, so on a cluster with no GPU nodes the pod stays `Pending`, and on one with GPU nodes it occupies a GPU node it has no reason to hold.

```yaml
layout:
  inference:
    deviceType: cpu            # 1. drops the GPU request and limit
    node: eyelevel-cpu-memory  # 2. retarget off the GPU node group
```

The GPU keys do not need to be overridden by hand, and should not be: the helper only strips them when `deviceType` is `cpu`, so a hand-written `resources` block that omits them is both redundant and misleading about what does the work.

**Version caveat — chart `0.2.6` and earlier.** The auto-strip is a `0.2.7` addition. On `0.2.6` the template has no GPU-strip logic, so `deviceType: cpu` is schema-valid but **inert** — the inherited `nvidia.com/gpu` request and limit stay on the rendered pod, which then remains GPU-constrained or unschedulable. It fails silently, not loudly. A `0.2.6` CPU configuration must null both GPU keys by hand **and** retarget off the `eyelevel-gpu-layout` node group:

```yaml
layout:
  inference:
    deviceType: cpu                      # no effect on 0.2.6, kept for forward-compat
    node: eyelevel-cpu-memory            # retarget off the GPU node group
    resources:
      limits:
        nvidia.com/gpu: null             # 0.2.6: strip the GPU limit by hand
      requests:
        nvidia.com/gpu: null             # 0.2.6: strip the GPU request by hand
```

Confirm with `helm template … | grep nvidia.com/gpu` that no `layout-inference` entry remains before installing on `0.2.6`. This handling is layout-only: the strip does not apply to `ranker` or `summary` whatever their `deviceType` says. `ranker-inference` carries an explicit `nvidia.com/gpu` request; `summary-inference` renders no GPU device request at all — its GPU placement comes from the `eyelevel-gpu-summary` node group. Confirm with `helm template … | grep nvidia.com/gpu` before installing (a default render shows exactly four entries: `layout-inference` and `ranker-inference`, limits and requests each).

**Cross-field implications:** Do not use the bare label key `node` — it collides with reserved metric labels in Prometheus / Grafana. See `references/node-groups.md` § 1 for the full reasoning.

## 4. Archetypes (worked examples)

Five named archetypes. When a deployment matches an archetype exactly, the agent can collapse the questionnaire's per-question dialogue to a single confirmation per archetype. The agent must still confirm each answer; do not assume the archetype matches without checking.

### 4.1 AWS-EKS-cloud-managed

**Profile:** Production AWS deployment. All backing services cloud-managed (S3, RDS, ElastiCache, SQS, AWS OpenSearch managed). GPUs available on EC2 (g5 / p4d instance families). IRSA for workload identity. HPA on. Self-hosted summary stack. No air-gapped / Chainguard constraints.

**Pre-canned answers:**
- 3.1 Target platform → AWS EKS.
- 3.2 Deployment mode → Full platform.
- 3.3 GPU availability → Yes; a 48 GB summary GPU for the default summary values, or a 24 GB one with the single-copy values in `cluster-requirements.md` § 2.3.
- 3.4 Summary engine → Self-hosted (Gemma 4 E4B).
- 3.5 Backing services → Cloud-managed across the board (S3 / RDS / ElastiCache / AWS OpenSearch managed / SQS).
- 3.6 Capability toggles → Extract: per deployment. Workspace: per deployment. OCR: Tesseract default.
- 3.7 Security → Standard (non-Chainguard).
- 3.8 Identity → IRSA via `serviceAccount.name`.
- 3.9 HPA + observability → HPA on; the separate upstream ServiceMonitor manifest applied for kube-prometheus-stack.
- 3.10 License + admin → Procured key + bootstrap admin.
- 3.11 Node-group scheme → Chart defaults (Terraform-provisioned EKS managed node groups apply the labels).

**Note:** the archetype's pre-canned "Chart defaults" answer for 3.11 still requires running the § 3.11 enumeration/reconciliation step (`kubectl get nodes -L eyelevel_node`) — the archetype shortcuts the dialogue, not the verification. A bring-your-own EKS cluster (no Phase-1 Terraform — `references/install-flow.md § 1` skips Phase 1 for that case) cannot assume its own node groups exist.

**Internal upstream verification reference:** customer-specific values files cover extract + workspace variants. Do not surface those file names in user-facing output unless the user explicitly asks about upstream source files.

### 4.2 AKS-with-Azure-services

**Profile:** Production Azure deployment. Backing services cloud-managed (Azure Database for MySQL with TLS, Azure Cache for Redis, Azure Blob via S3-compat or an in-cluster MinIO AIStor object store, AKS-bundled Strimzi or Event Hubs). Chainguard images for compliance, except for the object store: Chainguard lists no MinIO AIStor image. Workload Identity for cloud auth. GPUs on `NC` / `ND` series. Self-hosted summary stack on a 48 GB GPU, or on a 24 GB GPU with the single-copy values in `cluster-requirements.md` § 2.3.

**Pre-canned answers:**
- 3.1 Target platform → Azure AKS.
- 3.2 Deployment mode → Full platform (or ingest-only per deployment).
- 3.3 GPU availability → Yes.
- 3.4 Summary engine → Self-hosted *or* Azure OpenAI (per deployment).
- 3.5 Backing services → Azure Database for MySQL (Mode 3), Azure Cache for Redis (Mode 3), MinIO AIStor (Mode 2) or Azure Blob (per deployment), AKS-bundled Strimzi (Mode 2).
- 3.6 Capability toggles → per deployment.
- 3.7 Security → Chainguard (`imageType: chainguard`). Plus `db.existing.rootCerts` for Azure Database TLS.
- 3.8 Identity → Workload Identity via `serviceAccount.name`.
- 3.9 HPA + observability → per deployment.
- 3.10 License + admin → per deployment.
- 3.11 Node-group scheme → AKS node pools labeled to match chart defaults.

**Notes:** NVIDIA GPU Operator on AKS needs `runtimeClass: nvidia-container-runtime`. Upstream reference: `values.aks.yaml`.

### 4.3 OpenShift-FedRAMP-air-gapped

**Profile:** Highly regulated / air-gapped on-prem OpenShift deployment. Chainguard images, except for the object store: Chainguard's image directory lists no MinIO AIStor image ([images.chainguard.dev](https://images.chainguard.dev/directory), read 2026-10-15). All backing services chart-deployed-dedicated (no cloud egress). NVIDIA GPU Operator in offline mode. No external LLM (forced self-hosted summary). Custom CA. Long-lived per-customer deployment.

**Pre-canned answers:**
- 3.1 Target platform → Red Hat OpenShift; air-gapped.
- 3.2 Deployment mode → Full platform.
- 3.3 GPU availability → Yes (procured GPU hardware).
- 3.4 Summary engine → Self-hosted (only legal option in an air-gapped deployment).
- 3.5 Backing services: all chart-deployed-dedicated (operators pre-installed via OperatorHub or manually; OpenSearch is a plain Helm release with no operator). For the object store, choose one of: MinIO AIStor without Chainguard images (`services-operators.md` § 4), or an existing store through `file.existing` (`service-substitution.md` § 4.3).
- 3.6 Capability toggles → Extract: per deployment; workspace: typically off; OCR: Tesseract (GCV would require external egress).
- 3.7 Security → Chainguard + air-gapped + custom CA on each supported ingress and backing-service TLS surface. The chart has no cluster-wide TLS switch. The object store follows the 3.5 choice (see the profile note on AIStor images).
- 3.8 Identity → Static keys in Kubernetes Secret via `cluster.secrets`.
- 3.9 HPA + observability → HPA per deployment; adapt and apply a separate ServiceMonitor manifest for OpenShift user-workload monitoring when selected.
- 3.10 License + admin → Procured key + bootstrap admin (in Secret).
- 3.11 Node-group scheme → OpenShift MachineSets labeled per chart defaults; non-default scheme acceptable if surfaced.

**Internal upstream verification reference:** a customer-specific values file covers OpenShift + Chainguard-adjacent settings. Do not surface that file name in user-facing output unless the user explicitly asks about upstream source files.

### 4.4 Minikube / dev (everything bundled)

**Profile:** Single-node developer environment. Everything bundled (Mode 2 across the board). Often GPU-less or single GPU. HPA off. External summary engine (because the dev cluster usually has neither the 48 GB GPU the default summary values need nor a 24 GB one for the single-copy values). Inline credentials acceptable.

**Pre-canned answers:**
- 3.1 Target platform → Minikube / kind.
- 3.2 Deployment mode → Full platform *or* ingest-only.
- 3.3 GPU availability → Often no.
- 3.4 Summary engine → External (OpenAI is the typical dev choice).
- 3.5 Backing services → All chart-deployed-dedicated. Persistence often disabled to keep the dev cluster small.
- 3.6 Capability toggles → Per task being prototyped.
- 3.7 Security → Standard.
- 3.8 Identity → Inline in values.yaml (acceptable for dev).
- 3.9 HPA + observability → Off.
- 3.10 License + admin → Dev license key; admin bootstrap with `password` (acceptable for dev only).
- 3.11 Node-group scheme → Single-node — `cluster.nodeLabels` collapsed to a single value.

**Upstream reference:** `src/groundx/values/minikube/values.yaml`.

### 4.5 Ingest-only benchmarking

**Profile:** Throughput-benchmarking deployment. Only the ingest pipeline runs. Retrieval DB skipped. Often paired with a separate hand-off cluster.

**Pre-canned answers:**
- 3.2 Deployment mode → `mode: ingest`.
- 3.5.4 Retrieval DB → skipped.
- 3.6 Capability toggles → Extract typically on; workspace typically off; OCR per benchmarking goal.
- Everything else → per § 4.1 / 4.2 / 4.3 depending on platform.

**Internal upstream verification reference:** customer-specific values files cover workspace-enabled variants. Do not surface those file names in user-facing output unless the user explicitly asks about upstream source files.

## 5. Validation gate — before emission

Before producing values.yaml, the agent confirms every item in this checklist:

1. **§ 3.1 Target platform** has a single answer.
2. **§ 3.2 Deployment mode** has a single answer.
3. **§ 3.3 GPU availability + budget** has a single answer.
4. **§ 3.4 Summary engine** is consistent with § 3.3 (no self-hosted-summary answer when § 3.3 is "no GPUs").
5. **§ 3.5.1–§ 3.5.5** each have a single answer. § 3.5.4 may be skipped only when § 3.2 is `mode: ingest`.
6. **§ 3.6.1–§ 3.6.3** each have a single answer. If § 3.6.1 = Yes, the agent has captured at least one engine for the extract agent. If § 3.6.2 = Yes, the agent has captured the git-provider credentials shape. If § 3.6.3 = GCV, the agent has captured the GCP service account JSON path.
7. **§ 3.7 Security & compliance** has a single answer. If Chainguard, the agent has confirmed the image-pull-secret is configured. If air-gapped, the agent has captured the image-mirror endpoints. If custom CA, the agent has mapped it to the supported fields (`<microservice>.ingress.tls[]` for ingress, `db.existing.rootCerts` for the DB) and has told the operator that every other operator-supplied TLS endpoint must present a certificate the container's system CA bundle trusts (`tls-and-certs.md` § 4). On the 0.2.8 chart line and later, the agent has also captured the `fileAccess.caSecretName` Secret name, confirmed the chart passes the `tls-and-certs.md` § 3.2 render probe, and told the operator to create that Secret before the install or upgrade. The agent has asked, for each operator-run TLS endpoint other than the database, whether its certificate comes from a public or a private CA; for a private CA it appends the operator's CA file to the existing `fileAccess.caSecretName` bundle without replacing it, and it has not generated a CA or server certificate (`tls-and-certs.md` § 3.3). The database's CA stays in `db.existing.rootCerts`.
8. **§ 3.8 Identity** has a single answer. If "Workload identity" or "Static keys in Kubernetes Secret", the agent has captured the ServiceAccount / Secret name.
9. **§ 3.9 HPA + observability** has an answer pair (HPA yes/no + existing-Prometheus yes/no). `metrics.useExisting` is not an observability toggle — it only reuses an existing `metrics-tls` Secret and never skips the metrics microservice.
10. **§ 3.10 License + admin** has an answer pair (license yes/no + bootstrap admin yes/no with credentials).
11. **§ 3.11 Node-group scheme** has a single answer, and that answer has been reconciled against the `kubectl get nodes -L eyelevel_node` output — not merely answered from the operator's self-report.

If any check fails, the agent loops back to § 3 and asks the user to resolve, naming the specific question that lacks an answer. The agent does not emit values.yaml with chart defaults filling in for missing answers.

## 6. After validation — emit

After the validation gate passes:

1. The agent emits two files:
   - `values.<env>.yaml` (main configuration, version-controlled).
   - `values.<env>.secret.yaml` (credentials, gitignored) — *or* a reference to a Kubernetes Secret installed via the `groundx-secret` prereq chart.
2. For each capability block, the agent uses the field shapes from `values-yaml.md` (§ 4 for backing services, § 5 for microservices, § 7 for cross-field implications).
3. The agent runs `helm template` against the produced values to confirm the chart renders. **Warning:** when `metrics.enabled: true` (not the chart default), the rendered output contains a chart-generated `metrics-tls` RSA private key. Do not paste the raw render output into logs, PRs, or chat — redact the Secret `data`/`stringData` fields, or save the full render to a local gitignored file treated as secret. See `references/credentials.md` for the same never-pasted-in-chat handling applied to `values.<env>.secret.yaml`.
4. The agent hands off to `install-flow.md` for the install ordering.

## 7. What this file does not cover

- **Field shapes** → `values-yaml.md`. Every field this questionnaire pins is documented there.
- **Backing-service decision logic** → `services-prereqs.md`.
- **Node-group label scheme + per-microservice overrides** → `node-groups.md`.
- **Cluster prerequisites (chips, GPUs, k8s/helm versions)** → `cluster-requirements.md`.
- **Install ordering after the values.yaml is produced** → `install-flow.md`.
- **Architectural rationale for any answer** → `groundx-architecture/references/`.
- **Annotated minimum-viable / production example values files** → `examples/`.
- **Secret-handling depth and placeholder discipline** → `credentials.md`.

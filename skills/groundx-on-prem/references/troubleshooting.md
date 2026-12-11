# Troubleshooting — Common Failure Modes

This file documents **the failure modes a deployer hits during install, upgrade, and runtime**, organized by *where in the deployment lifecycle the failure surfaces*. Each entry has a symptom, the chart-side or cluster-side cause, and the fix.

For the canonical install sequence, route to `install-flow.md`. For the per-subsystem ownership map (which file owns what), route to `references/README.md`. Contributors should follow the skill maintenance workflow when this file's diagnoses go stale.

## 0. Access preflight

Before running Kubernetes or Helm commands:

- Ask for access by capability, not secret values: Kubernetes read access to the target cluster/namespace and Helm release visibility.
- Prefer existing local auth: current kube context, cloud CLI/SSO/VPN, or a mounted/read-only kubeconfig. Do not ask the user to paste raw kubeconfig, tokens, certs, passwords, or Secret values into chat.
- If the cluster's EKS API endpoint is private only and your machine has no network path to it, that is a reachability problem, not missing credentials: set up access with `install-flow.md` § 2.1 first.
- Verify the current kube context and namespace before reading cluster state: `kubectl config current-context` and either an explicit `-n <namespace>` on each command or `kubectl config view --minify --output 'jsonpath={..namespace}'`.
- Start read-only: `kubectl get`, `kubectl describe`, `kubectl logs`, `helm status`, and `helm get values`.
- Require explicit approval before mutation: rollout restart, pod delete, `helm upgrade`, `helm uninstall`, values changes, secret rotation, or repair jobs.

## 1. `helm install` / `helm template` failures

### 1.1 `workspace requires workspace.token or workspace.existingSecret when enabled`

**Symptom.** `helm install` fails immediately with that exact message.

**Cause.** `workspace.enabled: true` was set, but neither `workspace.token` nor `workspace.existingSecret` was supplied. The chart hard-fails at template-render time via `_helpers/app/workspace.tpl:15`:

```go-template
{{- if and (eq (dig "token" "" $in) "") (eq (dig "existingSecret" "" $in) "") -}}
  {{- fail "workspace requires workspace.token or workspace.existingSecret when enabled" -}}
{{- end -}}
```

This is the only `fail` call in the chart's helpers.

**Fix.** Supply one of:

```yaml
workspace:
  enabled: true
  token: "<long-random-shared-secret>"
```

or

```yaml
workspace:
  enabled: true
  existingSecret: "my-workspace-secret"   # must contain WORKSPACE_RUNNER_TOKEN
```

See `workspace-service.md` § 3 for the bootstrap minimum and `credentials.md` § 9 for the credential mechanics.

### 1.2 `layout.ocr.credentials file not found at path: <path>`

**Symptom.** `helm install` fails with this message when GCV OCR is configured.

**Cause.** `layout.ocr.credentials` points at a file path that doesn't exist inside the chart directory at template-render time. The chart's `.Files.Glob` check at `templates/resources/layout-ocr-credentials.yaml:16` fails fast.

**Fix.** Copy the GCP service-account JSON into the chart at the configured path before installing:

```sh
cp /path/to/gcp-service-account.json src/groundx/files/ocr/credentials.json
```

And confirm `layout.ocr.credentials: files/ocr/credentials.json` matches. See `ocr-mode.md` § 4.1.

### 1.3 Schema validation rejected an `additionalProperties` field

**Symptom.** `helm install` fails with `error converting YAML to JSON: ... values don't meet the specifications of the schema(s) in the following chart(s): groundx: - additional property X is not allowed`.

**Cause.** A values block has `additionalProperties: false` in `values.schema.json`. Many subsystem blocks (`workspace.pvc`, `cache.existing`, `db.existing`, etc.) reject unknown fields. Common offenders: `workspace.pvc.enabled` (doesn't exist — the chart `omit`s it explicitly), legacy environment-style `environment:` at the top level, mistyped field names.

**Fix.** Grep the schema (`values.schema.json`) for the parent block and use only the listed `properties`. The chart itself rejects unknown fields at install time.

### 1.4 `KafkaTopic` CRD not registered

**Symptom.** `helm install` succeeds but `kubectl -n eyelevel get kafkatopic` returns `error: the server doesn't have a resource type "kafkatopic"`. Or the GroundX chart's KafkaTopic CRDs render but the Strimzi operator never reconciles them into real topics.

**Cause.** Strimzi operator wasn't installed (or wasn't installed in the right namespace) before the GroundX chart. The chart renders `KafkaTopic` resources but Strimzi must be running to interpret them.

**Fix.** Install Strimzi first (see `services-operators.md` § 6), then `helm install` GroundX.

### 1.5 Missing image pull secret

**Symptom.** Pods stuck in `ImagePullBackOff` with `ErrImagePull` and the imagepull error mentions auth failure or unauthorized.

**Cause.** `cluster.imagePullSecrets` references a secret that doesn't exist in the namespace, or the secret doesn't have valid credentials for the registry.

**Fix.** Create the secret in the install namespace before `helm install`:

```sh
kubectl -n eyelevel create secret docker-registry chainguard-pull-secret \
  --docker-server=cgr.dev \
  --docker-username=<token-id> \
  --docker-password=<token-secret>
```

See `image-variants.md` § 6.

### 1.6 Google-OCR enabled: `error converting YAML to JSON: ... mapping values are not allowed in this context`

**Symptom.** With `layout.ocr.type: google` and a valid, present `credentials.json` (`ocr-mode.md` § 4), `helm template` / `helm install` / `helm upgrade` fails with `error converting YAML to JSON: yaml: line N: mapping values are not allowed in this context`, pointing at a rendered `templates/app/celery.yaml`.

**Cause.** A whitespace-chomp bug in `celery.yaml` (a `-}}` that collapses adjacent YAML keys) on chart versions before the Google-OCR render fix. It is triggered by enabling Google OCR; the credentials file itself is fine, so this is distinct from § 1.2 (the *missing*-file case) and from § 1.3 (a *schema* rejection). It is a chart-code defect, not a values error: no values change avoids it on an affected chart.

**Fix.** Use a chart version that includes the Google-OCR render fix. The bug was observed on chart `0.2.6`; the fix shipped on the `0.2.7` line of the upstream `groundx-on-prem` chart. Pin the fixed version explicitly (`helm search repo groundx --versions`, then `--version`; see `install-flow.md` § 4.2). If you must stay on an affected chart, the only stopgaps are to switch to Tesseract (`layout.ocr.type: tesseract`) or patch the template locally, neither recommended for production.

**Related.** For the `{layout.serviceName}-ocr-credentials-map` resource and its resolution when extract/workspace celery services are also enabled, see `ocr-mode.md` § 5. On the `0.2.6` chart this section applies to, that resource renders as a **ConfigMap** (`kubectl get configmap …`); it becomes a **Secret** only on the `0.2.7` line (GX-17).

### 1.7 `kubectl` and `helm` time out through the native Session Manager port forward

**Observation.** In one install in October 2026, through the native Session Manager port forward (`AWS-StartPortForwardingSessionToRemoteHost`), the first connection worked and later `kubectl` and `helm` calls timed out under sustained use. SSH carried over Session Manager, set up as in `install-flow.md` § 2.1, held for the rest of that install. No AWS documentation found describes this behavior, so no cause is given here, and none should be offered to the operator.

**Fix.** Before any retry, run `helm status <release> -n <namespace>` to see what state the interrupted command left the release in. Then retry through the SSH route in `install-flow.md` § 2.1, which held in that install, or through your existing port forward. Keep certificate verification on either way.

## 2. Pod scheduling failures

### 2.1 Pods stuck `Pending` with `nodeSelector` not matching any node

**Symptom.** `kubectl describe pod` shows `0/N nodes are available: N node(s) didn't match Pod's node affinity/selector`.

**Cause.** GroundX pods target node-label values like `eyelevel-cpu-only`, `eyelevel-cpu-memory`, `eyelevel-gpu-layout`, `eyelevel-gpu-ranker`, `eyelevel-gpu-summary` under the **`eyelevel_node` label key** (not the bare `node` key). If the cluster's nodes are labeled with a different scheme, scheduling fails.

**Fix.** Apply the labels:

```sh
kubectl label node my-cpu-node-1 eyelevel_node=eyelevel-cpu-only
```

Or override the chart's expected values via `cluster.nodeLabels.*` (`node-groups.md` § 1.1). For GPU node groups, the corresponding `eyelevel-gpu-layout` / `eyelevel-gpu-ranker` / `eyelevel-gpu-summary` labels must also be applied to GPU nodes.

### 2.2 GPU pods scheduled but failing to acquire GPU

**Symptom.** `layout-inference`, `ranker-inference`, or `summary-inference` pods schedule but fail with `CUDA error: no CUDA-capable device is detected` or similar.

**Cause.** NVIDIA GPU Operator isn't installed (or isn't running). `layout-inference` and `ranker-inference` request `nvidia.com/gpu: 1` and the cluster has no device plugin registering that resource. `summary-inference` does not request `nvidia.com/gpu` by default; without the operator's driver and container runtime on its GPU node it still sees no device.

**Fix.** Install the NVIDIA GPU Operator before GroundX (`services-operators.md` § 2). On AKS, use the `runtimeClass: nvidia-container-runtime` variant. See `gpu-operator.md` for deep-dive.

### 2.3 PVC stuck in `Pending`

**Symptom.** `kubectl get pvc -n eyelevel` shows the workspace-data PVC (or a Percona PXC PVC) in `Pending` with `waiting for first consumer to be created before binding` or `no persistent volumes available for this claim`.

**Cause.** The cluster's default StorageClass is missing or not in the right access mode. The chart requests `cluster.pvClass` and `cluster.pvAccessMode`; if those don't match an available StorageClass, PVCs don't bind.

**Fix.** Set a default StorageClass that supports the access mode requested. On AKS use `managed-csi-premium` or `azurefile`; on EKS use `gp3` or `efs-sc`; on GKE use `standard-rwo` or `filestore`. Override `cluster.pvClass` and `cluster.pvAccessMode` to match.

### 2.4 ALB ingress never gets an `ADDRESS` — `FailedDeployModel` / invalid ACM `certificate-arn`

**Symptom.** `kubectl get ingress ranker -n eyelevel` (or any GroundX ingress on an AWS Load-Balancer-Controller-managed `alb` ingress class) shows an empty `ADDRESS` indefinitely. `kubectl get events -n eyelevel --sort-by='.lastTimestamp'` shows repeated `FailedDeployModel ... CreateListener ... api error ValidationError: Certificate ARN '<arn>' is not valid`.

**Cause.** The ingress' `alb.ingress.kubernetes.io/certificate-arn` annotation references an ACM certificate ARN that is invalid, malformed, or in a different AWS account/region than the ALB. The AWS Load Balancer Controller can't create the HTTPS listener, so it never finishes provisioning the ALB and the Ingress never gets an `ADDRESS`.

**Fix.** Correct the `certificate-arn` annotation to a valid, same-account, same-region ACM certificate ARN — see `tls-and-certs.md § 2.4` for the correct annotation shape. If the ingress is meant to be cluster-internal only, drop the HTTPS listener configuration instead of pointing at an invalid cert.

## 3. Init-container `wait-for-*` looping

The chart's app pods (`api.yaml`, `golang.yaml`, `celery.yaml`, etc.) ship init containers that block startup until backing services are reachable. From `templates/app/api.yaml:93–114`:

- `wait-for-cache` — `nc -z <cache.addr> <cache.port>`. Loops with `sleep 2` until reachable.
- `wait-for-metrics` — `wget -T 5 -qO- <metrics.serviceUrl>/health`. Rendered when `metrics` is in `dpnd`.
- `wait-for-callback` — `wget -T 5 -qO- <callback.url>/health`. Rendered for some service flavors.
- `wait-for-database` — `nc -z <db.rw> <db.port>`.

### 3.1 `wait-for-cache` loops forever

**Cause.** Cache (Redis) isn't reachable at `cache.addr:cache.port`. Common causes: NetworkPolicy blocking egress to the in-cluster cache, `cache.existing.addr` pointing at a non-resolvable host, the cache StatefulSet not yet ready.

**Fix.** `kubectl -n eyelevel logs <pod> -c wait-for-cache` confirms the loop. Check `kubectl get statefulset cache` is ready; verify NetworkPolicy allows pod-to-cache traffic; for existing-cache mode, confirm `cache.existing.addr` resolves from inside the cluster.

### 3.2 `wait-for-database` loops forever

**Cause.** MySQL HAProxy service at `<db.serviceName>-cluster-haproxy.<ns>.svc.cluster.local` not resolvable. Common causes: Percona PXC cluster not deployed (or named differently than `db-cluster`), `db.existing.rw` pointing at a non-resolvable host, NetworkPolicy egress block.

**Fix.** Verify the Percona PXC cluster service exists: `kubectl -n eyelevel get svc | grep haproxy`. For cloud-managed MySQL, verify the RDS endpoint resolves and security groups allow the cluster's outbound IPs.

## 4. Runtime / pipeline failures

### 4.1 Documents stuck in pre-process or process queue

**Symptom.** Documents ingested via the API never complete. `kubectl logs -n eyelevel pre-process-xxx` shows the file pulled from the queue but no progress.

**Cause.** Most common: the layout pipeline (`layout-api`, `layout-process`, `layout-inference`) isn't responding. Either GPU pods aren't healthy or callback URLs are misconfigured.

**Fix.** Check `layout-inference` pod logs for CUDA errors; check `layout-api` pod logs for connection errors; verify `layoutWebhook` service is reachable from the layout pipeline (the chart auto-wires this, but custom node-label overrides can disrupt it).

### 4.2 Search returns no results despite successful ingest

**Symptom.** `POST /search` returns empty results for documents that show as fully ingested.

**Cause.** OpenSearch index isn't populated. Either the `layout-save` worker hit a permission error against OpenSearch, the OpenSearch privileged credentials weren't supplied, or `mode: ingest` was set (which disables search-side rendering).

**Fix.** Check `process` and `layout-save` pod logs for OpenSearch auth errors (`process` writes the index). Verify `search.privilegedUsername` and `search.privilegedPassword` (or, from the first chart release after 0.2.7, `SEARCH_INIT_PASSWORD` in the cluster credentials Secret) match the OpenSearch admin credentials; a Secret-delivered password is read at pod start, so after changing it restart `groundx`, wait for it, then restart `process`. The Secret route needs the `groundx` and `process` images that the same chart release deploys by default, or `groundx.image` and `process.image` overrides built from that release or later. With a `groundx` image that does not read `SEARCH_PASSWORD` / `SEARCH_INIT_PASSWORD` the API has no search password and crash-loops with an unauthorized error; with such a `process` image the indexing worker cannot write to OpenSearch, so documents fail at the indexing step. If `mode: ingest` is intentional, the deployment is ingest-only and search isn't a feature — see `deployment-modes.md` § 2.

### 4.3 Summary requests timing out

**Symptom.** Summary requests hang or return 504 / "model timeout."

**Cause.** Most common: external LLM endpoint slow or rate-limited; or self-hosted `summary-inference` pod underprovisioned / not GPU-scheduled.

**Fix.** For external LLM, check `summary.existing.url` reachable from cluster; verify `summary.existing.apiKey` is correct; check the LLM provider's rate-limit / quota status. For self-hosted, check `summary-inference` pod CUDA status (see § 2.2). If the summary worker logs `model load failed; exiting worker` together with a traceback from `fcntl.flock` on `initializing.flock`, the model volume rejects file locks; the log line alone is not enough, because it is logged for every model-load failure (including the GPU-memory stall). On a fresh install the first symptom is the `download-model` init container's file-lock error. See `cluster-requirements.md` § 5.

### 4.4 A document keeps OOM-killing `layout-process`

**Symptom.** `kubectl get pods -n eyelevel` shows a `layout-process` pod restarting repeatedly with reason `OOMKilled` while working the same document, followed by one error callback (or one `statusMessage` failure) for that document and no further restarts for it. On a node that kills only the worker process rather than the whole container, the pod does not restart at all — `kubectl describe pod` shows no `OOMKilled` reason and no increased restart count — but the same document still reappears for a fresh attempt, and that next attempt starts immediately rather than after the broker's visibility timeout.

**Cause.** The document's rendering needs more memory than is available to the pod: `layout.process.resources.limits.memory` when an operator has set one, otherwise the node's available memory — the chart's default `layout.process` block sets only a `1Gi` memory request and no memory limit, so by default nothing caps the pod below whatever memory the node itself has free. What happens next depends on which image the `layout-process` pod runs: an image built from `ai-server` with the GX-61 change counts broker redelivery after a worker loss (via the task's redelivery marker) and fails the document after the initial attempt plus two retries (three attempts total), attempting the existing terminal failure callback and acknowledging the final message once the bound is reached. An older image does not count that redelivery, so the render restarts from page one on every redelivery and the document loops instead of failing.

**Fix.** Confirm the pattern: repeated `layout-process` `OOMKilled` restarts for the same document, then one terminal error callback and no further restarts (an image with the GX-61 change). On nodes that kill the whole container on OOM, Kubernetes restarts the container in place (same pod), and each attempt can wait up to roughly the broker's visibility timeout — about an hour by Celery's Redis/Valkey default — before the next attempt starts, so three attempts can span a few hours end to end. On nodes where only the worker process is killed, the pod does not restart, and the next attempt starts immediately without that wait — the three-attempt bound and terminal callback still apply either way. On-prem has no stuck-document monitor, so the document stays in its last-reported failed state until a human or a future ticket acts on it (GroundX cloud's stuck-document monitor may resubmit a still-active document after 60 minutes, starting a fresh attempt budget, but that behavior does not apply on-prem). To raise the memory ceiling for a document that legitimately needs more, set `layout.process.resources.limits.memory` explicitly — the chart's default `layout.process` block sets only a `1Gi` memory request and no memory limit, so there is no chart-default limit to raise from. `layout.podMemory` (default `2Gi`) is written into the shared layout `config.py` Secret that every layout pod mounts, as a batch-sizing hint for `ai-server`; it is not a Kubernetes resource field and does not set or bound the pod's actual memory limit. Confirm the node group the pod schedules to has the memory headroom for whatever limit is set — see `references/node-groups.md` for the `eyelevel-cpu-memory` profile. Raising `layout.process.workers`, `layout.process.threads`, or `layout.process.renderDiskBudgetMi` instead, or as well, means re-sizing the node's ephemeral disk too — see `references/cluster-requirements.md` § 6.1 for the sizing rule and `references/values-yaml.md` § 5.2 for the field itself.

### 4.5 `Error 9501 (HY000): Timed-out waiting to acquire database connection`

**Symptom.** GroundX service logs show `Error 9501 (HY000): Timed-out waiting to acquire database connection` while the database sits behind AWS RDS Proxy. Some documents fail or stall.

**Cause.** RDS Proxy could not get a database connection before its borrow timeout: the proxy reached its maximum connections, or the database was unavailable.

**Fix.** Check the proxy's target health first, then pinning, then connection limits, before scaling RDS. The metrics, the pool facts, and the sizing rule are in `services-prereqs.md` § 3.2.

### 4.6 OpenSearch certificate verification fails

**Symptom.** `groundx` exits at startup, or `groundx` and `process` OpenSearch calls fail, with `request timed out`. The client reports a rejected OpenSearch certificate as a timeout, so the log does not mention `x509`. GroundX checks OpenSearch against the `ca.crt` in `opensearch-tls`, or in `search.caSecretName` when it is set; images from 0.2.8 to 0.2.9 check it against the `fileAccess.caSecretName` bundle. Check that Secret's `ca.crt` against the node certificate with `openssl verify -CAfile ca.crt node.crt`, and the certificate's names with `openssl x509 -in node.crt -noout -ext subjectAltName`.

**Cause.** One of three:

1. The CA that signed the node certificate is not in the `ca.crt` of the Secret GroundX uses for OpenSearch.
2. The node certificate's subject alternative name does not match the host GroundX connects to, `<serviceName>-cluster-master.<namespace>.svc.cluster.local` (default `opensearch-cluster-master.<namespace>.svc.cluster.local`).
3. `opensearch-tls` was re-issued from a different CA than the one in that Secret.

**Fix.** Per cause:

1. Add the CA that signed the node certificate to the `ca.crt` GroundX uses for OpenSearch: `opensearch-tls`, `search.caSecretName` when you use it, or, with images from 0.2.8 to 0.2.9, the `fileAccess.caSecretName` bundle, keeping the public root CAs (`tls-and-certs.md` section 3.2). Then restart `groundx` and `process`.
2. Re-issue the node certificate with the SAN above and subject `CN=opensearch-node`, update `opensearch-tls`, then restart `opensearch-cluster-master`, `groundx`, `process` in that order.
3. Compare the issuer of `node.crt` with the CAs in that Secret, put the matching CA into it, then restart `groundx` and `process`.

The fix is always to correct the certificate or the Secret GroundX uses for OpenSearch. See `tls-and-certs.md` section 4.2.

## 5. Upgrade failures

### 5.1 `helm upgrade` rejected by schema after chart bump

**Symptom.** `helm upgrade` fails with new `values.schema.json` rejections that didn't exist in the prior version.

**Cause.** Chart-side schema strictening — new `additionalProperties: false` or `required` constraints, or a renamed field.

**Fix.** Diff `helm/values.schema.json` between the old and new chart versions. Update values.yaml to match. The chart's CHANGELOG (when present) flags breaking changes. See `upgrades.md` for the canonical upgrade flow.

### 5.2 Config resource roll-out didn't restart pods

**Symptom.** After `helm upgrade`, a ConfigMap's or Secret's contents changed but pods didn't restart.

**Cause.** Most chart-rendered Deployments include a hash annotation (`config-hash`, `gunicorn-conf-hash`, `supervisord-hash`, or a sibling — e.g., `celery.yaml:78`) tied to the corresponding rendered resource's contents — ConfigMap or Secret, depending on which annotation — this forces a rollout when that resource changes. But changes that don't touch the hashed file won't trigger rollouts.

**Fix.** `kubectl -n eyelevel rollout restart deployment <name>` forces a restart. For sweeping changes, rolling-restart all of the relevant subsystem's deployments.

### 5.3 Single-replica GPU / ReadWriteOnce upgrade deadlock

**Symptom.** During a `helm upgrade`, a single-replica GPU inference Deployment — `layout-inference` or `ranker-inference`, each holding one GPU and mounting a model-cache volume whose access mode follows `cluster.pvAccessMode` (chart default `ReadWriteMany`; on EKS `gp3` is `ReadWriteOnce`-only and `efs-sc` is `ReadWriteMany` — see § 4 / § 2.3) — has its rollout hang. Two **independent** triggers produce the hang, and either alone is enough: (a) **single-GPU contention**, always present on these single-replica inference Deployments, leaves the new pod stuck `Pending` on `Insufficient nvidia.com/gpu`; (b) **`ReadWriteOnce` Multi-Attach**, present only when `cluster.pvAccessMode: ReadWriteOnce` (the EBS/`gp3` scenario), leaves the new pod stuck on a `Multi-Attach error` when it is scheduled onto a different node from the one whose running pod still holds the volume. Under the `ReadWriteMany` default only trigger (a) occurs. The per-service `<svc>.inference.updateStrategy` knob (Prevention, below) avoids both on the next upgrade. `summary-inference` stalls differently; see **Summary inference** at the end of this section.

**Cause.** The chart's Deployments use the default `RollingUpdate` strategy. At one replica, `maxUnavailable` rounds down to 0, so Kubernetes must schedule the new pod *before* removing the old one. With a single GPU, the new pod cannot acquire the GPU the old pod still holds; and when the model-cache volume is `ReadWriteOnce`, the new pod additionally cannot attach the volume the old pod still mounts. Either condition stalls the new pod, so the upgrade never completes.

**Recovery.** This step recovers any single-replica Deployment stuck because its old pod still holds the GPU or ReadWriteOnce volume the new pod needs — it does not address an unrelated stuck rollout (image-pull failure, crash loop, no schedulable node). Scale the stuck Deployment to zero, wait for the old pod to fully terminate (releasing the GPU or detaching the volume), then scale back to one:

```sh
kubectl -n eyelevel scale deployment <deployment> --replicas=0
# then, once the old pod is gone:
kubectl -n eyelevel scale deployment <deployment> --replicas=1
```

**Prevention (inference microservices only).** Set the per-service `<svc>.inference.updateStrategy` values knob to `Recreate` so the chart renders `strategy.type: Recreate` on the Deployment — Kubernetes then removes the old pod before creating the new one, avoiding the deadlock on the next upgrade. This knob exists only on the inference microservices — `layout.inference`, `ranker.inference`, and `summary.inference` on chart 0.2.7 — and its value is a bare string:

```yaml
layout:
  inference:
    updateStrategy: Recreate
```

A single-replica non-inference Deployment that hits the same `Multi-Attach` ReadWriteOnce deadlock has no equivalent chart knob; recover it with the scale-to-zero-then-up step above. The chart does not apply a `Recreate` strategy by default; the default is Kubernetes' own `RollingUpdate`. Because `Recreate` removes the old pod *before* creating the new one, the new pod reuses the single GPU and the ReadWriteOnce volume the old pod frees, so the rollout completes on a single-GPU / RWO node with **no spare GPU or node capacity** to schedule a second pod — at the cost of a brief downtime during the swap, while no pod is serving. Apply it only to the affected inference service through the per-service `<svc>.inference.updateStrategy` knob above; do not make `Recreate` a global default. The downtime is acceptable for a single-replica inference service, which is already unavailable while its one pod is replaced.

**Summary inference.** `summary-inference` stalls in a different way, so the layout and ranker text above does not apply to it.

- **Symptom.** During a `helm upgrade` that changes the `summary-inference` pod, the new summary copy is scheduled and starts but never becomes Ready, and its log shows vLLM's `less than desired GPU memory utilization` error. The old copies keep serving and the rollout never completes. The new copy is not `Pending` on `Insufficient nvidia.com/gpu`. A `Multi-Attach error` appears only when the `summary-model-40gi` claim is `ReadWriteOnce` and the new copy lands on a different node from a running copy.
- **Cause.** `summary-inference` requests no `nvidia.com/gpu` by default, so its copies share the summary node's GPU instead of each holding one. The default rolling update adds a new copy beside the running ones before it removes an old one. When the number of copies on that GPU, counting the new one, multiplied by `summary.inference.workers` and `summary.inference.deviceUtilize` exceeds 1, the new copy cannot reserve its share of GPU memory and fails to load.
- **Recovery.** Scale `summary-inference` to zero with `kubectl -n eyelevel scale deployment summary-inference --replicas=0`, wait until its pods have terminated so the GPU memory is freed, then scale back to the configured `summary.inference.replicas.desired` with `kubectl -n eyelevel scale deployment summary-inference --replicas=<desired>` (2 with the chart defaults, 1 with the 24 GB values). This does not help when the configured copies do not fit the GPU even without an upgrade, such as the default 2 copies on one 24 GB GPU.
- **Prevention.** Set `summary.inference.updateStrategy: Recreate`, which stops the old copies before the new one starts, so summary is down for the drain time plus model load on each upgrade that changes the summary pod (the drain applies on the 0.2.8 chart line and later; earlier charts can still cut off in-flight tasks; see `references/values-yaml.md` § 5.2). On a 24 GB summary GPU the default values do not fit; apply the single-copy values in `references/cluster-requirements.md` § 2.3, which include Recreate, as an in-place `helm upgrade` that passes your existing values file and then that block as a second values file. With more than one summary GPU node or `cluster.hpa: true`, also follow `references/autoscaling.md` § 8. This behavior was observed on a 24 GB GPU with the 24 GB values; for the 48 GB defaults the Recreate recommendation is derived from the rolling-update behavior, not tested on a 48 GB card. See `references/upgrades.md` § 8.

## 6. Where to look when none of these match

When the failure doesn't match a category above:

1. **Render the chart locally without installing, and inspect it for the resource you expect:**

   ```sh
   helm template -f your-values.yaml ./src/groundx > rendered.yaml
   ```

   When `metrics.enabled: true` (not the chart default), `rendered.yaml` contains a chart-generated `metrics-tls` private key — treat the file as secret, do not paste it into chat, logs, or a PR, and delete it afterwards; see `references/credentials.md`'s render-output handling.

2. **`kubectl get events -n eyelevel --sort-by='.lastTimestamp' | tail -40`** — Kubernetes-level events surface scheduling, image-pull, and resource-limit failures.

3. **`kubectl -n eyelevel logs -f <pod> --all-containers`** — pod-level logs including init containers.

4. **`kubectl -n eyelevel describe pod <pod>`** — full event history for that pod (image-pull retries, OOM, eviction).

5. **Re-survey the chart helpers** for the failing subsystem — the per-subsystem helper files under `templates/_helpers/app/` (`workspace.tpl`, `layout-ocr.tpl`, `summary.tpl`, etc.) — to confirm the chart is doing what your doc says it is. The same drift patterns that bite docs bite mental models.

## 7. What this file does not cover

- **Chart-rendered config.yaml structure** → `groundx-architecture/references/data-flow.md`.
- **Application-layer errors** (specific API response codes, RAG quality issues, embedding errors) → application docs; out of chart scope.
- **Kubernetes / Helm fundamentals** (RBAC, pod disruption budgets, taints/tolerations) → upstream Kubernetes docs.
- **Per-cloud provider tuning** → `deployment-options.md` and `terraform-aws.md`.
- **GPU Operator deep-dive** → `gpu-operator.md`.
- **OpenShift-specific issues** → `openshift.md`.
- **Air-gapped failures** → `air-gapped.md`.
- **Upgrade-specific procedures** → `upgrades.md`.

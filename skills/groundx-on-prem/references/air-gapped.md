# Air-Gapped Deployment

This file documents **how to run GroundX in an air-gapped cluster** — clusters that have no outbound internet egress. Covers image mirroring (chart pods, backing services, GPU Operator, busybox), `admin.imageRepository` re-pointing, the engines / OCR / metrics choices that conflict with air-gapped, the hardcoded model-weight fetch (§ 6.5), and the pre-install staging procedure.

For the image-variant story (Chainguard hardened images, busybox), route to `image-variants.md`. For the `admin.imageRepository` field mechanics, route to `license-and-admin.md` § 4. For the OCR-side trust-boundary implications, route to `ocr-mode.md` § 2.

## 1. What "air-gapped" means here

An **air-gapped cluster** is a Kubernetes cluster with no outbound internet egress — pods cannot reach `public.ecr.aws`, `cgr.dev`, `api.openai.com`, `vision.googleapis.com`, etc. All container images, Helm charts, dependencies, and runtime API calls must be served from inside the deployer's network.

Common deployment contexts: government / FedRAMP, defense, regulated finance, on-prem manufacturing, classified research.

The GroundX chart **supports** air-gapped deployment, but the deployer takes on responsibility for: mirroring every image, replacing every external runtime call with an in-cluster equivalent, and confirming the chart's runtime config doesn't accidentally egress.

## 2. The full image set to mirror

Every container image the cluster pulls — whether for the GroundX chart pods, the backing services, the operators, or auxiliary tooling — must be mirrored into a registry the cluster can reach.

| Image source | Default registry | Mirror target |
| --- | --- | --- |
| GroundX chart pods | `public.ecr.aws/c9r4x6y5/eyelevel/*` | Override via `admin.imageRepository: my-mirror.internal/c9r4x6y5` |
| Chainguard variants (if `imageType: chainguard`) | `cgr.dev/eyelevel.ai/*` | Override per-pod `image:` to `my-mirror.internal/eyelevel.ai/*` |
| Busybox helper | `public.ecr.aws/c9r4x6y5/eyelevel/busybox:1.0.0` or `cgr.dev/eyelevel.ai/busybox-fips:latest` | `busybox.image: my-mirror.internal/...`; from chart 0.3.0 the image must include `flock` (`upgrades.md` § "Inference model downloads") |
| NVIDIA GPU Operator | `nvcr.io/nvidia/*`, `nvcr.io/nvidia/cloud-native/*` | Mirror all NVIDIA images; pin operator install via offline values |
| Percona PXC operator + cluster | `percona/*` (Docker Hub) | Mirror via Percona's air-gapped install procedure |
| MinIO AIStor operator + object store | The images referenced by the pinned charts `minio/aistor-operator` 6.0.0 and `minio/aistor-objectstore` 1.1.0 from `https://helm.min.io/` | Mirror every image those two charts reference, and mirror the charts |
| Strimzi Kafka operator | `quay.io/strimzi/*` | Mirror; use offline values for the operator and cluster Helm releases |
| OpenSearch | `opensearchproject/opensearch`, `opensearchproject/opensearch-dashboards` | Mirror |
| Redis | `redis:*` from Docker Hub (in-cluster cache mode) | Mirror |

Common mirror choices: AWS ECR (within the deployer's account, when AWS is the host), Harbor on-prem, Nexus Repository, Artifactory, or a tarball-driven `docker save` / `crictl pull` workflow on each node.

## 3. Re-pointing the chart-wide image prefix

The chart's per-pod image helpers build paths as `{admin.imageRepository}/eyelevel/<service>:<tag>` (default prefix `public.ecr.aws/c9r4x6y5` when admin.imageRepository is unset). Re-point all chart pod images at once via:

```yaml
admin:
  imageRepository: my-mirror.internal/c9r4x6y5
```

This affects every pod that uses the chart's *fallback* image path. Per-pod overrides via `<pod>.image: <full-path>` still take precedence, so for hybrid scenarios (some pods from the mirror prefix, others as explicit overrides) override the specific cases.

See `license-and-admin.md` § 4 for the `admin.imageRepository` mechanics and `image-variants.md` § 5 for the air-gapped Chainguard combination.

## 4. Per-pod image overrides — when the prefix isn't enough

For pods where the image tag in your mirror differs from the chart's default tag, override the full image path:

```yaml
layout:
  ocr:
    image: my-mirror.internal/c9r4x6y5/eyelevel/layout-process:v2.4.1-private
```

This bypasses the chart's `coalesce` over the fallback. Pod-level `image:` is always literal.

## 5. Image-pull credentials

The mirror typically requires authentication. Create a Kubernetes secret in the install namespace:

```sh
kubectl -n eyelevel create secret docker-registry mirror-pull-secret \
  --docker-server=my-mirror.internal \
  --docker-username=<user> \
  --docker-password=<pass>
```

Reference it in `cluster.imagePullSecrets`:

```yaml
cluster:
  imagePullSecrets:
    - mirror-pull-secret
```

For multiple secrets (e.g., one for the chart-image mirror and another for the Chainguard-image mirror), the list takes both names. See `credentials.md` § 5.

## 6. Engine choices that conflict with air-gapped

Air-gapped deployments force chart-side choices to avoid external egress:

| Default behaviour | Conflict with air-gapped | Required override |
| --- | --- | --- |
| Summary inference via external LLM (`summary.existing.url: https://api.openai.com/v1`) | OpenAI / Azure / Bedrock unreachable | Use self-hosted summary inference: omit `summary.existing.*`, enable `summary.api.enabled: true` + `summary.inference.enabled: true`. See `engines.md`. |
| Layout OCR via Google Cloud Vision (`layout.ocr.type: google`) | `vision.googleapis.com` unreachable | Use Tesseract: `layout.ocr.type: tesseract` (default). See `ocr-mode.md` § 2. |
| Cloud-managed backing services (RDS, MSK, ElastiCache, S3, OpenSearch Service) | All unreachable | Run all backing services in-cluster (Mode 2: operators, plus the OpenSearch Helm release). See `service-substitution.md` § 5. |
| ServiceMonitor scraping external Prometheus | Out-of-cluster Prometheus unreachable | Run Prometheus in-cluster (`kube-prometheus-stack` per `monitoring.md`). |
| Workspace publishing to its Git provider API (`workspace.enabled: true` → `github` reaches `api.github.com`, `gitlab` reaches `gitlab.com/api/v4`) | Configured Git provider API unreachable | Leave `workspace.enabled: false` (chart default), or point `workspace.github.apiBaseUrl` / `workspace.gitlab.apiBaseUrl` at an in-cluster Git remote. |
| Extraction output published to Google Drive / Sheets (`extract.save` with `driveId` + `templateId`, authed with a GCP service-account credential) | Google Drive / Sheets and the GCP service-account auth endpoint unreachable | Leave `extract.save.enabled: false` (chart default) — there is no in-cluster equivalent for Google Drive / Sheets, so this publish path must stay disabled. |

**The air-gapped reference deployment assumes every config-gated egress path in the authoritative egress table (`cost-estimation.md` § 7.1) is turned off** (e.g. no external summary or extract engine, no Google Cloud Vision OCR, Cognito identity avoided, workspace publishing disabled, no `extract.save` target) — and runs everything else in-cluster: all backing services via in-cluster operators except OpenSearch, which is its own Helm release, self-hosted summary inference (Gemma 4 E4B on a GPU), Tesseract OCR, and Prometheus / Grafana in the same cluster. Treat that as the assumed configuration, **not** a claim that this file enumerates every egress path: the authoritative list is `cost-estimation.md` § 7.1, the model weights are still fetched from a hardcoded external host at pod init (§ 6.5) and must be staged or intercepted, and § 9's deny-all NetworkPolicy plus the runtime egress probe is the empirical backstop — verify any path not disabled empirically rather than trusting a hand count.

## 6.5 Model-weight fetch — hardcoded egress at pod init

**In one line:** weights come from the hardcoded `upload.groundx.ai` host, there is no values-based override, the no-egress failure depends on the chart version (**0.2.9 and earlier:** a *silent poisoned cache*, init exits 0 after writing a false `complete.<version>` marker; **from 0.3.0:** the init container fails in `Init:Error` / `Init:CrashLoopBackOff` and writes no marker), and the offline direction is to **pre-seed the model-cache PVC** — with the caveats in this section.

Every inference pod (layout, ranker, summary) runs a `download-model` init container. For ranker and summary it `wget`s model weights from a **hardcoded** URL — `https://upload.groundx.ai/<ranker|summary>/model/current/<version>.tar.gz.part.NN` — and `tar`-extracts them into a model-cache PVC. The layout pod's `download-model` has no model parts and fetches nothing; layout instead downloads four files in its `init-layout` init container (`fg_faster_rcnn_R_50_FPN_3x.101424.pth`, `fg_faster_rcnn_R_50_FPN_3x_config.101424.yaml`, `tb_faster_rcnn_R_101_FPN_3x.101624.pth` and `tb_faster_rcnn_R_101_FPN_3x_config.101624.yaml`, each from `https://upload.groundx.ai/layout/model/current/`, set in ai-server `models/layout.py`) into the same volume, skipping any file already there. Without egress `init-layout` fails, so a layout pod stops in Init on every chart version, and its files need seeding too. The host is a literal in the chart template (`templates/app/inference.yaml`), **not** a values.yaml field, so there is no values-based way to re-point it.

**Chart 0.2.9 and earlier: the no-egress failure is silent, not blocking — expect a poisoned cache, not a stuck pod.** Every `wget` fails, but the download loop's exit status is never checked (`xargs` returns non-zero; the outer `/bin/sh` has no `set -e` and does not test it), so the script proceeds through cleanup and **unconditionally `touch`es the `complete.<version>` marker**. On chart 0.2.9 and earlier the init container therefore **still exits 0**:

- On chart 0.2.9 and earlier, the inference pod **starts with an empty or partial model cache** and fails later with confusing model/runtime errors — not with a clear "cannot reach `upload.groundx.ai`" signal, and never with `Init:Error`.
- On chart 0.2.9 and earlier, the false marker persists on the **shared** model-cache PVC, so every subsequent replica and restart sees "complete", **skips the download entirely**, and inherits the same broken cache — with no further download attempt in the logs to point at the cause.

**Recovery on chart 0.2.9 and earlier:** delete `complete.<version>`, any partial `*.tar.gz.part.*` files and a stale `downloading` lock from the model-cache PVC, or the skip logic keeps the broken state indefinitely. They sit at the root of the volume. Do it in this order, the same one `cluster-requirements.md` § 5 and `services-prereqs.md` § 3.1 give. Every path starts by scaling the inference Deployment (`layout-inference`, `ranker-inference` or `summary-inference` by default) to 0, which keeps replacement pods away: Kubernetes stops an HPA from acting on a Deployment scaled to 0. A `helm upgrade`, or a `terraform apply` that upgrades the GroundX release, renders the replica count again, so run neither until cleanup is done.

- **Clear and re-seed in place.** After scaling to 0, run `kubectl get pods -n <namespace> -l app=<inference-service>` until it returns no pods; the scale command returns before the pods stop. A pod left `Terminating` on a terminated or fenced node is cleared by the `node.kubernetes.io/out-of-service` taint (`cluster-requirements.md` § 5), or by force-deleting only that pod. Then, and only after that wait succeeds, start a short-lived pod that mounts the claim. From it, delete the files above, then re-seed the volume: extract the model archive parts into the root of the volume, as `download-model` does, and create `complete.<version>` last. Then delete the short-lived pod before you restore the replicas (scale back to the previous count, or re-run your `helm upgrade`).
- **On `ReadWriteOnce`, replacing the claim is also an option (chart 0.2.9 and earlier).** After scaling to 0, wait until no pod using the claim remains, with the same `kubectl get pods` check and `Terminating`-pod handling as the in-place step above: while such a pod exists, even one left `Terminating` on the lost node, the claim is in use and its deletion does not finish. Only after that wait succeeds, delete the PVC, then wait until the deleted claim is gone, then re-run your `helm upgrade` with your original values. A claim that `kubectl get pvc` still lists, including one in `Terminating`, is not gone. With no egress the recreated claim comes back empty and, on chart 0.2.9 and earlier, the init container still exits 0, so scale the Deployment back to 0 and re-seed it with the in-place order above, from its first step.
- **Check the model works.** On chart 0.2.9 and earlier, the init container's exit 0 and the `complete.<version>` marker do not prove the model is complete. Check the recovered service with its own test. For `summary-inference`, ingest a PDF with text per `install-flow.md` § 7.4 steps 1-3, then fetch that document's X-Ray (`GET /v1/ingest/document/xray/{documentId}`, or the document's `xrayUrl`; for the call shape, route to `groundx-api/`) and confirm its `fileSummary` is present and is not the literal `None`: an ingest status of complete and an empty `statusMessage` do not reveal summary failures. For `layout-inference`, the ingest completing (not `error`) is the check. For `ranker-inference`, the § 7.4 search must return the test document. Whichever check applies, if it fails, delete `complete.<version>` before retrying, using the in-place order above so no pod using the claim can start while you do.

**Chart 0.3.0 and later: the no-egress failure is loud and leaves no marker.** The download loop's exit status is checked: a failed `xargs` or `tar` ends the init container with exit 1 and no `complete.<version>` is written. With no egress the inference pod shows `Init:Error`, then `Init:CrashLoopBackOff`, and never starts with an empty model cache. The chart treats a missing `flock` binary in the busybox image or an unopenable lock file as an immediate exit 1 as well. Seed the weights with this sequence:

1. Install the chart without `--wait` (Helm would wait on pods that cannot become ready). The inference pods fail in Init (`Init:Error` / `Init:CrashLoopBackOff`) and no marker is written.
2. Scale each inference Deployment to 0, then wait until its pods are gone: `kubectl wait -n <namespace> --for=delete pod -l app=<inference-service> --timeout=20m`. An old pod can keep running until its shutdown grace period ends.
3. On a machine with internet access, download every part (`ranker`: model `model`, parts `00` to `02`; `summary`: model `g4e4b-120126`, parts `00` to `02`; the service's `download-model` init container lists the same URL and parts). From a short-lived pod that mounts the inference Deployment's claim and uses its security settings and image pull credentials, extract each part in order into the root of the volume, as `download-model` does, delete the parts, and create `complete.<version>` last. For layout, download the four `init-layout` files and copy them into the root of its volume under the same names, with no marker; make sure each copy finished, since `init-layout` skips a file that exists. Delete the short-lived pod. The chart's `docs/upgrades.md` § "Inference model downloads" gives these steps with an example command block.
4. Scale the Deployments back up. The init container finds the marker and skips the download.

For a Gemma 4 upgrade that creates a replacement claim, use the zero-replica upgrade procedure below.

A pod that starts after an upgrade from chart 0.2.9 or earlier may find a false `complete.<version>` marker. That pod cannot download a replacement, so re-seed the volume: do step 2, delete the marker from the short-lived pod in step 3 before extracting, then step 4 (`upgrades.md` § "Inference model downloads").

Air-gapped options, in order of preference:

1. **Pre-seed the model-cache PVC.** Keep inference enabled so the chart creates its claim.

   **Verified mechanics (chart source):**
   - The `download-model` init container **always renders**. Each inference helper `mergeOverwrite`s **non-empty** PVC defaults, so the `pvc` block is never empty and the container cannot be switched off by omitting it.
   - The chart **creates the claim itself** (`kind: PersistentVolumeClaim`) and mounts it by `claimName`. Defaults: **`layout-model` (20Gi)**, **`ranker-model` (10Gi)**, **`summary-model-40gi` (40Gi; a custom `summary.inference.pvc.name` requests 20Gi unless you set `capacity`)**, with `storageClassName` / `accessModes` from `cluster.pvClass` / `cluster.pvAccessMode`.
   - **The claim is settable on all three services.** `layout.inference.pvc.*`, `ranker.inference.pvc.*` and `summary.inference.pvc.*` are each schema-valid and accept `name`, `capacity`, `class` and `access`. Each service's inference block sets `additionalProperties: false`, so a misspelled key under `pvc` is rejected by `values.schema.json` rather than ignored.
   - PVC and Deployment are created **together** — disabling a service (`<svc>.inference.enabled: false`) removes its PVC too, so keep inference enabled when creating a replacement claim.
   - The only skip condition is the marker: the init container skips downloading when `complete.<version>` already exists on the volume.

   **Gemma 4 summary upgrade (0.3.0).** Stage all three archive parts before the upgrade. Keep summary inference enabled and set `summary.inference.replicas.desired: 0` for the first Helm upgrade so it creates the replacement claim. Wait for old summary pods to stop, then mount the new claim (`summary-model-40gi` by default) in a temporary pod. Use the summary pod's node selector and tolerations so zonal storage is provisioned where summary can use it. With `WaitForFirstConsumer`, the claim can remain Pending until this pod is scheduled. Extract the three archive parts in order into the volume root, remove the parts, and create `complete.g4e4b-120126` last. See the chart's [seeding commands](https://github.com/eyelevelai/groundx-on-prem/blob/0.3.0/docs/upgrades.md#inference-model-downloads) for the temporary pod's storage permissions. Remove the temporary pod, restore the normal replica count through Helm, and verify summary with the X-Ray check above.

   Pre-creating the claim outside Helm and relying on Helm to adopt it is **not yet a supported, verified path**.
2. **Intercept the host** — make an in-network mirror answer for `upload.groundx.ai` via internal DNS and a TLS certificate the pods trust.
3. **Patch/fork the chart** to change the host.

This is a known chart limitation (the host is not parameterized) — track a chart fix separately. Do not tell the operator to "override the URL" through values; no such value exists. `install-flow.md` § 9 places this in the wider install flow.

## 7. Helm chart distribution

The chart itself must be available offline. Two patterns:

### 7.1 Tarball

```sh
# On a network-connected machine
helm package src/groundx -d /tmp
# /tmp/groundx-X.Y.Z.tgz

# Transfer the tarball into the air-gapped environment, then:
helm install groundx /path/to/groundx-X.Y.Z.tgz -n eyelevel -f my-values.yaml
```

### 7.2 Internal Helm repository

Mirror the chart into a Harbor / Artifactory / ChartMuseum instance inside the air-gapped network. Then `helm repo add` points at the internal repo.

## 8. Pre-install staging procedure

Before `helm install` in an air-gapped cluster:

1. **Inventory every image the chart's vanilla install pulls:**

   ```sh
   helm template -f my-values.yaml ./src/groundx | grep 'image:' | sort -u
   ```

   Save the list. When `metrics.enabled: true` (not the chart default), the unfiltered render also contains a chart-generated `metrics-tls` private key — redact before sharing the full output; see `references/credentials.md`.
2. **Add the backing-service images** (the Percona, MinIO AIStor and Strimzi operator charts and the `opensearch/opensearch` chart; each chart has its own image list).
3. **Add NVIDIA GPU Operator images** (operator itself + driver + device plugin + DCGM exporter, when applicable).
4. **Add the busybox helper image** (from chart 0.3.0 it must include `flock`).
5. **Mirror every image to your internal registry.** Verify with `crictl pull` or `docker pull` against the mirror from a node.
6. **Set `admin.imageRepository`, `cluster.imagePullSecrets`, and per-pod overrides** to reference the mirror.
7. **Disable every config-gated egress path** listed in the authoritative egress table (`cost-estimation.md` § 7.1).
8. **Stage model weights.** Populate each inference service's model-cache PVC (the chart-created `layout-model` / `ranker-model` / `summary-model-40gi` claims) with the extracted weights and the `complete.<version>` marker (on chart 0.3.0 and later, after the pods have failed in Init and been scaled to 0), or stand up the `upload.groundx.ai` intercept — § 6.5. Use the **service-specific** mechanics there rather than assuming one shared volume: each service gets its own claim, with its own default name and size (§ 6.5). For a Gemma 4 upgrade, stage the three archive parts before the upgrade and seed the replacement claim with summary at zero replicas (§ 6.5). Skipping this does **not** block the pods on chart 0.2.9 and earlier — the init container still exits 0 and every inference pod starts with a poisoned, empty model cache that later replicas inherit; from chart 0.3.0 the pods stay in `Init:Error` / `Init:CrashLoopBackOff` instead (§ 6.5).
9. **Grep the render for any remaining external references:**

   ```sh
   helm template -f my-values.yaml ./src/groundx | grep -E 'cgr.dev|public.ecr|nvcr.io|googleapis|amazonaws|openai|github.com|gitlab.com'
   ```

   Any hits are leaks to be patched. When `metrics.enabled: true` (not the chart default), the unfiltered render contains a chart-generated `metrics-tls` private key — redact before sharing the full output; see `references/credentials.md`.
10. **Install.** `helm install groundx /path/to/chart.tgz -n eyelevel -f my-values.yaml`.

## 9. Runtime egress verification

After install, verify no pod can reach the public internet:

```sh
# Exec into a chart pod and try to reach an external host
kubectl -n eyelevel exec groundx-xxx -- wget --timeout=5 https://example.com

# Expected: connection timeout / DNS failure
```

If a connection succeeds, the cluster has unintended egress. Common culprits: NodePort or LoadBalancer services with default-allow egress, init-container `wait-for-callback` patterns pointing at external hosts, runtime config that references external endpoints.

NetworkPolicy is the right tool to *enforce* the air gap at the K8s layer:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-egress-to-internet
  namespace: eyelevel
spec:
  podSelector: {}
  policyTypes: [Egress]
  egress:
    - to:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: eyelevel
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: kube-system
      # No external CIDRs — all egress restricted to in-cluster namespaces
```

## 10. Updates and patches

Air-gapped clusters can't pull updates automatically. The update procedure:

1. **On a network-connected machine**, pull the new chart version and new images.
2. **Test against a representative network-connected environment** (staging mirror), verify behaviour.
3. **Mirror new images into the air-gapped registry**.
4. **Transfer new chart tarball into the air-gapped environment**.
5. **`helm upgrade`** with the new chart + new image references.

See `upgrades.md` for the general upgrade flow; air-gapped just adds the mirror-and-transfer step at the front.

## 11. Cross-field implications

| Set this... | …and this is implied or required |
| --- | --- |
| Air-gapped cluster | All operator and backing-service releases (Percona, MinIO AIStor, Strimzi, the OpenSearch Helm release, NVIDIA GPU Operator, Prometheus) must also be air-gapped: each release's images mirrored, charts mirrored. |
| `summary.existing.url: https://api.openai.com/v1` in an air-gapped cluster | Pod can't reach the URL; summary calls fail. Use self-hosted summary inference. |
| `layout.ocr.type: google` in an air-gapped cluster | Pod can't reach `vision.googleapis.com`; OCR calls fail. Use Tesseract (the chart default). |
| `workspace.enabled: true` or `extract.save.enabled: true` in an air-gapped cluster | The configured Git provider API or Google Drive / Sheets is unreachable and the publish fails. Leave each disabled (chart default); `workspace` can instead point at an in-cluster Git remote, but Google Drive / Sheets has no in-cluster equivalent, so `extract.save` must stay disabled. See the authoritative egress table (`cost-estimation.md` § 7.1). |
| `admin.imageRepository` unset in an air-gapped cluster | All chart pods try to pull from `public.ecr.aws/c9r4x6y5` — fail. Must override. |
| No model-weight staging in an air-gapped cluster | `download-model` init containers cannot reach the hardcoded `upload.groundx.ai` host, but on chart 0.2.9 and earlier they still exit 0 after writing a false `complete.<version>` marker, so inference pods start with an empty cache and later replicas skip the download entirely; on chart 0.3.0 and later the pods stay in `Init:Error` / `Init:CrashLoopBackOff` and no marker is written. Pre-seed the model-cache PVC or intercept the host (§ 6.5). |
| `cluster.imagePullSecrets` empty in an air-gapped cluster | If the mirror requires auth, all pulls fail. Provision the secret and reference it. |
| Updates / patches | Each upgrade requires the mirror-and-transfer cycle (§ 10). Budget operational time accordingly. |

## 12. What this file does not cover

- **The `admin.imageRepository` field mechanics** → `license-and-admin.md` § 4.
- **Chainguard image-variant choices** → `image-variants.md`.
- **Per-pod image override pattern** → `image-variants.md` § 4.
- **OCR engine choice** → `ocr-mode.md` § 2.
- **External LLM engine choice** → `engines.md`.
- **Backing-service substitution decisions** → `service-substitution.md`.
- **Network-policy authoring beyond the deny-egress sketch** → upstream Kubernetes NetworkPolicy docs.
- **Specific registry mirror tools** (Harbor, Nexus, Artifactory, ECR) → vendor docs.
- **Vulnerability scanning of mirrored images** → out of chart scope; deployer's compliance toolchain.

# Autoscaling — HPA, External Metrics, Per-Service Control

This file documents **how the GroundX chart's HPA story works** — the cluster-wide enable flag, the per-service hpa switch on the few services that accept it, the external-metrics server, the per-service threshold / target / throughput defaults, and the two-axis scaling model (pipeline throughput plus pod-specific metric).

For the chart's per-pod resource defaults and node-group placement, route to `node-groups.md`. For the cost implications of HPA-on vs HPA-off, route to `cost-estimation.md`. For monitoring the metrics the autoscaler consumes, route to `monitoring.md`. For deployer-grade failure-mode diagnosis, route to `troubleshooting.md` § 3.

## 1. The three knobs

| Knob | Default | Effect |
| --- | --- | --- |
| `cluster.hpa` | `false` | Cluster-wide default for HPA. When `true`, the chart renders HorizontalPodAutoscaler resources for every service that autoscales. It only sets the default: a service in § 1.1 that sets `replicas.hpa: true` keeps its autoscaler even when `cluster.hpa` is `false`. |
| `<svc>.replicas.hpa` | follows `cluster.hpa` | Per-service override, accepted on only a few services (§ 1.1). Set to `false` on one of them to disable HPA there even when `cluster.hpa: true`; set to `true` to keep it there even when `cluster.hpa: false`. Every other service rejects the key. |
| `metrics.enabled` | `false` | Enables the custom metrics server pod that exposes the GroundX metrics the HPAs scale on. **Required** for HPA-driven scaling to work — without it, the HPAs render but have no metrics source. |

To turn autoscaling on cluster-wide:

```yaml
cluster:
  hpa: true

metrics:
  enabled: true
```

After install, verify with `kubectl get hpa -n eyelevel` — every autoscaled pod gets an HPA resource.

### 1.1 Which services accept replicas.hpa

**0.2.7**: `extract.agent`, `extract.api`, `extract.download`, `extract.save`, `workspace.api`, `workspace.provision`, `workspace.cleanup`, `workspace.command`, `workspace.publish`, `workspace.workspace`, `ranker.inference`

**0.2.6**: `extract.agent`, `extract.api`, `extract.download`, `extract.save`, `workspace.api`, `workspace.provision`, `workspace.cleanup`, `workspace.command`, `workspace.publish`, `workspace.workspace`

Every other service has no per-service switch: its `replicas` block sets `additionalProperties: false`, so `helm install` fails schema validation with `additional properties 'hpa' not allowed` if you set the key. The services that autoscale follow `cluster.hpa`. `metrics` and `largeFileDeliver` never get an autoscaler, and `largeFileDeliver` exists only on 0.2.7. To hold a service without the key at a fixed count, pin `replicas.min` equal to `replicas.max` (§ 8) or set `cluster.hpa: false`; the services without the key have no per-service value to override that.

## 2. The two-axis scaling model

Every autoscaled pod scales on **two metrics simultaneously**:

### 2.1 Pipeline throughput (all pods)

The metrics server estimates total pipeline throughput for files moving through GroundX. Each pod declares the throughput a single replica can support via the per-service `groundx.<svc>.throughput.default` helper. Replicas increase until total pod capacity meets estimated pipeline throughput.

This is a chart-wide signal — every pod with HPA participates in it.

### 2.2 Pod-specific metric (by pod type)

Different pod types scale on different secondary metrics:

| Pod type | Secondary metric | Default target |
| --- | --- | --- |
| **api** (`groundx`, `extract.api`, `layout.api`, `summary.api`, `workspace.api`, etc.) | Response latency / requests | threshold 4000 ms |
| **queue** (`preProcess`, `process`, `queue`, `upload`, `summaryClient`) | Message backlog | threshold 10 |
| **task** (`layout.{ocr, correct, map, process, save}`, `extract.{agent, download, save}`, `workspace.{cleanup, command, provision, publish, workspace}`) | Celery task backlog | threshold 10 |
| **ranker inference** (`ranker.inference`) | Busy time (chart 0.2.7) | The chart reports the ranker to the metrics service with `busyWindowSeconds` instead of `tokensPerMinute`: `ranker.inference.busyWindowSeconds`, default 60, sent only when ranker HPA is on. Default HPA threshold 10, target 0.5. On chart 0.2.6 the ranker scaled on throughput like the other inference services. |
| **inference** (`layout.inference`, `summary.inference`) | Model request throughput | Per-replica capacity = throughput-default × workers × threads (tokens/min). Scales when requests exceed per-replica capacity. Default throughput-per-worker-per-thread is 60000 for layout.inference; see the per-helper `<svc>.inference.throughput.default` |

These come from the per-service `groundx.<svc>.threshold.default` helpers (e.g., `_helpers/app/groundx.tpl:45` for the `groundx` pod, `_helpers/app/workspace-api.tpl:58–60` for workspace-api).

## 3. Replicas — `desired` / `min` / `max`

The semantics of the three `replicas` fields differ by HPA mode:

**HPA disabled** (`extract.api.replicas.hpa: false`, or any service following `cluster.hpa: false`):

```yaml
extract:
  api:
    replicas:
      hpa: false     # needed when cluster.hpa is true; otherwise follows cluster.hpa
      desired: 2     # replica count is fixed at 2
```

**HPA enabled** (`extract.api.replicas.hpa: true`, or any service following `cluster.hpa: true`):

```yaml
extract:
  api:
    replicas:
      desired: 1     # initial value at install; autoscaler then adjusts
      min: 1         # lower bound
      max: 16        # upper bound
      hpa: true
```

With `cluster.hpa: false`, a service without the `hpa` key (§ 1.1) is held at its `desired` count. A § 1.1 service is held there only if it does not set `hpa: true`, because its own `hpa: true` overrides `cluster.hpa`.

When HPA is enabled, the chart sets `desired` as the initial replica count; `min` and `max` bound the autoscaler's adjustment range.

## 4. Per-service threshold / target / throughput defaults

Every autoscaled service ships with three default helpers:

| Helper suffix | Meaning |
| --- | --- |
| `<svc>.threshold.default` | The metric target the HPA tries to maintain (queue backlog count, API latency ms, etc.) |
| `<svc>.target.default` | Fraction of the threshold the HPA aims for (typically `1`) |
| `<svc>.throughput.default` | Per-replica throughput estimate (tokens/min or messages/min) for the pipeline-throughput axis |

Each is overridable via `<svc>.replicas.{threshold, target, throughput}` in values.yaml. For example, to halve the workspace command worker's queue threshold:

```yaml
workspace:
  command:
    replicas:
      hpa: true
      threshold: 5     # half the default 10 → scale earlier
```

For the documented defaults per workspace component, see `workspace-service.md` § 8.

## 5. The metrics server

The custom metrics server (`metrics.enabled: true`) is what the chart's HPAs scale on. It registers the `external.metrics.k8s.io` aggregated API — a cluster-scoped `APIService` plus a `Role`/`RoleBinding` (see `install-flow.md` § 3.5) — that the chart's `type: External` HPAs read directly. **No separate Kubernetes external-metrics adapter (prometheus-adapter, KEDA, or similar) is needed: the chart's `metrics` microservice is that provider.** The same pod also exposes a Prometheus-format `/metrics` endpoint (§ 6) for optional observability scraping — a separate path the HPAs do not consume. It serves:

- Pipeline throughput
- API latency
- Queue backlog
- Task backlog
- Inference request throughput

For the namespace and listening port, see `templates/app/metrics.yaml`. The metrics server is a single chart-deployed pod (typically `replicas.desired: 1`); it doesn't itself autoscale because it's the source of truth for the autoscaler.

**Without the metrics server, HPAs render but have no signal.** Setting `cluster.hpa: true` without `metrics.enabled: true` produces HPAs in `<unknown>` state — they don't scale.

## 6. Prometheus integration (optional)

For Prometheus Operator users, keep the metrics endpoint enabled:

```yaml
metrics:
  enabled: true
```

The chart **does not render** a `ServiceMonitor`. Inspect and apply the separate upstream `monitoring/service-monitor.yaml` manifest so Prometheus discovers the GroundX `/metrics` endpoint. The similarly named `metrics.serviceMonitor.enabled` flag only controls whether the metrics template may create a missing `ServiceAccount`; it does not register the endpoint with Prometheus. See `monitoring.md` for the full Prometheus + Grafana setup.

## 7. Cost implications of HPA-on

`cluster.hpa: true` multiplies the cluster's resource budget by the per-pod `replicas.max` values. The vanilla chart sets max values that are reasonable for moderate-to-high throughput; production deployments that need higher peaks can raise them but must scale node-group capacity to match.

The per-pod max footprint is computed by `Σ (replicas.max × resources.limits)` for each pod, summed per node group. See `cost-estimation.md` § 4 for the manual sizing pattern and § 8 for the cost-modelling discipline.

A common pattern: **autoscale queue / task / api pods; hold inference pods at a fixed count by pinning `replicas.min` equal to `replicas.max`** (§ 8). Inference pods consume GPU memory at a fixed multiple of GPU memory per pod, and the GPUs are expensive enough that overprovisioning at peak is rarely justified.

## 8. Holding inference pods at a fixed count

`layout.inference` and `summary.inference` have no `replicas.hpa` key (§ 1.1), so a per-service `hpa: false` fails validation. To keep `cluster.hpa: true` and the metrics server for the rest of the cluster while holding these two at a fixed count, pin `replicas.min` equal to `replicas.max` and set `desired` to the same value:

```yaml
cluster:
  hpa: true

metrics:
  enabled: true

layout:
  inference:
    replicas:
      desired: 1
      min: 1
      max: 1

summary:
  inference:
    replicas:
      desired: 1
      min: 1
      max: 1
```

The chart still renders the HorizontalPodAutoscaler object for each pinned service, with `minReplicas` equal to `maxReplicas`, so the count is held and the metrics dependency remains.

**Summary copies per GPU.** `summary-inference` requests no `nvidia.com/gpu` by default, so the scheduler can place several copies on one summary GPU node, where they share its GPU. The per-node budget is copies × `summary.inference.workers` × `summary.inference.deviceUtilize`, at most 1 on every summary GPU node. With more than one summary GPU node, or with `cluster.hpa: true` letting the count rise above 1 (the chart default `summary.inference.replicas.max` is 32), cap `summary.inference.replicas.max` at the copies the summary GPUs hold and keep each copy on its own GPU: request a GPU per copy through `summary.inference.resources` (preferred, so a copy with no free GPU waits instead of loading beside another), or spread the copies one per node with `summary.inference.topologySpreadConstraints` (`whenUnsatisfiable: DoNotSchedule`, see `values-yaml.md` § 5.11).

Copies on more than one node also need ReadWriteMany storage for the summary model volume. Every copy mounts the one `summary-model-40gi` claim, whose access mode follows `cluster.pvAccessMode` unless `summary.inference.pvc.access` overrides it. A `ReadWriteOnce` claim mounts from one node only, so the copy on the second node never starts. Set `summary.inference.pvc.access: ReadWriteMany` with a ReadWriteMany storage class in `summary.inference.pvc.class`. On an existing install also set a new `summary.inference.pvc.name` and `summary.inference.pvc.capacity: 40Gi` or more: Kubernetes rejects any change to a bound claim's access mode or class, so the upgrade must create a new claim, and the model is downloaded again into it. Do not change `cluster.pvAccessMode` on an existing install to fix summary; every chart claim that follows it would change, and the upgrade fails. A fresh install may use either `cluster.pvAccessMode: ReadWriteMany` or the `summary.inference.pvc` keys. Without a ReadWriteMany storage class, keep summary on one node (the single-replica ReadWriteOnce paragraph in `cluster-requirements.md` § 5). For two 24 GB summary GPU nodes running the single-copy values from `cluster-requirements.md` § 2.3:

```yaml
cluster:
  hpa: true

metrics:
  enabled: true

summary:
  inference:
    replicas:
      desired: 1
      min: 1
      max: 2
    workers: 1
    deviceUtilize: 0.9
    updateStrategy: Recreate
    resources:
      limits:
        nvidia.com/gpu: 1
      requests:
        nvidia.com/gpu: 1
    pvc:
      access: ReadWriteMany
      class: <rwx-storage-class>
      name: summary-model-rwx
      capacity: 40Gi
```

The chart's default `summary.inference.resources` CPU and memory requests still apply beside the GPU request. Keep `summary.inference.updateStrategy: Recreate` from those values (`upgrades.md` § 8). Replace `<rwx-storage-class>` with a storage class that supports ReadWriteMany and file locks (`cluster-requirements.md` § 5). The new name gives an existing install a new claim instead of changing its bound `summary-model-40gi` claim. Leave out the `pvc` block only when the `summary-model-40gi` claim is already `ReadWriteMany` on a storage class with file-lock support. On an air-gapped cluster the new claim starts empty; seed it as `air-gapped.md` § 6.5 describes.

To turn autoscaling off for every service at once, set `cluster.hpa: false` and also remove, or set to `false`, any per-service `replicas.hpa: true` on the § 1.1 services; each service then runs at its `desired` count and no HorizontalPodAutoscaler is rendered. A § 1.1 service that still sets `hpa: true` keeps its autoscaler, because `cluster.hpa` only supplies the default when that key is absent. Turning it off cluster-wide also stops autoscaling for the services you wanted to keep autoscaled.

On the services listed in § 1.1, the per-service switch overrides `cluster.hpa` for that service alone. For example, `extract.api` runs at a fixed count while the rest of the cluster autoscales:

```yaml
cluster:
  hpa: true

extract:
  api:
    replicas:
      hpa: false
      desired: 2
```

On 0.2.7 only, `ranker.inference` accepts the same switch (the published 0.2.6 chart rejects it):

```yaml
cluster:
  hpa: true

ranker:
  inference:
    replicas:
      hpa: false
      desired: 1
```

## 9. Cross-field implications

| Set this... | …and this is implied or required |
| --- | --- |
| `cluster.hpa: true` | `metrics.enabled: true` is effectively required. Without the metrics server, HPAs have no signal and don't scale. |
| `metrics.enabled: false` + `cluster.hpa: true` | HPAs render but show `<unknown>` for their target metric. Misleading state — not an outright failure, but the autoscaler does nothing. |
| `extract.api.replicas.hpa: true` (or any autoscaled service) + missing `replicas.max` | The HPA defaults `max` to a chart-sensible value; verify by inspecting the rendered HPA resource. Always pin `max` explicitly for production. |
| Custom worker queue names (e.g., `workspace.command.queue: my-command-queue`) | Keep them in values, not by editing templates — the metrics-server's queue config and the HPA's metric source must stay in sync. The chart wires both from the same value. |
| HPA on + node-group capacity not increased | Pods scale up to `replicas.max` but stay `Pending` because node capacity is exhausted. Plan node-group capacity for `replicas.max × resources.requests` per pod, summed per node group. See `cost-estimation.md` § 4. |

## 10. Verification

After enabling HPA:

```sh
# Every autoscaled pod has an HPA resource
kubectl -n eyelevel get hpa

# Targets should show real values, not <unknown>
kubectl -n eyelevel describe hpa <pod>-hpa

# Metrics server is up and responding
kubectl -n eyelevel logs <metrics-pod>
kubectl -n eyelevel get svc metrics
```

If `kubectl describe hpa` shows `<unknown>` for the metric, the metrics server is not exposing the expected metric — check `metrics.enabled: true` is set, the metrics pod is `READY 1/1`, and the chart's expected metric names match what the metrics server publishes.

## 11. What this file does not cover

- **Per-pod resource defaults and node-group placement** → `node-groups.md`.
- **Cost modelling around HPA min/max footprint** → `cost-estimation.md`.
- **Prometheus / Grafana setup beyond the ServiceMonitor toggle** → `monitoring.md`.
- **A separate external-metrics adapter (prometheus-adapter, KEDA)** → not needed and not used. The chart's `metrics` microservice registers the `external.metrics.k8s.io` API itself (§ 5), and the `type: External` HPAs read from it directly. Do not install a second adapter.
- **Workspace runner specific HPA defaults** → `workspace-service.md` § 8.
- **Architectural rationale for the two-axis model** → `groundx-architecture/references/observability.md`.
- **HPA stuck on `<unknown>` / metrics not resolving** → § 10 (Verification) above; for a metrics pod that will not start, see `troubleshooting.md` § 3 (`wait-for-metrics`).

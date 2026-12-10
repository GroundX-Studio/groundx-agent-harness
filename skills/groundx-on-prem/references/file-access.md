# Protected files on a local deployment

Protection requires compatible API, FileAccess gateway, upload/layout workers and
extraction SDK images, private storage origins, encrypted transport and the selected
backend's acceptance evidence. Chart rendering or an API source branch proves none of
those deployment gates. Keep the feature disabled until the release gates pass.

Use the deployment's own `AGENTS.md` and
[`docs/agents/private-file-access.md`](https://github.com/eyelevelai/groundx-on-prem/blob/b7539d92c67def7185059286dad6faa7dd65c9f9/docs/agents/private-file-access.md)
for the candidate chart contract. Verify the chosen released chart/image refs before
copying its settings. That reference owns activation, migration, credentials, transport,
origin inventory and rollback; do not duplicate an operator runbook in application code.

## Extraction storage setting: `public_read`

This is an operator's Python service setting, not a customer file policy or a
`values.yaml` field. The SDK default is `True`. The `0.2.8` chart sets it to `False`
when creating the file-access gateway; file access is disabled by default.

It controls anonymous downloads only when provisioning a new MinIO/S4 bucket.
Existing buckets and S3 permissions are unchanged. See the
[SDK definition](https://github.com/eyelevelai/groundx-python/blob/main/CONTRIBUTING.md#extraction-storage-settings).
Extraction also uses this flag for image validation and delivery. Its checks must
accept the current document's original PNG/JPG source and generated pages/crops.
Do not toggle the flag to bypass a failed image check. Verify full public/protected
image extraction, not only chart rendering or file downloads.

## Native image delivery

The shared signer/cache changes require a compatible SDK, worker and chart release.
SDK 4.2.1 includes the helpers from
[SDK #125](https://github.com/eyelevelai/groundx-python/pull/125).
The deployment changes are in
[chart #201](https://github.com/eyelevelai/groundx-on-prem/pull/201).
Build consuming workers with the compatible published SDK. SDK publication alone
does not prove installed support or live acceptance.

Authorized internal reads use existing S3, MinIO/AIStor or S4 clients. For owned
public and protected images, URL-based model requests can use native signed GETs,
so storage serves image bytes directly rather than FileAccess. For inherited
extraction storage, the chart passes `fileAccess.signingEndpoint` when enabled,
otherwise `file.signingEndpoint`, as SDK `upload.signing_endpoint`. A distinct
extraction store does not inherit the primary store's signing endpoint.
`storageEndpoint` and storage TLS do not implicitly select a model route.
Without a signing endpoint, S3 retains its SDK route and MinIO/S4 retain their
existing public or protected fallback.

Keep the existing provider transport: URL providers receive native links,
inline/Base64/PIL keeps direct byte reads, and Bedrock retains S3 references or
embedded non-S3 bytes. Existing HTTPS requirements remain. Caller-supplied native
grants and external URLs are not re-signed.

The document lifetime applies, shortened by credential expiry, without a separate
one-hour image cap. Go workers and the SDK reuse URLs through existing main
Redis clients, not metrics or per-image pools. Both clients must use the same
Redis host, port and database. If Celery's queue
database differs, its existing `CELERY_RESULT_BACKEND` setting on API and worker
can select the Go cache database without moving broker queues. Task results also
move, so drain active work first. The chart's inherited broker already uses database 0.
Cache failure retains signing; saved references, policies and bucket permissions
stay unchanged. Before rollout,
verify repeated URLs, direct native downloads with no FileAccess image bytes,
unchanged dev extraction/RAG and Redis memory/connections. Qualify each claimed
backend independently; Azure/GKE deployment does not add Blob/GCS storage support.

## Storage delivery aliases

Use `fileAccess.trustedOrigins` for historical HTTPS
delivery origins of the primary file bucket. It also applies when
`fileAccess.enabled: false`; configuring aliases does not create a gateway or enable
protection. An alias must identify the same bucket and storage namespace as the
current delivery root. For a separate extraction store, use `extract.file.trustedOrigins` on charts
that expose that field in `values.schema.json`. It uses the same HTTPS origin
rules and feeds only the extraction SDK. Primary origins are inherited only
when both stores match.

The chart derives complete alternate roots from these origins and the native
bucket root. S3 keeps the configured root; MinIO/S4 adds the bucket only when absent
and preserves delivery prefixes. The existing rendered configuration carries:

| Consumer | Configuration |
| --- | --- |
| API, workers and gateway | Go YAML `fileAccess.trustedOrigins`, including a disabled block when aliases exist |
| Layout | Python `uploadURL` and `uploadReplaceURL` (string or list) |
| Extraction | Python `upload` settings: `url` and optional `url_aliases` (list) |

These stay in the chart's existing configuration Secrets. See the
[file helpers](https://github.com/eyelevelai/groundx-on-prem/blob/0.2.8/src/groundx/templates/_helpers/services/file.tpl)
and [configuration templates](https://github.com/eyelevelai/groundx-on-prem/tree/0.2.8/src/groundx/templates/resources).
Alias distribution and extraction `url_aliases` require coordinated compatible chart
and SDK releases; the linked `0.2.8` source paths do not prove deployed support.
Hosted services receive the same mapping through their existing saved or
mounted configuration, after the backing resource and exact sanitized diff are reviewed.

Current and alias roots resolve to the same exact object key. Ownership, task/document
scope and file-policy checks still apply before service storage reads. `public_read`
does not establish ownership. SDK image consumers preserve exact native signed links
and never retry a denied grant with service credentials. Layout retains its existing
literal saved-filename handling for owned query-bearing references. No Fern schema,
MCP permission, upload issuance or public API shape changes are required.

## Deployment boundaries

- `fileAccess.enabled` defaults false. Enabling adds a streaming file gateway, with
  bandwidth and capacity cost. Use a stable HTTPS `publicUrl` and private HTTPS
  `storageEndpoint`; `signingEndpoint` is the native S3 API origin, separate from a
  store UI and the file delivery gateway. Preserve signed Host/path/query.
- Configure storage credentials and CA trust through the chart's Secret references.
  GroundX customer keys are not native-store credentials. Keep GroundX auth headers
  off native storage, and preserve them only on authenticated gateway requests.
- Forward file paths and `view=links` unchanged. Bypass caches and honor no-store.
  Verify HTTPS termination and its encrypted backplane before asserting
  `frontProxyTLSVerified`. `originsPrivate` is an operator assertion, not a bucket-policy
  mutation or evidence that anonymous GET/HEAD are denied on every alias.
- Pin the exact store release/digest, chart/operator version, gateway and worker images.
  Native S3, MinIO, AIStor and S4 need independent transport/read/upload/sign/expiry
  checks. Do not treat S3 compatibility or a Helm render as vendor certification.
- Upgrade legacy HTTP links to HTTPS before adding auth headers. Do not send credentials
  to an HTTP redirect. Historical source repair remains an operator-owned procedure.

## Existing documents

Use compatible API, gateway and worker images. Stop older writers, run the normal
database upgrade, then deploy compatible writers before resuming ingestion. The
upgrade builds a historical-reference index once, reading task metadata in small
batches without accessing storage. Follow the [existing-file upgrade procedure](https://github.com/eyelevelai/groundx-on-prem/blob/0.2.8/docs/agents/private-file-access.md#upgrade-existing-files-before-activation).

An older original without a binding migrates on first access. The service uses
indexed current or historical references, verifies the saved file and current owner,
then saves the binding. Downloads do not scan the database or storage. No separate
binding backfill command is required. Deleted documents and detected conflicts remain
unavailable; legacy shared-source repair remains an operator procedure.

Verify owner access to old originals and X-Ray, and anonymous/wrong-owner denial for
protected files. The API must support saved HTTP references under configured HTTPS
roots. Never send credentials over HTTP. Keep native storage private. These rules
apply to S3 and compatible local stores, with separate acceptance for each deployment.

## Local API and MCP use

Use the local API base and local MCP hostname from the installed deployment. Every upload uses the local API and configured storage, for public and protected
files. Upload issuance does not require `fileAccess.enabled`. Set `file.signingEndpoint`
when public upload recipients need a different native origin; enabled protection
continues to use `fileAccess.signingEndpoint`. New clients do not fall back to a hosted
upload broker. Verify local discovery exposes
`Customer_update`, `Bucket_create`, `Document_ingestRemote`, `Documents_fileLink` and
`Buckets_fileUpload` with the current schemas and scopes before relying on them.
Use `groundx-mcp/references/07-file-access.md` for the standalone list/describe/call flow,
or `groundx-api/references/13-file-access.md` for REST semantics.

Create protected buckets and files with initial `fileAccess`; omitted/null inherits,
later changes send the desired settings without a revision. For each field,
document settings take priority over bucket, then account. A child can explicitly
allow public access or a longer temporary-link lifetime. Choose private bucket-owned staging before bytes whenever inheritance
or the requested file override is protected, even for a protected file in a public bucket.
Keep per-file overrides through split/crawl/bulk preparation. Verify the installed SDK's
private-upload implementation and initial-policy models; use explicit REST otherwise.

For acceptance, prove ordinary public and protected paths separately: anonymous denial,
authenticated stable reads, private PUT then ingest, a saved page share and expiry,
search-citation refresh, raw X-Ray capture versus `view=links`, owner isolation and
fail-closed dependency failure. Native grants remain reusable until expiry despite key
revocation or policy changes. Record actual deployed identities and outcomes; do not
promote source/local-test results to live acceptance.

## Temporary file links

Set `fileAccess.linkSigningKeySecretName` to an existing Kubernetes Secret with
`GROUNDX_FILE_LINK_SIGNING_KEY`. Generate at least 32 random bytes once and store
the base64-encoded value. The chart passes it only to the API and file service.
All replicas must use the same key. Do not generate it during Helm rendering or
put its value in committed values files.

`requireAuthentication: true` on `file-link` creates an expiring link requiring
current owner credentials. False creates an expiring link anyone can use. Leaving
out the field keeps existing storage-signed sharing. Without the key, older links
work and the new option returns 404. No new database or service is needed.

Deploy compatible images first. Restart the API and file service after changing
the Secret because they read it at startup. Rotation cancels outstanding links.
During rollback, retain verification and the key until those links expire. Test
the actual storage backend; a rendered chart does not certify MinIO, AIStor or S4.

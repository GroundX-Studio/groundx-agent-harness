# 4. SDK integration

Before any command here creates local output, read
[`local-artifact-closeout.md`](./local-artifact-closeout.md). Planned work must
use the initializer's exact run root. Ad-hoc work uses one dedicated root.

## 6. One workflow authoring path

Cashbot is the only workflow validator and compiler. Harness and the GroundX
Python SDK submit the exact authored YAML to:

- `workflows.validate(name=..., yaml=...)`
- `workflows.create(name=..., yaml=...)`
- `workflows.update(id=..., name=..., yaml=...)`

To test a prompt before `create` or `update`, pass the YAML text to
[`workflows.replay`](prompt-improvement-loop.md#replay-one-custom-step) with a completed
document ID, step name and one chunk index. Read `result.replay.outputs`.
For a separate explanation, pass `explain_fields` and read `result.replay.explanations`.
Replay leaves the stored workflow unchanged.

Do not build, normalize, repair, or recompile workflow JSON locally. Never
derive roles, routes, relationships, prompts, aliases, or defaults from group
names. Save the server response as `workflow.json` for evidence only.

Product YAML upload is a separate caller of the same Cashbot compiler. Use that
path when testing upload persistence or internal legacy normalization.
The local SDK path cannot prove product upload behavior.

## Local source readers

`templates/_workflow_source.py` is intentionally small and non-authoritative.
It reads source YAML only for:

- custom-step levels used by the request-fanout estimator;
- authored final-field names used by field-coverage checks.

It does not read identity or relationship intent, validate or compile YAML, or
emit execution metadata.
Changing this boundary requires a server-compiler change, not another Harness
derivation path.

## Execution paths

| Need | Path |
| --- | --- |
| Validate, create, update, optionally attach | `deploy_workflow.py` |
| Deploy, ingest, poll, capture X-Ray, retrieve extraction | `run_extraction.py` |
| Repeat over documents and score | `batch_extraction.py` |
| Interactive API operations | `groundx-api` |
| Prove product upload or legacy normalization | Product YAML upload |

Local scripts and interactive agents use the Python SDK by default. MCP is
optional and prod-only. Use the target environment's `GROUNDX_API_KEY`.
For dev extraction, set `GROUNDX_BASE_URL=https://devapi.groundx.ai/api`.
For prod, leave it unset. Delegate endpoint semantics to `groundx-api`.

## Output authority

`documents.get_extract()` is the only source of customer extraction output.
When present, save it unchanged as `output.json`. Harness writes no second
customer-output artifact and never mutates the response.

A split PDF has one document ID and one ordered array in `output.json`.
Read `documentParts` on the parent X-Ray to pair results with original page ranges.
An array without parts may contain ordinary rows. [Combined PDFs](3_prompt_pipeline.md#combined-pdfs)
explains how to enable the steps.

Always preserve `xray.json` when available, but never reconstruct customer
output from X-Ray. If server extraction is missing, report that fact and keep
the evidence. Do not invoke a local compiler, SDK reassembler, group-name
fallback, or legacy adapter.

## Extending workflows

Author new document types and arbitrary group names through explicit v1 YAML:
`extraction_policy_version`, `workflow.custom_steps`, `workflow_step`, and
`workflow_output_key`. Cashbot owns their meaning. Harness orchestration must
remain document-neutral.

If the compiler contract must change, update Cashbot first with server tests,
then submit the unchanged source through every caller. Do not add a parallel
Harness implementation.

## Ownership

| Concern | Owner |
| --- | --- |
| YAML validation and compilation | Cashbot |
| Workflow persistence and runtime definition | GroundX platform |
| Metadata persistence and dispatch | Cashbot |
| Generic identity deduplication, custom-output reassembly, and relationship selection | GroundX Python |
| Service-specific hosted policy | Owning hosted extraction service, using the shared SDK relationship selector |
| Source submission, fanout estimate, non-mutating scoring, evidence | Harness |
| Generated API models | Fern/OpenAPI source |
| Legacy compatibility | Internal compatibility adapter |

For deployment details, use [`deploy.md`](./deploy.md). For endpoint semantics,
use `groundx-api`.

## Protected source assets and QC

Before ingesting protected sources or opening their pages, read
`groundx-api/references/13-file-access.md`. Private staging must precede bytes, including
per-file protection in a public bucket. Preserve initial policy through split/bulk/crawl
preparation; verify the installed SDK's helper/models before relying on it. Use explicit
REST when released support is absent. Account/bucket/file inheritance and later revisioned
updates do not alter extraction schemas, prompts, roles or routing.

Capture raw `documents.get_extract()` and raw X-Ray unchanged. Authenticated `view=links`
is a presentation copy for QC, never a replacement for raw captures, certified fixtures
or answer keys. Protected image readers need supported credentialed transport or native
bounded grants; MCP OAuth is not a storage credential. Keep keys server-side and off model
URLs. Refresh expired QC links by asset identity rather than changing file policy.
Existing extraction contracts remain unchanged; file-delivery acceptance requires
independent deployment evidence.

Worker `ContainerUploadSettings.public_read` is not a customer file policy. See
`groundx-on-prem/references/file-access.md` before changing it. It defaults to
`True`; extraction also uses `False` for image validation/delivery. Accept the
current document's original PNG/JPG source as well as generated pages/crops.
Do not change the flag to bypass a failed check. Use existing service credentials for authorized originals and
generated pages/crops. Preserve authorization on external and signed links. Test
full extraction for public/protected images; successful downloads and X-Rays do
not prove that extraction works.

Source, page and crop references can use different configured delivery roots for the
same bucket. Use the SDK's `Upload.storage_key` with `upload.url` and optional
`upload.url_aliases`, then retain the existing task/document and original-source
authorization before a native read. The result is the exact object-key suffix;
`None` leaves native signed grants and external URLs on their existing transport.
Preserve every signed URL byte and never retry a denied grant with service credentials.
On-prem `fileAccess.trustedOrigins` supplies this mapping even with the gateway off;
see [`storage delivery aliases`](../../groundx-on-prem/references/file-access.md#storage-delivery-aliases).
Aliases do not change extraction schemas, prompts, API shape or MCP permissions.

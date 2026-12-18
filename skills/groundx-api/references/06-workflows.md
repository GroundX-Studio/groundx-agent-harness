# Workflows

This reference covers the eleven workflow operations: creating, validating, listing,
getting, updating, and deleting workflow definitions; looking up the account-level
workflow assignment; assigning and removing a workflow from the account; and assigning
and removing a workflow from a specific group or bucket.

## 1. Workflow overview

A workflow defines the agentic processing pipeline applied to documents during ingest.
`processLevel` controls whether GroundX runs that agentic reprocessing at all:
`full` runs OCR / text extraction, chunking, and the workflow-configurable agentic
pipeline; `none` runs OCR / text extraction and basic chunking but skips GroundX
agentic reprocessing. The workflow controls the details of *how* the `full` pipeline
behaves — chunking strategy, section strategy, custom LLM steps, and extract agent
definitions.

Workflows can also normalize language for RAG: use ingest-time steps to translate
non-English documents into English, and either pre-translate queries or customize the
`search-query` stage to translate/rewrite queries into English before retrieval. If you
do not normalize, keep one language per bucket and configure the bucket for that
language.

For a full conceptual explanation of the pipeline, steps, element types, fields,
strategies, and SDK objects, see `guides/09-workflows.md`.

### 1.1 Workflow scope hierarchy

Workflows can be assigned at three levels. More specific assignments override broader ones:

1. **Account level** — applies to all ingested files by default
2. **Group or bucket level** — overrides the account-level workflow for files in that group or bucket
3. **Document processing depth** — `processLevel` can opt an individual document out of
   the agentic workflow pipeline by using `none` (§1.2 in 02-documents.md)

This is the documented runtime configuration surface for choosing workflow behavior by
scope. Do not describe it as a separate account-level or bucket-level "model config" API.
The account/group/bucket surface assigns a workflow; model endpoint changes happen inside
workflow steps through `engine` configuration (§1.3). Install-time summary-engine choices in
Helm values live in `groundx-on-prem/references/engines.md` and are a different surface.

### 1.2 Workflow fields

| Field | Description |
|---|---|
| `workflowId` | UUID assigned at creation |
| `name` | Display name |
| `chunkStrategy` | How document content is chunked: `element` (by structural element) or `size` (by approximate token size) |
| `sectionStrategy` | How sections are handled: `chunks` (multiple chunks per section) or `page` (one section per page) |
| `steps` | Custom processing steps — see §1.3 and `guides/09-workflows.md` §6 |
| `extract` | Extract agent definitions |

### 1.3 Custom LLM steps

Any pipeline step can be configured with either a custom prompt (using GroundX's
built-in LLM) or a custom LLM endpoint.

#### Combined PDFs

Both steps are disabled by default. Use full processing. For search without
extraction, pass structured `steps` at the top level on create or update.
Omit `extract` and `metadataVersion`. GroundX derives the version.

```json
{
  "name": "invoice-search",
  "steps": {
    "doc-classify": {
      "all": {"prompt": {"request": {"prompt": "Does this PDF combine independent invoices? Return JSON with combined set to \"yes\", \"no\" or \"uncertain\"."}}}
    },
    "doc-split": {
      "all": {
        "when": {"source": "doc-classify", "field": "combined", "equals": "yes"},
        "prompt": {"request": {"prompt": "Find original pages starting invoices. Return JSON arrays starts and uncertain. For a shared cover, include sharedSummaryThrough."}}
      }
    }
  }
}
```

For extraction, use the [full YAML workflow](../../groundx-extraction-workflows/references/3_prompt_pipeline.md#combined-pdfs).
YAML uses `workflow.steps` and string requests. Keep the extraction groups,
custom steps and agent chain. To turn splitting off, submit the complete YAML
without `doc-split`. Remove both keys to stop classification.

#### Pipeline-stage identifiers vs output field names

There are two distinct vocabularies that share a prefix and are easy to confuse: the
**pipeline-stage identifiers** (the keys on `WorkflowSteps`) and the eight
**output field names** (the values accepted by `WorkflowStepConfig.field`).

| Pipeline-stage identifier (`WorkflowSteps` key / wire form) | Output field name (`WorkflowStepConfig.field` value) | Description |
|---|---|---|
| `doc-classify` | none | Optional multi-page PDF check. |
| `doc-split` | none | Optional scan after a positive check. |
| `doc-summary` | `doc-sum` | Document-level summary stage. |
| `doc-keys` | `doc-keys` | Document-level keywords stage. |
| `sect-summary` | `sect-sum` | Section-level summary stage. |
| `sect-instruct` | _(no `field=` value — see below)_ | Section-level instructions stage. |
| `sect-keys` | `sect-keys` | Section-level keywords stage. |
| `chunk-summary` | `chunk-sum` | Chunk-level summary stage. |
| `chunk-instruct` | `chunk-instruct` | Chunk-level instructions stage. |
| `chunk-keys` | `chunk-keys` | Chunk-level keywords stage. |
| `search-query` | _(no `field=` value)_ | Search-query rewriting stage. |
| _(any stage)_ | `text` | Write the agent's text output back into the chunk's primary text. |

Two notes that bite:

- **The `field=` enum is narrower than the stage list.** The canonical `field=` values
  per the SDK's `WorkflowStepConfigField` literal are the eight in the right column
  above. The stage identifiers `sect-instruct` and `search-query` are
  **not** in that literal — and the server **silently drops them to `null`** when
  passed (no error, no rejection — just `field` ends up unset on the stored workflow).
  Don't use a stage name where a field name is expected; the SDK literal is the
  authoritative list.
- **Per-stage element-type targeting.** Each step configuration targets one or more
  element types (`all`, `paragraph`, `table`, `figure`, `json`, `table-figure`) — these
  appear as the keys on the `WorkflowStep` SDK class. On the wire the key is `table-figure`;
  the SDK attribute is `table_figure` (and `all` / `json` become `all_` / `json_` in
  Python because they collide with builtins).

See `references/12-python-sdk-objects.md` §6–§9 for the full SDK class details and
the same vocabulary table.

#### Engine configuration

To use a **custom LLM endpoint** instead of GroundX's built-in model for a step,
supply an `engine` object. The same field exists on the wire and on the
`WorkflowEngine` SDK class — wire form is camelCase, SDK form is snake_case:

| Wire/REST key | Python SDK attr | Description |
|---|---|---|
| `apiKey` | `api_key` | Bearer token for the custom LLM endpoint. |
| `baseURL` | `base_url` | Base URL of an OpenAI chat completion-compatible endpoint. |
| `engineID` | `engine_id` | Model name to include in the request. |
| `maxImages` | `max_images` | Optional positive limit for the combined image attachments in each provider request using this engine. Omission uses the default of 50. |
| `service` | `service` | Identifies the kind of endpoint — see §1.3.1 below. The field name is `service` on **both** wire and SDK; earlier versions of this reference incorrectly called it `serviceType`. |
| `reasoningEffort` | `reasoning_effort` | One of: `minimal`, `low`, `medium`, `high`. |

`maxImages` follows the selected model engine, not the workflow step type. Set it only
on routes whose provider or model has an image limit. Normal engine precedence selects
one value: application config seeds defaults, workflow engines supersede config, and an
authored step engine supersedes its workflow engine default. No separate route-specific
image-count value overrides the selected engine. Page images and crop images share one
combined request-wide count. If the count is exceeded, GroundX removes earlier images
first and preserves all text; later crop images therefore survive in the current summary
request layout. If the selected engine omits `maxImages`, GroundX uses the default of
50. An explicit positive value takes precedence over this default.
The independent `openai-base64` serialized request-size guard may still remove images by
byte size. The Python `max_images` attribute requires an SDK release generated from the
Fern contract that contains this field; use the REST `maxImages` key with older SDK
versions.
The 50-image default is a fallback, not a universal provider-safe limit. When a provider
or model supports fewer than 50 images, set an explicit `maxImages` to its tested lower
limit. For DeepInfra `google/gemma-4-31B-it`, set `maxImages` to 30. Do not apply 30 to
another provider or model without verifying its limit.

See `references/12-python-sdk-objects.md` §3 for the `WorkflowEngine` constructor
example.

Use "per-agent model configuration" only when the agent maps to a specific workflow step
that carries an `engine` object. If the request asks for a broader per-agent model switch,
or a separate account/bucket model-config endpoint, treat that scope as source-pending
until a source documents it.

### 1.3.1 service vocabulary

`service` is a label describing the kind of OpenAI-compatible endpoint the
engine points at. In practice it does almost nothing — its only behavior is that
two values prepopulate `baseURL` when `baseURL` is not explicitly set. Beyond
that, it is account metadata. The **canonical** values (those listed in the SDK's
`WorkflowEngineService` literal) are:

| Value | Behavior |
|---|---|
| `openai` | Prepopulates the public OpenAI `baseURL`. Override by setting `baseURL` explicitly. |
| `openai-base64` | Same prepopulation as `openai`, but images are base64-encoded into the request payload instead of referenced by URL. Use this against any OpenAI-compatible endpoint — including a hosted one — when the model cannot fetch URLs (network-isolated, private deployment, or the provider doesn't accept image URLs). |
| `azure` | Prepopulates the Azure OpenAI `baseURL`. Override by setting `baseURL` explicitly. |
| `deep-infra` | Account metadata only — no prepopulation. `baseURL` must be supplied. Use for a DeepInfra-hosted endpoint. |
| `hosted` | Account metadata only — no prepopulation. `baseURL` must be supplied. Use for any other third-party-hosted OpenAI-compatible endpoint. |

Only `openai` and `azure` (and their `-base64` variants) actually drive endpoint
behavior. The other values are labels for accounting and reporting; the request
is determined by the explicit `baseURL`, `engineID`, and `apiKey`. Pick whichever
value most accurately describes the deployment.

The server currently still accepts the legacy value `eyelevel` (used historically
for EyeLevel-self-hosted endpoints), but it was removed from the SDK
`WorkflowEngineService` literal — pass `hosted` (with an explicit `baseURL`) for
forward-compatibility.

For configuring **custom prompts** using GroundX's built-in LLM, use the
`WorkflowStepConfig` / `WorkflowPromptGroup` SDK objects described in
`guides/09-workflows.md` §6. For prompt wording, use
`guides/10-prompt-writing.md`.

All `steps` and `extract` fields are optional — omit them to use GroundX defaults.

#### Updates are custom overlays

Workflow updates use the same model as workflow creation: the body describes the
custom overlay relative to GroundX defaults, not a delta against the previously
stored custom workflow. Send only the fields you want to customize. Omitted step
settings fall back to defaults.

This structured update model applies only to workflows authored as structured
workflow fields. For a YAML-authored workflow, do not send structured fields
such as `steps`, `customSteps`, `outputRoutes`, or `leafFields` to change an
engine. That replaces the stored definition and authored-source lineage. Edit
the complete authored YAML and resubmit it in `yaml` so every custom step, route,
and field is preserved.

A name-only update is not a metadata-only patch. If custom processing settings
should remain in effect, include those custom settings again in the update body.

| Update shape | Meaning |
|---|---|
| Step omitted | Use the default step and remove any previous custom override for that step. |
| Step value `null` | Disable/clear that default step. |
| Step config with only `engine` | Use the default step config and prompt with the custom engine. |
| `prompt` omitted or `prompt: {}` | Use the default prompt group. |
| `prompt: null` | Use no prompt group for that step config. |
| `prompt.request: null` or `prompt.task: null` | Clear only that prompt member and default omitted members. |
| `prompt.request` or `prompt.task` object | Use the supplied custom prompt member and default omitted members. |

`prompt.request.additionalContext` and `prompt.task.additionalContext` are additive
workflow prompt supplements. They append extra instructions to the default full
request or task prompt without replacing that prompt. Each value is limited to
4096 UTF-8 bytes. Workflow-level `template.CUSTOM_INSTRUCTIONS` remains a global
fallback, but prompt-member `additionalContext` takes precedence for that one prompt
render. Use it only on fixed GPT or EyeLevel workflow default request/task prompts.
Do not put `additionalContext` under `customSteps`, nested `useExtras` prompt objects,
or prompt members that replace the full prompt with `prompt`, `role`, `long`, or `val`.

If you are working against a backend that predates default-overlay workflow
updates, send explicit prompt objects for any step that must not become empty.

## 2. workflow_create / POST /v1/workflow

Create a new workflow definition. All fields are optional — creating a workflow with no
fields creates a default-configuration workflow.

**MCP discovery:** List operations and describe `Workflow_create` first, then:
```json
{
  "operationId": "Workflow_create",
  "args": {
    "name": "technical-docs",
    "chunkStrategy": "element",
    "sectionStrategy": "chunks"
  }
}
```
Tool: `call_operation` → returns `workflow.workflowId`

**REST:**
```http
POST /v1/workflow
X-API-Key: YOUR_API_KEY
Content-Type: application/json

{
  "name": "technical-docs",
  "chunkStrategy": "element",
  "sectionStrategy": "chunks"
}
```

**Response:** `{ "workflow": { "workflowId": "uuid", "name": "technical-docs", ... } }`

## 3. workflow_validate / POST /v1/workflow/validate

Validate a workflow definition without creating or modifying anything. The request body
matches `workflow_create`, including authored workflow YAML in `yaml`; the server
compiles and validates it, then returns the compiled workflow on success.

**MCP discovery:** List operations and describe `Workflow_validate` first, then:
```json
{
  "operationId": "Workflow_validate",
  "args": {
    "name": "technical-docs",
    "yaml": "workflow: ..."
  }
}
```
Tool: `call_operation`

**REST:**
```http
POST /v1/workflow/validate
X-API-Key: YOUR_API_KEY
Content-Type: application/json

{
  "name": "technical-docs",
  "yaml": "workflow: ..."
}
```

**Response:** `{ "workflow": { ... } }` — compiled workflow object. Validation failures
return the same structured error shape as create.

## 4. workflow_list / GET /v1/workflow

List all workflow definitions associated with the API key.

**MCP discovery:** List operations and describe `Workflow_list` first, then:
```json
{
  "operationId": "Workflow_list",
  "args": {}
}
```
Tool: `call_operation`

**REST:**
```http
GET /v1/workflow
X-API-Key: YOUR_API_KEY
```

**Response:** `{ "workflows": [...] }` — array of workflow objects.

## 5. workflow_get / GET /v1/workflow/{id}

Look up a workflow by its `workflowId` (UUID), or by a `groupId` or `bucketId` to find
the workflow currently assigned to that group or bucket.

**MCP discovery:** List operations and describe `Workflow_get` first, then:
```json
{
  "operationId": "Workflow_get",
  "args": {
    "id": "workflow-uuid"
  }
}
```
Tool: `call_operation`

Optional inputs:

| Field | Meaning |
|---|---|
| `format` | `json` returns the compiled workflow object; `yaml` returns the stored authored workflow YAML source when available. |
| `metadataOnly` | When true, returns workflow metadata such as `workflowId` and `updatedAt` without the workflow extract/settings body. |

**REST:**
```http
GET /v1/workflow/workflow-uuid
X-API-Key: YOUR_API_KEY
```

**Response:** `{ "workflow": { ... } }` — workflow object.

Workflow readback may preserve `null` for optional relationship and step fields,
including `workflow.relationships.documents`,
`workflow.steps.chunk-instruct.figure`, and
`workflow.steps.chunk-instruct.table-figure`. Those shapes are REST- and Python
SDK-valid. If hosted MCP `workflow_get` fails output validation on those paths,
classify it as MCP output-schema drift and use REST or the Python SDK with an
`X-API-Key` from env/session secret storage while the hosted schema is fixed.

## 6. workflow_update / PUT /v1/workflow/{id}

Update an existing workflow definition. Supply the desired custom overlay relative
to GroundX defaults. Omitted step settings return to defaults; they do not
preserve previous custom values. This also applies when the update changes only
the workflow name.

**MCP discovery:** List operations and describe `Workflow_update` first, then:
```json
{
  "operationId": "Workflow_update",
  "args": {
    "id": "workflow-uuid",
    "name": "technical-docs-v2",
    "chunkStrategy": "size"
  }
}
```
Tool: `call_operation`

**REST:**
```http
PUT /v1/workflow/workflow-uuid
X-API-Key: YOUR_API_KEY
Content-Type: application/json

{
  "name": "technical-docs-v2",
  "chunkStrategy": "size"
}
```

**Input parameters:**

| Parameter | Required | Description |
|---|---|---|
| `id` | yes | UUID of the workflow to update (path) |
| `name` | no | New display name for the workflow (body) |
| `chunkStrategy` | no | Chunking strategy: `element` or `size` (body) |
| `sectionStrategy` | no | Section strategy: `chunks` or `page` (body) |
| `steps` | no | Custom processing steps object (body) |
| `extract` | no | Extract agent definitions object (body) |

**Response:** Updated workflow object.

To customize only a step engine, keep the overlay narrow:

```json
{
  "id": "workflow-uuid",
  "steps": {
    "chunk-summary": {
      "all": {
        "engine": {
          "apiKey": "CUSTOM_PROVIDER_KEY",
          "baseURL": "https://api.deepinfra.com/v1/openai",
          "engineID": "EyeLevel/gemma-4-31B-it-turbo",
          "service": "deep-infra"
        }
      }
    }
  }
}
```

Do not add `prompt: {}` to clear prompts; omit `prompt` or send `{}` to use the
default prompt group. To reset a previously customized or disabled step to
defaults, omit that step from the next update. If a stored workflow already shows
`prompt: {}` where custom prompts were expected, restore custom prompt text from
prior workflow JSON, logs, backups, or source YAML. For default prompts, resubmit
the desired overlay after the backend fix or recreate the workflow from a clean
source definition.

## 7. workflow_delete / DELETE /v1/workflow/{id}

Delete a workflow definition by its `workflowId`. This removes the definition but does
not affect documents already processed with it.

**MCP discovery:** List operations and describe `Workflow_delete` first, then:
```json
{
  "operationId": "Workflow_delete",
  "args": {
    "id": "workflow-uuid"
  }
}
```
Tool: `call_operation`

**REST:**
```http
DELETE /v1/workflow/workflow-uuid
X-API-Key: YOUR_API_KEY
```

**Response:** `{ "message": "OK" }`

## 8. workflow_get_account / GET /v1/workflow/relationship

Get the workflow currently assigned at the account level (the default workflow applied
to all files unless overridden).

**MCP discovery:** List operations and describe `Workflow_get_account` first, then:
```json
{
  "operationId": "Workflow_get_account",
  "args": {}
}
```
Tool: `call_operation`

**REST:**
```http
GET /v1/workflow/relationship
X-API-Key: YOUR_API_KEY
```

**Response:** `{ "workflow": { ... } }` — the account-level workflow, if one is assigned.

## 9. workflow_add_to_account / POST /v1/workflow/relationship

Assign a workflow to the account level. This becomes the default for all ingested files
unless a more specific assignment (group, bucket) overrides it.

**MCP discovery:** List operations and describe `Workflow_add_to_account` first, then:
```json
{
  "operationId": "Workflow_add_to_account",
  "args": {
    "workflowId": "workflow-uuid"
  }
}
```
Tool: `call_operation`

**REST:**
```http
POST /v1/workflow/relationship
X-API-Key: YOUR_API_KEY
Content-Type: application/json

{ "workflowId": "workflow-uuid" }
```

**Response:** `{ "message": "OK" }`

## 10. workflow_remove_from_account / DELETE /v1/workflow/relationship

Remove the account-level workflow assignment. After removal, ingest uses the GroundX
default processing unless a group- or bucket-level workflow is assigned.

**MCP discovery:** List operations and describe `Workflow_remove_from_account` first, then:
```json
{
  "operationId": "Workflow_remove_from_account",
  "args": {}
}
```
Tool: `call_operation`

**REST:**
```http
DELETE /v1/workflow/relationship
X-API-Key: YOUR_API_KEY
```

**Response:** `{ "message": "OK" }`

## 11. workflow_add_to_id / POST /v1/workflow/relationship/{id}

Assign a workflow to a specific group or bucket. Files ingested into that group or bucket
will use this workflow instead of the account-level default.

**MCP discovery:** List operations and describe `Workflow_add_to_id` first, then:
```json
{
  "operationId": "Workflow_add_to_id",
  "args": {
    "id": 1234,
    "workflowId": "workflow-uuid"
  }
}
```
Tool: `call_operation`

**REST:**
```http
POST /v1/workflow/relationship/1234
X-API-Key: YOUR_API_KEY
Content-Type: application/json

{ "workflowId": "workflow-uuid" }
```

**Input parameters:**

| Parameter | Required | Description |
|---|---|---|
| `id` | yes | ID of the group or bucket to assign the workflow to (path) |
| `workflowId` | yes | UUID of the workflow to assign (body) |

**Response:** `{ "message": "OK" }`

## 12. workflow_remove_from_id / DELETE /v1/workflow/relationship/{id}

Remove the workflow assignment from the group or bucket identified by `id`. After
removal, the account-level workflow (if any) applies again.

**MCP discovery:** List operations and describe `Workflow_remove_from_id` first, then:
```json
{
  "operationId": "Workflow_remove_from_id",
  "args": {
    "id": 1234
  }
}
```
Tool: `call_operation`

**REST:**
```http
DELETE /v1/workflow/relationship/1234
X-API-Key: YOUR_API_KEY
```

**Response:** `{ "message": "OK" }`

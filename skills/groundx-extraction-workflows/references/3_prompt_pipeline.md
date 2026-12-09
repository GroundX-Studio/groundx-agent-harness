# 3. Prompt pipeline

How the YAML becomes the actual text the LLM receives. Read this when
designing a new group, choosing between extraction shapes, or debugging
why a field is or is not producing output.

## 1. Overview

```
prompt.yaml
  │
  ▼
prepare → final groups + workflow groups + route map (groundx.extract)
  │
  ▼
parse workflow groups → Group + ExtractedField data model
  │
  ▼
render → field-spec text + field-description bullets + group definition
  │
  ▼
wrap → "request" message (user) + "task" message (developer)
  │
  ▼
register → customSteps/outputRoutes/leafFields
  │
  ▼
upload → server-side per-chunk LLM calls produce JSON
```

Cashbot parses the authored YAML, renders prompts, and compiles custom steps and
routes. Harness submits the exact source and does not model that output locally.
Steps 5-6 happen on the GroundX platform.

## 2. Step 1: YAML parsing

The SDK parses the YAML into a typed data model:

- Top-level `extraction_policy_version: v1` selects the supported custom
  workflow YAML contract.
- `workflow.agent_chain` defines the runtime task schedule and must cover every
  executable workflow group.
- Real top-level YAML groups define the final data object.
- `_defs`, when present, expands into final groups before workflow routing.
- `_pseudo_groups`, when present, define workflow-only groups that route back to
  real final fields.
- The SDK emits `workflow_field_paths`, a route map from workflow field aliases
  to final-output JSON Pointer paths such as `/statement/account_number`.
- Each entry under a prepared workflow group's `fields:` block becomes an `ExtractedField`
  with a `Prompt` carrying its description, format, identifiers,
  instructions, and type
- Each field's `attr_name` is set automatically from its YAML key — this
  is the JSON key the LLM is instructed to use in workflow output

The data model is read-only; the YAML is the only edit surface.

## 3. Step 2: Field rendering

Each `ExtractedField` renders to a structured spec block:

```
## field_key

Field:                  field_key
Description:            <description>
Format:                 <format>
Example Identifiers:    <identifiers, comma-separated>
Special Instructions:
<instructions>
```

All fields in one group concatenate into the field-spec block the user
message will inject.

A condensed version — the field-description bullets — is also produced
for the developer message:

```
- **field_key** - <description>
- **other_key** - <description>
```

## 4. Step 3: Group prompt rendering

If the YAML group has a top-level `prompt.instructions` block, it renders
as:

```
# <group_name> Definition

<instructions>
```

This becomes the "Extraction Guidelines" section in the user message for
that group.

## 5. Step 4: Wrapper templates

The compiler wraps the rendered blocks with exactly two reusable templates:
one user-facing `request` prompt and one developer-facing `task` prompt. It
persists the rendered text under each compiled custom step:

```
customSteps[].config.figure.prompt.request
customSteps[].config.figure.prompt.task
customSteps[].config.paragraph.prompt.request
customSteps[].config.paragraph.prompt.task
customSteps[].config.table-figure.prompt.request
customSteps[].config.table-figure.prompt.task
```

The same generated prompt config is written for `figure`, `paragraph`, and
`table-figure`, with `includes.pageImages: true`, unless the YAML already
authored a molecule-specific override; authored overrides win for that molecule
only.

- **Request prompt:** document-analysis request, extraction guidelines, optional
  group definition, field-spec blocks, output contract, and final JSON-only
  notes. This is the per-extraction prompt the LLM acts on.
- **Task prompt:** structured-data assistant identity, evidence rules, process
  steps, field-description bullets, response-shape contract, parser-safety
  rule, and response-shape examples. This is the system-level context.

The wrapper templates are rendered server-side at create time. For a pilot that
needs domain-specific wrapper wording, author molecule-specific custom step
config in YAML or update the Cashbot compiler contract with tests.

By default, compiled extraction workflows set these built-in runtime steps to `null`:
`doc-summary`, `doc-keys`, `sect-summary`, `sect-instruct`, `chunk-summary`,
and `chunk-instruct`. That prevents the runtime from applying stock extraction
prompts before the custom steps run.

## 6. Choosing custom workflow steps

Harness workflow groups are wired through `workflow_step:`, declare an explicit
`role:`, and route outputs
through `customChunkOutputs`, `customSectionOutputs`, or `customDocumentOutputs`.
The custom step's `level` and `kind` determine how the platform runs the prompt.
Cashbot owns final routing; Harness never reconstructs final JSON from X-Ray.

Choose `level` with request fanout in mind. Estimate
`pages * chunks per page * chunk-level custom steps` before live ingest. Pseudo
groups reduce field and prompt load, but pseudo groups at `level: chunk` still
multiply requests. For long statement-style documents, use
`workflow.section_strategy: page` and `level: section` for broad statement
passes when chunk fanout approaches the 2000 request cap. Use chunk level for
local repeating records only when the estimate fits.

### 6.1 `kind: instruct`

- **Output shape:** one flat object
- **Cross-chunk behavior:** reconcile and merge (each chunk contributes
  partial fields)
- **Used for:** per-document workflow groups, often a `statement` group or
  another real final group that should merge partial fields
- **Mental model:** assembling one puzzle from pieces scattered across
  the document

A statement field like `invoice_date` may appear on chunk A only; an
address field may appear on chunk B only. Both chunks return JSON with
just their visible fields; the platform merges them into one flat
top-level object.

### 6.2 `kind: keys`

- **Output shape:** array of objects
- **Cross-chunk behavior:** aggregate (each chunk contributes complete
  records)
- **Used for:** repeating workflow groups, often a `charges` group
- **Mental model:** collecting stamps — each chunk adds more instances of
  a record

Each chunk that contains a record returns a complete record object. Compiled
custom routes write those records to the authored final group, such as
`charges`. The array shape does not decide whether repeated observations of
one record are matched or conflicting readings reach review. The configured
processing role, policy and task chain decide that behavior.

So a YAML step like:

```yaml
- name: charge_lines
  level: chunk
  kind: keys
```

means "run a chunk-level prompt that returns zero or more charge-line objects
from each chunk." It does not mean "extract key-value pairs for a single final
object." If the output should be one final object, use `kind: instruct`.

### 6.3 `kind: summary`

- **Output shape:** array of objects
- **Cross-chunk behavior:** aggregate (each chunk contributes complete
  records)
- **Used for:** a second repeating workflow group, often physical meters or
  metered-usage records
- **Mental model:** same repeated-record shape as `keys`, but through the
  summary step family

`kind: summary` does not mean "return one document summary object." A step like:

```yaml
- name: meter_records
  level: chunk
  kind: summary
```

means "run a chunk-level prompt that returns zero or more meter-record objects
from each chunk." If the output should be one final object, use
`kind: instruct`.

### 6.4 Decision rules

| Question | If yes |
|---|---|
| Does the field appear at most once per document? | custom step with `kind: instruct` |
| Are there many of these, each with the same shape? | custom step with `kind: keys` |
| Is this a second repeating record stream, such as meters beside charges? | custom step with `kind: summary` |
| Can observations of the same record disagree? | Keep stable identity separate from disputed values; select the supported record-review role and chain in `2_schema_design.md`, Runtime role labels |

Choose the record unit before the step kind. Two readings of one claim item
with different amounts can be one identity requiring review. Two distinct
items with the same amount remain separate. Do not add a disputed amount to
identity merely to avoid a conflict. `kind: keys` or `kind: summary` defines
an array response, not proof that record matching or review executes.

Use the existing processing choices in `2_schema_design.md`, Runtime role
labels. Intentional lists without matching and supported SDK assembly remain
valid; do not convert every array to hosted record review. Preserve each
path's supported identity types and optional missing-identifier behavior.

If a field is conceptually one-per-document but accidentally appears in
multiple chunks (e.g. a footer reprints the account number on every page), an
instruct-style step handles it correctly: the reconciliation step de-duplicates
identical values.

If a field is conceptually repeating but the runner produces one merged object
instead of an array, the workflow group is wired to the wrong custom step kind.
Move that workflow group to a repeating custom step or split it into a real
group with the right step kind.

### 6.5 Run extractors only on relevant pages

Use a page classifier when several extractors run on every page but most pages need few or none. The classifier costs one extra model call per page. It saves calls only when it skips more extractor calls than it adds. If every page needs the same fields, run the extractor directly.

Start from the [complete page-routing YAML](../examples/page-routing/prompt.yaml). It extracts a price from quotation pages and a phone number from contact pages. A page can contain both. A terms page can contain neither.

1. Set `workflow.section_strategy: page` and put the classifier first in `workflow.custom_steps` with `level: section`. GroundX groups the page's chunks before calling it. If the workflow needs page summaries, keep `sect-summary` as a separate step.
2. Give the classifier a prompt asking for one JSON boolean per decision. Use `includes: {pageImages: false}` when the decision can be made from the text. Include the page image when layout or marks matter. A classifier used only for routing needs no output field group.
3. On each extractor, also set `level: section`. Add `when: {source: classify_page, field: pricing, equals: true}` to run it only on a pricing page. Keep its ordinary field group, `workflow_step`, output keys and save. Each extractor checks its own condition.
4. Use `inputs: [{source: classify_page, field: pricing}]` only when the next prompt should also receive that value. `when` selects whether to call the model. `inputs` supplies data to a call. An omitted field reads the whole result.

For example, `{"pricing": true, "contacts": false}` runs only the pricing extractor. Two false values skip both extractors. A missing field or a string such as `"true"` is a dependency error. A deliberately skipped source skips its dependents.

**Scope.** A page step can read earlier results from that page or its document. A chunk step can also read its own earlier results. For a model task in `workflow.agent_chain`, put the rule on the task, for example `{task: qa_statement, inputs: [{source: reconcile_statement}]}` in the same branch. Worker tasks can use earlier document results or eligible task results in their branch. A page classification belongs on the page extractor. Save tasks stay unconditional.

**Verify before enabling.** The deployment must support workflow result references. Submit the complete YAML to `workflows.validate`. Replay labeled pages that should match, skip, and resemble a match. Compare the classifier's answer with the page label, then compare the model calls with that answer. For a single-language example, expect one classifier call per page, zero calls to a skipped extractor, one call per matching extractor, and a completed final save. Include summaries and downstream tasks separately when comparing total calls.

## 7. Custom workflow routing contract

Every prepared workflow group with fields must declare group-level
`workflow_step:`. Direct routed fields declare `workflow_output_key`; pseudo
fields use the pseudo field key as the output key and declare `path` to the
final field. The compiler rejects partially routed YAML instead of letting a
group disappear from `outputRoutes`.

The server-generated workflow has three public custom-workflow fields:

| Workflow field | What it carries |
|---|---|
| `customSteps` | Executable step definitions: `name`, `level`, `kind`, optional config, optional required template keys |
| `outputRoutes` | Where each workflow field writes in X-Ray and server output |
| `leafFields` | Final field metadata used by the hosted runtime |

Use X-Ray maps by custom step level:

| Step level | X-Ray map |
|---|---|
| `chunk` | `customChunkOutputs` |
| `section` | `customSectionOutputs` |
| `document` | `customDocumentOutputs` |

## 8. What the LLM sees at runtime

For every configured custom step scope the platform processes, the LLM receives:

1. The developer message (process instructions + field-description bullets
   + few-shot examples)
2. The user message (field-spec block + group definition + the chunk's
   text content + the chunk's page images, if `pageImages: True` is set)

The LLM responds with JSON whose keys are the workflow output keys: direct
fields use `workflow_output_key`, and pseudo fields use the pseudo field key.
The custom step `kind` controls whether GroundX treats the response as one
object (`instruct`) or a repeating record stream (`keys` or `summary`), then
makes the result available through `get_extract()`.

The harness-supported path keeps final groups stable while allowing workflow
groups to be direct real groups or pseudo execution groups. Use
`workflow_field_paths`, `outputRoutes`, and `leafFields` as diagnostics for
where custom step output lands in the final object.

For debugging — if a field is missing from the final JSON, the per-chunk
LLM response is visible via `get_xray()`. See §3 in `6_known_limitations.md`
for when to use X-Ray vs. tightening the prompt.

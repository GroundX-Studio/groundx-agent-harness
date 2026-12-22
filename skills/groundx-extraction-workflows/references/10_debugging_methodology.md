# 10. Debugging methodology

Before any command here creates local output, read [`local-artifact-closeout.md`](./local-artifact-closeout.md). Planned work must initialize and use its exact absolute run root. Ad-hoc work uses one dedicated root. Settle or hand off useful results, delete raw evidence, verify absence, and report what remains.

How to investigate failures in `groundx-extraction-workflows` skill output or
customer extractions. Complements `references/9_testing_methodology.md`,
which covers verifying that changes work in the first place — debugging
is what you reach for when a test reveals a problem.

For a wrong field, compare the source, the saved step output and `get_extract`.
[Replay the step](prompt-improvement-loop.md#replay-one-custom-step) to inspect a fresh
response. Use `explain_fields` to ask why the model picked a value. Check its
answer against the page. If the saved step had the right value and the final
JSON lost it, trace the later processing before editing the prompt.

## 10.0 Currency first

When observed behavior contradicts what this skill documents (the SDK rejects
a documented key, an API accepts something the docs say it will not, a
template behaves differently than described), run the local `groundx-studio`
server's `harness_doctor` tool before forming any hypothesis. It reports
whether the installed harness plugin is current and whether the venv's
`groundx` SDK sits inside `templates/requirements.txt`'s verified pin. A stale
install explains the mismatch more often than a defect does; update the stale
surface and reproduce before continuing here, and before filing an issue.

## 10.1 Diff-before-debug discipline

When a new customer onboarding or a regression produces unexpected
behavior **and** a known-working reference exists (production code,
prior customer, working notebook), the cheapest test is **artifact
diff**, not behavioral hypothesis.

### 10.1.1 The principle

When something works in a known reference but fails in your
implementation, **compare the artifact the system actually consumes**
(workflow JSON, request body, serialized config) **before forming
behavioral hypotheses**. Behavior is downstream of artifacts; mysterious
behavior usually has a boring artifact cause.

### 10.1.2 When this applies

- Onboarding a new customer with an existing production reference
- Diagnosing why a skill change regressed extraction
- Investigating "works for them, doesn't for us" reports

### 10.1.3 When it doesn't apply

- Brand-new domain with no reference — must reason from the SDK + docs
- Behavioral differences with no shared artifact format

## 10.2 Worked example — the v0.1.2 bug

invoice-001 testing produced `account_charges: []` despite per-chunk
X-Ray extractions being correct. The actual cause was a wire-format
issue in the retired local compiler: Pydantic v1's `.dict()` silently dropped
unset fields, so its generated workflow JSON was missing 5 of 7 `WorkflowSteps` slot keys
and 3 of 6 `WorkflowStep` variant keys per populated step. The
platform's aggregator silently skipped the chunk_keys → account_charges
step.

Debugging path actually taken (≈3 hours, 6 ingests across v3–v7):

- v3: rewrote prompt wrappers to match a reference manager (wrong direction)
- v4: removed schema fields without checking the workflow readback diff (wrong direction)
- v5: changed `section_strategy="page"` two-step flow (wrong direction)
- v6: added `workflows.add_to_account()` (wrong direction)
- v7: ran the reference manager directly — worked. Bug isolated to our path.
- v8: diffed workflow JSON — caught it.

Debugging path the discipline would have taken (≈5 minutes, 0 ingests):

- Capture the known-working server workflow readback via SDK introspection
- Register the same source YAML through the server compiler
- Diff the two readbacks
- 11 structural differences visible immediately

## 10.3 Useful diagnostic artifacts

- **X-Ray** (`gx.documents.get_xray(document_id)`) — per-chunk LLM
  output; shows what each chunk produced before platform aggregation.
  Preserve it to diagnose platform aggregation, but do not rebuild customer
  output locally. `get_extract()` is authoritative.
- **Workflow readback** (`gx.workflows.get(id, format="json")`) — what
  the platform actually persisted. The API compiles the submitted YAML
  server-side; there is no locally compiled submission body to inspect.
- **`run.log`** — JSONL event timeline from a `run_extraction.py`
  invocation. Useful for reconstructing the timing and ordering of
  the run after a sub-agent terminates. It redacts obvious account identity,
  auth header, API-key, bearer-token, and private-key values by default.
- **`timeout_summary.json` / `timeout_history.json`** — written when local
  polling reaches `--max-polls`. The latest summary includes process ID,
  workflow ID, bucket ID, last status, progress counts, scoreability, and the
  exact `python run_extraction.py --resume --out <run-dir>` command. Resume
  the same process before creating another workflow, bucket, or ingest.
- **`output_provenance.json`** — records which process/document produced the
  raw `output.json`, so stale output from an older run is not scored by
  accident.
- **`compare-report.txt`** — per-field PASS/FAIL diff against the
  mapped expected-answer JSON. Identifies which fields regressed.

## 10.4 Cleanup Boundaries

If setup fails before ingest, `run_extraction.py` may roll back a workflow it
created while that workflow is still unattached. After ingest starts, preserve
the workflow, bucket, process ID, X-Ray, and run logs for resume/debugging.

Use `cleanup_orphans.py` only for workflow-only orphan cleanup. It is dry-run by
default; destructive cleanup requires `--yes`; it deletes only workflows that
are clearly unattached/orphaned. It is not a bucket cleanup tool, and it is not
an attached-workflow cleanup tool.

## 10.5 Relationship failures

When a meter, charge, line item, or other related record is missing,
duplicated, or attached to the wrong parent, debug the relationship before
rewriting prompts:

1. Inspect the source document and find the printed values that should link the
   records.
2. Inspect X-Ray to see whether those values were parsed and extracted.
3. Check whether the expected answers use the printed value or a normalized
   system value.
4. Check the final JSON shape and the final-group identity/relationship metadata.
5. Verify the correct boundary: Cashbot compiled and dispatched the metadata;
   GroundX Python applied generic identity, reassembly, and relationship logic;
   the hosted extraction service applied only its service-specific policy.
   Harness must preserve raw output and must not repair it.

Common evidence problems include OCR or model ambiguity (`I` vs `1`, `O` vs
`0`), a value appearing on one page but not the page that contains the related
record, and expected answers that store a customer system value instead of the
printed document value.

## 10.6 Prompt-manager debug loop

For quickstart-style projects that use `manager.py`, `simple.yaml`, and
extract/reconcile/QA prompt modules, debug the run before rewriting prompts:

1. Check processing status and confirm the document completed.
2. Retrieve `get_extract` and inspect the structured result.
3. Retrieve `get_xray` and inspect the source chunk evidence.
4. Compare the initial extraction result shape against the expected output shape.
5. Verify the saved source revision, rendered request, evidence actually supplied
   and executed model. Source evidence elsewhere in X-Ray is insufficient.
6. Compare the actual initial response, review predecessor and reply, parsing and
   final saved result to locate the first incorrect value. Request private
   service evidence from GroundX support when it is not available publicly.
7. Change instructions only for an evidenced instruction problem; follow
   `prompt-improvement-loop.md` for controls, regression checks and stop conditions.

This keeps the today-path manager executable while preserving the future goal:
one YAML-driven `groundx-python/extract` abstraction.

## 10.7 Cross-references

- `references/9_testing_methodology.md` — verifying changes work
  proactively; this reference is for investigating why they don't
- `references/6_known_limitations.md` — legacy compatibility field vocabulary,
  convention ambiguities, and the escalation playbook
- `references/prompt-manager.md` — minimal today-path manager for
  quickstart-style prompt modules
- `CHANGELOG.md` `[0.1.2]` entry — full bug narrative

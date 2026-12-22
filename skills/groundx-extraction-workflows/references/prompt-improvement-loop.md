# Prompt Improvement Loop

Before any command here creates local output, read [`local-artifact-closeout.md`](./local-artifact-closeout.md). Planned work must initialize and use its exact absolute run root. Ad-hoc work uses one dedicated root. Settle or hand off useful results, delete raw evidence, verify absence, and report what remains.

Use this guide when extraction output is missing, wrong, or weaker than the expected
quality bar.

**Testing a prompt on a completed document?** [Replay one step](#replay-one-custom-step).
`workflows.replay` runs one extraction step without
processing the whole file again. Inspect `outputs`. If a choice looks wrong,
use `explain_fields` in a separate call to ask the model why it chose that value.

For current live runs, score the raw GroundX `get_extract` response captured as
`output.json`. Treat X-Ray as diagnostic evidence, not as a second output or an input
for local reconstruction.

## What Looping Means

Looping is the repeated process of diagnosing one problem, making one change, compiling,
running or rescoring, and checking whether the change improved the result without a
regression.

One loop is:

1. Pick one field or one group rule.
2. Locate the source evidence in the document and X-Ray.
3. Compare source evidence, expected answer, raw `get_extract` output, and X-Ray evidence.
4. Source-adjudicate disagreements before changing YAML.
5. Classify the miss.
   If a custom extraction prompt is responsible, replay the original YAML
   on the saved input. Check any explanation against the source.
6. Change one prompt or one group rule.
7. Compile and inspect the prompt diff.
   For a replay comparison, test the edit on the same chunk or page with
   explanations off. Check all fields, including previously correct ones.
8. Run or rescore.
9. Score the result.
10. Record artifacts, accuracy delta, and the next decision.

## Classify the miss

Use the smallest category that explains the failure:

- **Prompt quality**: the source has the value, but the prompt did not explain how to
  identify or choose it.
- **Group prompt**: record selection or shared group rules are wrong.
- **Expected-answer issue**: the expected value is unsupported, normalized differently,
  or mapped to the wrong field.
- **X-Ray issue**: the source evidence is missing or OCR/layout did not capture it.
- **Hosted identity or relationship behavior**: raw extraction does not reflect
  supported YAML identity or relationship intent.
- **Platform behavior**: workflow execution, image evidence, or runtime behavior blocked
  the right result.

## Debug Decision Tree

Use this before changing YAML:

1. If the expected answer and extraction disagree, inspect the source document first.
   Expected-answer issues include unsupported values, wrong field mapping, or different
   normalization. If the expected answer is not source-supported, fix the expected answer
   or mark the field unscoreable. Do not change the prompt.
2. If the source document does not support the value, follow the declared
   missing-value rule, including null only where allowed and required key presence.
   Do not prompt around a value that is not there.
3. If X-Ray is missing the source evidence, classify this as X-Ray issues or platform
   behavior. Do not keep tightening prompts until the source evidence is available.
4. Verify the saved authored workflow revision and rendered request. Inspect the
   text, page images and scope actually supplied, and the model that executed.
   Evidence elsewhere in X-Ray and a requested model setting do not prove what
   this request received. Resolve stale settings or missing request evidence
   before changing wording.
5. Compare the initial response with parsing/loading, record review, final save
   and raw `get_extract`. Find the first incorrect result. A correct value
   removed by later review is not an initial-reading failure. If private stage
   evidence is unavailable, preserve the identifiers and ask GroundX support
   to trace it; do not guess which prompt failed.
6. If raw extract omits supported identity or relationship behavior, preserve
   the raw artifact and file a product defect in the owning repository. Do not
   add a Harness mutation fallback.
7. If raw extract is missing, `progress.errors` is populated, or the run never reaches
   extract retrieval, debug runtime processing failures before scoring or changing
   prompts.
8. If captured rendered request evidence does not contain the YAML rule you changed,
   fix the server authoring path or stale workflow before running again.
9. Once evidence identifies a missing or contradictory instruction, change one
   coherent field or group policy. Compare all affected rendered instructions,
   including review prompts. Test the correction and previously correct cases
   with unchanged source checks; matching totals alone do not prove retention.

When comparing models, keep source documents, prompts and checks identical and
change only the model. Verify the executed model at each relevant stage. Keep
repeat runs within the iteration budget, retain variation and failed candidates,
and do not infer a universally better model or reliability rate from a few cases.

## One change per loop

Make one meaningful change per loop. Examples:

- tighten one field's exclusion rule
- add one representative identifier
- move one shared rule to group-level `prompt.instructions`
- adjust one expected-answer mapping after source-adjudication

Do not rewrite a whole group because one field failed. If several fields fail for the
same reason, fix the shared group rule and record that decision.

## Run or rescore

Choose the cheapest valid verification:

- If only expected-answer mapping changed, rescore existing output.
- For a prompt edit, run server validation. To test one step, use replay below.
- For final scoring, register and rerun only with separate authorization.
  Score the new raw `get_extract` result.
- If raw X-Ray already proves the platform missed source evidence, do not keep
  rewriting prompts.

Inspect captured rendered request evidence before judging prompt propagation. A YAML
edit that does not reach the model request cannot improve extraction.

### Replay one custom step

Use the public Python SDK with an authenticated `gx` client and the `document_id`
of a completed document the account owns. Replay is on by default. If the SDK
lacks `workflows.replay` or the server denies access, stop and report the blocker.
Never ingest, change a workflow or use private tools as a fallback.

Use the default GroundX engines. Replay rejects workflow and step engine
overrides to preserve server image and token limits. If the original YAML
requires an override, stop and report that the baseline cannot be replayed.

Choose one routed custom extraction step and one zero-based chunk index in
the parent X-Ray. Index 12 selects only that chunk for a chunk step, or the
whole containing page for a page-section step. GroundX reconstructs the step
from saved evidence, including earlier results. It leaves the saved workflow
and extract unchanged.

Send the contents of your local v1 YAML file. Run the original prompt
first with the `explain_fields` line removed.
To investigate a wrong value, run the example as shown. Replace `extract_invoice`,
`total_due` and index `12` with the step, YAML field and chunk from your document.

```python
from pathlib import Path

if not callable(getattr(gx.workflows, "replay", None)):
    raise SystemExit("Replay is unavailable in this GroundX SDK.")

result = gx.workflows.replay(
    document_id=document_id,
    yaml=Path("prompt.yaml").read_text(encoding="utf-8"),
    step="extract_invoice",
    chunk_indices=[12],
    explain_fields=["total_due"],
    request_options={"max_retries": 0},
)
replay = result.replay
print(replay.status, replay.outputs, replay.explanations)
print(replay.process_id, replay.step, replay.chunk_indices, replay.page_numbers)
```

If `total_due` has `workflow_output_key: amount`, look for `amount` in both
`outputs` and `explanations`. For a list, match rows by position. If the model
cites a subtotal, check the page and try a rule such as "Use the amount
labeled Total Amount Due. Exclude the subtotal."

Explanations change the prompt for the whole step. **Omit `explain_fields`
from both comparison runs.** Change only the target instructions and rerun
on the same document and index. Compare `result.replay.outputs` only when
both runs completed on the same document with matching `process_id`, `step`,
`chunk_indices` and `page_numbers`. If any differ, report the mismatch and
stop. Start a new comparison on matching input. Check the target field,
previously correct values, repeated rows, nulls and empty lists.

Report `xray_reconstruction` as a new response to input rebuilt from X-Ray.
It cannot establish what the model originally saw or prove final accuracy.
Unmeasured usage is unknown.

- `skipped` means the step made no model call. Stop without scoring it.
- For 400, correct the named input. For 401, 403 or 404, check access and
  the document ID. For 409, report the missing or incompatible saved context.
- For 429 or server errors, stop and report the error. A timeout can follow
  model execution. Keep SDK retries off for replay only (TypeScript request
  options `{ maxRetries: 0 }`).

## Source-adjudicate before scoring

When expected answers and extraction disagree, inspect the source document before calling
it a miss. Record:

- field path
- source location
- expected value
- extracted value
- source-supported value
- scoreability decision
- rationale

Only count true source-supported misses against prompt quality.

## Stop Conditions

Stop looping and escalate or hand off when:

- the same field does not improve after a clear prompt fix
- a new run causes a regression in fields that previously passed
- the miss is caused by missing source evidence in X-Ray
- the expected answer is not source-supported
- the prompt would need sample-specific wording to pass
- the workflow shape or hosted identity/relationship behavior is the real problem

## Artifacts

Keep enough artifacts that another agent can continue without guessing:

- source PDF or source reference
- prompt.yaml diff
- server workflow readback and captured rendered request excerpt
- raw GroundX `get_extract` output (`output.json`)
- X-Ray or diagnostic output
- score report
- source-adjudicated discrepancy list
- loop notes with hypothesis, change, result, regression check, and next step

## Good loop note

```text
Field: effective_date
Problem: raw `get_extract` output used a signature date.
Source evidence: page with selected effective-date option.
Change: field instructions now exclude signature/revision dates and require selected option evidence.
Result: field passed; no regression in related date fields.
Next: continue to next true miss.
```

## Weak loop note

```text
Improved dates.
```

This is not enough. It does not say what changed, why, what was verified, or whether
anything regressed.

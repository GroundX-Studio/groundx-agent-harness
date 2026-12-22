---
name: groundx-extraction-workflows
version: 0.2.0
description: >
  Use this skill when an agent needs to extract structured data from a PDF
  or other document using GroundX. Triggers include drafting or iterating an
  extraction YAML schema, compiling workflow JSON, running an extraction, comparing output
  to reviewer-provided expected answers, debugging missing or wrong fields, classifying
  pages or documents to select extractors, carrying document-wide context into page prompts, and
  planning a serious extraction pilot. Platform API operations delegate to
  `groundx-api`.
---

# GroundX Extraction Workflows

Start with the fields you want to extract. The [utility invoice](examples/utility-invoice/prompt.yaml)
and [insurance claim](examples/insurance-claim/prompt.yaml) examples show how to define those fields in YAML.

**Testing a prompt on a completed document?** [Replay one custom step](references/prompt-improvement-loop.md#replay-one-custom-step)
with `workflows.replay`. It is faster than processing the whole file again.
Show the returned values. To see why the model chose a value, request
`explain_fields` in a separate call. If a requested replay is unavailable,
report why. Never deploy or ingest as a fallback.

For page classification, use [boolean flags](examples/page-routing/prompt.yaml) when several extractors can apply,
or [a numeric form code](examples/numeric-page-routing/prompt.yaml) when just one applies.
For multiple invoices or employees in one PDF, see [combined PDFs](references/3_prompt_pipeline.md#combined-pdfs).
For document classification, [choose by document type](examples/document-routing/prompt.yaml) using a string such as `"invoice"` or `"purchase_order"`.

To pass a value to later steps, see [how to reuse statement units on every page](examples/document-context/prompt.yaml).

Keep `extraction_policy_version: v1` in authored YAML. GroundX writes metadata
version 2 automatically when a step uses `when` or `inputs`.
[Examples and expected results](references/3_prompt_pipeline.md#66-use-a-document-result-on-later-pages).

Before returning prose to a human, read `../RESPONSE_STYLE.md`. Its base rules apply to
everything you write. Add its external-writing section on top for Valantor or GroundX
collateral.

This skill is schema-first: the durable artifact is a YAML schema;
the GroundX API compiles it server-side; `deploy_workflow.py`
deploys a finished YAML through the GroundX Python SDK; `run_extraction.py`
runs the full ingest/poll/X-Ray/extract loop and can resume a timed-out local
poll with `--resume --out <run-dir>`. Interactive platform execution delegates
to `groundx-api`.

Before live ingest, estimate request fanout from expected pages, chunks per
page, and chunk-level custom steps. Pseudo groups reduce prompt load but pseudo
groups at `level: chunk` still multiply requests. For large statement-style
documents, prefer `workflow.section_strategy: page` with `level: section` when
the chunk estimate approaches the request cap.

For public extraction documentation and installed-agent runtime guidance, read
`references/public-docs.md` first. Public docs should use the GroundX SDK path,
including `client.ingest(...)`, and keep harness/compiler internals out unless
the user explicitly asks for SDK internals.

Before authoring or running a demo, confirm the source document is attached or
at a path the user explicitly supplied. Do not search ambient files for it. If
it is missing, ask for a secure attachment or approved private path and the
desired fields. Do not guess a schema, populate results, claim execution, or
claim accuracy.

For protected source assets, QC links and raw capture, read `references/4_sdk_integration.md`.

## Routing Contract

- **Role:** `artifact`.
- **First-entry intents:** schema-first extraction, extraction YAML, extraction
  workflow authoring, server workflow creation, field-accuracy iteration, pilot
  acceptance criteria, or comparison to expected answers.
- **Deferrals:** interactive workflow registration, bucket attachment, document
  ingest, polling, and extraction retrieval route to `groundx-api`; on-prem
  deployment questions route to `groundx-on-prem`; architecture questions route to
  `groundx-architecture`.
- **Before producing output:** read this skill's reference index and schema/compiler
  guidance before drafting YAML or workflow JSON.
- **Misuse cases:** do not put real API keys in generated files, examples, logs,
  prompts, or transcripts. Use `deploy_workflow.py` for local deploy-only SDK
  execution, `groundx-api` MCP for interactive agent operations, and
  `run_extraction.py` for deploy + ingest + poll + X-Ray + extract.

## Fast Path

1. Read `references/README.md`.
2. Before any local run or output is created, read
   `references/local-artifact-closeout.md`. Planned work uses its initialized absolute
   run root; ad-hoc work uses one dedicated root and the manual closeout checklist.
3. For the broad ordered workflow path, read `references/workflow-how-to.md`.
3. For public extraction docs, read `references/public-docs.md`.
4. For a new customer or serious pilot, read `references/customer-onboarding.md` and
   optionally `references/openspec-pilots.md`.
   If the source document is missing, stop before drafting and use
   `references/13_customer_intake.md`.
5. Draft or revise `prompt.yaml` using `references/16_prompt_writing.md`,
   `references/prompt-quality.md`, `references/prompt-improvement-loop.md`,
   `references/2_schema_design.md`, and `references/3_prompt_pipeline.md`.
   When only some pages need extraction, read section 6.5 and use
   `examples/page-routing/prompt.yaml` to decide whether a classifier saves calls.
6. If the domain needs custom extract/reconcile/QA prompt wrappers, read
   `references/prompt-manager.md` and use `templates/prompt_manager.py` as the
   minimal today-path manager.
7. Validate the YAML with the server (`gx.workflows.validate(name=..., yaml=...)`).
8. Estimate request fanout with `templates/estimate_workflow_requests.py` or
   live-run preflight before ingest.
9. For a finished YAML, read `references/deploy.md`, then use
   `templates/deploy_workflow.py` to deploy the workflow through the GroundX Python SDK.
   For a full local run, use
   `templates/run_extraction.py`. For interactive platform execution, route to
   `groundx-api`.
10. Score against expected answers: `templates/score_extraction.py` for one document, or
   `templates/batch_extraction.py` to ingest + score a folder live. To re-score a captured
   run **offline (no re-ingest)** — after fixing expected-answer mappings or to score on
   another machine — use `templates/batch_score.py <run_dir> --keys-dir <expected-answers>`.
   If expected answers arrive as spreadsheets, documents, text files, PDFs, or
   human-review notes, map them into runner-shaped JSON before scoring.
11. Iterate one field at a time with `references/prompt-improvement-loop.md`; inspect
   X-Ray before tightening prompts when accuracy stalls or a field is wrong.
   For a prompt edit, compare both versions on the same saved input with
   explanations off. Confirm final accuracy with an authorized full extraction.

## What This Skill Produces

This skill produces `prompt.yaml`, server workflow readback in `workflow.json`, extracted JSON after
`groundx-api` execution, deploy metadata from `templates/deploy_workflow.py`, an
accuracy report when expected answers exist, and the minimal
`templates/prompt_manager.py` manager shape when custom prompt wrappers are needed. A
full deployable project scaffold is not part of the default deliverable.

## Pre-return Checklist

- [ ] Local artifacts passed `references/local-artifact-closeout.md`; report the exact
      removed root plus every durable handoff or intentionally unresolved run.
- [ ] YAML remains the durable source of truth.
- [ ] Workflow JSON is server readback from the registered source YAML.
- [ ] Finished-YAML deploy uses `deploy_workflow.py`; interactive platform execution
      delegates to `groundx-api`.
- [ ] No real GroundX API key appears in any artifact.
- [ ] Group decomposition is explicit.
- [ ] Request fanout is estimated from pages, chunks per page, custom steps, and
      pseudo groups before live ingest; large statement-style workflows consider
      `workflow.section_strategy: page`.
- [ ] Field fixes identify the specific YAML line or field to change.
- [ ] Prompt edits follow `references/16_prompt_writing.md`,
      `references/prompt-quality.md`, and `references/prompt-improvement-loop.md`.
- [ ] X-Ray was inspected before tightening prompts when accuracy stalls.

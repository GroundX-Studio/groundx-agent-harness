# 16. Extraction Prompt Writing

This is the first prompt-authoring reference for extraction work. It explains the whole
process first, then routes to the detailed prompt quality and improvement loop guides.

Pick a sample with two plausible answers, such as a signature date and
an effective date. Write the rule that distinguishes them. On a completed
document, [replay the step](prompt-improvement-loop.md#replay-one-custom-step)
to test the rule before saving it. Inspect the returned fields and ask the
model to explain an unexpected choice in a separate replay.

## High-quality extraction process

1. Read the source schema, field catalog, manifest, expected answers, and sample
   documents. Do not write prompts from field names alone.
2. Sketch the final JSON shape and the workflow groups. Keep groups small enough that
   the agent can reason over the fields together.
3. For each field, locate the field in at least one source document before writing the
   prompt. Record the visible label, surrounding context, value shape, and nearby values
   that should not be used.
4. Write field prompts with `description`, `identifiers`, `instructions`, `type`, and
   optional `format`, `required`, and `default`. Use `prompt-quality.md` for the
   checklist.
5. Put shared record-selection rules in group-level `prompt.instructions`. Do not repeat
   the same rule in every field when the whole group needs it.
6. Validate and register the YAML with the server. Inspect captured rendered request
   evidence when proving what the model received. Workflow readback alone is not proof.
7. Run extraction, retrieve raw output and X-Ray, then compare against expected answers
   only after source-adjudicating disagreements.
8. Improve by looping one field or one group rule at a time. Use
   `prompt-improvement-loop.md`.

The generic GroundX API prompt guide is useful background for chat prompts, but
extraction prompt work starts here because extraction quality depends on schema shape,
field evidence, X-Ray, scoring, and iteration.

## References

- `prompt-quality.md` defines what a good field, group, and wrapper prompt looks like.
- `prompt-improvement-loop.md` defines how to improve prompts without overfitting or
  losing regressions.
- `2_schema_design.md` defines YAML shape, workflow groups, and source schema rules.
- `3_prompt_pipeline.md` defines custom workflow step behavior and wrapper prompt flow.
- `5_validation.md` defines scoring and source-adjudicated expected-answer mapping.
- `8_iteration_and_feedback.md` defines iteration budgets, non-convergence, and handoff.

## Field prompts

Each field prompt should answer four questions:

1. What does this field mean, and what is in scope? Put that in `description`.
2. Where can evidence for it be found? Put at least one non-empty string in the
   required `identifiers` array; it cannot be empty. Use as many distinct visible
   labels or stable source cues as needed to represent the breadth of ways the label
   may appear. About three is common; use more when materially different forms justify
   them. Keep redundant variants to a minimum. This is a representative set, not a
   comprehensive list. Identifiers are location hints, not proof.
3. How should the model choose, reject, normalize, or return a value? Put short
   behavior-changing directives in `instructions`, with the positive rule first.
4. What shape should the value have? Put that in `type` and `format`.

Use the complete workflow type and format contract in `2_schema_design.md`. Ask for the
declared JSON shape directly. Use `bool` for native JSON `true` or `false`. Use `str`
only when the intended output is text, including the literal text `"true"` or `"false"`.
For `list` or `dict`, require a native JSON array or object. If structured data must live in a `str`, say
"JSON-encoded string" and explicitly reject a native array or object. Runtime
coercion can safely normalize compatible mismatches, but it is not a substitute
for a clear output contract. A failed conversion is not an approved final-null
answer; downstream validation and missing-value rules still apply. When null is
an allowed final value, include quoted `'null'` in the type list and specify
when to return it.

`format` is optional representation guidance preserved exactly as authored. It does not
change or validate `type`. Prefer an applicable OpenAPI format such as `date`,
`date-time`, `email`, or `uuid`, but use descriptive domain text when that is clearer.

Do not use output values, whitelists, conflicting labels, or negative examples as
identifiers. If an inferred value has a reusable source cue, the cue may be an
identifier, but the inference rule belongs in `instructions`.

Good field prompt:

```yaml
event_date:
  workflow_output_key: event_date
  prompt:
    description: Date when the covered event happened.
    identifiers:
      - Event Date
      - Date of Event
      - Occurrence Date
    instructions: |
      Use the date labeled as the covered event or occurrence date.
      Do not use a report date, signature date, received date, or revision date.
      Return null if no event date is shown.
    format: YYYY-MM-DD
    type: [str, 'null']
```

Avoid vague prompts such as "find the relevant date". Say which date wins and which
nearby dates are wrong.

## Group prompts

Use group-level `prompt.instructions` for rules that apply to every record in a group.

Use it for:

- what counts as one record
- what to exclude
- how to handle subtotals, totals, duplicates, headers, or repeated footers
- rules shared by several fields

Good group prompt:

```yaml
items:
  prompt:
    instructions: |
      Extract each requested item supported by a source row, column, or labeled value.
      Preserve distinct requested items even when they share a physical line.
      Exclude a combined total that only repeats the requested items.
      Retain a requested value when a summary or heading is its only source.
```

Do not bury group-wide rules in one field. If the rule affects record selection, put it
on the group. Check that field and rendered reconcile/QA instructions agree with it;
repair a contradictory policy together rather than append competing exceptions.

For example, a requested settlement amount may exist only in a summary. That
does not make it an extra item. If the output instead requests each component,
retain those components and exclude a total that repeats them. Let requested
meaning, not a label such as summary or adjustment, determine eligibility.

Preserve printed signs, zeroes and decimal positions. Prefer a printed value
over a chart estimate for the same requested quantity, period and unit. A daily
average is not a monthly total. State whether estimates or derivation are
allowed; otherwise follow the declared missing-value and key-presence rules.

## Dates, names, codes, and selected values

- Dates: say the exact date role, output format, and which nearby dates are not valid.
- Names: say whether to return the printed name, legal name, short name, or normalized
  value.
- Codes: preserve printed codes exactly unless the user asks for normalization.
- Selected values: when the source uses checkboxes, radio buttons, marked rows, or
  selected states, the selection mark confirms the value. Nearby unselected labels are
  evidence only for locating the field, not for choosing the value.

## Wrapper prompts

Custom extract, reconcile, and QA wrappers should stay thin.

- Extract prompt: source evidence plus field specs in, JSON out.
- Reconcile prompt: candidate values plus source evidence in, best supported value out.
- QA prompt: proposed JSON plus field rules in, corrected JSON or issues out.

Do not put customer business logic only in wrapper prose when it belongs in `prompt.yaml`
metadata or group instructions. YAML should remain the durable source.

When configured by the runner, response parsing gets one bounded retry for
malformed JSON or a wrong final response type. The second failure remains
terminal. Keep wrappers strictly JSON-only and do not add transport or stage
retry instructions to the prompt. Ordinary logs and terminal exception messages
omit provider content. The SDK trace callback retains exact parser evidence for
an authorized private diagnostic path.

## Iteration rules

When a value is wrong:

1. Inspect X-Ray and the per-step output first.
2. Decide whether the problem is field wording, group wording, expected-answer mapping,
   hosted identity/relationship behavior, or another platform behavior.
3. Change one thing.
4. Recompile and compare the prompt diff before re-running.
   For a custom extraction step, replay both versions on the same saved
   input with explanations off. Check the other fields for regressions.
5. Run or rescore, then record whether the change improved accuracy or caused a
   regression.
   Rescore existing output if only the answer key changed. Confirm a prompt
   change with an authorized full extraction before reporting final accuracy.

Do not tune prompts to match an expected answer until the source document proves that
expected answer is correct.

## Scope by printed position, not category name

Before writing a rule like "taxes are account-level," check whether that
category can also print inside one instance of the repeating entity (a
per-meter tax line, a per-line-item fee). On multi-entity documents the same
category often appears both ways, and a by-name rule mis-scopes the per-entity
occurrences: on a live multi-meter bill, "taxes = account-level" stripped the
meter tag from per-meter tax lines and left $274 permanently unattributable.
Write the scoping rule from where the line is physically printed (which page,
sub-page, or section it appears in), and use the category name only as a
secondary signal.

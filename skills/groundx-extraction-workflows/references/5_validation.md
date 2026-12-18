# 5. Validation

Before any command here creates local output, read [`local-artifact-closeout.md`](./local-artifact-closeout.md). Planned work must initialize and use its exact absolute run root. Ad-hoc work uses one dedicated root. Settle or hand off useful results, delete raw evidence, verify absence, and report what remains.

How the comparison harness scores extraction output against expected answers,
how to map reviewer-provided expected answers before scoring, and how to read
its report.

## 1. The compare loop

The comparator (`skills/groundx-extraction-workflows/templates/score_extraction.py`) reads the
extracted JSON and a runner-shaped JSON expected-answer file and emits a
field-by-field report:

```
============================================================
EXTRACTION COMPARISON
============================================================

Answer key: 23 statement fields, 3 charges
Extraction: 23 statement fields, 3 charges

------------------------------------------------------------
STATEMENT FIELDS
------------------------------------------------------------
  ✅ acct_level_1: PASS
  ✅ inv_date: PASS
  ⚠️  billed_company_city: WARN (casing)
       Expected:  DANVILLE
       Extracted: Danville
  ✅ tot_amt_due: PASS
  ❌ pmts_app_thru_date: FAIL
       Expected:  2026-01-22
       Extracted: 2026-01-10

Statement: 22/23 passed

------------------------------------------------------------
CHARGES
------------------------------------------------------------
  [PASS] Classic Cable - Bulk: PASS
  [PASS] Franchise Fee: PASS
  [FAIL] FCC Regulatory Fee: FAIL
       line_item_amount: expected '0.40' got '0.04' [field-mismatch]

  per-field accuracy (charges):
    line_item_amount: 2/3 (67%)  [0 not-found, 1 mismatch]
    line_item_description: 3/3 (100%)

charges: 5/6 fields, 3/3 records matched, 0 extra

============================================================
SUMMARY
============================================================
  singleton fields: 22/23
  charges: 5/6 fields (83%), 3/3 records
```

PASS is the goal. WARN means a known-acceptable discrepancy. FAIL means
the field needs a tighter prompt or escalation. For groups, a single bad
field no longer zeroes the record — the per-field breakdown names exactly
what to fix.

### Combined PDFs

Keep raw `output.json` intact. For a split PDF, load `documentParts` from
`xray.json`, then load one independently reviewed answer key per range in page
order. For example, with a shared cover and two invoices, supply two keys.

```python
import score_extraction as score

parts = xray["documentParts"]
if not isinstance(output, list) or len(output) != len(parts) or len(keys) != len(parts):
    raise ValueError("Expected one result and one answer key per document")
reports = [score.compare_extraction(result, key) for result, key in zip(output, keys)]
```

The single-key scorer, batch tools and iteration loop cannot score the entire
array as one document. Without `documentParts` an array can represent rows.

### 1.1 Three ways to score

| tool | scope | ingest? |
|---|---|---|
| `score_extraction.py output.json expected_answers.json` | one document, raw GroundX `get_extract` output | no (offline) |
| `batch_extraction.py …` | a folder of documents | **yes** — live ingest + extract + score + aggregate |
| `batch_score.py <run_dir> --keys-dir expected_answers/` | a captured run (a `batch_extraction` `--out`) | **no** — re-scores raw `<doc>.extracted.json` offline |
| `batch_score.py <run_dir> --keys-dir expected_answers/ --artifact-kind final` | historical captured Harness final artifacts only | **no** — explicit offline compatibility for `<doc>.final_output.json`; current live runs never write it |

`batch_score.py` is the economical iteration loop: ingest **once** with
`batch_extraction`, then re-score the captured set as many times as you like —
after fixing an expected-answer mapping, comparison logic, or to score the same
run on another machine — **without paying for ingest again**. It imports only
the SDK-free `score_extraction` engine, so it runs anywhere with no GroundX
credentials. `aggregate_reports` lives in `batch_score.py` and is shared by
both `batch_extraction` (live) and `batch_score.py` (offline).

Artifact names matter:

- `output.json` and `<doc>.extracted.json` are raw GroundX `get_extract`
  responses.
- `final_output.json` and `<doc>.final_output.json` are historical Harness
  artifacts. Current live runs never write them. The batch scorer retains only
  explicit offline compatibility through `--artifact-kind final`.
- `xray.json` and `<doc>.xray.json` are debugging evidence, never scoreable
  customer output.

### 1.2 Expected-answer formats and mapping

Expected answers may arrive as runner-shaped JSON, spreadsheets, documents,
text files, PDFs, or human-review notes. Only runner-shaped JSON goes directly
into `score_extraction.py`; every other format must be converted or mapped
first.

When expected answers and extraction output disagree:

1. Ignore fields where both sides agree.
2. Inspect the source document for each conflict.
3. Decide whether the expected answer, extraction value, or neither value is
   source-supported.
4. Score only fields that can be mapped and adjudicated.
5. Mark unsupported reviewer notes, schema mismatches, or ambiguous source
   evidence as unscored or WARN with rationale.
6. Count improvements and regressions against the same adjudicated field set.
7. Do not claim current live improvement unless a new raw `output.json` exists.
   Historical final-artifact rescoring must remain labeled offline historical
   compatibility.

Keep a minimal mapping record for each reviewed field:

| field | meaning |
|---|---|
| `field_path` | JSON path in the runner output, such as `/claim/loss_date` |
| `expected_source_location` | where the expected answer came from: sheet tab + cell, document page/section, PDF page, text line, or reviewer note |
| `normalized_expected_value` | value after format normalization |
| `extracted_value` | value from `output.json` or the explicitly chosen local-final artifact |
| `source_support` | `expected_supported`, `extraction_supported`, `neither_supported`, or `ambiguous` |
| `scoreability` | `score`, `warn`, or `unscored` |
| `rationale` | one sentence explaining the decision |

## 2. Comparison rules

The comparator normalizes both expected and extracted values before
comparing, to avoid false negatives from trivial formatting differences.

### 2.1 Date normalization

Date strings in the form `M/D/YYYY` (or `MM/DD/YYYY`) are normalized to
`YYYY-MM-DD` before comparison. This means a CSV cell `1/22/2026` matches
an extracted value `2026-01-22` without false negative.

The normalization rule applies only when the value contains a `/` and is
≤10 characters long. Longer strings or strings without slashes are passed
through unchanged.

### 2.2 Float tolerance

Numeric fields are compared with a `0.01` tolerance. Both expected and
extracted values are parsed as floats; if their absolute difference is
under `0.01`, the field passes. This avoids false negatives from
representations like `38.99` vs `38.990` or `36.75` vs `36.7500`.

If float parsing fails for either value, the comparator falls back to
string comparison.

### 2.3 String comparison

String fields are compared case-insensitively after normalization.

| Outcome | Verdict |
|---|---|
| Exact case-sensitive match | PASS |
| Case-insensitive match (e.g. "DANVILLE" vs "Danville") | WARN (casing) |
| Extracted value is empty | FAIL (missing) |
| Both non-empty but mismatched | FAIL |

The casing WARN exists because some documents print mixed casing for the
same value. If casing matters for downstream use, either tighten the
field's `instructions` to enforce casing ("preserve original casing
exactly as printed") or accept the WARN.

## 3. Repeating-record (group) matching and field-level scoring

Comparing arrays of objects is harder than comparing flat dicts. The
comparator pairs records, then scores **each field within a matched
record** — never all-or-nothing:

1. For each expected record, find the extracted record with the best
   field overlap (no per-domain match key required — works for charges,
   meters, claims, line items, any repeating group).
2. If no match, mark the record `not_found` and count each value the key
   specified as a `not-found` field miss.
3. If matched, compare every field within the record. Each field gets a
   status **and a miss type** (see §3.1). A single bad field no longer
   zeroes the record: the record reports per-field detail, and group
   accuracy is computed field-by-field.
4. After matching all expected records, scan the extracted records for
   ones with no expected match — mark those `extra` (over-extraction).

This is the keystone of repeating-group accuracy. Under the old
all-or-nothing rule a meter that matched on 13 of 14 fields scored 0%;
field-level scoring reports it as ~93% and names the one field that
missed, turning an opaque `0%` into a precise iteration target.

The report carries, per group: a `field_breakdown` (per field name:
pass / scored / not_found / field_mismatch / expected_null), a
`record_summary` (matched / expected / extra / not_found), and the
summary tuples `records: (matched, expected)` and `fields: (passed,
scored)`. The batch rollup (`batch_extraction.aggregate_reports`) adds
`group_field_accuracy` (per-field-within-group across the whole set —
the precise iteration target), `group_record_coverage`, and
`group_top_misses`.

### 3.1 Miss-type classification

Every field within a matched (or not-found) record carries a `miss_type`,
so genuine extraction failures separate from non-failures:

| `miss_type` | Meaning | Counts toward accuracy? |
|---|---|---|
| `None` (clean pass) | exact or casing-only match | yes — pass |
| `expected-null` | expected-answer JSON has no value here | **no** — excluded from the denominator (informational only) |
| `not-found` | expected answer has a value; extraction produced nothing | yes — miss |
| `field-mismatch` | expected answer has a value; extraction produced a different one | yes — miss |

Legitimately-null expected-answer fields (e.g. a meter's `supplier_name` on a
direct-billed account) are **excluded** from the field-accuracy
denominator — they are not extraction targets, so they neither pass nor
fail. They are reported as `expected-null` counts separately.

The split is the triage tool. A cluster of `field-mismatch` on one field
across many records points at either a prompt problem (truncated /
non-verbatim descriptions) or an expected-answer artifact (DB-normalized
values that diverge from the printed document). A cluster of `not-found`
points at missed rows or a too-narrow prompt. `extra` records point at
over-extraction (subtotals, recap boxes, cross-chunk duplicates). See
`15_repeating_groups.md` for the prompt patterns that fix each.

A comparison policy can declare `record_keys` for a group of records with textual identifiers.
Set it to a map from the group name to its identifying field names. The scorer compares
the full tuple after text normalization. At least one component must be populated.
Within an identity, the usual field-overlap rule pairs individual occurrences.
Missing identities and surplus occurrences remain visible in the report.

### 3.2 The `extra` verdict

The `extra` verdict typically catches one of two patterns:

- The model is over-extracting subtotals/recap rows — fix by tightening
  the group-level `prompt.instructions` with explicit IS-NOT examples, or
  dedup cross-chunk duplicates with `unique_attrs` (see
  `12_business_logic.md`).
- The expected answers are incomplete — confirm with the user before changing
  the extraction.

## 4. What WARN means

WARN is not a failure. It means the field's value is acceptable but
worth flagging:

- **WARN (casing)** — string matched case-insensitively. Acceptable if
  downstream code is also case-insensitive; tighten the prompt if not.
- **WARN (value; key null)** — extraction produced a value the expected-answer JSON
  leaves null. Not a failure (extract the printed value anyway; the
  customer reconciles).

A WARN row should be either accepted with documentation or fixed in the
YAML. Do not let WARN rows accumulate silently across iterations.

## 5. Meters and other metered-usage groups

Meter groups score exactly like any other repeating group (§3): records
pair by best field overlap (no hardcoded `meter_number` key), then every
field scores individually with its miss type. Add expected meter records
under a top-level `meters` array in expected-answer JSON:

```json
{
  "meters": [
    { "meter_id": "A12345", "metered_usage_quantity": 1842 }
  ]
}
```

Spreadsheet expected answers do not have a general meter convention. Map them
into runner-shaped JSON before scoring. Spreadsheet and CSV files remain
supported as field-catalog inputs for the coverage helper, not as direct
`score_extraction.py` inputs.

## 6. Accuracy thresholds

Per-field accuracy is the primary metric: the fraction of scored fields
(singleton and within-group) whose verdict is PASS or an acceptable WARN.
For production-grade extractions the bar is ≥95% per-field PASS, with all
WARN rows explicitly accepted.

For repeating groups, read **field-level** group accuracy
(`group_field_accuracy`), not record pass/fail. The per-field breakdown
is what you iterate against: drive each field's accuracy up, and confirm
record coverage (matched vs expected, plus `extra`) separately so
over/under-extraction stays visible. A genuinely missing record (a missed
charge) shows as a `not_found` record / `docs_with_structural_failure`,
and for production billing the bar there is 0 missing records.

## 7. When to stop

Stop iterating when any of these is true:

- All FAIL rows are documented platform-side issues (see
  `6_known_limitations.md`)
- All FAIL rows are convention ambiguities the user has explicitly
  decided to accept
- Iteration is not converging — iteration N regresses or fails to
  improve over iteration N-1. See `8_iteration_and_feedback.md` §2 for
  the iteration budget and the non-convergence signal; do not tighten
  prompts further past this point.

Use `prompt-improvement-loop.md` before changing YAML: source-adjudicate the
disagreement, classify the miss, change one prompt or group rule, validate, run
or rescore, and check for regression.

Do not stop because the loop is "good enough" without recording why each
remaining FAIL or WARN is acceptable. The accuracy report is the
hand-off artifact for the user to review; it should be self-explanatory.

## Field comparison policies

Use explicit, versioned profiles when a field's content has multiple valid
representations. Keep expected answers and raw extraction values unchanged.
Assign profiles to exact paths; `[]` traverses array members. An example policy:

```json
{
  "version": 1,
  "profiles": {
    "currency": {"kind": "equivalence", "values": {"USD": ["USD", "currency_dollars"], "EUR": ["EUR", "currency_euros"]}},
    "customer": {"kind": "source_review", "criterion": "Identify the same customer; incidental site labels may differ only when the source establishes that identity."}
  },
  "fields": {"items[].charges[].currency": "currency", "customer_name": "customer"}
}
```

Currency aliases never convert amounts or infer a currency from an ambiguous
symbol. Native nested JSON compares structurally: `55` and `55.0` are equal;
strings, booleans, array order and duplicates remain significant. Only explicitly
configured selection lists ignore outer order. Existing scalar rules remain.

Single scoring accepts `--comparison-policy`, `--review-context`,
`--review-decisions` and `--report-json`. Batch scoring accepts the same policy
and `--review-context-dir` / `--review-decisions-dir`, each containing `<doc>.json`.
Its per-document accuracy file preserves the complete `comparison_report`,
including raw values and statuses, content statuses, policy, packets and decisions.
Pending reviews appear in individual and aggregate reports and make the batch
command exit nonzero. They never count as a pass.

A source review first produces packets for remaining string mismatches, after
record pairing. Supply context with `sources` entries containing a local PDF
`reference`, its `sha256` and a one-based physical `page`. `field_definitions`
maps each reviewed field path to its exact source description. `definition_source`
contains the local YAML `reference`, `sha256`, and `fields` mapping those same
field paths to arrays of YAML keys locating their descriptions. The scorer reads
the files, verifies hashes, page bounds and description contents. This optional
path uses `pypdf` and `PyYAML`; no GroundX credentials are needed.

An independent reviewer reads the packet, field definition and cited source pages.
Return a separate object with `version: 1` and `decisions`. Each decision contains
`packet_sha256`, `decision` (`equivalent`, `wrong` or `unresolved`), `reviewer`
with `id` and `version`, a specific `rationale`, and `citations` containing source
`sha256` and physical `page`. Use equivalent only when evidence resolves identity;
never strip numbers or legal-name components globally. Reviews cannot waive a
missing value, type difference or missing record, or change record pairing.

The packet binds all expected/extracted values, policy and verified context.
Changed inputs require fresh review. Missing, stale, duplicate or mismatched
receipts cannot produce a pass. Preserve raw comparison failures even when a
content-equivalence decision passes. Content equivalence does not waive a
separate output-shape contract.

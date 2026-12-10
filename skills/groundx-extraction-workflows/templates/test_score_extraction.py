"""Contract tests for score_extraction (scoring + the aggregate rollup).

Run: python -m pytest templates/test_score_extraction.py -q

Asserts score_extraction.py:
  - scores arbitrary nested record groups (not just statement/charges/meters),
  - scores per-field WITHIN repeating records (not all-or-nothing) + miss types,
  - distinguishes a legitimately null answer-key field from an extraction miss,
  - does not penalize extracting a value the answer key leaves null,
  - pairs records without per-domain hardcoded match keys,
  - loads JSON answer keys (keeping nulls) and rejects non-JSON formats,
  - aggregate_reports rolls per-doc reports into a consolidated field-level report.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import score_extraction as compare  # noqa: E402


def _statuses(field_results):
    return {r["field"]: r["status"] for r in field_results}


def test_arbitrary_group_is_scored():
    expected = {"singleton": {}, "groups": {"claims": [{"claim_id": "A1", "amount": "10.00"}]}}
    extracted = {"claims": [{"claim_id": "A1", "amount": "10.00"}]}
    report = compare.compare_extraction(extracted, expected)
    assert "claims" in report["groups"]
    assert report["summary"]["groups"]["claims"]["records"] == (1, 1)
    assert report["summary"]["groups"]["claims"]["fields"] == (2, 2)
    assert report["has_failure"] is False


def test_null_expected_and_null_extracted_is_match_not_miss():
    expected = {"singleton": {"bill_reference_id": None}, "groups": {}}
    extracted = {"bill_reference_id": None}
    report = compare.compare_extraction(extracted, expected)
    st = _statuses(report["singleton"])
    assert st["bill_reference_id"] == "PASS"
    assert report["has_failure"] is False


def test_nested_singleton_group_scores_against_nested_extraction():
    expected = {
        "singleton": {
            "statement.sp_inv_num": "UTIL-2026-0007",
            "statement.budget_plan_name": None,
        },
        "groups": {},
    }
    extracted = {
        "statement": {
            "sp_inv_num": "UTIL-2026-0007",
            "budget_plan_name": None,
        }
    }

    report = compare.compare_extraction(extracted, expected)
    st = _statuses(report["singleton"])
    assert st["statement.sp_inv_num"] == "PASS"
    assert st["statement.budget_plan_name"] == "PASS"
    assert report["has_failure"] is False


def test_json_answer_key_field_value_objects_score_as_nested_singletons(tmp_path):
    key_path = tmp_path / "customer-shaped-answer.json"
    key_path.write_text(
        """
{
  "employer_information": {
    "employer_name": {
      "value": "Z&N Coffeehouse Companies Inc",
      "_raw_text": null,
      "_confidence": "yellow"
    },
    "address_state": {
      "value": "CO",
      "_raw_text": null,
      "_confidence": "yellow"
    }
  },
  "plan_information": {
    "plan_number": {
      "value": "001",
      "_raw_text": "Plan Sequence Number 001",
      "_confidence": "green"
    }
  }
}
""",
        encoding="utf-8",
    )
    expected = compare.load_answer_key(str(key_path))
    extracted = {
        "employer_information": {
            "employer_name": "Z&N Coffeehouse Companies Inc",
            "address_state": "CO",
        },
        "plan_information": {
            "plan_number": "001",
        },
    }

    report = compare.compare_extraction(extracted, expected)

    assert expected["singleton"] == {
        "employer_information.employer_name": "Z&N Coffeehouse Companies Inc",
        "employer_information.address_state": "CO",
        "plan_information.plan_number": "001",
    }
    assert report["summary"]["singleton"] == (3, 3)
    assert report["has_failure"] is False


def test_expected_value_but_missing_extraction_is_miss():
    expected = {"singleton": {"payment_amount_due": "312.47"}, "groups": {}}
    extracted = {"payment_amount_due": ""}
    report = compare.compare_extraction(extracted, expected)
    st = _statuses(report["singleton"])
    assert st["payment_amount_due"].startswith("FAIL")
    assert report["has_failure"] is True


def test_value_when_answer_key_is_null_is_not_a_failure():
    # Extract the printed account number even when the answer key is
    # null; the customer reconciles. Must not count as a failure.
    expected = {"singleton": {"customer_account_id": None}, "groups": {}}
    extracted = {"customer_account_id": "4001234567"}
    report = compare.compare_extraction(extracted, expected)
    st = _statuses(report["singleton"])
    assert not st["customer_account_id"].startswith("FAIL")
    assert report["has_failure"] is False


def test_presentation_only_text_differences_match():
    assert compare.compare_field("Z&N  Coffeehouse", "Z & N\u00a0Coffeehouse") == "PASS"
    assert compare.compare_field("Caf\u00e9", "Cafe\u0301") == "PASS"


def test_percentage_word_and_symbol_are_the_same_unit():
    assert compare.compare_field("5%", "5 percent") == "PASS"
    assert compare.compare_field("5% demand charge", "5 percent demand charge") == "PASS"
    assert compare.compare_field("5% demand charge", "6 percent demand charge") == "FAIL"
    assert compare.compare_field("5% demand charge", "5 percent usage charge") == "FAIL"
    assert compare.normalize_value("5 percent-based limit") == "5 percent-based limit"


def test_declared_accepted_value_matches_without_weakening_normal_comparison():
    field = "employee_contributions.contribution_limit"
    expected = {
        "singleton": {
            field: "0% to 92% of compensation in increments of 1%",
        },
        "groups": {},
    }
    extracted = {
        "employee_contributions": {
            "contribution_limit": "0 percent to 92 percent in increments of 1 percent",
        }
    }

    strict = compare.compare_extraction(extracted, expected)
    accepted = compare.compare_extraction(
        extracted,
        expected,
        accepted_values={field: ["0% to 92% in increments of 1%"]},
    )

    assert strict["has_failure"] is True
    assert accepted["summary"]["singleton"] == (1, 1)
    assert accepted["has_failure"] is False
    assert accepted["singleton"][0]["matched_accepted_value"] == (
        "0% to 92% in increments of 1%"
    )


def test_declared_accepted_values_validate_fields_and_scalar_values():
    expected = {"singleton": {"statement.total": "10.00"}, "groups": {}}

    with pytest.raises(ValueError, match="unknown expected field"):
        compare.compare_extraction(
            {"statement": {"total": "10.00"}},
            expected,
            accepted_values={"statement.other": ["10.00"]},
        )
    with pytest.raises(ValueError, match="non-null scalar"):
        compare.compare_extraction(
            {"statement": {"total": "10.00"}},
            expected,
            accepted_values={"statement.total": [["10.00"]]},
        )


def test_declared_accepted_value_applies_to_repeating_group_fields():
    expected = {
        "singleton": {},
        "groups": {"claims": [{"claim_id": "A1", "rate": "5%"}]},
    }
    extracted = {"claims": [{"claim_id": "A1", "rate": "five percent"}]}

    report = compare.compare_extraction(
        extracted,
        expected,
        accepted_values={"claims.rate": ["five percent"]},
    )

    assert report["summary"]["groups"]["claims"]["fields"] == (2, 2)
    rate = next(
        field
        for field in report["groups"]["claims"]["records"][0]["fields"]
        if field["field"] == "rate"
    )
    assert rate["matched_accepted_value"] == "five percent"


def test_json_container_serialization_differences_match():
    expected = '[{"name":"Z&N","enabled":true,"count":2}]'
    extracted = '[ { "count": 2, "enabled": true, "name": "Z & N" } ]'

    assert compare.compare_field(expected, extracted) == "PASS"


def test_declared_selection_list_is_unordered_without_mutating_inputs():
    expected = {"singleton": {"plan.exclusions": '["A","B","A"]'}, "groups": {}}
    actual = {"plan": {"exclusions": '["B","A","A"]'}}
    assert compare.compare_extraction(actual, expected)["has_failure"]
    report = compare.compare_extraction(actual, expected, unordered_array_fields=["plan.exclusions"])
    assert not report["has_failure"]
    assert report["singleton"][0]["extracted"] == '["B","A","A"]'
    assert expected["singleton"]["plan.exclusions"] == '["A","B","A"]'


def test_selection_list_preserves_duplicates_types_members_and_nested_order():
    for expected, actual in [
        ('["A","A","B"]', '["B","A"]'),
        ('["A","B"]', '["A","C"]'),
        ('[true,1]', '[1,1]'),
        ('[1,"2"]', '[1,2]'),
        ('[[1,2],3]', '[3,[2,1]]'),
    ]:
        assert compare.compare_field(expected, actual, unordered_array=True) == "FAIL"


def test_selection_list_configuration_rejects_invalid_paths():
    import pytest
    expected = {"singleton": {"plan.exclusions": '["A"]'}, "groups": {}}
    for fields in ["plan.exclusions", [""], [None], ["other"], ["plan.exclusions", "plan.exclusions"]]:
        with pytest.raises(ValueError, match="unordered array"):
            compare.compare_extraction({}, expected, unordered_array_fields=fields)


def test_selection_list_rule_applies_to_record_pairing_and_alternatives():
    expected = {"singleton": {}, "groups": {"records": [{"tags": '["A","B"]'}]}}
    actual = {"records": [{"tags": '["B","A"]'}]}
    assert not compare.compare_extraction(actual, expected, unordered_array_fields=["records.tags"])["has_failure"]
    expected = {"singleton": {"plan.tags": '["C"]'}, "groups": {}}
    report = compare.compare_extraction({"plan": {"tags": '["B","A"]'}}, expected,
        unordered_array_fields=["plan.tags"], accepted_values={"plan.tags": ['["A","B"]']})
    assert not report["has_failure"]


def test_semantic_differences_still_fail():
    pairs = (
        ("Plan A", "Plan B"),
        ("Plan A.", "Plan A"),
        ("2", "3"),
        ("true", "false"),
        ("null", "[]"),
        ("Cafe", "Caf\u00e9"),
        ('["first","second"]', '["second","first"]'),
        ('{"name":"Plan A"', '{"name":"Plan A"}'),
    )

    for expected, extracted in pairs:
        assert compare.compare_field(expected, extracted) == "FAIL"


def test_records_pair_without_hardcoded_match_key():
    # Two records that pair by best field overlap, in arbitrary order, in a
    # group whose name is not charges/meters.
    expected = {"singleton": {}, "groups": {"line_items": [
        {"desc": "Distribution", "amt": "148.22"},
        {"desc": "Transmission", "amt": "87.36"},
    ]}}
    extracted = {"line_items": [
        {"desc": "Transmission", "amt": "87.36"},
        {"desc": "Distribution", "amt": "148.22"},
    ]}
    report = compare.compare_extraction(extracted, expected)
    assert report["summary"]["groups"]["line_items"]["records"] == (2, 2)
    assert report["summary"]["groups"]["line_items"]["fields"] == (4, 4)
    assert report["has_failure"] is False


def test_group_name_alias_charges_account_charges():
    # Answer key says `charges`; xray_to_extract emits `account_charges`.
    expected = {"singleton": {}, "groups": {"charges": [{"desc": "Tax", "amt": "5.00"}]}}
    extracted = {"account_charges": [{"desc": "Tax", "amt": "5.00"}]}
    report = compare.compare_extraction(extracted, expected)
    assert report["summary"]["groups"]["charges"]["records"] == (1, 1)


def test_scoring_uses_final_groups_not_extra_pseudo_workflow_groups():
    expected = {
        "singleton": {},
        "groups": {
            "statement": [{"account_number": "A1", "total_due": "10.00"}],
        },
    }
    extracted = {
        "statement": [{"account_number": "A1", "total_due": "10.00"}],
        "statement_identity": [{"account_number": "A1"}],
        "statement_totals": [{"total_due": "10.00"}],
    }
    report = compare.compare_extraction(extracted, expected)
    assert set(report["groups"]) == {"statement"}
    assert report["summary"]["groups"]["statement"]["fields"] == (2, 2)
    assert report["has_failure"] is False


def test_repeating_record_scores_per_field_not_all_or_nothing():
    # The keystone: a meter that matches the answer key on every field except
    # one (service_address carries a DB-normalized value) must NOT score 0% —
    # it scores per-field. Legitimately-null key fields are excluded from the
    # denominator (reported as expected-null), not counted as passes.
    expected = {"singleton": {}, "groups": {"meters": [{
        "meter_id": "M1",
        "metered_usage_quantity": "232",
        "usage_unit_of_measure": "therms",
        "meter_service_address": "4351 Highway 12 SE",   # key (DB-normalized)
        "supplier_name": None,                            # legit null
        "market_role": None,                              # legit null
    }]}}
    extracted = {"meters": [{
        "meter_id": "M1",
        "metered_usage_quantity": "232",
        "usage_unit_of_measure": "therms",
        "meter_service_address": "12620 Vincent Ave",     # printed (mismatch)
    }]}
    report = compare.compare_extraction(extracted, expected)
    fp, ft = report["summary"]["groups"]["meters"]["fields"]
    assert ft == 4          # 4 non-null fields scored; 2 nulls excluded
    assert fp == 3          # 3/4 correct — NOT zeroed by the one mismatch
    gr = report["groups"]["meters"]
    fb = gr["field_breakdown"]
    assert fb["meter_service_address"]["field_mismatch"] == 1
    assert fb["supplier_name"]["expected_null"] == 1
    assert fb["supplier_name"]["scored"] == 0
    sa = next(f for f in gr["records"][0]["fields"] if f["field"] == "meter_service_address")
    assert sa["miss_type"] == "field-mismatch"


def test_field_miss_types_not_found_and_expected_null():
    expected = {"singleton": {}, "groups": {"meters": [
        {"meter_id": "M1", "metered_usage_quantity": "100", "note": None},
    ]}}
    extracted = {"meters": [{"meter_id": "M1"}]}   # usage missing entirely
    report = compare.compare_extraction(extracted, expected)
    gr = report["groups"]["meters"]
    fb = gr["field_breakdown"]
    assert fb["metered_usage_quantity"]["not_found"] == 1
    assert fb["meter_id"]["pass"] == 1
    assert fb["note"]["expected_null"] == 1
    assert report["summary"]["groups"]["meters"]["fields"] == (1, 2)


@pytest.mark.parametrize(
    "group,expected_rows,extracted_rows,matched,missing,extra,fields,has_failure",
    [
        pytest.param(
            "meters",
            [{"meter_id": "M1", "usage": "100"}, {"meter_id": "M2", "usage": "200"}],
            [{"meter_id": "M1", "usage": "100"}],
            1, 1, 0, (2, 4), True,
            id="original-missing-meter",
        ),
        pytest.param(
            "line_items",
            [{"description": "Service", "amount": 100}, {"description": "Correction", "amount": -2}],
            [{"description": "Service", "amount": 100}],
            1, 1, 0, (2, 4), True,
            id="missing-itemized-credit",
        ),
        pytest.param(
            "line_items",
            [{"description": "Service A", "amount": 70}, {"description": "Service B", "amount": 30}],
            [{"description": "Service A", "amount": 70}, {"description": "Service B", "amount": 30},
             {"description": "Combined services", "amount": 100}],
            2, 0, 1, (4, 4), False,
            id="extra-recap-is-reported-even-without-field-failure",
        ),
        pytest.param(
            "line_items",
            [{"description": "Peak service", "amount": 70}, {"description": "Off-peak service", "amount": 30}],
            [{"description": "Combined service", "amount": 100}],
            0, 2, 1, (0, 4), True,
            id="itemized-components-replaced-by-equal-total",
        ),
        pytest.param(
            "line_items",
            [{"description": "Correction", "amount": -2}, {"description": "Late fee", "amount": 0}],
            [{"description": "Late fee", "amount": 0}, {"description": "Correction", "amount": -2}],
            2, 0, 0, (4, 4), False,
            id="valid-credit-and-zero-fee",
        ),
    ],
)
def test_unmatched_expected_record_is_not_found_with_field_counts(
    group, expected_rows, extracted_rows, matched, missing, extra, fields, has_failure,
):
    expected = {"singleton": {}, "groups": {group: expected_rows}}
    extracted = {group: extracted_rows}
    report = compare.compare_extraction(extracted, expected)
    assert report["groups"][group]["record_summary"] == {
        "matched": matched, "expected": len(expected_rows), "extra": extra, "not_found": missing,
    }
    assert report["summary"]["groups"][group]["fields"] == fields
    assert report["has_failure"] is has_failure


def test_json_answer_key_keeps_nulls_and_groups():
    import json, tempfile
    key = {"total": "10.00", "bill_ref": None, "charges": [{"desc": "Tax", "amt": "5.00"}]}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(key, f); path = f.name
    expected = compare.load_answer_key(path)
    assert expected["singleton"]["total"] == "10.00"
    assert "bill_ref" in expected["singleton"]  # null kept for null-vs-miss
    assert expected["groups"]["charges"] == [{"desc": "Tax", "amt": "5.00"}]


def test_non_json_answer_key_rejected():
    import pytest
    with pytest.raises(ValueError):
        compare.load_answer_key("answers.csv")


# ── scoring-input helpers (moved here with the functions) ────────────────────


def test_load_manifest_parses_dimensions(tmp_path):
    m = tmp_path / "m.csv"
    m.write_text("filename,vendor,service_type\ngas_01.pdf,CenterPoint,gas\nwater_01.pdf,Aqua,water\n")
    out = compare.load_manifest(str(m))
    assert out["gas_01"] == {"vendor": "CenterPoint", "service_type": "gas"}
    assert out["water_01"]["service_type"] == "water"


def test_load_manifest_missing_returns_empty():
    assert compare.load_manifest(None) == {}
    assert compare.load_manifest("/no/such/file.csv") == {}


def test_find_answer_key_variants(tmp_path):
    (tmp_path / "bill_01.json").write_text("{}")
    assert compare.find_answer_key(str(tmp_path), "bill_01") == str(tmp_path / "bill_01.json")
    assert compare.find_answer_key(str(tmp_path), "missing") is None

def test_keyed_group_preserves_missing_records_and_distinct_endpoints():
    def row(start, end):
        return {"start": start, "end": end, "state": "PA", "items": []}

    expected_rows = [row("missing", None), row("001", None), row("001", "Z"), row(None, None)]
    extracted_rows = [row("001", "Z"), row("001", None), row("1", None), row(None, None), row("001", "Z")]
    policy = {"version": 1, "profiles": {}, "fields": {}, "record_keys": {"sites": ["start", "end"]}}
    for rows in (extracted_rows, extracted_rows[::-1]):
        result = compare.compare_extraction(
            {"sites": rows}, {"singleton": {}, "groups": {"sites": expected_rows}},
            comparison_policy=policy,
        )["groups"]["sites"]
        assert [r["match"] for r in result["records"][:4]] == ["not_found", "matched", "matched", "not_found"]
        assert result["record_summary"] == {"expected": 4, "matched": 2, "not_found": 2, "extra": 3}

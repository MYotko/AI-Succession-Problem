#!/usr/bin/env python3
"""Writes the validator's synthetic controls, controls/*.json, and controls/EXPECTED.json. Drafted 2026-12-04.

Usage: python -B -I make_controls.py <specification-set folder> <FREEZE_RECORD.json>

Every control is a synthetic DIAGNOSIS.json. Its event dates are in 2096 or 2099, so no control can be taken
for a real report. Each failing control breaks exactly one rule, so its expected outcome is the validator's
first failure. Expected outcomes are written here from A6.6's text and the interpretations I1 to I8, not by
running the validator. The line counts this script needs are measured here with readlines(), independently of
the validator's own count, from files checked against the freeze record's sha256.
"""

import hashlib
import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "controls"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def measured_lines(root, freeze, build, name):
    package = freeze["payload"]["readers"][build]["package"]
    wanted = {f["path"]: f["sha256"] for f in package["files"]}[name]
    data = root.joinpath(*package["r_copy"][2:].strip("/").split("/"), name).read_bytes()
    assert sha(data) == wanted, "source differs from the freeze record: " + build + "/" + name
    return len(io.BytesIO(data).readlines())


def main(argv):
    spec_dir = Path(argv[0]).resolve()
    root = spec_dir.parents[3]
    freeze_bytes = Path(argv[1]).read_bytes()
    freeze = json.loads(freeze_bytes)
    draft = [d for d in freeze["payload"]["specification_set"]["documents"] if d["name"] == "STAGE2_READER_SPEC_DRAFT.md"][0]
    draft_bytes = (spec_dir / draft["name"]).read_bytes()
    assert sha(draft_bytes) == draft["sha256"]
    draft_lines = len(io.BytesIO(draft_bytes).readlines())
    reader_a = measured_lines(root, freeze, "A", "reader.py")
    gates_b = measured_lines(root, freeze, "B", "gates.py")

    base = {
        "schema": "a10-stage2-diagnosis-1",
        "event_id": "E20990101-1",
        "component": "A10",
        "class": ["a"],
        "presence": "some",
        "fields_involved": ["final_population", "diagnostics.allocation_evaluated"],
        "specification_clause": "A6.1",
        "code_location": "B/gates.py:273",
    }
    all_fields = ["job_id", "component", "category", "grid", "arm", "variant", "rr", "alpha", "capability", "kappa",
                  "theta", "crowding", "steps", "k_star", "g", "final_population", "fired", "job", "code_hash",
                  "status", "output_hash", "survived_threshold_30", "population_path", "fixture_tables",
                  "yield_events", "diagnostics.time", "diagnostics.population", "diagnostics.capability",
                  "diagnostics.allocation_evaluated", "diagnostics.survival_first", "diagnostics.unavailable_rules",
                  "continuation_availability.allocation_steps", "a13_decision_incidence"]
    assert len(all_fields) == 33 and len(set(all_fields)) == 33

    def dump(obj):
        return (json.dumps(obj, indent=1, ensure_ascii=False) + "\n").encode("utf-8")

    def variant(**changes):
        obj = dict(base)
        for key, value in changes.items():
            obj[key] = value
        return obj

    controls = []

    def add(name, data, code, outcome, field=None, rule="", canaries=()):
        controls.append({"name": name, "data": data, "code": code, "outcome": outcome, "field": field,
                         "rule": rule, "canaries": list(canaries)})

    # Valid reports.
    add("pass_01_typical", dump(base), 0, "pass", rule="a typical report")
    add("pass_02_empty_lists", dump(variant(component="both", **{"class": []}, presence="not_applicable",
                                            fields_involved=[], specification_clause="D:1",
                                            code_location="A/__init__.py:1")),
        0, "pass", rule="I1: empty lists; the draft's first line; a three-line file's first line")
    add("pass_03_every_letter_every_field", dump(variant(component="A6", **{"class": list("abcdefghi")},
                                                         presence="all", fields_involved=all_fields,
                                                         specification_clause="A6.4a",
                                                         code_location="A/reader.py:%d" % reader_a)),
        0, "pass", rule="all nine letters and all 33 names; a lettered clause; the last line of A/reader.py")
    pretty = {key: variant(presence="none", specification_clause="D:%d" % draft_lines,
                           code_location="B/gates.py:%d" % gates_b)[key] for key in reversed(list(base))}
    add("pass_04_last_draft_line_reordered_keys",
        (json.dumps(pretty, indent=4, ensure_ascii=True) + "\n\n").encode("utf-8"), 0, "pass",
        rule="I8: key order and whitespace are not content; the draft's last line; the last line of B/gates.py")
    add("pass_05_leap_day", dump(variant(event_id="E20960229-7", component="A6", **{"class": ["f", "b"]},
                                         specification_clause="A10.3d", code_location="B/labels.py:1")),
        0, "pass", rule="I3: a real leap day; I2: unsorted letters are allowed; an A10 lettered clause")

    # Each missing field.
    for field in base:
        obj = dict(base)
        del obj[field]
        add("missing_" + field, dump(obj), 15, "field_missing", field, rule="exactly these fields")

    # An extra field.
    add("extra_free_text_field", dump(variant(notes="ZQXCANARY01 boundary 0.4321")), 16, "field_extra",
        rule="no other field and no free text", canaries=["ZQXCANARY01", "0.4321"])
    add("extra_field_name_carries_text", dump(variant(ZQXCANARY02=[])), 16, "field_extra",
        rule="no other field; the extra key's name is never printed", canaries=["ZQXCANARY02"])

    # Each wrong type.
    add("type_schema_number", dump(variant(schema=1)), 17, "field_type", "schema", rule="schema is a string")
    add("type_event_id_list", dump(variant(event_id=["E20990101-1"])), 17, "field_type", "event_id",
        rule="event_id is a string")
    add("type_component_null", dump(variant(component=None)), 17, "field_type", "component",
        rule="component is a string")
    add("type_class_string", dump(variant(**{"class": "a"})), 17, "field_type", "class", rule="class is a list")
    add("type_presence_bool", dump(variant(presence=True)), 17, "field_type", "presence",
        rule="presence is a string")
    add("type_fields_involved_object", dump(variant(fields_involved={"job_id": True})), 17, "field_type",
        "fields_involved", rule="fields_involved is a list")
    add("type_specification_clause_number", dump(variant(specification_clause=455)), 17, "field_type",
        "specification_clause", rule="specification_clause is a string")
    add("type_code_location_list", dump(variant(code_location=["B/gates.py", 273])), 17, "field_type",
        "code_location", rule="code_location is a string")
    add("element_class_number", dump(variant(**{"class": [1]})), 18, "element_type", "class",
        rule="class's elements are strings")
    add("element_class_nested_list", dump(variant(**{"class": [["a"]]})), 18, "element_type", "class",
        rule="class's elements are strings")
    add("element_fields_involved_null", dump(variant(fields_involved=["job_id", None])), 18, "element_type",
        "fields_involved", rule="fields_involved's elements are strings")

    # The report as a file.
    good = dump(base)
    add("report_not_utf8", good.replace(b'"some"', b'"so\xffme"'), 11, "report_not_utf8", rule="UTF-8")
    add("report_truncated", good[: len(good) // 2], 12, "report_not_json", rule="one JSON document")
    add("report_trailing_data", good + b"{}\n", 12, "report_not_json", rule="one JSON document")
    add("report_nan_literal", good.replace(b'"some"', b"NaN"), 12, "report_not_json", rule="I8: strict JSON")
    add("report_byte_order_mark", b"\xef\xbb\xbf" + good, 12, "report_not_json", rule="I8: no byte order mark")
    add("report_empty_file", b"", 12, "report_not_json", rule="one JSON document")
    add("report_deep_nesting", b"[" * 100000 + b"]" * 100000, 12, "report_not_json",
        rule="a pathological document fails closed")
    add("report_duplicate_key", good.replace(b'"presence": "some",', b'"presence": "some",\n "presence": "none",'),
        13, "report_duplicate_key", rule="I8: exact field set; a key may not appear twice")
    add("report_top_level_array", dump([base]), 14, "report_not_object", rule="the report is an object")
    add("report_unreadable", None, 10, "report_unreadable", rule="the file must exist and be readable")

    # Every content rule, broken once (some more than once).
    add("schema_wrong_version", dump(variant(schema="a10-stage2-diagnosis-2")), 20, "schema_value",
        rule="schema: a10-stage2-diagnosis-1")
    add("event_id_free_text", dump(variant(event_id="E20990101-1 ZQXCANARY03")), 21, "event_id_form",
        rule="event_id: E<yyyymmdd>-<n>", canaries=["ZQXCANARY03"])
    add("event_id_month_13", dump(variant(event_id="E20991332-1")), 21, "event_id_form", rule="I3: a real date")
    add("event_id_february_30", dump(variant(event_id="E20990230-1")), 21, "event_id_form", rule="I3: a real date")
    add("event_id_leading_zero", dump(variant(event_id="E20990101-01")), 21, "event_id_form",
        rule="I3: canonical n")
    add("event_id_fullwidth_digits", dump(variant(event_id="E２０９９０１０１-1")),
        21, "event_id_form", rule="I3: ASCII digits")
    add("event_id_trailing_newline", dump(variant(event_id="E20990101-1\n")), 21, "event_id_form",
        rule="the whole value must match")
    add("component_lowercase", dump(variant(component="a10")), 22, "component_value",
        rule="component: A10, A6 or both")
    add("component_trailing_newline", dump(variant(component="A10\n")), 22, "component_value",
        rule="component: A10, A6 or both")
    add("class_letter_j", dump(variant(**{"class": ["j"]})), 23, "class_value", rule="class: A6.4's letters a to i")
    add("class_parenthesized", dump(variant(**{"class": ["(a)"]})), 23, "class_value", rule="I4: bare letters")
    add("class_uppercase", dump(variant(**{"class": ["A"]})), 23, "class_value", rule="class: letters a to i")
    add("class_duplicate", dump(variant(**{"class": ["a", "a"]})), 24, "class_duplicate", rule="I2: no repeats")
    add("presence_free_text", dump(variant(presence="some ZQXCANARY04")), 25, "presence_value",
        rule="presence: none, some, all or not_applicable", canaries=["ZQXCANARY04"])
    add("presence_count", dump(variant(presence="3")), 25, "presence_value",
        rule="presence is never a number (A6.3)")
    add("fields_outside_set", dump(variant(fields_involved=["values.json"])), 26, "fields_value",
        rule="fields_involved: drawn only from A6.6's set")
    add("fields_prefix_only", dump(variant(fields_involved=["diagnostics"])), 26, "fields_value",
        rule="fields_involved: drawn only from A6.6's set")
    add("fields_canary", dump(variant(fields_involved=["ZQXCANARY05"])), 26, "fields_value",
        rule="fields_involved: drawn only from A6.6's set", canaries=["ZQXCANARY05"])
    add("fields_duplicate", dump(variant(fields_involved=["job_id", "job_id"])), 27, "fields_duplicate",
        rule="I2: no repeats")
    add("clause_free_text", dump(variant(specification_clause="A6.4 step 1")), 28, "clause_form",
        rule="specification_clause: D:<n> or A<k>.<n>, optionally one letter")
    add("clause_lowercase", dump(variant(specification_clause="a6.4")), 28, "clause_form",
        rule="specification_clause's form")
    add("clause_leading_zero", dump(variant(specification_clause="D:0455")), 28, "clause_form",
        rule="I3: canonical n")
    add("clause_two_letters", dump(variant(specification_clause="A6.4ab")), 28, "clause_form",
        rule="at most one letter")
    add("clause_requirements_document", dump(variant(specification_clause="REQ:56")), 28, "clause_form",
        rule="REQ is not in the specification set's forms")
    add("clause_no_such_addendum", dump(variant(specification_clause="A12.1")), 29, "clause_not_found",
        rule="the clause exists in the specification set")
    add("clause_no_such_section", dump(variant(specification_clause="A6.12")), 29, "clause_not_found",
        rule="the clause exists in the specification set")
    add("clause_no_such_lettered_section", dump(variant(specification_clause="A6.4c")), 29, "clause_not_found",
        rule="the clause exists in the specification set")
    add("clause_past_draft_end", dump(variant(specification_clause="D:%d" % (draft_lines + 1))), 29,
        "clause_not_found", rule="D:<n> exists when the draft has line n")
    add("clause_draft_line_with_letter", dump(variant(specification_clause="D:455a")), 29, "clause_not_found",
        rule="I5: the draft has no lettered clauses")
    add("location_free_text", dump(variant(code_location="gates.py line 273")), 30, "location_form",
        rule="code_location: <build>/<file>:<line>")
    add("location_line_zero", dump(variant(code_location="B/gates.py:0")), 30, "location_form",
        rule="I3: canonical positive line")
    add("location_no_line", dump(variant(code_location="B/gates.py")), 30, "location_form",
        rule="code_location: <build>/<file>:<line>")
    add("location_unknown_build", dump(variant(code_location="C/gates.py:1")), 31, "location_file",
        rule="a file in the freeze record's source list")
    add("location_other_builds_file", dump(variant(code_location="A/gates.py:1")), 31, "location_file",
        rule="a file in that build's source list")
    add("location_tool_file", dump(variant(code_location="A/values_compare.py:1")), 31, "location_file",
        rule="I6: tools are not in the source list")
    add("location_shared_module", dump(variant(code_location="v3/artifacts.py:98")), 31, "location_file",
        rule="I6: shared v3 modules are not in the source list")
    add("location_package_folder_as_build", dump(variant(code_location="reading_stage2_b/gates.py:273")), 31,
        "location_file", rule="I6: <build> is A or B")
    add("location_canary", dump(variant(code_location="ZQXCANARY06/x.py:1")), 31, "location_file",
        rule="a file in the freeze record's source list", canaries=["ZQXCANARY06"])
    add("location_past_end", dump(variant(code_location="B/gates.py:%d" % (gates_b + 1))), 32, "location_line",
        rule="that line present")

    OUT.mkdir(exist_ok=True)
    manifest = []
    for index, control in enumerate(controls, 1):
        entry = {"name": control["name"], "expect_code": control["code"], "expect_outcome": control["outcome"],
                 "expect_field": control["field"], "rule": control["rule"], "canaries": control["canaries"]}
        if control["data"] is None:
            entry["file"] = "c%02d_%s.json" % (index, control["name"])
            entry["file_sha256"] = None
            entry["note"] = "this file deliberately does not exist"
        else:
            entry["file"] = "c%02d_%s.json" % (index, control["name"])
            entry["file_sha256"] = sha(control["data"])
            (OUT / entry["file"]).write_bytes(control["data"])
        manifest.append(entry)
    expected = {
        "schema": "a10-stage2-diagnosis-validator-controls-1",
        "written": "2026-12-04",
        "synthetic": "every control is synthetic; event dates in 2096 and 2099 mark them",
        "measured_for_these_controls": {"draft_lines": draft_lines, "A/reader.py_lines": reader_a,
                                        "B/gates.py_lines": gates_b},
        "controls": manifest,
    }
    (OUT / "EXPECTED.json").write_bytes((json.dumps(expected, indent=1, ensure_ascii=True) + "\n").encode("ascii"))
    print("MAKE_CONTROLS wrote %d controls (%d files); draft_lines=%d A/reader.py=%d B/gates.py=%d"
          % (len(manifest), sum(1 for c in controls if c["data"] is not None), draft_lines, reader_a, gates_b))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

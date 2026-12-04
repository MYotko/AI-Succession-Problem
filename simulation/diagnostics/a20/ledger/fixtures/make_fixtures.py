"""Build the synthetic, outcome-free fixture set for validate_ledger.py.

Every value here is invented. Quantity keys are the registered key names, which carry no outcome; every
verdict, status, share, row, hash and text below is synthetic and says nothing about any study result.
Times use an artificial 2099 timeline, except the coherence review's confirmation time, which is a
recorded procedural fact.

  python -I -B make_fixtures.py          writes ./valid/*.json (refuses to overwrite)
  python -I -B make_fixtures.py --check  rebuilds in memory and compares with ./valid
"""
from __future__ import annotations

import copy
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import validate_ledger as v  # noqa: E402

VALID = HERE / "valid"
S = "SYNTHETIC FIXTURE: "
RELEASE = "SYNTHETIC-RELEASE-1"
REVIEW_COMPLETED = "2026-12-03T23:11:57Z"


def h(label):
    return hashlib.sha256(("fixture:" + label).encode("utf-8")).hexdigest()


def g(label):
    return h("git:" + label)[:40]


def t(day, hour=0):
    return "2099-01-%02dT%02d:00:00Z" % (day, hour)


def actor(role):
    return {"role": role, "session": S + role + " session"}


def header(schema, version=1, previous=None, created=t(1), role="executor"):
    file_name = v.RECORD_FILES[schema]
    schema_sha = hashlib.sha256((v.SCHEMA_DIR / file_name).read_bytes()).hexdigest()
    return {
        "schema": schema,
        "fixture": True,
        "record_version": version,
        "previous_version": previous,
        "created_utc": created,
        "created_by": actor(role),
        "schema_binding": {"path": v.SCHEMA_REPO_PREFIX + file_name, "commit": "0" * 40, "sha256": schema_sha},
        "a20": {"commit": "f69e02ca040d30634c3a9686ccbc0272b9e463d2",
                "path": "simulation/diagnostics/a20/A20_READING_AND_CLAIMS.md",
                "sha256": "c77f509e056fa874d60ad0ee0a1ef9ba64f4006e34255213eb37fcbcd68589f2"},
        "a20_1": {"commit": "161b88c9384930d5880f222b7105a2aaa592868a",
                  "path": "simulation/diagnostics/a20/A20_1_PLACEMENT.md",
                  "sha256": "41c9a654d965279464c3e0a4b29751f3741aca191330f1db87d700ad1746edac"},
        "external_records": [{"label": S + "external adoption record", "location": S + "location",
                              "sha256": h("external adoption record")}],
    }


# ---------------------------------------------------------------- families and sides

NOT_RUN_REASON = S + "registered not-run reason"
ARM_STATE = {"crowding": "run", "sigma_squared_x10": "run", "sigma_squared_x0.1": "not run"}


def family_record(name):
    run = ARM_STATE.get(name, "run") == "run"
    accepted = [nominal_accepted()] if name == "nominal" else []
    phases = [{"phase_id": S + "phase x10", "commissioning_record_sha256": h("commission x10"),
               "state": "in progress", "failure_evidence_sha256": []}] if name == "sigma_squared_x10" else []
    policy = {"crowding": "A16 no-label exemption", "sigma_squared_x0.1": "A16 no-label exemption",
              "nominal": "A5 labels required"}.get(name)
    return {
        "family": name,
        "availability": {"state": "run" if run else "not run",
                         "registered_reason": None if run else NOT_RUN_REASON,
                         "evidence_sha256": [] if run else [h("not run evidence")]},
        "table_sha256": h("table:" + name) if run else None,
        "table_seal": h("table seal:" + name) if run else None,
        "calibration_sha256": h("calibration:" + name),
        "calibration_seal": h("calibration seal:" + name),
        "identity_record_sha256": h("identity:" + name) if run else None,
        "accepted_a5_records": accepted,
        "phases": phases,
        "policy_note": policy,
    }


def nominal_accepted():
    return {
        "record_id": S + "nominal A5 record",
        "sha256": h("nominal labels"),
        "covers_whole_tested_set": True,
        "bound_table_sha256": h("table:nominal"),
        "bound_kernel_hash": h("kernel:nominal"),
        "bound_calibration_sha256": h("calibration:nominal"),
        "protocol_sha256": h("protocol:nominal"),
        "completion_checks_passed": True,
        "publication_checks_passed": True,
        "item7_confirmatory": None,
        "kernel_certification_sha256": None,
        "accepted_utc": t(1),
        "accepted_by": actor("interpreter"),
    }


VIOLATION_ROW = {"row": S + "row A", "violated_cells": 2, "total_exposure": 0.25}


def nominal_violates(quantity):
    """Synthetic: the nominal side 'violates' only where its lookup set would include the 0.055 cell."""
    return quantity in ("A6.boundary.crowding", "A6.boundary_point.crowding",
                        "A6.survival_difference.crowding.0.055")


def side_entry(eid, quantity, side, family, fam, lookup_set_id):
    run = fam["availability"]["state"] == "run"
    entry = {
        "entry_id": eid,
        "quantity": quantity,
        "side": side,
        "family": family,
        "availability": copy.deepcopy(fam["availability"]),
        "bindings": {"table_sha256": fam["table_sha256"], "table_seal": fam["table_seal"],
                     "calibration_sha256": fam["calibration_sha256"], "calibration_seal": fam["calibration_seal"],
                     "kernel_hash": h("kernel:" + family) if run else None,
                     "lookup_set_id": lookup_set_id},
        "status": None, "reason": None, "policy_note": fam["policy_note"], "phase": None,
        "accepted_record": None, "annotations": [], "unresolved_cells_present": None, "violations": [],
        "adverse_evidence": [],
        "completeness_checks": [{"check": S + "whole declared tested set covered", "result": "pass",
                                 "evidence_sha256": h("completeness:" + eid)}],
        "status_history": [],
    }
    if not run:
        return entry
    if family == "nominal":
        entry["accepted_record"] = nominal_accepted()
        if nominal_violates(quantity):
            entry["status"], entry["violations"] = v.VIOLATION, [dict(VIOLATION_ROW)]
        else:
            entry["status"] = v.CLEAN
            entry["annotations"] = ["no certified cells in this quantity's configured lookup rows"]
            entry["unresolved_cells_present"] = False
    elif family == "crowding":
        entry["status"], entry["reason"] = v.NOT_ASSESSED, "exempt under A16"
    elif family == "sigma_squared_x10":
        entry["status"] = v.FAILED
        entry["phase"] = copy.deepcopy(fam["phases"][0])
    entry["status_history"] = [{"status": entry["status"], "reason": entry["reason"],
                                "phase_state": entry["phase"]["state"] if entry["phase"] else None,
                                "from_utc": t(1)}]
    return entry


def build_assessment():
    families = {name: family_record(name) for name in list(v.VARIANT_ARMS) + ["nominal"]}
    entries, lookup_sets, comparisons, n = [], [], [], 0
    for q in sorted(v.VARIANT_KEYS):
        arm, kind = v.VARIANT_KEYS[q]
        ids = {}
        for side in v.sides_for(kind):
            n += 1
            family = arm if side == "arm" else "nominal"
            fam = families[family]
            lsid = None
            if fam["availability"]["state"] == "run":
                lsid = "LS-%04d" % n
                lookup_sets.append({
                    "lookup_set_id": lsid, "family": family, "quantity": q, "side": side,
                    "row_count": 4 if family == "nominal" else 8,
                    "row_keys_sha256": h("rows:%s:%s" % (q, side)),
                    "derivation": {"method": S + "configured rows as both frozen readers derive them",
                                   "inputs_sha256": [h("configurations:" + family)]}})
            eid = "AS-%04d" % n
            ids[side] = eid
            entries.append(side_entry(eid, q, side, family, fam, lsid))
        if kind != "survival":
            by_id = {e["entry_id"]: e for e in entries}
            arm_e, nom_e = by_id[ids["arm"]], by_id[ids["nominal"]]
            headline = None
            if arm_e["availability"]["state"] == "run":
                headline = v.expected_headline(arm_e["status"], nom_e["status"])
            comparisons.append({"quantity": q, "arm_entry_id": ids["arm"], "nominal_entry_id": ids["nominal"],
                                "headline": headline})
    payload = header("a20-assessment-record-1")
    payload.update({"regime": "variant", "families": list(families.values()), "lookup_sets": lookup_sets,
                    "entries": entries, "comparisons": comparisons})
    return payload


def build_assessment_v2(v1_payload, v1_seal, v1_file_sha):
    payload = copy.deepcopy(v1_payload)
    payload.update({"record_version": 2, "created_utc": t(6),
                    "previous_version": {"record_version": 1, "sha256": v1_seal, "file_sha256": v1_file_sha}})
    for e in payload["entries"]:
        if e["family"] == "sigma_squared_x10" and e["status"] == v.FAILED:
            e["phase"]["state"] = "awaiting verification"
            e["status_history"].append({"status": v.FAILED, "reason": None,
                                        "phase_state": "awaiting verification", "from_utc": t(6)})
    for f in payload["families"]:
        if f["family"] == "sigma_squared_x10":
            f["phases"][0]["state"] = "awaiting verification"
    return payload


def build_shares(assessment):
    entries = {(e["quantity"], e["side"]): e for e in assessment["entries"]}
    sets = {ls["lookup_set_id"]: ls for ls in assessment["lookup_sets"]}
    rows = []
    for q in sorted(v.VARIANT_KEYS):
        arm, kind = v.VARIANT_KEYS[q]
        for side in v.sides_for(kind):
            e = entries.get((q, side))
            if e is None:  # a negative test removed this side entry
                continue
            family = arm if side == "arm" else "nominal"
            row = {"quantity": q, "side": side, "family": family, "state": None, "numerator": None,
                   "denominator": None, "unavailable_configured_rows": None, "value": None, "reason": None,
                   "lookup_set_id": None, "configured_row_keys_sha256": None}
            if e["availability"]["state"] == "not run":
                row.update(state="not applicable", reason=S + "arm not run; " + NOT_RUN_REASON)
            elif family == "sigma_squared_x10":
                row.update(state="unavailable", reason=S + "required row without verifiable route metadata")
            else:
                ls = sets[e["bindings"]["lookup_set_id"]]
                row.update(state="available", numerator=1, denominator=ls["row_count"],
                           unavailable_configured_rows=0, value=1 / ls["row_count"],
                           lookup_set_id=ls["lookup_set_id"], configured_row_keys_sha256=ls["row_keys_sha256"])
            rows.append(row)
    fams = []
    for fam, state in (("crowding", "available"), ("sigma_squared_x10", "unavailable"),
                       ("sigma_squared_x0.1", "not applicable"), ("nominal", "available")):
        item = {"family": fam, "state": state, "numerator": None, "denominator": None, "value": None,
                "reason": None, "primary_source_jobs_sha256": None, "sensitivity_jobs_excluded": True}
        if state == "available":
            item.update(numerator=3, denominator=10, value=3 / 10, primary_source_jobs_sha256=h("sources:" + fam))
        else:
            item["reason"] = S + ("route evidence inconsistent" if state == "unavailable" else "arm not run")
        fams.append(item)
    payload = header("a20-share-record-1", created=t(3))
    payload.update({
        "opening_go_utc": t(2), "computed_utc": t(3),
        "definitions": {"family_primary_source_fv_share": "A20 line 70",
                        "configured_row_fv_share": "A20 line 72"},
        "procedure": {"code": {"label": S + "share procedure", "sha256": h("share code")},
                      "changes_no_frozen_file": True,
                      "uses_only": "immutable run configurations and final published tables' metadata"},
        "inputs": [{"label": S + "run configurations", "sha256": h("configs")},
                   {"label": S + "published tables' metadata", "sha256": h("table metadata")}],
        "family_shares": fams, "row_shares": rows})
    return payload


def fv_entry(vid, reader, pattern, sides, uses, result="verified", quantities=("*",)):
    return {
        "verification_id": vid,
        "reader": {"name": reader, "package_path": "simulation/reading_stage2_a" if reader.endswith("A")
                   else "simulation/reading_stage2_b", "identity_sha256": h("reader:" + reader),
                   "source_commit": g("reader commit")},
        "field_pattern": pattern, "quantities": list(quantities), "sides": list(sides),
        "semantics": S + "verified meaning of " + pattern,
        "sources": [{"path": "simulation/diagnostics/a16/stage2_reader/STAGE2_READER_SPEC_DRAFT.md",
                     "commit": g("spec commit"), "sha256": h("spec"), "lines": "SYNTHETIC 1-2"}],
        "lookup_joins": [S + "lookup join checked"],
        "method": S + "read from frozen source and specification",
        "verifier": actor("field_verifier"),
        "independent_of": ["executor", "interpreter"],
        "verified_utc": t(4),
        "result": result,
        "permitted_uses": list(uses) if result == "verified" else [],
    }


def build_field_verification():
    payload = header("a20-field-verification-record-1", created=t(4), role="field_verifier")
    payload["entries"] = [
        fv_entry("FV-0001", "stage2-A", "<F>.boundary.<arm>", ["both"],
                 ["registered verdict", "frozen value", "availability", "nominal level"]),
        fv_entry("FV-0002", "stage2-A", "disclosure.<quantity>", ["nominal"], ["nominal-side A5 disclosure"]),
        fv_entry("FV-0003", "stage2-B", "family.<name>.labels", ["none"], ["frozen input policy"]),
        fv_entry("FV-0004", "stage1-A", "A10arm.boundary.<arm>", ["both"], ["registered verdict"]),
        fv_entry("FV-0005", "stage2-B", "incidence_counts.<quantity>", ["both"], [], result="not verifiable"),
    ]
    return payload


# ---------------------------------------------------------------- claims

A20_LIM_REFS = {"A20-L1": "line 57", "A20-L2": "line 58", "A20-L3": "line 59", "A20-L4": "line 60",
                "A20-L5": "line 61", "A20-L6": "line 62"}


def a20_limitations(concerns, inapplicable=()):
    out = []
    for lid, ref in A20_LIM_REFS.items():
        applies = lid not in inapplicable
        out.append({"id": lid, "source": {"document": "A20", "ref": ref}, "applies": applies,
                    "text": S + "limitation text standing for A20 " + ref if applies else "",
                    "inapplicable_reason": None if applies else S + "no comparison interval here",
                    "concerns": list(concerns)})
    return out


def f01_limitations(concerns, ids=v.F01_CONTROLLER):
    return [{"id": lid, "source": {"document": "COHERENCE_DECISIONS", "ref": "F-01"}, "applies": True,
             "text": S + "F-01 limitation " + lid, "inapplicable_reason": None, "concerns": list(concerns)}
            for lid in ids]


def placements(limitation_ids, anchor="lim-1"):
    return [
        {"release_id": RELEASE, "unit": "front limitations section", "locator": anchor, "standalone": False,
         "form": "front limitations section", "front_section_anchor": None, "limitation_ids": list(limitation_ids),
         "plain_words": False, "group": None},
        {"release_id": RELEASE, "unit": "main text", "locator": S + "section 9", "standalone": False,
         "form": "local qualification and reference", "front_section_anchor": anchor, "limitation_ids": [],
         "plain_words": True, "group": None},
        {"release_id": RELEASE, "unit": "abstract", "locator": S + "abstract", "standalone": False,
         "form": "full local list", "front_section_anchor": None, "limitation_ids": list(limitation_ids),
         "plain_words": True, "group": None},
    ]


def proposal(day=7):
    return {"register_version_id": "RV-0001", "proposed_utc": t(day), "proposed_by": actor("claim_proposer"),
            "checked_against_register": True, "rendered_text_verified": True}


NOT_EXPLORATORY = {"is_exploratory": False, "label": None, "qualifies_or_replaces": [], "operator_approval_utc": None}
A5_CONDITION = {"kind": "A5 violation", "text": S + "conditional on the violation in row A",
                "met": "unknown", "row": VIOLATION_ROW["row"], "violated_cells": VIOLATION_ROW["violated_cells"],
                "total_exposure": VIOLATION_ROW["total_exposure"]}
CERT = {"kind": "two derivations", "certifications": [
    {"package": "SYNTHETIC", "item": "S.1", "verdict": "CERTIFIED", "derivations": 2,
     "comparison": "comparisons/SYNTHETIC_comparison.md", "date": "2099-01-01"}], "external_theorem": None}


def stmt(rule, quantity, text):
    return {"rule": rule, "quantity": quantity, "text": S + text}


CROWDING_STMT = stmt("RW-CROWDING", None, "the crowding variant is a sensitivity, not robustness")
UNRESOLVED_STMT = stmt("RW-UNRESOLVED", "A6.boundary.crowding",
                       "sensitivity to crowding not resolved at the registered seeds")

VERDICTS = {"A6.boundary.crowding": "inconclusive", "A6.boundary.sigma_squared_x10": "robust",
            "A6.boundary.sigma_squared_x0.1": "undetermined", "A6.capstar.crowding.0.5": "robust",
            "A6.capstar.crowding.0.75": "moves_materially_higher", "A6.capstar.crowding.1.0": "undetermined",
            "A6.capstar.crowding.1.25": "inconclusive", "A6.capstar.crowding.1.5": "moves_materially_lower"}
REPORTED = {"A6.boundary.crowding", "A6.boundary.sigma_squared_x10", "A6.boundary.sigma_squared_x0.1",
            "A6.survival.crowding.0.056"}


def frozen_value(q):
    arm, kind = v.VARIANT_KEYS[q]
    if ARM_STATE[arm] == "not run":
        if kind in v.VERDICT_KINDS:
            return {"status": "not run", "verdict": "undetermined", "reason": "arm not run: " + NOT_RUN_REASON,
                    "note": "SYNTHETIC"}
        return {"status": "not run"}
    value = {"status": "run", "note": "SYNTHETIC"}
    if kind in v.VERDICT_KINDS:
        value["verdict"] = VERDICTS[q]
    return value


RESULT_STATEMENTS = {
    "A6.boundary.crowding": lambda: [UNRESOLVED_STMT, CROWDING_STMT],
    "A6.boundary.sigma_squared_x10": lambda: [stmt("RW-ROBUST-SCOPE", "A6.boundary.sigma_squared_x10",
                                                   "registered robustness verdict for the implemented "
                                                   "approximate-table controller on the specified comparison "
                                                   "and grid")],
    "A6.boundary.sigma_squared_x0.1": lambda: [stmt("RW-NOT-RUN", "A6.boundary.sigma_squared_x0.1",
                                                    "not run, with its registered reason")],
    "A6.survival.crowding.0.056": lambda: [CROWDING_STMT],
}


def build_variant_ledger(refs):
    six = list(A20_LIM_REFS)
    quantities = []
    for n, q in enumerate(sorted(v.VARIANT_KEYS), 1):
        arm, kind = v.VARIANT_KEYS[q]
        value = frozen_value(q)
        reported = q in REPORTED
        quantities.append({
            "quantity": q, "status": ARM_STATE[arm], "reported": reported,
            "verdict": value.get("verdict") if kind in v.VERDICT_KINDS else None,
            "frozen_values": [{"reader_role": role, "component": "A6", "file": "values.json", "key": q,
                               "value": value, "value_sha256": v.digest(value)} for role in ("A", "B")],
            "assessment_entry_ids": refs["entry_ids"][q],
            "required_statements": RESULT_STATEMENTS[q]() if reported else [],
            "limitations": a20_limitations([q]) if reported else [],
            "plain_words": {"text": S + "plain words beside the result", "covers": [q]} if reported else None,
            "placements": placements(six, anchor="lim-q%d" % n) if reported else []})
    lv1 = {
        "claim_id": "LV-0001", "register_id": "C-9001", "recorded_utc": t(6),
        "text": S + "claim resting on the crowding boundary comparison",
        "scope": S + "the implemented approximate-table controller on the registered grid",
        "rests_on": {"quantities": ["A6.boundary.crowding"], "claims": [], "via": ["evidence"]},
        "kind": "empirical", "evidence_types": ["comparison_verdict"],
        "evidence": [{"label": S + "frozen reading A6 component", "sha256": h("reading A6")}],
        "proposed_status": "empirical_measured", "status_proposal": proposal(),
        "certification_support": None, "conditions": [dict(A5_CONDITION)],
        "limitations": a20_limitations(["A6.boundary.crowding"]),
        "required_statements": [UNRESOLVED_STMT, CROWDING_STMT],
        "plain_words": {"text": S + "plain words for item 5", "covers": ["A6.boundary.crowding"]},
        "placements": placements(six),
        "frozen_field_uses": [
            {"field": "A6.boundary.crowding", "reader": "stage2-A", "side": "both", "use": "registered verdict",
             "verification_id": "FV-0001", "used_utc": t(6)},
            {"field": "disclosure.A6.boundary.crowding", "reader": "stage2-A", "side": "nominal",
             "use": "nominal-side A5 disclosure", "verification_id": "FV-0002", "used_utc": t(6)}],
        "exploratory": dict(NOT_EXPLORATORY),
    }
    lv2 = copy.deepcopy(lv1)
    lv2.update({
        "claim_id": "LV-0002", "register_id": "C-9002", "text": S + "claim resting on LV-0001 and a sigma arm",
        "rests_on": {"quantities": ["A6.boundary.sigma_squared_x10"], "claims": ["LV-0001"],
                     "via": ["evidence", "robustness qualification"]},
        "limitations": a20_limitations(["A6.boundary.crowding", "A6.boundary.sigma_squared_x10"]),
        "required_statements": [UNRESOLVED_STMT, CROWDING_STMT,
                                stmt("RW-ROBUST-SCOPE", "A6.boundary.sigma_squared_x10",
                                     "registered robustness verdict for the implemented approximate-table "
                                     "controller on the specified comparison and grid")],
        "plain_words": {"text": S + "plain words", "covers": ["A6.boundary.sigma_squared_x10"]},
        "placements": placements(six, anchor="lim-2"),
        "frozen_field_uses": [{"field": "A6.boundary.sigma_squared_x10", "reader": "stage2-A", "side": "both",
                               "use": "registered verdict", "verification_id": "FV-0001", "used_utc": t(6)}],
    })
    lv3 = copy.deepcopy(lv1)
    lv3.update({
        "claim_id": "LV-0003", "register_id": None, "text": S + "claim naming the arm that did not run",
        "rests_on": {"quantities": ["A6.boundary.sigma_squared_x0.1"], "claims": [], "via": ["scope"]},
        "evidence_types": ["registered_reading"], "proposed_status": None, "status_proposal": None,
        "conditions": [], "limitations": a20_limitations(["A6.boundary.sigma_squared_x0.1"]),
        "required_statements": [stmt("RW-NOT-RUN", "A6.boundary.sigma_squared_x0.1",
                                     "not run, with its registered reason")],
        "plain_words": {"text": S + "plain words", "covers": ["A6.boundary.sigma_squared_x0.1"]},
        "placements": [], "frozen_field_uses": [],
    })
    lv4 = copy.deepcopy(lv1)
    lv4.update({
        "claim_id": "LV-0004", "register_id": "C-9004", "text": S + "exactly scoped proof claim about a variant "
                                                                    "computation, with substantive conditions",
        "rests_on": {"quantities": ["A6.survival.crowding.0.056"], "claims": [], "via": ["scope"]},
        "kind": "theorem", "evidence_types": ["derivation_independent_of_outputs"],
        "evidence": [], "proposed_status": "proven_conditional", "certification_support": copy.deepcopy(CERT),
        "conditions": [{"kind": "substantive premise", "text": S + "premise supported by the derivation",
                        "met": "unknown", "row": None, "violated_cells": None, "total_exposure": None}],
        "limitations": a20_limitations(["A6.survival.crowding.0.056"], inapplicable=("A20-L6",)),
        "required_statements": [CROWDING_STMT],
        "plain_words": {"text": S + "plain words", "covers": ["A6.survival.crowding.0.056"]},
        "placements": placements([x for x in six if x != "A20-L6"], anchor="lim-4"),
        "frozen_field_uses": [],
    })
    payload = header("a20-claims-ledger-1", created=t(8))
    payload.update({
        "bindings": {
            "frozen_readings": [
                {"role": role, "package": "simulation/reading_stage2_%s" % role.lower(),
                 "reader_identity": h("reader identity " + role),
                 "components": {c: {"seal_file_sha256": h("seal file %s %s" % (role, c)),
                                    "seal_sha256": h("seal %s %s" % (role, c))} for c in ("A10", "A6")}}
                for role in ("A", "B")],
            "seal_record": {"repository": "AI-Succession-Problem", "commit": g("seal record"),
                            "path": "SYNTHETIC/seal_record.md", "sha256": h("seal record")},
            "assessment_record": refs["assessment"],
            "share_record": refs["shares"],
            "field_verification_record": refs["fv"],
            "register_versions": [register_version()],
            "coherence_decisions": {"label": S + "coherence decisions", "location": S + "location",
                                    "sha256": h("coherence decisions")},
            "treatment_rules": repo_file("TREATMENT_RULES.md"),
            "mapping_procedure": repo_file("CLASS_MAPPING_PROCEDURE.md")},
        "chronology": {"coherence_review_completed_utc": REVIEW_COMPLETED, "opening_go_utc": t(2),
                       "disclosure": None},
        "quantities": quantities,
        "claims": [lv1, lv2, lv3, lv4],
        "checks_log": [
            {"check_id": "CK-0001", "subject": "LV-0001", "kind": S + "evidence binding", "outcome": "pass",
             "utc": t(7), "evidence_sha256": h("check 1"), "by": actor("interpreter")},
            {"check_id": "CK-0002", "subject": "LV-0002", "kind": S + "adverse check", "outcome": "adverse",
             "utc": t(7), "evidence_sha256": h("check 2"), "by": actor("interpreter")}],
    })
    return payload


def register_version():
    return {"register_version_id": "RV-0001", "repository": "lineage_v3_cert", "commit": g("register"),
            "schema": {"path": "claims/schema.md", "blob": g("schema blob"), "sha256": h("schema bytes")},
            "validator": {"path": "claims/validate_claims.py", "blob": g("validator blob"),
                          "sha256": h("validator bytes")},
            "hash_basis": "committed blob bytes", "recorded_utc": t(5)}


def repo_file(name):
    return {"repository": "AI-Succession-Problem", "commit": g("ledger commit"),
            "path": "simulation/diagnostics/a20/ledger/" + name, "sha256": h(name)}


CLASS_RESULTS = [
    {"result_id": "SYNTHETIC.C1.A10arm.boundary.k1p5", "class": "C1", "two_sided": True,
     "source": S + "stage 1 reading key"},
    {"result_id": "SYNTHETIC.C7a.R4.crowding.boundary", "class": "C7a", "two_sided": True,
     "source": S + "R4 reading key"},
    {"result_id": "SYNTHETIC.C4a.main.quantity", "class": "C4a", "two_sided": False,
     "source": S + "stage 1 reading key"},
]


def class_family(name, policy, accepted=False):
    return {"family": name, "availability": {"state": "run", "registered_reason": None, "evidence_sha256": []},
            "table_sha256": h("table:" + name), "table_seal": h("table seal:" + name),
            "calibration_sha256": h("calibration:" + name), "calibration_seal": h("calibration seal:" + name),
            "identity_record_sha256": h("identity:" + name),
            "accepted_a5_records": [nominal_accepted()] if accepted else [], "phases": [], "policy_note": policy}


def build_class_sides():
    fams = {"nominal": class_family("nominal", "A5 labels required", accepted=True),
            "SYNTHETIC-k1p5": class_family("SYNTHETIC-k1p5", None),
            "SYNTHETIC-R4-crowding": class_family("SYNTHETIC-R4-crowding", "historical A6 no-label policy"),
            "SYNTHETIC-R4-nominal": class_family("SYNTHETIC-R4-nominal", "historical A6 no-label policy")}
    plan = [("CS-0001", CLASS_RESULTS[0]["result_id"], "arm", "SYNTHETIC-k1p5"),
            ("CS-0002", CLASS_RESULTS[0]["result_id"], "nominal", "nominal"),
            ("CS-0003", CLASS_RESULTS[1]["result_id"], "arm", "SYNTHETIC-R4-crowding"),
            ("CS-0004", CLASS_RESULTS[1]["result_id"], "nominal", "SYNTHETIC-R4-nominal"),
            ("CS-0005", CLASS_RESULTS[2]["result_id"], "arm", "nominal")]
    entries, sets = [], []
    for n, (eid, rid, side, fam) in enumerate(plan, 1):
        lsid = "CLS-%04d" % n
        sets.append({"lookup_set_id": lsid, "family": fam, "quantity": rid, "side": side, "row_count": 4,
                     "row_keys_sha256": h("class rows " + eid),
                     "derivation": {"method": S + "configured rows", "inputs_sha256": [h("class inputs")]}})
        e = side_entry(eid, rid, side, fam, fams[fam], lsid)
        if fam != "nominal":
            e.update(status=v.NOT_ASSESSED, reason="no assessment commissioned",
                     status_history=[{"status": v.NOT_ASSESSED, "reason": "no assessment commissioned",
                                      "phase_state": None, "from_utc": t(1)}])
        else:
            e.update(status=v.CLEAN, violations=[],
                     annotations=["no tested cells in this quantity's configured lookup rows"],
                     unresolved_cells_present=False,
                     status_history=[{"status": v.CLEAN, "reason": None, "phase_state": None, "from_utc": t(1)}])
        entries.append(e)
    comparisons = [
        {"quantity": CLASS_RESULTS[0]["result_id"], "arm_entry_id": "CS-0001", "nominal_entry_id": "CS-0002",
         "headline": "not assessed"},
        {"quantity": CLASS_RESULTS[1]["result_id"], "arm_entry_id": "CS-0003", "nominal_entry_id": "CS-0004",
         "headline": "not assessed"}]
    payload = header("a20-class-side-status-record-1", created=t(5))
    payload.update({"regime": "comparison_class", "results": copy.deepcopy(CLASS_RESULTS),
                    "families": list(fams.values()), "lookup_sets": sets, "entries": entries,
                    "comparisons": comparisons})
    return payload


def rules(applying, reasons):
    out = []
    for rule in v.ADDRESSED_RULES:
        if rule in applying:
            out.append({"rule": rule, "applies": True, "inapplicable_reason": None})
        else:
            out.append({"rule": rule, "applies": False,
                        "inapplicable_reason": reasons.get(rule, S + "evidence type or quantity absent")})
    return out


def build_class_ledger(refs):
    mapping_sha = repo_file("CLASS_MAPPING_PROCEDURE.md")["sha256"]

    def mapping():
        return {"procedure_sha256": mapping_sha,
                "answers": [{"step": "M%d" % n, "answer": S + "answer", "reason": S + "reason"} for n in range(1, 4)],
                "mapped_by": actor("executor"), "mapped_utc": t(6), "verified_by": actor("release_reviewer"),
                "verified_utc": t(6, 12)}

    r1, r2, r3 = (r["result_id"] for r in CLASS_RESULTS)
    lc1 = {
        "claim_id": "LC-0001", "register_id": "C-9101", "recorded_utc": t(6),
        "text": S + "class claim on a stage 1 comparison", "scope": S + "implemented controller, registered grid",
        "class": "C1", "rests_on": {"results": [{"result_id": r1, "source": S + "stage 1 reading"}], "claims": [],
                                    "via": ["evidence"]},
        "mapping": mapping(),
        "governing_rules": rules({"Q0", "F-01", "F-02", "F-05", "F-06", "F-07", "F-08", "F-09", "F-11", "F-12",
                                  "F-13", "F-14", "A20.1"}, {}),
        "existing_register_status": None, "interim_flag": False, "f03_conditions": None,
        "per_side_entry_ids": ["CS-0001", "CS-0002"],
        "kind": "empirical", "evidence_types": ["comparison_verdict"],
        "evidence": [{"label": S + "stage 1 reading", "sha256": h("stage 1 reading")}],
        "proposed_status": "empirical_measured", "status_proposal": proposal(),
        "certification_support": None, "conditions": [],
        "limitations": f01_limitations([r1]),
        "required_statements": [],
        "plain_words": {"text": S + "plain words", "covers": [r1]},
        "placements": placements(list(v.F01_CONTROLLER), anchor="lim-c1"),
        "frozen_field_uses": [{"field": "A10arm.boundary.k1p5", "reader": "stage1-A", "side": "both",
                               "use": "registered verdict", "verification_id": "FV-0004", "used_utc": t(6)}],
        "exploratory": dict(NOT_EXPLORATORY),
    }
    lc2 = copy.deepcopy(lc1)
    lc2.update({
        "claim_id": "LC-0002", "register_id": "C-9102", "class": "C6a",
        "text": S + "generic derivation comparable in scope to an exactly scoped variant proof",
        "rests_on": {"results": [], "claims": [], "via": ["scope"]},
        "governing_rules": rules({"Q0", "F-03", "F-11", "F-13", "F-14"},
                                 {"F-01": S + "pure proof; F-14 bars irrelevant empirical caveats"}),
        "per_side_entry_ids": [], "kind": "theorem", "evidence_types": ["derivation_independent_of_outputs"],
        "evidence": [], "proposed_status": "proven", "certification_support": copy.deepcopy(CERT),
        "f03_conditions": {
            "c1_register_prerequisites": True, "c1_not_design_requirement": True,
            "c2_truth_independent_of_outputs": True, "c3_text_states_only_proved_proposition": True,
            "c4_unproved_premises_written_or_carried": True, "c4_carried_as_conditions": 0,
            "c5_independent_verification": {"verifier_session": S + "verifier", "verifier_model_family": "GPT",
                                            "drafter_model_family": "Claude", "blind_to_all_results": True,
                                            "verified_utc": t(6), "report_sha256": h("proof verification")},
            "c6_operator_approval": None},
        "limitations": [], "plain_words": {"text": S + "states the proved proposition only", "covers": ["LC-0002"]},
        "placements": [], "frozen_field_uses": [],
    })
    lc3 = copy.deepcopy(lc1)
    lc3.update({
        "claim_id": "LC-0003", "register_id": "C-9103", "class": "C7a",
        "text": S + "class claim on an R4-era crowding arm",
        "rests_on": {"results": [{"result_id": r2, "source": S + "R4 reading"}], "claims": [], "via": ["evidence"]},
        "governing_rules": rules({"Q0", "F-01", "F-02", "F-04", "F-05", "F-06", "F-08", "F-09", "F-11", "F-13",
                                  "F-14", "A20.1"}, {}),
        "per_side_entry_ids": ["CS-0003", "CS-0004"],
        "limitations": f01_limitations([r2]),
        "required_statements": [stmt("RW-R4-NO-LABELS", None, "no A5 labels were made for that family under A6"),
                                stmt("RW-R4-EMPTY-DISCLOSURE", None, "no empty disclosure is a negative A5 finding"),
                                stmt("RW-R4-MAPPING", None, "from the R4 instrument mapping that A10 corrected"),
                                stmt("RW-R4-HISTORICAL-SCOPE", None, "historical scope label"),
                                stmt("RW-CROWDING", None, "the variant is a sensitivity, not robustness")],
        "plain_words": {"text": S + "plain words", "covers": [r2]},
        "placements": placements(list(v.F01_CONTROLLER), anchor="lim-c3"),
        "frozen_field_uses": [],
    })
    lc4 = copy.deepcopy(lc1)
    lc4.update({
        "claim_id": "LC-0004", "register_id": "C-9104", "class": "C4a",
        "text": S + "class claim on a main reading quantity, formerly recorded proven",
        "rests_on": {"results": [{"result_id": r3, "source": S + "stage 1 reading"}], "claims": [],
                     "via": ["evidence"]},
        "governing_rules": rules({"Q0", "F-01", "F-02", "F-05", "F-06", "F-08", "F-09", "F-11", "F-13", "F-14",
                                  "A20.1"}, {}),
        "existing_register_status": "proven", "interim_flag": True,
        "per_side_entry_ids": ["CS-0005"], "evidence_types": ["registered_reading"],
        "limitations": f01_limitations([r3]),
        "plain_words": {"text": S + "plain words", "covers": [r3]},
        "placements": placements(list(v.F01_CONTROLLER), anchor="lim-c4"),
        "frozen_field_uses": [],
    })
    payload = header("a20-class-claims-ledger-1", created=t(8))
    payload.update({
        "bindings": {"class_side_status_record": refs["class_sides"], "field_verification_record": refs["fv"],
                     "register_versions": [register_version()],
                     "coherence_decisions": {"label": S + "coherence decisions", "location": S + "location",
                                             "sha256": h("coherence decisions")},
                     "treatment_rules": repo_file("TREATMENT_RULES.md"),
                     "mapping_procedure": repo_file("CLASS_MAPPING_PROCEDURE.md")},
        "chronology": {"coherence_review_completed_utc": REVIEW_COMPLETED, "opening_go_utc": t(2),
                       "disclosure": None},
        "results": [
            {"result_id": r1, "class": "C1", "reported": True, "per_side_entry_ids": ["CS-0001", "CS-0002"],
             "required_statements": [], "limitations": f01_limitations([r1]),
             "plain_words": {"text": S + "plain words beside the result", "covers": [r1]},
             "placements": placements(list(v.F01_CONTROLLER), anchor="lim-r1")},
            {"result_id": r2, "class": "C7a", "reported": True, "per_side_entry_ids": ["CS-0003", "CS-0004"],
             "required_statements": copy.deepcopy(lc3["required_statements"]), "limitations": f01_limitations([r2]),
             "plain_words": {"text": S + "plain words beside the result", "covers": [r2]},
             "placements": placements(list(v.F01_CONTROLLER), anchor="lim-r2")},
            {"result_id": r3, "class": "C4a", "reported": False, "per_side_entry_ids": ["CS-0005"],
             "required_statements": [], "limitations": [], "plain_words": None, "placements": []},
        ],
        "claims": [lc1, lc2, lc3, lc4],
        "checks_log": [{"check_id": "CK-0101", "subject": "LC-0001", "kind": S + "mapping check",
                        "outcome": "pass", "utc": t(7), "evidence_sha256": None, "by": actor("release_reviewer")}],
    })
    return payload


def build_approval_list(variant_doc, class_doc):
    items = []
    for doc, ids in ((variant_doc, ("LV-0001", "LV-0002", "LV-0004")),
                     (class_doc, ("LC-0001", "LC-0002", "LC-0003", "LC-0004"))):
        payload, seal = doc
        for claim in payload["claims"]:
            if claim["claim_id"] in ids:
                items.append({"claim_id": claim["claim_id"], "ledger_sha256": seal,
                              "register_id": claim["register_id"], "final_status": claim["proposed_status"],
                              "entry_sha256": v.digest(claim)})
    payload = header("a20-status-approval-list-1", created=t(10), role="operator")
    payload.update({
        "name": S + "final statuses for release 1", "release_id": RELEASE,
        "ledgers": [{"schema": "a20-claims-ledger-1", "record_version": 1, "sha256": variant_doc[1]},
                    {"schema": "a20-class-claims-ledger-1", "record_version": 1, "sha256": class_doc[1]}],
        "items": items, "items_sha256": v.digest(items),
        "exceptions": [{"claim_id": "LV-0003", "reason": S + "no status proposed yet",
                        "disposition": "excluded from this approval"}],
        "release_check": {"sha256": h("release check"), "passed_utc": t(9)},
        "register_validator_guard": {"present": True, "commit": g("guard commit"), "validator_sha256": h("guard")},
        "approval_act": {"by": "operator", "utc": t(10), "words": S + "approval words",
                         "knowledge_statement": S + "knowledge statement"},
    })
    return payload


# ---------------------------------------------------------------- assembly


def ref_of(payload):
    data = v.sealed_bytes(payload)
    return {"record_version": payload["record_version"], "sha256": v.digest(payload),
            "file_sha256": hashlib.sha256(data).hexdigest()}


def build_all(overrides=None):
    """Return {file name: payload}, bound and ready to seal. `overrides` maps a stage name to a function
    that edits that payload in place before dependants bind to it."""
    overrides = overrides or {}

    def stage(name, payload):
        if name in overrides:
            overrides[name](payload)
        return payload

    fv = stage("fv", build_field_verification())
    assessment = stage("assessment", build_assessment())
    a_ref = ref_of(assessment)
    assessment_v2 = stage("assessment_v2", build_assessment_v2(assessment, a_ref["sha256"], a_ref["file_sha256"]))
    shares = stage("shares", build_shares(assessment))
    entry_ids = {}
    for e in assessment["entries"]:
        entry_ids.setdefault(e["quantity"], []).append(e["entry_id"])
    refs = {"assessment": a_ref, "shares": ref_of(shares), "fv": ref_of(fv), "entry_ids": entry_ids}
    sides = stage("class_sides", build_class_sides())
    refs["class_sides"] = ref_of(sides)
    variant = stage("variant", build_variant_ledger(refs))
    klass = stage("class", build_class_ledger(refs))
    approval = stage("approval", build_approval_list((variant, v.digest(variant)), (klass, v.digest(klass))))
    return {
        "field_verification_record.v0001.json": fv,
        "a20_assessment_record.v0001.json": assessment,
        "a20_assessment_record.v0002.json": assessment_v2,
        "a20_share_record.v0001.json": shares,
        "class_side_status_record.v0001.json": sides,
        "a20_claims_ledger.v0001.json": variant,
        "class_claims_ledger.v0001.json": klass,
        "status_approval_list.SYNTHETIC-RELEASE-1.v0001.json": approval,
    }


def main(argv):
    built = {name: v.sealed_bytes(payload) for name, payload in build_all().items()}
    if "--check" in argv:
        bad = [n for n, data in built.items() if not (VALID / n).exists() or (VALID / n).read_bytes() != data]
        extra = sorted(p.name for p in VALID.glob("*.json") if p.name not in built)
        for n in bad + extra:
            print("DIFFERS: " + n)
        print("fixtures match the builder" if not bad and not extra else "fixtures differ from the builder")
        return 1 if bad or extra else 0
    VALID.mkdir(exist_ok=True)
    for name, data in built.items():
        with open(VALID / name, "xb") as handle:
            handle.write(data)
        print("%s %s" % (hashlib.sha256(data).hexdigest(), name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

"""Self-tests for validate_ledger.py on synthetic, outcome-free fixtures.

Run:  python -I -B ledger_selftest.py
The file name does not match pytest's default patterns, so a repository-wide pytest run does not collect it.
Each negative test edits synthetic payloads, re-binds and re-seals the set, and names the rule it expects.
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "fixtures"))
import validate_ledger as v  # noqa: E402
import make_fixtures as mf  # noqa: E402

VALID = HERE / "fixtures" / "valid"
SCHEMAS = v.SchemaSet()


def write_set(directory, built, raw=None):
    paths = []
    for name, payload in built.items():
        path = Path(directory) / name
        data = (raw or {}).get(name)
        path.write_bytes(data if data is not None else v.sealed_bytes(payload))
        paths.append(path)
    return paths


def run(overrides=None, fixture=True, only=None, raw=None):
    built = mf.build_all(overrides)
    if only is not None:
        built = {k: p for k, p in built.items() if k in only}
    with tempfile.TemporaryDirectory() as d:
        return v.check_documents(write_set(d, built, raw), fixture=fixture, schemas=SCHEMAS)


def claim(payload, cid):
    return next(c for c in payload["claims"] if c["claim_id"] == cid)


def entry(payload, quantity, side):
    return next(e for e in payload["entries"] if e["quantity"] == quantity and e["side"] == side)


class Base(unittest.TestCase):
    def assertRule(self, report, fragment):
        joined = "\n".join(report.errors)
        self.assertIn(fragment, joined, "expected an error containing %r; got:\n%s" % (fragment, joined))


class RegisteredConstants(Base):
    def test_54_variant_quantity_keys(self):
        self.assertEqual(len(v.VARIANT_KEYS), 54)
        for key in ("A6.boundary.crowding", "A6.capstar_point.crowding.1.25", "A6.survival.sigma_squared_x10.0.06",
                    "A6.survival_difference.sigma_squared_x0.1.0.059", "A6.boundary_point.sigma_squared_x0.1"):
            self.assertIn(key, v.VARIANT_KEYS)
        self.assertNotIn("A6.capstar.sigma_squared_x10.0.5", v.VARIANT_KEYS)
        sides = sum(len(v.sides_for(kind)) for _, kind in v.VARIANT_KEYS.values())
        self.assertEqual(sides, 89)

    def test_canonical_is_the_repository_form(self):
        self.assertEqual(v.canonical({"b": 1, "a": [1.5, "σ"]}), b'{"a":[1.5,"\\u03c3"],"b":1}')
        with self.assertRaises(ValueError):
            v.canonical({"x": float("nan")})


class ValidSet(Base):
    def test_committed_fixtures_pass_complete(self):
        report = v.check_documents(sorted(VALID.glob("*.json")), fixture=True, schemas=SCHEMAS)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.unchecked, [])

    def test_committed_fixtures_equal_the_builder(self):
        for name, payload in mf.build_all().items():
            self.assertEqual((VALID / name).read_bytes(), v.sealed_bytes(payload), name)

    def test_cli_pass_and_complete(self):
        files = [str(p) for p in sorted(VALID.glob("*.json"))]
        self.assertEqual(v.main(["check", "--fixture", "--complete", *files]), 0)
        ledger = str(VALID / "a20_claims_ledger.v0001.json")
        self.assertEqual(v.main(["check", "--fixture", ledger]), 0)
        self.assertEqual(v.main(["check", "--fixture", "--complete", ledger]), 1)

    def test_fixture_documents_refused_outside_fixture_mode(self):
        self.assertRule(run(fixture=False), "fixture flag does not match the mode")


class Envelope(Base):
    def test_seal_tamper(self):
        built = mf.build_all()
        name = "field_verification_record.v0001.json"
        envelope = {"payload": copy.deepcopy(built[name]), "sha256": v.digest(built[name])}
        envelope["payload"]["entries"][0]["semantics"] = "changed after sealing"
        report = run(only={name}, raw={name: v.canonical(envelope) + b"\n"})
        self.assertRule(report, "seal does not verify")

    def test_pretty_printed_file_is_not_canonical(self):
        built = mf.build_all()
        name = "field_verification_record.v0001.json"
        envelope = {"payload": built[name], "sha256": v.digest(built[name])}
        report = run(only={name}, raw={name: json.dumps(envelope, indent=2).encode("ascii")})
        self.assertRule(report, "not in sealed canonical form")

    def test_duplicate_key_refused(self):
        name = "field_verification_record.v0001.json"
        report = run(only={name}, raw={name: b'{"payload":{"a":1,"a":2},"sha256":"00"}\n'})
        self.assertRule(report, "cannot be read as strict JSON")

    def test_unknown_key_refused(self):
        report = run({"fv": lambda p: p.update(extra=1)}, only={"field_verification_record.v0001.json"})
        self.assertRule(report, "key not allowed: extra")

    def test_a20_binding_is_constant(self):
        def edit(p):
            p["a20"]["sha256"] = "0" * 64
        report = run({"fv": edit}, only={"field_verification_record.v0001.json"})
        self.assertRule(report, "$.payload.a20: differs from the required constant")

    def test_version_one_has_no_predecessor(self):
        def edit(p):
            p["previous_version"] = {"record_version": 1, "sha256": "0" * 64, "file_sha256": "0" * 64}
        report = run({"fv": edit}, only={"field_verification_record.v0001.json"})
        self.assertRule(report, "record_version 1 exactly when previous_version is null")

    def test_schema_loader_refuses_unknown_keywords(self):
        with tempfile.TemporaryDirectory() as d:
            for p in v.SCHEMA_DIR.glob("*.schema.json"):
                shutil.copy(p, d)
            path = Path(d) / "common.schema.json"
            doc = json.loads(path.read_text(encoding="utf-8"))
            doc["$defs"]["sha256"]["patternProperties"] = {}
            path.write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaises(ValueError):
                v.SchemaSet(d)


class AssessmentRecord(Base):
    def test_missing_side_entry(self):
        def edit(p):
            p["entries"] = [e for e in p["entries"]
                            if not (e["quantity"] == "A6.boundary.crowding" and e["side"] == "nominal")]
            p["comparisons"] = [c for c in p["comparisons"] if c["quantity"] != "A6.boundary.crowding"]
        self.assertRule(run({"assessment": edit}), "missing entry for A6.boundary.crowding nominal side")

    def test_annotation_only_on_clean_assessed_side(self):
        def edit(p):
            entry(p, "A6.boundary.crowding", "arm")["annotations"] = ["no tested cells in family"]
        self.assertRule(run({"assessment": edit}), "annotations attach only")

    def test_not_run_side_has_no_status(self):
        def edit(p):
            e = entry(p, "A6.boundary.sigma_squared_x0.1", "arm")
            e["status"], e["reason"] = "not assessed", "exempt under A16"
        self.assertRule(run({"assessment": edit}), "a not-run side has no assessment status")

    def test_headline_rule(self):
        def edit(p):
            for c in p["comparisons"]:
                if c["quantity"] == "A6.boundary.crowding":
                    c["headline"] = "not assessed"
        self.assertRule(run({"assessment": edit}), "combined headline does not follow A20 lines 42 to 46")

    def test_no_headline_for_comparison_that_did_not_run(self):
        def edit(p):
            for c in p["comparisons"]:
                if c["quantity"] == "A6.boundary.sigma_squared_x0.1":
                    c["headline"] = "not assessed"
        self.assertRule(run({"assessment": edit}), "receives no combined headline")

    def test_failed_never_becomes_not_assessed(self):
        def edit(p):
            e = entry(p, "A6.boundary.sigma_squared_x10", "arm")
            e["status"], e["reason"], e["phase"] = "not assessed", "no assessment commissioned", None
            e["status_history"].append({"status": "not assessed", "reason": "no assessment commissioned",
                                        "phase_state": None, "from_utc": mf.t(2)})
        self.assertRule(run({"assessment": edit}), "never reclassified as not assessed")

    def test_variant_label_work_needs_item7_standing(self):
        def edit(p):
            fam = next(f for f in p["families"] if f["family"] == "crowding")
            e = entry(p, "A6.boundary.crowding", "arm")
            rec = mf.nominal_accepted()
            rec.update(bound_table_sha256=e["bindings"]["table_sha256"],
                       bound_calibration_sha256=e["bindings"]["calibration_sha256"], item7_confirmatory=False)
            fam["accepted_a5_records"] = [rec]
            e.update(status="assessed, no violation in looked-up rows", reason=None, accepted_record=rec)
            e["status_history"][-1]["status"] = e["status"]
            e["status_history"][-1]["reason"] = None
        self.assertRule(run({"assessment": edit}), "item 7 confirmatory standing")

    def test_exemption_is_for_variant_arm_sides_only(self):
        def edit(p):
            e = entry(p, "A6.boundary.sigma_squared_x10", "nominal")
            e.update(status="not assessed", reason="exempt under A16", accepted_record=None, annotations=[],
                     unresolved_cells_present=None)
            e["status_history"] = [{"status": "not assessed", "reason": "exempt under A16", "phase_state": None,
                                    "from_utc": mf.t(1)}]
        self.assertRule(run({"assessment": edit}), "exempt under A16 applies only")

    def test_rule_order_accepted_record_assigns_assessed(self):
        def edit(p):
            e = entry(p, "A6.boundary.crowding", "nominal")
            e.update(status="not assessed", reason="no assessment commissioned", accepted_record=None,
                     violations=[], annotations=[], unresolved_cells_present=None)
            e["status_history"] = [{"status": "not assessed", "reason": "no assessment commissioned",
                                    "phase_state": None, "from_utc": mf.t(1)}]
            for c in p["comparisons"]:
                if c["quantity"] == "A6.boundary.crowding":
                    c["headline"] = "not assessed"
        self.assertRule(run({"assessment": edit}), "rule 1 assigns an assessed status")

    def test_rule_order_begun_phase_assigns_failed(self):
        def edit(p):
            fam = next(f for f in p["families"] if f["family"] == "crowding")
            fam["phases"] = [{"phase_id": "SYNTHETIC phase", "commissioning_record_sha256": None,
                              "state": "in progress", "failure_evidence_sha256": []}]
        self.assertRule(run({"assessment": edit}), "rule 2 assigns incomplete or failed")

    def test_arm_is_run_or_not_run_throughout(self):
        def edit(p):
            e = entry(p, "A6.survival.crowding.0.055", "arm")
            e["availability"] = {"state": "not run", "registered_reason": "x", "evidence_sha256": []}
            e.update(status=None, reason=None, status_history=[])
        self.assertRule(run({"assessment": edit}), "recorded both run and not run")

    def test_chain_binding(self):
        def edit(p):
            p["previous_version"]["sha256"] = "0" * 64
        self.assertRule(run({"assessment_v2": edit}), "previous_version does not bind")

    def test_chain_keeps_history(self):
        def edit(p):
            e = entry(p, "A6.boundary.sigma_squared_x10", "arm")
            e["status_history"] = e["status_history"][1:]
        self.assertRule(run({"assessment_v2": edit}), "status history is kept, never rewritten")


class ShareRecord(Base):
    def test_computed_after_opening_go(self):
        self.assertRule(run({"shares": lambda p: p.update(computed_utc=mf.t(1))}),
                        "only at or after the opening go")

    def test_value_is_the_exact_ratio(self):
        def edit(p):
            p["row_shares"][0]["value"] = 0.5
        self.assertRule(run({"shares": edit}), "value must equal numerator / denominator exactly")

    def test_unavailable_is_never_zero(self):
        def edit(p):
            s = next(s for s in p["row_shares"] if s["state"] == "unavailable")
            s["value"] = 0.0
        self.assertRule(run({"shares": edit}), "it is never zero")

    def test_sides_never_pooled(self):
        def edit(p):
            p["row_shares"].append(copy.deepcopy(p["row_shares"][0]))
        self.assertRule(run({"shares": edit}), "sides are never pooled")

    def test_denominator_is_the_configured_row_count(self):
        def edit(p):
            s = next(s for s in p["row_shares"] if s["state"] == "available")
            s["numerator"], s["denominator"], s["value"] = 1, 5, 0.2
        self.assertRule(run({"shares": edit}), "number of distinct configured row keys")

    def test_missing_family_share(self):
        def edit(p):
            p["family_shares"] = [f for f in p["family_shares"] if f["family"] != "crowding"]
        self.assertRule(run({"shares": edit}), "missing family primary-source FV share for crowding")


class VariantLedger(Base):
    def test_no_variant_claim_is_proven(self):
        def edit(p):
            c = claim(p, "LV-0004")
            c["proposed_status"] = "proven"
        self.assertRule(run({"variant": edit}), "recorded as proven (A20 line 52)")

    def test_empirical_claim_never_proven_conditional(self):
        def edit(p):
            c = claim(p, "LV-0001")
            c["proposed_status"], c["certification_support"] = "proven_conditional", copy.deepcopy(mf.CERT)
        self.assertRule(run({"variant": edit}), "never proposed proven or proven_conditional")

    def test_a5_violation_never_supplies_proven_conditional(self):
        def edit(p):
            c = claim(p, "LV-0004")
            c["conditions"] = [dict(mf.A5_CONDITION)]
        self.assertRule(run({"variant": edit}), "A5 violations and limitations never supply them")

    def test_every_a20_limitation_addressed(self):
        def edit(p):
            c = claim(p, "LV-0001")
            c["limitations"] = [l for l in c["limitations"] if l["id"] != "A20-L3"]
            for pl in c["placements"]:
                pl["limitation_ids"] = [x for x in pl["limitation_ids"] if x != "A20-L3"]
        self.assertRule(run({"variant": edit}), "limitation A20-L3 is neither stated nor recorded as inapplicable")

    def test_limitation_never_filed_as_condition(self):
        def edit(p):
            c = claim(p, "LV-0001")
            c["conditions"].append({"kind": "substantive premise", "text": c["limitations"][1]["text"],
                                    "met": "unknown", "row": None, "violated_cells": None, "total_exposure": None})
        self.assertRule(run({"variant": edit}), "never filed as a condition (F-13)")

    def test_violation_carried_as_condition(self):
        def edit(p):
            claim(p, "LV-0001")["conditions"] = []
        self.assertRule(run({"variant": edit}), "carries that violation as a condition")

    def test_crowding_phrase(self):
        def edit(p):
            c = claim(p, "LV-0001")
            c["required_statements"] = [s for s in c["required_statements"] if s["rule"] != "RW-CROWDING"]
        self.assertRule(run({"variant": edit}), "is a sensitivity, not robustness")

    def test_robust_scope(self):
        def edit(p):
            c = claim(p, "LV-0002")
            c["required_statements"] = [s for s in c["required_statements"] if s["rule"] != "RW-ROBUST-SCOPE"]
        self.assertRule(run({"variant": edit}), "scope the robust verdict")

    def test_unresolved_wording_reaches_indirect_claims(self):
        def edit(p):
            c = claim(p, "LV-0002")
            c["required_statements"] = [s for s in c["required_statements"] if s["rule"] != "RW-UNRESOLVED"]
        self.assertRule(run({"variant": edit}), "not resolved at the registered seeds")

    def test_not_run_wording(self):
        def edit(p):
            claim(p, "LV-0003")["required_statements"] = []
        self.assertRule(run({"variant": edit}), "report 'not run' with its registered reason")

    def test_errata_wording_refused(self):
        def edit(p):
            claim(p, "LV-0001")["text"] += " so the family-wise error is at most 0.05"
        self.assertRule(run({"variant": edit}), "A20 item 6 or F-07 corrects")

    def test_appendix_only_placement(self):
        def edit(p):
            c = claim(p, "LV-0001")
            c["placements"] = [dict(c["placements"][0], unit="appendix", form="full local list", plain_words=False)]
        self.assertRule(run({"variant": edit}), "only in an appendix or the front section")

    def test_abstract_needs_full_list(self):
        def edit(p):
            c = claim(p, "LV-0001")
            c["placements"][2]["limitation_ids"] = ["A20-L1"]
        self.assertRule(run({"variant": edit}), "carries its full applicable limitations")

    def test_reference_resolves_to_front_section(self):
        def edit(p):
            claim(p, "LV-0001")["placements"][1]["front_section_anchor"] = "elsewhere"
        self.assertRule(run({"variant": edit}), "does not resolve to the claim's front-section entry")

    def test_field_verified_before_use(self):
        def edit(p):
            claim(p, "LV-0001")["frozen_field_uses"][0]["used_utc"] = mf.t(3)
        self.assertRule(run({"variant": edit}), "verified before it is used (F-12)")

    def test_unverifiable_field_not_used(self):
        def edit(p):
            claim(p, "LV-0001")["frozen_field_uses"].append(
                {"field": "incidence_counts.A6.boundary.crowding", "reader": "stage2-B", "side": "nominal",
                 "use": "A13/A16 availability and admission", "verification_id": "FV-0005", "used_utc": mf.t(6)})
        self.assertRule(run({"variant": edit}), "unverified fields are not used (F-12)")

    def test_disclosure_speaks_for_nominal_side_only(self):
        def edit(p):
            claim(p, "LV-0001")["frozen_field_uses"][1]["side"] = "arm"
        self.assertRule(run({"variant": edit}), "the disclosure fields speak for the nominal side only")

    def test_labels_field_is_the_input_policy(self):
        def edit(p):
            claim(p, "LV-0001")["frozen_field_uses"].append(
                {"field": "family.crowding.labels", "reader": "stage2-B", "side": "none",
                 "use": "nominal-side A5 disclosure", "verification_id": "FV-0003", "used_utc": mf.t(6)})
        self.assertRule(run({"variant": edit}), "outside A20 item 1's scope")

    def test_readers_frozen_values_agree(self):
        def edit(p):
            q = next(q for q in p["quantities"] if q["quantity"] == "A6.boundary.crowding")
            other = dict(q["frozen_values"][1]["value"], note="SYNTHETIC-B")
            q["frozen_values"][1].update(value=other, value_sha256=v.digest(other))
        self.assertRule(run({"variant": edit}), "the two readers' frozen values differ")

    def test_verdict_matches_frozen_value(self):
        def edit(p):
            q = next(q for q in p["quantities"] if q["quantity"] == "A6.boundary.crowding")
            q["verdict"] = "robust"
        self.assertRule(run({"variant": edit}), "verdict differs from the frozen value")

    def test_register_version_recorded_before_proposal(self):
        def edit(p):
            claim(p, "LV-0001")["status_proposal"]["proposed_utc"] = mf.t(4)
        self.assertRule(run({"variant": edit}), "recorded before the status is proposed")

    def test_rendered_text_verified(self):
        def edit(p):
            claim(p, "LV-0001")["status_proposal"]["rendered_text_verified"] = False
        self.assertRule(run({"variant": edit}), "rendered text are verified before proposal")

    def test_claims_need_a_dated_opening_go(self):
        def edit(p):
            p["chronology"]["opening_go_utc"] = None
        self.assertRule(run({"variant": edit}), "recorded after the opening go, which is dated")

    def test_chronology_disclosure(self):
        def edit(p):
            p["chronology"]["opening_go_utc"] = "2026-12-03T20:00:00Z"
        self.assertRule(run({"variant": edit}), "disclose the chronology (A20 line 125)")

    def test_claim_must_rest_on_a_variant_quantity(self):
        def edit(p):
            c = claim(p, "LV-0003")
            c["rests_on"]["quantities"] = []
        self.assertRule(run({"variant": edit}), "rests on no variant quantity")

    def test_exploratory_alone_is_labelled(self):
        def edit(p):
            claim(p, "LV-0001")["evidence_types"] = ["exploratory_run_output"]
        self.assertRule(run({"variant": edit}), "exploratory evidence alone is an exploratory finding")

    def test_reported_result_records_its_placements(self):
        def edit(p):
            next(q for q in p["quantities"] if q["quantity"] == "A6.boundary.crowding")["placements"] = []
        self.assertRule(run({"variant": edit}), "records every place it will appear (A20 line 106)")

    def test_unreported_result_has_no_placements(self):
        def edit(p):
            q = next(q for q in p["quantities"] if q["quantity"] == "A6.boundary.crowding")
            other = next(q for q in p["quantities"] if q["quantity"] == "A6.survival.crowding.0.055")
            other["placements"] = copy.deepcopy(q["placements"])
        self.assertRule(run({"variant": edit}), "an unreported result has no placements")

    def test_reported_crowding_result_carries_the_sentence(self):
        def edit(p):
            q = next(q for q in p["quantities"] if q["quantity"] == "A6.survival.crowding.0.056")
            q["required_statements"] = []
        self.assertRule(run({"variant": edit}), "is a sensitivity, not robustness")

    def test_reported_result_needs_all_a20_limitations(self):
        def edit(p):
            q = next(q for q in p["quantities"] if q["quantity"] == "A6.boundary.sigma_squared_x10")
            q["limitations"] = q["limitations"][:5]
        self.assertRule(run({"variant": edit}), "limitation A20-L6 is neither stated nor recorded as inapplicable")

    def test_checks_log_kept_across_versions(self):
        built = mf.build_all()
        v1 = built["a20_claims_ledger.v0001.json"]
        v2 = copy.deepcopy(v1)
        v2.update(record_version=2, previous_version={
            "record_version": 1, "sha256": v.digest(v1),
            "file_sha256": hashlib.sha256(v.sealed_bytes(v1)).hexdigest()})
        v2["checks_log"] = v2["checks_log"][:1]
        built["a20_claims_ledger.v0002.json"] = v2
        with tempfile.TemporaryDirectory() as d:
            report = v.check_documents(write_set(d, built), fixture=True, schemas=SCHEMAS)
        self.assertRule(report, "failed and adverse checks are never dropped")


class ClassLedger(Base):
    def test_per_side_record_required(self):
        def edit(p):
            claim(p, "LC-0001")["per_side_entry_ids"] = []
        self.assertRule(run({"class": edit}), "has its per-side record before use (F-05)")

    def test_empirical_class_claim_never_proof(self):
        def edit(p):
            c = claim(p, "LC-0001")
            c["proposed_status"], c["certification_support"] = "proven", copy.deepcopy(mf.CERT)
        self.assertRule(run({"class": edit}), "never proposed proven or proven_conditional")

    def test_proof_verifier_of_another_family(self):
        def edit(p):
            claim(p, "LC-0002")["f03_conditions"]["c5_independent_verification"]["verifier_model_family"] = "Claude"
        self.assertRule(run({"class": edit}), "model family other than the drafter's")

    def test_interim_rule(self):
        def edit(p):
            claim(p, "LC-0002")["status_proposal"]["proposed_utc"] = "2026-12-03T22:00:00Z"
            p["bindings"]["register_versions"][0]["recorded_utc"] = "2026-12-03T21:00:00Z"
        self.assertRule(run({"class": edit}), "before the coherence review completes (A20 line 124)")

    def test_every_rule_addressed(self):
        def edit(p):
            c = claim(p, "LC-0001")
            c["governing_rules"] = [r for r in c["governing_rules"] if r["rule"] != "F-05"]
        self.assertRule(run({"class": edit}), "rule F-05 is neither applied nor recorded as inapplicable")

    def test_rule_that_applies_cannot_be_waved_off(self):
        def edit(p):
            r = next(r for r in claim(p, "LC-0003")["governing_rules"] if r["rule"] == "F-04")
            r.update(applies=False, inapplicable_reason="x")
        self.assertRule(run({"class": edit}), "rule F-04 applies to this claim")

    def test_r4_statements(self):
        def edit(p):
            c = claim(p, "LC-0003")
            c["required_statements"] = [s for s in c["required_statements"] if s["rule"] != "RW-R4-MAPPING"]
        self.assertRule(run({"class": edit}), "F-04 statement RW-R4-MAPPING")

    def test_status_needs_verified_mapping(self):
        def edit(p):
            m = claim(p, "LC-0001")["mapping"]
            m["verified_by"], m["verified_utc"] = None, None
        self.assertRule(run({"class": edit}), "proposed only on a verified mapping (F-11)")

    def test_existing_proof_status_on_empirical_evidence(self):
        def edit(p):
            claim(p, "LC-0004")["proposed_status"] = "argued"
        self.assertRule(run({"class": edit}), "proposed for empirical_measured or withdrawal (F-02)")

    def test_controller_limitations(self):
        def edit(p):
            c = claim(p, "LC-0001")
            c["limitations"] = [l for l in c["limitations"] if l["id"] != "F01-B6"]
            for pl in c["placements"]:
                pl["limitation_ids"] = [x for x in pl["limitation_ids"] if x != "F01-B6"]
        self.assertRule(run({"class": edit}), "limitation F01-B6")

    def test_reported_r4_result_carries_f04_statements(self):
        def edit(p):
            r = next(r for r in p["results"] if r["class"] == "C7a")
            r["required_statements"] = [s for s in r["required_statements"] if s["rule"] != "RW-R4-NO-LABELS"]
        self.assertRule(run({"class": edit}), "F-04 statement RW-R4-NO-LABELS")

    def test_reported_class_result_has_per_side_record(self):
        def edit(p):
            next(r for r in p["results"] if r["class"] == "C1")["per_side_entry_ids"] = []
        self.assertRule(run({"class": edit}), "has its per-side record before use (F-05)")

    def test_r4_arm_cites_historical_policy(self):
        def edit(p):
            e = next(e for e in p["entries"] if e["entry_id"] == "CS-0003")
            e["reason"] = "exempt under A16"
            e["status_history"][0]["reason"] = "exempt under A16"
        self.assertRule(run({"class_sides": edit}), "not the A16 exemption (F-04)")


class ApprovalList(Base):
    def test_items_hash(self):
        def edit(p):
            p["items_sha256"] = "0" * 64
        self.assertRule(run({"approval": edit}), "items_sha256 is not the digest of the items")

    def test_entry_hash_binds_the_ledger_entry(self):
        def edit(p):
            p["items"][0]["entry_sha256"] = "0" * 64
            p["items_sha256"] = v.digest(p["items"])
        self.assertRule(run({"approval": edit}), "entry_sha256 does not match the ledger entry")

    def test_guard_before_class_proof_approval(self):
        def edit(p):
            p["register_validator_guard"] = {"present": False, "commit": None, "validator_sha256": None}
        self.assertRule(run({"approval": edit}), "register validator guard exists before")

    def test_approval_after_release_check(self):
        def edit(p):
            p["approval_act"]["utc"] = mf.t(8)
        self.assertRule(run({"approval": edit}), "approval follows the release check")

    def test_status_difference_needs_exception(self):
        def edit(p):
            p["items"][0]["final_status"] = "argued"
            p["items_sha256"] = v.digest(p["items"])
        self.assertRule(run({"approval": edit}), "differs from the proposed status without a stated exception")

    def test_excluded_claim_not_listed(self):
        def edit(p):
            p["exceptions"][0]["claim_id"] = "LV-0001"
        self.assertRule(run({"approval": edit}), "an excluded claim is not in the approved items")


class FieldVerification(Base):
    def test_uses_within_item1_scope(self):
        def edit(p):
            p["entries"][2]["permitted_uses"] = ["frozen input policy", "nominal-side A5 disclosure"]
        self.assertRule(run({"fv": edit}, only={"field_verification_record.v0001.json"}),
                        "permitted uses exceed A20 item 1's scope")

    def test_verifier_independence(self):
        def edit(p):
            p["entries"][0]["independent_of"] = ["field_verifier"]
        self.assertRule(run({"fv": edit}, only={"field_verification_record.v0001.json"}),
                        "the verifier is independent of the named roles")


def premise(text=mf.S + "unproved premise"):
    return {"kind": "substantive premise", "text": text, "met": "unknown", "row": None, "violated_cells": None,
            "total_exposure": None}


class NullBindings(Base):
    """A null binding never switches off the F-12 or F-05 checks (second check, must-fix 1)."""

    def test_variant_null_field_verification_binding(self):
        report = run({"variant": lambda p: p["bindings"].update(field_verification_record=None)})
        self.assertRule(report, "claims use frozen fields only with the field verification record bound (F-12)")
        self.assertTrue(any("field_verification_record is null" in u for u in report.unchecked), report.unchecked)

    def test_class_null_field_verification_binding(self):
        report = run({"class": lambda p: p["bindings"].update(field_verification_record=None)})
        self.assertRule(report, "claims use frozen fields only with the field verification record bound (F-12)")
        self.assertTrue(any("field_verification_record is null" in u for u in report.unchecked), report.unchecked)

    def test_class_null_side_status_binding(self):
        def edit(p):
            p["bindings"]["class_side_status_record"] = None
            next(r for r in p["results"] if r["class"] == "C1")["per_side_entry_ids"] = ["CS-9998", "CS-9999"]
            claim(p, "LC-0001")["per_side_entry_ids"] = ["CS-9998", "CS-9999"]
        report = run({"class": edit})
        self.assertRule(report, "cite per-side entries only with the class side status record bound (F-05)")
        self.assertTrue(any("class_side_status_record is null" in u for u in report.unchecked), report.unchecked)

    def test_null_binding_fails_the_cli_with_complete(self):
        built = mf.build_all({"variant": lambda p: p["bindings"].update(field_verification_record=None)})
        with tempfile.TemporaryDirectory() as d:
            files = [str(p) for p in write_set(d, built)]
            self.assertEqual(v.main(["check", "--fixture", "--complete", *files]), 1)

    def test_null_binding_allowed_when_nothing_needs_it(self):
        def edit(p):
            p["bindings"]["field_verification_record"] = None
            for c in p["claims"]:
                c["frozen_field_uses"] = []
        report = run({"class": edit})
        self.assertEqual(report.errors, [])
        self.assertEqual(report.unchecked, [])


class ReaderLabel(Base):
    """A20 item 1's field rules never depend on an exact free-text reader name (second check, must-fix 2)."""

    @staticmethod
    def arm_disclosure(reader):
        def fv(p):
            p["entries"].append(mf.fv_entry("FV-0006", reader, "disclosure.<quantity>", ["arm"],
                                            ["labelled-side A5 disclosure"]))

        def variant(p):
            claim(p, "LV-0001")["frozen_field_uses"].append(
                {"field": "disclosure.A6.boundary.crowding", "reader": reader, "side": "arm",
                 "use": "labelled-side A5 disclosure", "verification_id": "FV-0006", "used_utc": mf.t(6)})
        return run({"fv": fv, "variant": variant})

    def test_variant_use_names_a_frozen_stage2_reader(self):
        for reader in ("reading_stage2_b", "stage2-a"):
            with self.subTest(reader=reader):
                self.assertRule(self.arm_disclosure(reader), "names reader stage2-A or stage2-B exactly")

    def test_disclosure_rule_applies_whatever_the_reader_label(self):
        self.assertRule(self.arm_disclosure("reading_stage2_b"),
                        "the disclosure fields speak for the nominal side only")

    def test_verification_scope_applies_whatever_the_reader_label(self):
        def edit(p):
            p["entries"].append(mf.fv_entry("FV-0006", "reading_stage2_b", "disclosure.<quantity>", ["nominal"],
                                            ["nominal-side A5 disclosure", "frozen value"]))
        self.assertRule(run({"fv": edit}, only={"field_verification_record.v0001.json"}),
                        "permitted uses exceed A20 item 1's scope")

    def test_class_use_scope_applies_whatever_the_reader_label(self):
        def fv(p):
            p["entries"].append(mf.fv_entry("FV-0006", "reading_stage2_b", "family.<family>.labels", ["none"],
                                            ["nominal-side A5 disclosure"]))

        def klass(p):
            claim(p, "LC-0001")["frozen_field_uses"].append(
                {"field": "family.crowding.labels", "reader": "reading_stage2_b", "side": "none",
                 "use": "nominal-side A5 disclosure", "verification_id": "FV-0006", "used_utc": mf.t(6)})
        self.assertRule(run({"fv": fv, "class": klass}), "this use of family.<name>.labels is outside A20 item 1")


class ProofStatusFromRecord(Base):
    """The proof-status checks read the record, not a declared field (second check, must-fix 3)."""

    def assertFileRule(self, report, prefix, fragment):
        lines = [e for e in report.errors if e.startswith(prefix)]
        self.assertTrue(any(fragment in e for e in lines),
                        "expected a %s error containing %r; got:\n%s" % (prefix, fragment, "\n".join(report.errors)))

    def test_proven_refused_with_a_carried_premise(self):
        def edit(p):
            claim(p, "LC-0002")["conditions"].append(premise())
        self.assertRule(run({"class": edit}), "make the status proven_conditional (F-03 condition 4)")

    def test_proven_refused_with_any_conditions_entry(self):
        def edit(p):
            claim(p, "LC-0002")["conditions"].append(dict(mf.A5_CONDITION))
        self.assertRule(run({"class": edit}), "make the status proven_conditional (F-03 condition 4)")

    def test_carried_count_is_read_from_the_conditions(self):
        def edit(p):
            c = claim(p, "LC-0002")
            c["proposed_status"] = "proven_conditional"
            c["conditions"].append(premise())
        self.assertRule(run({"class": edit}), "c4_carried_as_conditions differs from")

    def test_approval_of_proven_over_carried_conditions(self):
        def klass(p):
            c = claim(p, "LC-0002")
            c["proposed_status"] = "proven_conditional"
            c["conditions"].append(premise())
            c["f03_conditions"]["c4_carried_as_conditions"] = 1

        def approval(p):
            next(i for i in p["items"] if i["claim_id"] == "LC-0002")["final_status"] = "proven"
            p["exceptions"].append({"claim_id": "LC-0002", "reason": mf.S + "difference",
                                    "disposition": "approved with stated difference"})
            p["items_sha256"] = v.digest(p["items"])
        self.assertFileRule(run({"class": klass, "approval": approval}), "status_approval_list",
                            "make the status proven_conditional (F-03 condition 4)")

    def test_variant_proof_status_resting_on_a_verdict_as_evidence(self):
        def edit(p):
            c = claim(p, "LV-0004")
            c["rests_on"]["via"] = ["evidence"]
            c["rests_on"]["quantities"] = ["A6.boundary.crowding"]
            c["limitations"] = mf.a20_limitations(["A6.boundary.crowding"], inapplicable=("A20-L6",))
            c["required_statements"] = [mf.UNRESOLVED_STMT, mf.CROWDING_STMT]
            c["plain_words"]["covers"] = ["A6.boundary.crowding"]
            c["conditions"].append(dict(mf.A5_CONDITION))
        report = run({"variant": edit})
        self.assertFileRule(report, "a20_claims_ledger", "rests_on gives a quantity or result as its evidence")
        self.assertFileRule(report, "status_approval_list", "never approved into a proof status (F-02)")

    def test_class_proof_status_resting_on_a_result_as_evidence(self):
        def edit(p):
            claim(p, "LC-0002")["rests_on"] = {
                "results": [{"result_id": "SYNTHETIC.C1.A10arm.boundary.k1p5", "source": mf.S + "reading"}],
                "claims": [], "via": ["evidence"]}
        self.assertRule(run({"class": edit}), "rests_on gives a quantity or result as its evidence")

    def test_mixed_rests_on_is_left_to_the_interpreter(self):
        def edit(p):
            c = claim(p, "LV-0004")
            c["rests_on"].update(claims=["LV-0001"], via=["evidence", "scope"])
            c["required_statements"] = [mf.UNRESOLVED_STMT, mf.CROWDING_STMT]
            c["conditions"].append(dict(mf.A5_CONDITION))
        report = run({"variant": edit})
        self.assertEqual(report.errors, [])


class SecondCheckNits(Base):
    """Nits 1 to 6 of the second check."""

    @staticmethod
    def outside_fixture_mode(extra=None):
        def unfix(p):
            p["fixture"] = False
        overrides = {s: unfix for s in ("fv", "assessment", "assessment_v2", "shares", "class_sides", "variant",
                                        "class", "approval")}
        for name, edit in (extra or {}).items():
            overrides[name] = (lambda edit: lambda p: (unfix(p), edit(p)))(edit)
        return run(overrides, fixture=False)

    def test_rule_and_procedure_hashes_anchored_outside_fixture_mode(self):
        report = self.outside_fixture_mode()
        self.assertRule(report, "bindings.treatment_rules.sha256 differs from the committed TREATMENT_RULES.md")
        self.assertRule(report, "bindings.mapping_procedure.sha256 differs from the committed "
                                "CLASS_MAPPING_PROCEDURE.md")

    def test_committed_rule_and_procedure_hashes_pass_outside_fixture_mode(self):
        real = {n: hashlib.sha256((HERE / n).read_bytes()).hexdigest()
                for n in ("TREATMENT_RULES.md", "CLASS_MAPPING_PROCEDURE.md")}

        def bind(p):
            p["bindings"]["treatment_rules"]["sha256"] = real["TREATMENT_RULES.md"]
            p["bindings"]["mapping_procedure"]["sha256"] = real["CLASS_MAPPING_PROCEDURE.md"]
            for c in p["claims"]:
                if "mapping" in c:
                    c["mapping"]["procedure_sha256"] = real["CLASS_MAPPING_PROCEDURE.md"]
        report = self.outside_fixture_mode({"variant": bind, "class": bind})
        self.assertEqual(report.errors, [])
        self.assertEqual(report.unchecked, [])

    def test_review_completion_time_is_a_schema_constant(self):
        def edit(p):
            p["chronology"]["coherence_review_completed_utc"] = "2026-12-01T00:00:00Z"
        self.assertRule(run({"class": edit}),
                        "$.payload.chronology.coherence_review_completed_utc: differs from the required constant")

    def test_limitation_as_condition_ignores_case_and_punctuation(self):
        text = mf.S + "limitation text standing for A20 line 58"
        for variant_text in (text + ".", text.lower(), "[a20-l2] " + text):
            with self.subTest(text=variant_text):
                def edit(p, variant_text=variant_text):
                    claim(p, "LV-0004")["conditions"].append(premise(variant_text))
                self.assertRule(run({"variant": edit}), "never filed as a condition (F-13)")

    def test_a20_l1_applies_beside_every_reported_variant_result(self):
        def edit(p):
            q = next(q for q in p["quantities"] if q["quantity"] == "A6.boundary.crowding")
            next(l for l in q["limitations"] if l["id"] == "A20-L1").update(
                applies=False, text="", inapplicable_reason=mf.S + "judged not to bear")
            for pl in q["placements"]:
                pl["limitation_ids"] = [x for x in pl["limitation_ids"] if x != "A20-L1"]
        self.assertRule(run({"variant": edit}), "A20-L1 applies beside every reported variant result")

    def test_ledger_go_equals_the_share_record_go(self):
        self.assertRule(run({"variant": lambda p: p["chronology"].update(opening_go_utc=mf.t(5))}),
                        "the opening go differs from the bound share record's")

    def test_failed_side_phase_is_in_the_family_record(self):
        def edit(p):
            e = entry(p, "A6.boundary.crowding", "arm")
            e.update(status=v.FAILED, reason=None,
                     phase={"phase_id": mf.S + "phase", "commissioning_record_sha256": mf.h("c"),
                            "state": "in progress", "failure_evidence_sha256": []})
            e["status_history"] = [{"status": v.FAILED, "reason": None, "phase_state": "in progress",
                                    "from_utc": mf.t(1)}]
        self.assertRule(run({"assessment": edit}), "not among the shared family record's phases")


class RegisterMirror(Base):
    def test_render_and_mirror(self):
        ledger = VALID / "a20_claims_ledger.v0001.json"
        payload = v.loads_strict(ledger.read_text(encoding="utf-8"))["payload"]
        lim = claim(payload, "LV-0004")["limitations"]
        block = v.render_limitations(lim)
        self.assertTrue(block.startswith("Limitations:\n- [A20-L1] "))
        self.assertNotIn("A20-L6", block)
        with tempfile.TemporaryDirectory() as d:
            notes = Path(d) / "notes.txt"
            notes.write_bytes(("Free text.\r\n" + block.replace("\n", "\r\n") + "\r\n").encode("utf-8"))
            self.assertEqual(v.main(["mirror-check", str(ledger), "LV-0004", str(notes)]), 0)
            notes.write_bytes(block.replace("A20-L2", "A20-L9").encode("utf-8"))
            self.assertEqual(v.main(["mirror-check", str(ledger), "LV-0004", str(notes)]), 1)
            notes.write_bytes(block.replace("\n", "\n\n").encode("utf-8"))
            self.assertEqual(v.main(["mirror-check", str(ledger), "LV-0004", str(notes)]), 1)

    def test_seal_writes_once(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "payload.json", Path(d) / "record.json"
            payload = mf.build_field_verification()
            src.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            self.assertEqual(v.main(["seal", str(src), str(out)]), 0)
            self.assertEqual(out.read_bytes(), v.sealed_bytes(payload))
            with self.assertRaises(FileExistsError):
                v.main(["seal", str(src), str(out)])


if __name__ == "__main__":
    unittest.main(verbosity=1)

"""Self-tests for validate_a21_records.py on synthetic, outcome-free fixtures.

Run:  python -I -B a21_records_selftest.py        (or python -B; give the run an explicit timeout)
The file name does not match pytest's default patterns, so a repository-wide pytest run does not collect it.

Every rule has one invalid case in fixtures/make_fixtures.py (CASES). Each case is tested twice: rebuilt in
memory, and read from the committed files under fixtures/invalid/. The breach states of A21 draft 6 are in
BREACH_CASES and under fixtures/breach/, and are tested the same two ways. Ledgers that the adoption gate must
accept are in ADOPTABLE_CASES and under fixtures/adoptable/. The probes of the independent check are in
PROBE_CASES and under fixtures/probes/ (class Probes), those of the delta check (`check` 2; class Repair2
tests the rules of that second repair directly) and of the narrow confirmation (`check` 3; class Repair3)
among them. Temporary files go under the directory named by
A21_SELFTEST_TMP when it is set, otherwise under the system default.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "fixtures"))
import validate_a21_records as v  # noqa: E402
import make_fixtures as mf  # noqa: E402

VALID = HERE / "fixtures" / "valid"
INVALID = HERE / "fixtures" / "invalid"
BREACH = HERE / "fixtures" / "breach"
ADOPTABLE = HERE / "fixtures" / "adoptable"
PROBES = HERE / "fixtures" / "probes"
FIRST = HERE / "fixtures" / "first_versions"
SCHEMAS = v.SchemaSet()
TMP_BASE = os.environ.get("A21_SELFTEST_TMP") or None
CLI_TIMEOUT = 120
VALUE_LEAK = re.compile(r"SYNTHETIC FIXTURE|[0-9a-f]{40}")


def temp_dir():
    return tempfile.TemporaryDirectory(dir=TMP_BASE)


def write_files(directory, files):
    paths = []
    for rel, data in files.items():
        path = Path(directory) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        paths.append(path)
    return paths


def run_case(case, fixture=True):
    with temp_dir() as d:
        return v.check_documents(write_files(d, mf.materialise(case)), fixture=fixture, schemas=SCHEMAS,
                                 at_adoption=bool(case.get("at_adoption")))


def cli(*args):
    return subprocess.run([sys.executable, "-I", "-B", str(HERE / "validate_a21_records.py"), *args],
                          capture_output=True, text=True, timeout=CLI_TIMEOUT)


class Base(unittest.TestCase):
    def assertCase(self, case, report):
        pool = report.unchecked if case.get("unchecked") else report.errors
        joined = "\n".join(pool)
        for fragment in (case["expect"], case.get("expect_also")):
            if fragment:
                self.assertIn(fragment, joined, "%s: expected %r; got:\n%s\n%s"
                              % (case["name"], fragment, "\n".join(report.errors), "\n".join(report.unchecked)))
        if case.get("unchecked"):
            self.assertEqual(report.errors, [], case["name"])
        for line in report.errors + report.unchecked + report.breaches:
            self.assertIsNone(VALUE_LEAK.search(line), "a message echoes a document value: " + line)


class Vocabulary(Base):
    def test_a21_strings_are_in_a20s_committed_vocabulary(self):
        used = v.check_vocabulary(SCHEMAS.docs[v.A20_COMMON_ID], SCHEMAS.docs[v.A21_COMMON_ID])
        self.assertEqual(SCHEMAS.a20_common_sha256, v.A20_COMMON_SHA256)
        self.assertLessEqual(set(used["phase_states_used_by_a21"]), set(used["phase_state"]))
        self.assertEqual(len(v.CATEGORY_RULES), 27)

    def test_a_missing_a20_state_is_refused(self):
        for definition, value in (("phase_state", v.PS_CANCELLED), ("phase_state", v.PS_INVALID),
                                  ("not_assessed_reason", v.R_NOT_BEGUN), ("assessment_status", v.FAILED),
                                  ("annotation", "no tested cells in family")):
            common = copy.deepcopy(SCHEMAS.docs[v.A20_COMMON_ID])
            common["$defs"][definition]["enum"].remove(value)
            with self.assertRaises(ValueError, msg=value):
                v.check_vocabulary(common, SCHEMAS.docs[v.A21_COMMON_ID])

    def test_the_reviewers_role_is_a20s_correction_reviewer(self):
        # A21 item 20.2 (draft 4): where a record names the reviewer as an actor, the role is correction_reviewer.
        self.assertEqual(v.REVIEWER_ROLE, "correction_reviewer")
        common = copy.deepcopy(SCHEMAS.docs[v.A20_COMMON_ID])
        common["$defs"]["actor"]["properties"]["role"]["enum"].remove(v.REVIEWER_ROLE)
        with self.assertRaisesRegex(ValueError, "reviewer's role"):
            v.check_vocabulary(common, SCHEMAS.docs[v.A21_COMMON_ID])
        a21 = SCHEMAS.docs[v.A21_COMMON_ID]["$defs"]
        self.assertNotIn("party", a21)
        self.assertEqual(a21["reviewer"]["allOf"][1]["properties"]["role"], {"const": v.REVIEWER_ROLE})

    def test_item_13_2_mapping_gives_one_state_where_draft_4_settles_one(self):
        rules = v.CATEGORY_RULES
        self.assertEqual(rules[mf.PLAN_RANGE_OTHER], (v.INTEGRITY, (v.PS_INVALID,)))
        self.assertEqual(rules["projection refusal not cured in time"], (v.CEILING, (v.PS_EXEC,)))
        self.assertEqual(rules["dispatch stop reached with jobs or rechecks outstanding after the drain"],
                         (v.CEILING, (v.PS_CEILING,)))
        # A latched halt with an item 13.2 cause keeps that cause's state: the latch adds no permitted state.
        for category, (stop_class, allowed) in rules.items():
            if stop_class != v.INTEGRITY or v.PS_EXEC in allowed:
                continue
            report = v.Report()
            v.check_classification({"stop_class": stop_class, "category": category, "latched_halt": True,
                                    "phase_state": v.PS_EXEC}, report, "x")
            self.assertEqual(len(report.errors), 1, category)

    def test_fields_struck_for_draft_4_are_refused(self):
        built = mf.build_all()
        edits = {
            "eligibility_ledger.v0003.json": lambda p: p["a21"]["adoption"].update(adopted_utc=mf.t(10)),
            "correction_log.v0002.json": lambda p: p["entries"][0].update(relates_to=[]),
            "correction_log.v0003.json": lambda p: p["entries"][7].update(demotions=[]),
            "review_queue.v0002.json": lambda p: p["items"][0]["responsible_reviewer"].update(designation="reviewer"),
        }
        for name, edit in edits.items():
            payload = copy.deepcopy(built[name])
            edit(payload)
            errors = SCHEMAS.validate({"payload": payload, "sha256": v.digest(payload)},
                                      v.RECORD_FILES[payload["schema"]])
            self.assertTrue(any("key not allowed" in e for e in errors), name)

    def test_a_changed_a20_common_schema_is_refused_by_the_pin(self):
        with temp_dir() as d:
            path = Path(d) / "common.schema.json"
            path.write_bytes(v.locate_a20_common().read_bytes().replace(b"halt during execution", b"halted"))
            with self.assertRaisesRegex(ValueError, "differs from the pinned"):
                v.SchemaSet(a20_common=path)
            self.assertEqual(cli("vocabulary", "--a20-common", str(path)).returncode, 2)
            self.assertEqual(cli("vocabulary", "--a20-common", str(Path(d) / "absent.json")).returncode, 2)

    def test_a_renamed_a20_definition_is_refused_at_load(self):
        with temp_dir() as d:
            path = Path(d) / "common.schema.json"
            path.write_bytes(v.locate_a20_common().read_bytes().replace(b'"phase_state": {', b'"phase_states": {'))
            with self.assertRaisesRegex(ValueError, "unresolvable"):
                v.SchemaSet(a20_common=path, check_pin=False)

    def test_a21_schemas_restate_no_a20_status_string(self):
        defs = SCHEMAS.docs[v.A20_COMMON_ID]["$defs"]
        a20_strings = set(defs["assessment_status"]["enum"]) | set(defs["not_assessed_reason"]["enum"]) \
            | set(defs["phase_state"]["enum"]) | set(defs["annotation"]["enum"]) | set(defs["headline"]["enum"])

        def strings(node):
            if isinstance(node, str):
                yield node
            elif isinstance(node, dict):
                for key, value in node.items():
                    if key not in ("description", "title"):
                        yield from strings(value)
            elif isinstance(node, list):
                for value in node:
                    yield from strings(value)
        for name, (doc, _) in SCHEMAS.files.items():
            self.assertEqual(a20_strings & set(strings(doc)), set(), name)

    def test_schema_loader_refuses_unknown_keywords(self):
        with temp_dir() as d:
            for p in v.SCHEMA_DIR.glob("*.schema.json"):
                shutil.copy(p, d)
            path = Path(d) / "a21_common.schema.json"
            doc = json.loads(path.read_text(encoding="utf-8"))
            doc["$defs"]["date"]["patternProperties"] = {}
            path.write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unsupported schema keyword"):
                v.SchemaSet(directory=d)

    def test_canonical_is_the_repository_form(self):
        self.assertEqual(v.canonical({"b": 1, "a": [1.5, "σ"]}), b'{"a":[1.5,"\\u03c3"],"b":1}')
        with self.assertRaises(ValueError):
            v.canonical({"x": float("nan")})


class ValidSet(Base):
    def test_committed_fixtures_pass_complete(self):
        report = v.check_documents(sorted(VALID.glob("*.json")), fixture=True, schemas=SCHEMAS)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.unchecked, [])
        self.assertEqual(report.breaches, [])
        self.assertEqual(len(list(VALID.glob("*.json"))), 10)

    def test_committed_fixtures_equal_the_builder(self):
        files = mf.all_files()
        for rel, data in files.items():
            self.assertEqual((HERE / "fixtures" / rel).read_bytes(), data, rel)
        on_disk = {p.relative_to(HERE / "fixtures").as_posix() for d in (VALID, INVALID, BREACH, ADOPTABLE, PROBES)
                   for p in d.rglob("*") if p.is_file()}
        self.assertEqual(on_disk, set(files))

    def test_cli_pass_fail_and_complete(self):
        files = [str(p) for p in sorted(VALID.glob("*.json"))]
        done = cli("check", "--fixture", "--complete", *files)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("PASS: 10 file(s)", done.stdout)
        ledger = [f for f in files if "eligibility_ledger" in f]
        self.assertEqual(cli("check", "--fixture", *ledger).returncode, 0)
        done = cli("check", "--fixture", "--complete", *ledger)
        self.assertEqual(done.returncode, 1)
        self.assertIn("UNCHECKED", done.stdout)
        done = cli("check", *files)
        self.assertEqual(done.returncode, 1)
        self.assertIn("fixture flag does not match the mode", done.stderr)

    def test_fixture_documents_refused_outside_fixture_mode(self):
        report = run_case({}, fixture=False)
        self.assertIn("fixture flag does not match the mode", "\n".join(report.errors))

    def test_valid_variants_pass(self):
        for case in mf.VALID_VARIANTS:
            with self.subTest(case=case["name"]):
                report = run_case(case)
                self.assertEqual(report.errors, [])
                self.assertEqual(report.breaches, [])
                if not case.get("unchecked_ok"):
                    self.assertEqual(report.unchecked, [])


class AtAdoption(Base):
    """A21 items 4.6 and 21.2, and "At adoption": the versions named in the external adoption record."""

    def check(self, names, built=None):
        built = built or mf.build_all()
        with temp_dir() as d:
            files = {n: v.sealed_bytes(built[n]) for n in names}
            return v.check_documents(write_files(d, files), fixture=True, schemas=SCHEMAS, at_adoption=True)

    POPULATED = ("eligibility_ledger.v0001.json", "eligibility_ledger.v0002.json", "correction_log.v0001.json",
                 "review_queue.v0001.json")

    def test_a_populated_ledger_with_the_log_and_queue_passes(self):
        self.assertEqual(self.POPULATED, mf.AT_ADOPTION_FILES)
        report = self.check(self.POPULATED)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.unchecked, [])
        self.assertEqual(report.breaches, [])

    def test_the_gate_refuses_an_unresolved_family(self):
        # Draft 6, item 4.6: the version current at adoption holds no "unresolved" entry.
        def no_proposal(p):
            x10 = mf.fam(p, mf.X10)
            x10.update(determination="unresolved", exclusions=[], closure=None)
        for edit in (mf._unresolved_review, mf._pending_exclusion, no_proposal):
            report = self.check(self.POPULATED, mf.build_all({"ledger2": edit}))
            self.assertEqual(sum(v.GATE_UNRESOLVED in e for e in report.errors), 1, report.errors)
        # Without the flag the same files are a valid ledger that is not yet at adoption: no error, no breach.
        built = mf.build_all({"ledger2": mf._unresolved_review})
        with temp_dir() as d:
            files = {n: v.sealed_bytes(built[n]) for n in self.POPULATED}
            report = v.check_documents(write_files(d, files), fixture=True, schemas=SCHEMAS)
        self.assertEqual((report.errors, report.breaches), ([], []))

    def test_the_gate_refuses_an_exclusion_the_reviewer_has_not_approved(self):
        # Draft 6, "Before adoption": excluded by an exclusion the reviewer approved before the adoption commit.
        # A family that is not eligible and has no approved exclusion is refused, once, by family.
        for edit in (mf._unapproved_exclusion, mf._unresolved_review, mf._pending_exclusion):
            report = self.check(self.POPULATED, mf.build_all({"ledger2": edit}))
            self.assertEqual(sum(v.GATE_UNAPPROVED in e for e in report.errors), 1, report.errors)

        # Repair M1: a second proposal on a family that an approved exclusion already excludes does not block,
        # whether the reviewer left it unresolved or has not reviewed it.
        def unreviewed(p):
            mf._second_proposal(p)
            mf.fam(p, mf.X10)["exclusions"][1]["review"] = None
        for edit in (mf._second_proposal, unreviewed):
            report = self.check(self.POPULATED, mf.build_all({"ledger2": edit}))
            self.assertEqual(sum(v.GATE_UNAPPROVED in e for e in report.errors), 0, report.errors)
        report = self.check(self.POPULATED, mf.build_all({"ledger2": mf._second_proposal}))
        self.assertEqual((report.errors, report.unchecked, report.breaches), ([], [], []))
        # An approval dated after the version that records it is refused with or without the flag.
        late = mf.build_all({"ledger2": lambda p: mf.fam(p, mf.X10)["exclusions"][0]["review"].update(
            reviewed_utc=mf.t(6))})
        self.assertIn("a review is dated no later than the version", "\n".join(self.check(self.POPULATED, late).errors))

    def test_the_gate_is_by_family_and_passes_a_remedied_family(self):
        # Fix after update 6. "At adoption": each family is eligible, or excluded by an approved exclusion. A
        # proposal left on a family that is eligible, with every element passing, does not block adoption.
        report = self.check(self.POPULATED, mf.build_all({"ledger2": mf._stale_proposal}))
        self.assertEqual((report.errors, report.unchecked, report.breaches), ([], [], []))
        ledger = mf.build_all({"ledger2": mf._stale_proposal})["eligibility_ledger.v0002.json"]
        self.assertEqual(v.adoption_gate(ledger), [])

        # The same proposal with no review yet does not reach the gate either. The queue rule still wants it
        # pending with the reviewer, and that is the only error.
        def unreviewed(p):
            mf._stale_proposal(p)
            mf.fam(p, mf.CROWD)["exclusions"][0]["review"] = None
        report = self.check(self.POPULATED, mf.build_all({"ledger2": unreviewed}))
        self.assertEqual(sum(v.GATE_UNAPPROVED in e for e in report.errors), 0, report.errors)

        # The exemption needs both conditions. An "eligible" family with a refused element is not exempt, and
        # the same proposal on an excluded or an unresolved family still blocks.
        def not_all_pass(p):
            mf._stale_proposal(p)
            mf.el(p, mf.CROWD, "freeze").update(result="refusal")
        gate = v.adoption_gate(mf.build_all({"ledger2": not_all_pass})["eligibility_ledger.v0002.json"])
        self.assertEqual(gate, [("crowding", v.GATE_UNAPPROVED)])

        # Every element passes and the determination is not "eligible". The ledger rules refuse that record
        # by themselves, and the gate does not exempt it either.
        def not_eligible(p):
            mf._stale_proposal(p)
            mf.fam(p, mf.CROWD).update(determination="excluded")
        gate = v.adoption_gate(mf.build_all({"ledger2": not_eligible})["eligibility_ledger.v0002.json"])
        self.assertEqual(gate, [("crowding", v.GATE_UNAPPROVED)])
        gate = v.adoption_gate(mf.build_all({"ledger2": mf._unresolved_review})["eligibility_ledger.v0002.json"])
        self.assertEqual(gate, [("sigma_squared_x10", v.GATE_UNRESOLVED), ("sigma_squared_x10", v.GATE_UNAPPROVED)])

    def test_the_gate_asks_one_applicable_approved_exclusion_of_an_excluded_family(self):
        # Repair M1. "At adoption": each family is eligible, or excluded by an exclusion the reviewer approved.
        def ledger(edit):
            return mf.build_all({"ledger2": edit})["eligibility_ledger.v0002.json"]
        self.assertEqual(v.adoption_gate(ledger(mf._second_proposal)), [])
        self.assertEqual(v.adoption_gate(ledger(mf._superseded)), [])
        self.assertEqual(v.adoption_gate(ledger(mf._unapproved_exclusion)), [(mf.X10, v.GATE_UNAPPROVED)])

        # The approved exclusion must still apply. One whose element now passes excludes nothing, so a family
        # that is still called excluded on the strength of it is refused.
        def stale_approval(p):
            mf._superseded(p)
            mf.fam(p, mf.X10).update(determination="excluded")
        self.assertEqual(v.adoption_gate(ledger(stale_approval)), [(mf.X10, v.GATE_UNAPPROVED)])
        # A family with no determination is left to the rule on an unpopulated ledger.
        self.assertEqual(v.adoption_gate(mf.build_all()["eligibility_ledger.v0001.json"]), [])

    def test_adoptable_cases_are_listed_and_pass_with_the_flag(self):
        names = [c["name"] for c in mf.ADOPTABLE_CASES]
        self.assertEqual(len(names), len(set(names)))
        manifest = json.loads((ADOPTABLE / "MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual([m["case"] for m in manifest], names)
        self.assertEqual({m["expect_kind"] for m in manifest}, {"pass"})
        self.assertEqual({m["at_adoption"] for m in manifest}, {True})
        self.assertEqual({p.name for p in ADOPTABLE.iterdir() if p.is_dir()}, set(names))
        for case in mf.ADOPTABLE_CASES:
            with self.subTest(case=case["name"]):
                paths = sorted((ADOPTABLE / case["name"]).rglob("*.json"))
                self.assertTrue(paths)
                for report in (run_case(case),
                               v.check_documents(paths, fixture=True, schemas=SCHEMAS, at_adoption=True)):
                    self.assertEqual((report.errors, report.unchecked, report.breaches), ([], [], []))
                done = cli("check", "--fixture", "--complete", "--at-adoption", *[str(p) for p in paths])
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("PASS: 4 file(s)", done.stdout)

    def test_the_gate_reads_only_the_latest_ledger_version(self):
        # An earlier version may hold an unresolved question that was resolved before adoption.
        built = mf.build_all({"ledger1": lambda p: (p.update(created_utc=mf.t(4), families=mf.ledger_families(2)),
                                                    mf._unresolved_review(p))})
        report = self.check(self.POPULATED, built)
        self.assertEqual((report.errors, report.breaches), ([], []))

    def test_an_empty_initial_ledger_is_refused(self):
        report = self.check([n for n in self.POPULATED if n != "eligibility_ledger.v0002.json"])
        self.assertEqual(len(report.errors), 1)
        self.assertIn("never an empty initial record", report.errors[0])

    def test_a_partly_populated_ledger_is_refused(self):
        for edit in (lambda p: mf.fam(p, mf.CROWD).update(determination=None),
                     lambda p: mf.el(p, mf.X01, "freeze").update(mf.element(mf.X01, "freeze", None))):
            report = self.check(self.POPULATED, mf.build_all({"ledger2": edit}))
            self.assertIn("never an empty initial record", "\n".join(report.errors))

    def test_a_version_that_names_the_adoption_is_not_the_one_current_at_adoption(self):
        report = self.check(sorted(mf.build_all()))
        joined = "\n".join(report.errors)
        self.assertEqual(joined.count("cannot name the adoption commit or the external adoption record (item 4.6)"),
                         3)

    def test_a_missing_record_is_unchecked(self):
        report = self.check(("eligibility_ledger.v0001.json", "eligibility_ledger.v0002.json"))
        self.assertEqual(report.errors, [])
        self.assertEqual(sum("at adoption a sealed version of each" in u for u in report.unchecked), 2)

    def test_cli_flag(self):
        files = [str(VALID / n) for n in self.POPULATED]
        done = cli("check", "--fixture", "--complete", "--at-adoption", *files)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = cli("check", "--fixture", "--at-adoption", *[f for f in files if "v0002" not in f])
        self.assertEqual(done.returncode, 1)
        self.assertIn("never an empty initial record", done.stderr)
        # The unresolved family is a valid ledger that is not yet adoptable. The excluded family with no
        # approved exclusion is refused by the ledger rules with or without the flag, and by the gate with it.
        for name, without_flag in (("at_adoption_unresolved_family", 0), ("at_adoption_exclusion_not_approved", 1)):
            files = [str(p) for p in sorted((INVALID / name).glob("*.json"))]
            self.assertEqual(cli("check", "--fixture", "--complete", *files).returncode, without_flag, name)
            done = cli("check", "--fixture", "--complete", "--at-adoption", *files)
            self.assertEqual(done.returncode, 1, name)
            self.assertIn("FAIL:", done.stderr)
        done = cli("check", "--fixture", "--complete", "--at-adoption",
                   *[str(p) for p in sorted((INVALID / "at_adoption_exclusion_not_approved").glob("*.json"))])
        self.assertIn(v.GATE_UNAPPROVED, done.stderr)


class GateBreach(Base):
    """A21 draft 6, items 4.3 and 4.5: the path from unresolved to excluded after adoption stays valid, and
    the adoption that left the question open breached the gate. The validator says so and never passes it."""

    def assertBreach(self, case, report):
        self.assertEqual(report.errors, [], case["name"])
        self.assertEqual(report.unchecked, [], case["name"])
        joined = "\n".join(report.breaches)
        for fragment in (case["expect"], case.get("expect_also")):
            if fragment:
                self.assertIn(fragment, joined, case["name"])
        for line in report.breaches:
            self.assertIsNone(VALUE_LEAK.search(line), "a message echoes a document value: " + line)

    def test_case_names_are_unique_and_listed(self):
        names = [c["name"] for c in mf.BREACH_CASES]
        self.assertEqual(len(names), len(set(names)))
        manifest = json.loads((BREACH / "MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual([m["case"] for m in manifest], names)
        self.assertEqual({m["expect_kind"] for m in manifest}, {"breach"})
        self.assertEqual({p.name for p in BREACH.iterdir() if p.is_dir()}, set(names))

    def test_every_breach_case_in_memory(self):
        for case in mf.BREACH_CASES:
            with self.subTest(case=case["name"]):
                self.assertBreach(case, run_case(case))

    def test_every_breach_case_from_committed_files(self):
        for case in mf.BREACH_CASES:
            with self.subTest(case=case["name"]):
                paths = sorted((BREACH / case["name"]).rglob("*.json"))
                self.assertTrue(paths)
                self.assertBreach(case, v.check_documents(paths, fixture=True, schemas=SCHEMAS))

    def test_breach_lines_per_case(self):
        counts = {c["name"]: len(run_case(c).breaches) for c in mf.BREACH_CASES}
        # Gate lines for the version current at adoption, one line per later version that still holds the
        # family as unresolved, and one line where the question is resolved.
        self.assertEqual(counts, {"adopted_over_an_unresolved_family": 2 + 2,
                                  "unresolved_review_later_approved": 2 + 1 + 1,
                                  "unreviewed_exclusion_later_approved": 2 + 1 + 1})

    def test_the_cli_exit_status_is_3_and_never_0(self):
        for case in mf.BREACH_CASES:
            files = [str(p) for p in sorted((BREACH / case["name"]).rglob("*.json"))]
            done = cli("check", "--fixture", "--complete", *files)
            self.assertEqual(done.returncode, 3, case["name"])
            self.assertIn("BREACH: ", done.stderr)
            self.assertIn("BREACH STATE:", done.stderr)
            self.assertNotIn("PASS", done.stdout)

    def test_an_error_outranks_a_breach(self):
        case = dict(mf.BREACH_CASES[0], edits=mf.merge(mf.BREACH_CASES[0]["edits"], mf.on(
            "ledger4", lambda p: mf.fam(p, mf.X10).update(closure=mf.closure("a", 19)))))
        report = run_case(case)
        self.assertIn("an unresolved eligibility question is not closure", "\n".join(report.errors))
        self.assertTrue(report.breaches)
        with temp_dir() as d:
            done = cli("check", "--fixture", *[str(p) for p in write_files(d, mf.materialise(case))])
        self.assertEqual(done.returncode, 1)

    def test_the_path_is_open_only_to_a_question_unresolved_at_adoption(self):
        # A family that was eligible at adoption cannot become unresolved and then be excluded.
        def unresolve(p):
            mf.el(p, mf.X01, "freeze").update(result="refusal")
            mf.fam(p, mf.X01).update(determination="unresolved", a20_reason="no assessment commissioned",
                                     predicate_elements=["freeze"], discretionary_decisions=[])
        report = run_case(dict(edits=mf.on("ledger3 ledger4", unresolve)))
        joined = "\n".join(report.errors)
        self.assertIn("carries the determinations of the version current at adoption forward unchanged", joined)
        self.assertIn("element records are fixed at adoption", joined)

    def test_a_backdated_approval_is_refused_only_against_the_version_current_at_adoption(self):
        case = next(c for c in mf.CASES if c["name"] == "later_approval_backdated")
        self.assertIn("never backdated", "\n".join(run_case(case).errors))
        # With the version current at adoption not supplied, the date has no floor and the gap is UNCHECKED.
        report = run_case(dict(case, only=("eligibility_ledger.v0003.json", "eligibility_ledger.v0004.json")))
        self.assertNotIn("never backdated", "\n".join(report.errors))
        self.assertIn("earlier versions not supplied", "\n".join(report.unchecked))


class Probes(Base):
    """The probes of the independent check (../schemas_check/out/scratch), of the delta check
    (../schemas_check2/out/scratch, `check` 2) and of the narrow confirmation (../schemas_check3/out/scratch,
    `check` 3), rebuilt as fixtures. Each case states what the repaired
    validator must give. A case marked with a finding failed this test before the repair that answered it."""

    def assertProbe(self, case, report):
        name = case["name"]
        joined = "\n".join(report.errors + report.breaches)
        self.assertEqual(report.unchecked, [], name)
        self.assertEqual(len(report.errors), case.get("errors", 0), "%s:\n%s" % (name, "\n".join(report.errors)))
        self.assertEqual(len(report.breaches), case.get("breaches", 0), name)
        for fragment in (case.get("expect"), case.get("expect_also")):
            if fragment:
                self.assertIn(fragment, joined, name)
        for fragment in case.get("absent", ()):
            self.assertNotIn(fragment, joined, name)
        self.assertEqual(case["kind"], "error" if report.errors else "breach" if report.breaches else "pass", name)
        if "canary" not in name:        # the canary's own text is not a fixture marker; messages echo no value
            for line in report.errors + report.breaches:
                self.assertIsNone(VALUE_LEAK.search(line), "a message echoes a document value: " + line)

    def test_case_names_are_unique_and_listed(self):
        names = [c["name"] for c in mf.PROBE_CASES]
        self.assertEqual(len(names), len(set(names)))
        first = [c for c in mf.PROBE_CASES if c.get("check", 1) == 1]
        second = [c for c in mf.PROBE_CASES if c.get("check") == 2]
        third = [c for c in mf.PROBE_CASES if c.get("check") == 3]
        self.assertEqual((len(first), len(second), len(third), len(names)), (26, 7, 6, 39))
        manifest = json.loads((PROBES / "MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual([m["case"] for m in manifest], names)
        self.assertEqual({p.name for p in PROBES.iterdir() if p.is_dir()}, set(names))
        # The check made 35 validator runs: every probe in fixture mode, and nine of them outside it as well.
        self.assertEqual(len(first) + sum(bool(c.get("both")) for c in first), 35)
        self.assertEqual(sorted({c["finding"] for c in first} - {"control"}),
                         ["M1", "M2", "M3", "M4", "M5", "M6", "M7"])
        # The delta check: six probes, and the valid form of the one it supplied as a representation test.
        self.assertEqual(sorted(c["name"] for c in second), sorted([
            "remedy_after_closed_exclusion", "closed_campaign_control", "new_review_after_closed_campaign",
            "new_review_after_closed_campaign_indirect", "new_review_after_closed_campaign_completed",
            "excluded_prepared_no_false_reason", "excluded_prepared_status_bound"]))
        self.assertEqual(sorted({c["finding"] for c in second} - {"control"}), ["F1", "F2", "F3"])
        for case in second:      # each probe behind a finding is one the repaired validator passes
            self.assertEqual(case["kind"] == "pass", case["name"] != "excluded_prepared_no_false_reason")
        # The narrow confirmation: two counterexamples behind its one finding, and four of its controls. It ran
        # every probe in both modes.
        self.assertEqual(sorted(c["name"] for c in third if c["finding"] == "P1"),
                         ["cancellation_resets_bound_preparation", "status_reset_after_eligibility"])
        self.assertEqual(sorted(c["name"] for c in third if c["finding"] == "control"), sorted([
            "status_preserved_after_eligibility_control", "prepared_then_eligible_control",
            "direct_status_reset_control", "cancellation_preserves_bound_preparation_control"]))
        for case in third:       # each counterexample is one the repaired validator refuses
            self.assertTrue(case.get("both"))
            if case["finding"] == "P1":
                self.assertEqual(case["kind"], "error")

    def test_every_probe_in_memory(self):
        for case in mf.PROBE_CASES:
            with self.subTest(case=case["name"]):
                self.assertProbe(case, run_case(case))

    def test_every_probe_outside_fixture_mode(self):
        # The same payloads with the fixture flag off, resealed and relinked, as the check ran them.
        for case in mf.PROBE_CASES:
            if not case.get("both"):
                continue
            with self.subTest(case=case["name"]):
                with temp_dir() as d:
                    report = v.check_documents(write_files(d, mf.materialise(case, fixture=False)), fixture=False,
                                               schemas=SCHEMAS, at_adoption=bool(case.get("at_adoption")))
                self.assertProbe(case, report)

    def test_every_probe_from_committed_files_through_the_cli(self):
        status = {"pass": 0, "error": 1, "breach": 3}
        for case in mf.PROBE_CASES:
            with self.subTest(case=case["name"]):
                paths = sorted((PROBES / case["name"]).rglob("*.json"))
                self.assertTrue(paths)
                self.assertProbe(case, v.check_documents(paths, fixture=True, schemas=SCHEMAS,
                                                         at_adoption=bool(case.get("at_adoption"))))
                flags = ["--fixture", "--complete"] + (["--at-adoption"] if case.get("at_adoption") else [])
                done = cli("check", *flags, *[str(p) for p in paths])
                self.assertEqual(done.returncode, status[case["kind"]], done.stderr)
                self.assertEqual("PASS: %d file(s)" % len(paths) in done.stdout, case["kind"] == "pass")


class RepairedRules(Base):
    """Direct tests of the rules added by the repair after the independent check (M2, M3, M4, M7)."""

    def ratchet(self, *events):
        report = v.Report()
        v.check_ratchet([(v.parse_utc(mf.t(day)), begun, "record %d" % n) for n, (day, begun) in enumerate(events)],
                        report)
        return [e.split(":")[0] for e in report.errors]

    def test_the_ratchet_reads_event_time_and_not_the_order_of_entry(self):
        self.assertEqual(self.ratchet((15, False), (16, True), (17, True)), [])
        self.assertEqual(self.ratchet((16, True), (15, False)), [])            # the earlier act, entered later
        self.assertEqual(self.ratchet((15, True), (16, False)), ["record 1"])
        self.assertEqual(self.ratchet((16, False), (15, True)), ["record 0"])  # the later act, entered first
        self.assertEqual(self.ratchet((15, True), (16, False), (17, True), (18, False)), ["record 1", "record 3"])
        # Two records of one moment cannot disagree.
        self.assertEqual(self.ratchet((15, False), (15, True)), ["record 0"])
        self.assertEqual(self.ratchet(), [])

    def test_a_resumable_stop_does_not_establish_preparation(self):
        # Only a terminal failure does (item 4.5). The valid set's restoration leaves crowding free to be
        # recorded later as not yet in preparation.
        report = run_case(dict(edits=mf._later_decision(mf.CROWD, 21)))
        self.assertEqual((report.errors, report.unchecked, report.breaches), ([], [], []))

    def test_the_family_of_a_queued_review_is_resolved_through_the_log(self):
        entries = {"CL-1": {"kind": v.K_CLASS, "family": mf.CROWD},
                   "CL-2": {"kind": v.K_REVIEW, "of_entry_id": "CL-1"},
                   "CL-3": {"kind": v.K_CORRECTION}}

        def item(family, entry):
            return {"subject": {"family": family, "correction_log_entry_id": entry}}
        self.assertEqual(v.review_family(item(mf.X01, "CL-1"), entries), mf.X01)
        self.assertEqual(v.review_family(item(None, "CL-1"), entries), mf.CROWD)
        self.assertEqual(v.review_family(item(None, "CL-2"), entries), mf.CROWD)     # a review of an entry
        self.assertIsNone(v.review_family(item(None, "CL-3"), entries))
        self.assertIsNone(v.review_family(item(None, None), entries))
        self.assertIsNone(v.review_family(item(None, "CL-9"), entries))

    def test_without_the_log_a_review_named_by_its_entry_is_unchecked(self):
        # The family cannot be resolved, so nothing is concluded and --complete fails on the gap.
        case = next(c for c in mf.CASES if c["name"] == "cross_closure_over_pending_review_named_by_its_entry")
        names = mf.LEDGER_FILES + tuple("review_queue.v%04d.json" % n for n in (1, 2, 3))
        report = run_case(dict(case, only=names))
        self.assertNotIn("a pending review is not closure", "\n".join(report.errors))
        self.assertIn("correction log not supplied; the entry reference is not resolved", "\n".join(report.unchecked))

    def test_the_floor_is_the_latest_seal_among_the_versions_current_at_adoption(self):
        # The ledger's version current at adoption is sealed on day 5 and the log's on day 1. A cancellation
        # dated day 4 is after the log's seal and before the ledger's. Both records refuse it when both chains
        # are supplied. The log alone cannot see the ledger's seal.
        case = dict(edits=mf._later_decision(mf.X01, 4))
        errors = [e for e in run_case(case).errors if mf.FLOOR in e]
        self.assertEqual(sorted(e.split(" ")[0] for e in errors),
                         ["correction_log.v0003.json", "eligibility_ledger.v0004.json"])
        report = run_case(dict(case, only=mf.LOG_FILES))
        self.assertNotIn(mf.FLOOR, "\n".join(report.errors))
        self.assertTrue(report.unchecked)

    def test_the_floor_needs_the_version_current_at_adoption(self):
        # Without it the date has no floor, and the validator already lists the gap as UNCHECKED.
        case = next(c for c in mf.CASES if c["name"] == "late_version_defect_dated_before_adoption_version")
        self.assertIn(mf.FLOOR, "\n".join(run_case(case).errors))
        report = run_case(dict(case, only=("eligibility_ledger.v0003.json", "eligibility_ledger.v0004.json")))
        self.assertNotIn(mf.FLOOR, "\n".join(report.errors))
        self.assertIn("earlier versions not supplied", "\n".join(report.unchecked))

    def test_an_obsolete_closure_is_not_carried_into_coverage(self):
        # Disposition (a) does not fit a covered family. A family closed under (a) and then remedied before
        # adoption records no closure (repair round 2, class Repair2); keeping the old one is refused.
        def keep_closure(p):
            closure = mf.fam(p, mf.X10)["closure"]
            mf._superseded(p)
            mf.fam(p, mf.X10)["closure"] = closure
        report = run_case(dict(edits=mf.on(mf.ALL_LEDGERS_FROM_2, keep_closure)))
        self.assertTrue(report.errors)
        for line in report.errors:
            self.assertIn("a covered family closes only under disposition (b) or (c)", line)


class Repair2(Base):
    """Direct tests of the second repair, after the delta check: a closure under (a) superseded by a remedy
    before adoption, reviews opened after a closure, and the A20 entry of a prepared family that is not
    covered."""

    def check(self, built, fixture=True, at_adoption=False):
        with temp_dir() as d:
            return v.check_documents(write_files(d, mf.seal_chain(built, fixture)), fixture=fixture,
                                     schemas=SCHEMAS, at_adoption=at_adoption)

    # ---- finding 1
    def test_a_closure_is_superseded_only_before_adoption_and_only_by_a_remedy(self):
        old = mf.fam(mf.build_all()["eligibility_ledger.v0002.json"], mf.X10)
        self.assertEqual(old["closure"]["disposition"], "a")
        remedied = copy.deepcopy(old)
        mf._remedy(remedied)
        self.assertTrue(v.closure_superseded(old, remedied, False))
        self.assertFalse(v.closure_superseded(old, remedied, True))                         # after adoption
        self.assertFalse(v.closure_superseded(old, dict(remedied, closure=old["closure"]), False))
        self.assertFalse(v.closure_superseded(old, dict(old, closure=None), False))         # exclusion stands
        never_excluded = dict(remedied, closure=old["closure"])
        self.assertFalse(v.closure_superseded(never_excluded, remedied, False))             # nothing stood

    def test_the_superseded_closure_and_the_approval_stay_in_history(self):
        built = mf._p_closed_remedied()()
        before, after = (mf.fam(built["eligibility_ledger.v%04d.json" % n], mf.X10) for n in (2, 3))
        self.assertEqual(before["closure"], mf.closure("a", 4))
        self.assertIsNone(after["closure"])
        self.assertEqual(after["determination"], "eligible")
        self.assertEqual(after["exclusions"], before["exclusions"])
        self.assertEqual(after["exclusions"][0]["review"]["outcome"], "approved")
        report = self.check(built, at_adoption=True)
        self.assertEqual((report.errors, report.unchecked, report.breaches), ([], [], []))
        # The earlier sealed version is bound by the chain, and the exclusion cannot be dropped with the closure.
        after["exclusions"] = []
        self.assertIn("a proposed exclusion stays in the ledger", "\n".join(self.check(built).errors))

    def test_a_remedied_family_is_covered_from_the_adoption_on_and_then_fixed(self):
        built = mf._p_closed_remedied(adopt=True)()
        self.assertEqual(self.check(built).errors, [])
        # After adoption the family closes as a covered family does, and never again under (a).
        later = mf.append_version(built, "eligibility_ledger", 20)
        mf.fam(later, mf.X10)["closure"] = mf.closure("a", 19)
        self.assertIn("a covered family closes only under disposition (b) or (c)",
                      "\n".join(self.check(built).errors))

    def test_after_adoption_a_closure_under_a_stays_fixed(self):
        report = run_case(dict(edits=mf.on("ledger4", lambda p: mf.fam(p, mf.X10).update(closure=None))))
        self.assertEqual(len(report.errors), 1)
        self.assertIn(mf.CLOSURE_KEPT, report.errors[0])

    # ---- finding 2
    def test_a_review_opened_after_the_closure_stays_in_the_queue_with_its_family(self):
        built = mf._p_closed_campaign(1)()
        report = self.check(built)
        self.assertEqual((report.errors, report.unchecked, report.breaches), ([], [], []))
        item = built["review_queue.v0003.json"]["items"][0]
        self.assertEqual((item["pending_state"], item["subject"]["family"]), ("pending", mf.CROWD))
        ledger = built["eligibility_ledger.v0003.json"]
        self.assertEqual(mf.fam(ledger, mf.CROWD)["closure"], mf.closure("b", 19))
        self.assertEqual(ledger["campaign_close"], {"closed_utc": mf.t(19)})
        # It cannot be dropped, and its family cannot be hidden afterward.
        gone = copy.deepcopy(built)
        mf.append_version(gone, "review_queue", 23)["items"] = []
        self.assertIn("a queued review is never dropped", "\n".join(self.check(gone).errors))
        hidden = copy.deepcopy(built)
        mf.append_version(hidden, "review_queue", 23)["items"][0]["subject"]["family"] = None
        self.assertIn("a queued review keeps its opening date and subject", "\n".join(self.check(hidden).errors))

    def test_the_split_is_at_the_time_of_the_closure(self):
        # Crowding closes on day 19. A review opened that day or before is one the closure requires.
        for opened, closed, expect in ((18, None, "a pending review is not closure"),
                                       (19, None, "a pending review is not closure"),
                                       (19, 20, "closes no later than that closure"),
                                       (19, 19, None), (20, None, None), (20, 21, None)):
            with self.subTest(opened=opened, closed=closed):
                report = run_case(dict(edits=mf.merge(mf.CLOSED_C, mf._later_review(
                    "queue2 queue3", mf.CROWD, opened, closed_day=closed))))
                if expect is None:
                    self.assertEqual(report.errors, [])
                else:
                    self.assertEqual(len(report.errors), 1)
                    self.assertIn(expect, report.errors[0])

    def test_a_later_review_of_another_family_is_not_confused_with_this_one(self):
        # A pending review of sigma_squared_x0.1 opened before crowding closed does not touch crowding's closure.
        report = run_case(dict(edits=mf.merge(mf.CLOSED_C, mf._later_review("queue2 queue3", mf.X01, 18))))
        self.assertEqual(report.errors, [])

    # ---- finding 3
    def test_the_bound_status_is_read_from_the_exact_label(self):
        self.assertEqual(set(v.A20_PHASE_STATES),
                         set(SCHEMAS.docs[v.A20_COMMON_ID]["$defs"]["phase_state"]["enum"]))
        records = [{"label": v.status_label(mf.X10, state)} for state in v.A20_PHASE_STATES]
        self.assertEqual(v.status_bindings({"external_records": records}), ({mf.X10: list(v.A20_PHASE_STATES)}, 0))
        for label in ("A20 status of crowding: incomplete or failed; phase state: preparing",
                      "A20 status of crowding: not assessed; phase state: in progress",
                      "A20 status of sigma_squared_x5: incomplete or failed; phase state: in progress",
                      "A20 status of crowding: incomplete or failed; phase state: in progress ",
                      "A20 status of crowding"):
            self.assertEqual(v.status_bindings({"external_records": [{"label": label}]}), ({}, 1), label)
        other = {"label": "external adoption record"}
        self.assertEqual(v.status_bindings({"external_records": [other]}), ({}, 0))

    def test_a_phase_state_a20_adds_or_drops_is_refused_at_load(self):
        for change in (lambda states: states.append("a new state"), lambda states: states.remove("in progress")):
            common = copy.deepcopy(SCHEMAS.docs[v.A20_COMMON_ID])
            change(common["$defs"]["phase_state"]["enum"])
            with self.assertRaisesRegex(ValueError, "phase-state list differs"):
                v.check_vocabulary(common, SCHEMAS.docs[v.A21_COMMON_ID])

    def test_an_unprepared_family_still_gives_its_reason_and_a_prepared_one_gives_none(self):
        def errors(edit):
            return "\n".join(run_case(dict(edits=mf.on(mf.ALL_LEDGERS_FROM_2, edit))).errors)
        self.assertEqual(errors(mf._prepared), "")
        self.assertIn(mf.PREPARED, errors(lambda p: mf.fam(p, mf.X10).update(a20_reason=None)))
        self.assertIn(mf.PREPARED, errors(lambda p: p["external_records"].append(mf.status_record(mf.X10))))
        # The binding of another family does not serve.
        self.assertIn(mf.PREPARED, errors(lambda p: (mf.fam(p, mf.X10).update(a20_reason=None),
                                                     p["external_records"].append(mf.status_record(mf.X01)))))

    def test_the_bound_status_is_a_ratchet(self):
        # Reason to bound status is allowed at any version. Bound status back to a reason is refused, before
        # adoption and after it. A family remedied into coverage drops the binding with its exclusion.
        back = "is not returned to a not-assessed reason"
        self.assertIn(back, "\n".join(run_case(dict(edits=mf.on("ledger2", mf._prepared))).errors))
        self.assertIn(back, "\n".join(run_case(dict(edits=mf.on("ledger2 ledger3", mf._prepared))).errors))
        self.assertEqual(run_case(dict(edits=mf.on("ledger4", mf._prepared))).errors, [])
        self.assertEqual(run_case(dict(build=mf._p_closed_remedied(), pre=mf._prepared)).errors, [])

    def test_the_builder_writes_a_prepared_excluded_family_and_refuses_one_with_nothing_bound(self):
        families = populated_families()
        families[1]["elements"][3].update(result="refusal")
        families[1].update(determination="excluded", a20_reason=None, predicate_elements=["freeze"], exclusions=[{
            "exclusion_id": "EX-0001", "failed_element": "freeze", "evidence_sha256": "3" * 64,
            "dated_utc": "2098-12-31T00:00:00Z", "cause": "self-test cause", "earlier_discretionary_decision": None,
            "remedies_available": [], "review": dict(REVIEW)}])
        record = {"label": v.status_label(v.FAMILIES[1], v.PS_AWAITING), "location": "self-test location",
                  "sha256": "4" * 64}
        inputs = dict(FirstVersions.INPUTS, eligibility_ledger_families=families)
        with temp_dir() as d:
            path, out = Path(d) / "inputs.json", Path(d) / "out"
            path.write_text(json.dumps(inputs), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "nothing was written.*one and not both"):
                mf.write_first_versions(path, out)
            self.assertEqual([p.name for p in Path(d).iterdir()], ["inputs.json"])
            path.write_text(json.dumps(dict(inputs, eligibility_ledger_external_records=[record])),
                            encoding="utf-8")
            lines, report, unexpected = mf.write_first_versions(path, out)
            self.assertEqual((report.errors, report.unchecked, report.breaches, unexpected), ([], [], [], []))
            ledger = v.loads_strict((out / "eligibility_ledger.v0001.json").read_text(encoding="utf-8"))
            self.assertEqual(ledger["payload"]["external_records"], [record])


class Repair3(Base):
    """Direct tests of the third repair, after the narrow confirmation: the evidence that a family's preparation
    began is kept across every version of the ledger and of the log, and every later record is reconciled
    against it by event time."""

    LEDGERS = tuple("eligibility_ledger.v%04d.json" % n for n in (1, 2, 3, 4))
    LOGS = ("correction_log.v0001.json", "correction_log.v0002.json")
    DECISION = "eligibility_ledger.v0004.json sigma_squared_x10 DD-0001"
    ENTRY = "correction_log.v0002.json CL-0001"

    def check(self, built, at_adoption=False, only=None):
        files = {n: d for n, d in mf.seal_chain(built).items() if only is None or n in only}
        with temp_dir() as d:
            return v.check_documents(write_files(d, files), fixture=True, schemas=SCHEMAS, at_adoption=at_adoption)

    def prep(self, built, only=None):
        """The whole-chain rule alone, on the sealed documents of `built`: (where, is the reason rule)."""
        docs = [v.Document(name, data, v.loads_strict(data.decode("utf-8")))
                for name, data in sorted(mf.seal_chain(built).items()) if only is None or name in only]
        report = v.Report()
        v.check_preparation(docs, report)
        for line in report.errors:
            self.assertTrue(mf.RATCHET in line or mf.STATUS_RESET in line, line)
        return sorted((line.split(":")[0], mf.STATUS_RESET in line) for line in report.errors)

    def test_both_counterexamples_are_refused_and_their_controls_pass(self):
        reset = self.check(mf._p_status_reset()(), at_adoption=True)
        self.assertEqual(len(reset.errors), 1)
        self.assertTrue(reset.errors[0].startswith("eligibility_ledger.v0004.json sigma_squared_x10: "))
        self.assertIn(mf.STATUS_RESET, reset.errors[0])
        cancelled = self.check(mf._p_cancelled_after_binding(False)())
        self.assertEqual(sorted(e.split(":")[0] for e in cancelled.errors), [self.ENTRY, self.DECISION])
        for line in cancelled.errors:
            self.assertIn(mf.RATCHET, line)
        for control, at_adoption in ((mf._p_status_reset(rebind=True), True), (mf._p_prepared_remedied, True),
                                     (mf._p_cancelled_after_binding(True), False),
                                     (mf._p_cancelled_after_binding(False, bind=False), False)):
            report = self.check(control(), at_adoption=at_adoption)
            self.assertEqual((report.errors, report.unchecked, report.breaches), ([], [], []))

    def test_the_evidence_outlives_any_number_of_versions(self):
        # The binding of version 2 is evidence however many versions lie between it and the reset.
        for quiet in (0, 1, 3):
            with self.subTest(quiet=quiet):
                last = "eligibility_ledger.v%04d.json sigma_squared_x10" % (4 + quiet)
                self.assertEqual(self.prep(mf._p_status_reset(quiet_versions=quiet)()), [(last, True)])
        # Every later version that keeps the reason is refused, not only the first.
        built = mf._p_status_reset()()
        mf.append_version(built, "eligibility_ledger", 10)
        self.assertEqual([w for w, _ in self.prep(built)], ["eligibility_ledger.v0004.json sigma_squared_x10",
                                                           "eligibility_ledger.v0005.json sigma_squared_x10"])
        # The versions before the binding gave a reason and keep it: only later versions are read against it.
        self.assertEqual(self.prep(mf.build_all(mf.on("ledger4", mf._prepared))), [])

    def test_a_reason_sealed_before_the_binding_keeps_its_own_truth_at_the_same_time(self):
        # Version 2 gives a reason on day 5. Version 3, sealed at the same time, binds the status. The reason is
        # the earlier statement by version order, so it stands. The other way round is refused.
        built = mf._at_adoption(mf.build_all())
        mf._prepared(mf.append_version(built, "eligibility_ledger", 5))
        report = self.check(built, at_adoption=True)
        self.assertEqual((report.errors, report.unchecked, report.breaches), ([], [], []))
        built = mf._at_adoption(mf.build_all())
        mf._prepared(mf._ledger(built, 2))
        later = mf.append_version(built, "eligibility_ledger", 5)
        later["external_records"] = []
        mf.fam(later, mf.X10)["a20_reason"] = v.R_NOT_BEGUN
        self.assertEqual(self.prep(built), [("eligibility_ledger.v0003.json sigma_squared_x10", True)])
        # A later version that binds the status again does not excuse the version that reset it: the first
        # binding is the evidence.
        mf._prepared(mf.append_version(built, "eligibility_ledger", 6))
        self.assertEqual(self.prep(built), [("eligibility_ledger.v0003.json sigma_squared_x10", True)])

    def test_a_dated_record_is_read_by_its_event_time_against_the_binding(self):
        # The status is first bound in the version sealed on day 5. A cancellation that says preparation had not
        # begun keeps its truth when its act is dated before that, and is refused from that time on.
        for day, refused in ((4, False), (5, True), (6, True), (11, True)):
            with self.subTest(day=day):
                built = mf._p_cancelled_after_binding(False)()
                mf.fam(mf._ledger(built, 4), mf.X10)["discretionary_decisions"][0]["decided_utc"] = mf.t(day)
                built["correction_log.v0002.json"]["entries"][0]["decided_utc"] = mf.t(day)
                expected = [(self.ENTRY, False), (self.DECISION, False)] if refused else []
                self.assertEqual(self.prep(built), expected)

    def test_the_ledger_and_the_log_are_reconciled_together(self):
        built = mf._p_cancelled_after_binding(False)()
        self.assertEqual(self.prep(built, only=self.LOGS), [])          # the log alone holds no evidence
        self.assertEqual(self.prep(built, only=self.LEDGERS), [(self.DECISION, False)])
        self.assertEqual(self.prep(built), [(self.ENTRY, False), (self.DECISION, False)])
        # Evidence in the log is evidence against the ledger: the log says the cancelled family's preparation
        # had begun, and the ledger's record of the same act says it had not.
        built = mf._p_cancelled_after_binding(True, bind=False)()
        mf.fam(mf._ledger(built, 4), mf.X10)["discretionary_decisions"][0].update(
            preparation_had_begun=False, resulting_side_status=v.expected_side_status(False, True))
        self.assertEqual(self.prep(built), [(self.DECISION, False)])
        self.assertEqual(self.prep(built, only=self.LEDGERS), [])
        # A dated record of the log against a not-assessed reason in a ledger version sealed at or after it.
        # The versions sealed before the act gave a reason and keep it.
        for day, refused in ((11, True), (13, True)):
            with self.subTest(day=day):
                built = mf._p_cancelled_after_binding(True, bind=False)()
                for name in self.LEDGERS[2:]:
                    built[name]["created_utc"] = mf.t(10)
                later = mf.append_version(built, "eligibility_ledger", day)
                mf.fam(later, mf.X10)["a20_reason"] = v.R_NOT_BEGUN
                self.assertEqual(mf.fam(mf._ledger(built, 2), mf.X10)["a20_reason"], "no assessment commissioned")
                self.assertEqual(self.prep(built), [("eligibility_ledger.v0005.json sigma_squared_x10", True)])
                self.assertEqual(self.prep(built, only=self.LEDGERS + ("eligibility_ledger.v0005.json",)),
                                 [("eligibility_ledger.v0005.json sigma_squared_x10", True)])
                self.assertEqual(self.prep(built, only=self.LOGS + ("eligibility_ledger.v0005.json",)),
                                 [("eligibility_ledger.v0005.json sigma_squared_x10", True)])

        # The earliest dated evidence counts, in whichever record it lies: here the ledger dates the act a day
        # before the log does, and a version sealed between the two is refused.
        built = mf._p_cancelled_after_binding(True, bind=False)()
        for name in self.LEDGERS[2:]:
            built[name]["created_utc"] = mf.t(10)
        built["correction_log.v0002.json"]["entries"][0]["decided_utc"] = mf.t(12)
        mf.fam(mf.append_version(built, "eligibility_ledger", 11), mf.X10)["a20_reason"] = v.R_NOT_BEGUN
        self.assertEqual(self.prep(built), [("eligibility_ledger.v0005.json sigma_squared_x10", True)])
        # A record that says preparation had not begun is no evidence of it.
        built = mf._p_cancelled_after_binding(False, bind=False)()
        mf.fam(mf.append_version(built, "eligibility_ledger", 13), mf.X10)["a20_reason"] = v.R_NOT_BEGUN
        self.assertEqual(self.prep(built), [])

    def test_evidence_is_read_from_whatever_versions_are_supplied(self):
        built = mf._p_status_reset()()
        others = ("correction_log.v0001.json", "review_queue.v0001.json")
        # Without the remedied version between them the chain has a gap, and the binding is evidence still.
        report = self.check(built, only=("eligibility_ledger.v0001.json", "eligibility_ledger.v0002.json",
                                         "eligibility_ledger.v0004.json") + others)
        self.assertIn(mf.STATUS_RESET, "\n".join(report.errors))
        self.assertIn("version gap", "\n".join(report.unchecked))
        # Without the version that bound the status nothing shows the preparation, and the gap is UNCHECKED.
        report = self.check(built, only=("eligibility_ledger.v0003.json", "eligibility_ledger.v0004.json") + others)
        self.assertNotIn(mf.STATUS_RESET, "\n".join(report.errors))
        self.assertIn("earlier versions not supplied", "\n".join(report.unchecked))

    def test_the_evidence_of_one_family_does_not_bind_another(self):
        # sigma_squared_x10's status was bound. The cancellation of sigma_squared_x0.1 may say that its own
        # preparation had not begun.
        built = mf._p_cancelled_after_binding(False)()
        ledger = mf._ledger(built, 4)
        mf.fam(ledger, mf.X01)["discretionary_decisions"] = mf.fam(ledger, mf.X10)["discretionary_decisions"]
        mf.fam(ledger, mf.X10)["discretionary_decisions"] = []
        built["correction_log.v0002.json"]["entries"][0]["family"] = mf.X01
        report = self.check(built)
        self.assertEqual((report.errors, report.unchecked, report.breaches), ([], [], []))
        # Nor does a bound status: the other two families are excluded with a reason in the version after the
        # one that binds sigma_squared_x10, and keep it.
        built = mf._p_all_closed()()
        mf._prepared(mf._ledger(built, 2))
        self.assertEqual(mf.fam(mf._ledger(built, 3), mf.CROWD)["a20_reason"], "no assessment commissioned")
        self.assertEqual(self.prep(built), [])


class EveryRule(Base):
    def test_case_names_are_unique_and_listed(self):
        names = [c["name"] for c in mf.CASES]
        self.assertEqual(len(names), len(set(names)))
        manifest = json.loads((INVALID / "MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual([m["case"] for m in manifest], names)
        self.assertEqual({p.name for p in INVALID.iterdir() if p.is_dir()}, set(names))

    def test_every_invalid_case_in_memory(self):
        for case in mf.CASES:
            with self.subTest(case=case["name"]):
                self.assertCase(case, run_case(case))

    def test_every_invalid_case_from_committed_files(self):
        for case in mf.CASES:
            with self.subTest(case=case["name"]):
                paths = sorted(p for p in (INVALID / case["name"]).rglob("*.json"))
                self.assertTrue(paths)
                self.assertCase(case, v.check_documents(paths, fixture=True, schemas=SCHEMAS,
                                                        at_adoption=bool(case.get("at_adoption"))))

    def test_every_error_case_fails_the_cli_exit_status(self):
        for name in ("seal_tamper", "chain_link_broken", "cross_failure_not_in_ledger",
                     "cancelled_family_called_exempt"):
            done = cli("check", "--fixture", *[str(p) for p in sorted((INVALID / name).rglob("*.json"))])
            self.assertEqual(done.returncode, 1, name)
            self.assertIn("FAIL:", done.stderr)


class WriteOnce(Base):
    def test_seal_writes_the_sealed_form_and_never_overwrites(self):
        payload = mf.build_all()["review_queue.v0001.json"]
        with temp_dir() as d:
            source, out = Path(d) / "payload.json", Path(d) / "review_queue.v0001.json"
            source.write_text(json.dumps(payload), encoding="utf-8")
            done = cli("seal", str(source), str(out))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(out.read_bytes(), v.sealed_bytes(payload))
            self.assertIn(hashlib.sha256(out.read_bytes()).hexdigest(), done.stdout)
            before = out.read_bytes()
            done = cli("seal", str(source), str(out))
            self.assertEqual(done.returncode, 1)
            self.assertIn("written once", done.stderr)
            self.assertEqual(out.read_bytes(), before)

    def test_an_edit_to_an_earlier_version_breaks_the_chain(self):
        built = mf.build_all()
        files = {name: v.sealed_bytes(p) for name, p in built.items()}
        edited = copy.deepcopy(built["correction_log.v0002.json"])
        edited["entries"][2]["consequence"] = mf.S + "rewritten after version 3 was sealed"
        files["correction_log.v0002.json"] = v.sealed_bytes(edited)
        with temp_dir() as d:
            report = v.check_documents(write_files(d, files), fixture=True, schemas=SCHEMAS)
        self.assertIn("correction_log.v0003.json: previous_version does not bind", "\n".join(report.errors))


def populated_families():
    """A populated ledger body with no fixture marker: every applicable element passed, every family eligible."""
    fams = []
    for n, family in enumerate(v.FAMILIES):
        elements = []
        for m, name in enumerate(v.ELEMENTS):
            applies = not (name == v.CROWDING_ONLY and family != "crowding")
            elements.append({"element": name, "result": "pass" if applies else "not applicable",
                             "evidence_sha256": ("%x%x" % (n + 1, m + 1)).ljust(64, "0")[:64] if applies else None,
                             "checked_utc": "2098-12-31T00:00:00Z" if applies else None,
                             "checked_by": {"role": "executor", "session": "self-test session"} if applies else None})
        fams.append({"family": family, "elements": elements, "determination": "eligible", "a20_reason": None,
                     "predicate_elements": [], "exclusions": [], "post_adoption_defects": [],
                     "discretionary_decisions": [], "demotions": [], "closure": None})
    return fams


REVIEW = {"reviewer": {"role": "correction_reviewer", "session": "self-test session"},
          "reviewed_utc": "2098-12-31T12:00:00Z", "justification_review": "reviewed", "remedy_review": "reviewed",
          "outcome": "approved"}


class FirstVersions(Base):
    INPUTS = {"created_utc": "2099-01-01T00:00:00Z", "created_by_role": "executor",
              "created_by_session": "self-test session", "schema_commit": "1" * 40, "a21_sha256": "2" * 64,
              "eligibility_ledger_owner": "self-test owner A", "correction_log_owner": "self-test owner B",
              "review_queue_owner": "self-test owner C", "eligibility_ledger_families": populated_families(),
              "correction_log_entries": [], "review_queue_items": [],
              "eligibility_ledger_external_records": []}

    def test_complete_inputs_give_first_versions_that_pass_as_current_at_adoption(self):
        with temp_dir() as d:
            inputs = Path(d) / "inputs.json"
            inputs.write_text(json.dumps(self.INPUTS), encoding="utf-8")
            lines, report, unexpected = mf.write_first_versions(inputs, Path(d) / "out")
            self.assertEqual(report.errors, [])
            self.assertEqual(report.unchecked, [])
            self.assertEqual(len(lines), 3)
            with self.assertRaises(FileExistsError):
                mf.write_first_versions(inputs, Path(d) / "out")

    def test_first_versions_name_no_adoption_and_hold_no_synthetic_content(self):
        payloads = mf.first_version_payloads(self.INPUTS)
        self.assertEqual(sorted(payloads), ["correction_log.v0001.json", "eligibility_ledger.v0001.json",
                                            "review_queue.v0001.json"])
        ledger = payloads["eligibility_ledger.v0001.json"]
        self.assertEqual(v.unpopulated(ledger), [])
        self.assertIsNone(ledger["campaign_close"])
        for payload in payloads.values():
            self.assertIs(payload["fixture"], False)
            self.assertIsNone(payload["a21"]["adoption"])
            self.assertNotIn("SYNTHETIC", json.dumps(payload))

    def test_an_unpopulated_ledger_is_refused_and_nothing_is_written(self):
        inputs = dict(self.INPUTS, eligibility_ledger_families=mf.first_version_template()[
            "eligibility_ledger_families"])
        with temp_dir() as d:
            path = Path(d) / "inputs.json"
            path.write_text(json.dumps(inputs), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "never an empty initial record"):
                mf.write_first_versions(path, Path(d) / "out")
            self.assertFalse((Path(d) / "out").exists())
            self.assertEqual(mf.main(["first-versions", "--inputs", str(path), "--out", str(Path(d) / "out")]), 1)

    def test_the_adoption_gate_refuses_the_inputs_and_nothing_is_written(self):
        unresolved = populated_families()
        unresolved[1]["elements"][3].update(result="refusal")
        unresolved[1].update(determination="unresolved", a20_reason="no assessment commissioned",
                             predicate_elements=["freeze"])
        proposal = {"exclusion_id": "EX-0001", "failed_element": "freeze", "evidence_sha256": "3" * 64,
                    "dated_utc": "2098-12-31T00:00:00Z", "cause": "self-test cause",
                    "earlier_discretionary_decision": None, "remedies_available": [], "review": None}
        # A family recorded as excluded whose only exclusion the reviewer did not approve.
        unapproved = populated_families()
        unapproved[1]["elements"][3].update(result="refusal")
        unapproved[1].update(determination="excluded", a20_reason="no assessment commissioned",
                             predicate_elements=["freeze"],
                             exclusions=[dict(proposal, review=dict(REVIEW, outcome="unresolved"))])
        for families, rule in ((unresolved, v.GATE_UNRESOLVED), (unapproved, v.GATE_UNAPPROVED)):
            with temp_dir() as d:
                path = Path(d) / "inputs.json"
                path.write_text(json.dumps(dict(self.INPUTS, eligibility_ledger_families=families)),
                                encoding="utf-8")
                with self.assertRaises(ValueError) as caught:
                    mf.write_first_versions(path, Path(d) / "out")
                self.assertIn(rule, str(caught.exception))
                self.assertFalse((Path(d) / "out").exists())
                self.assertEqual(mf.main(["first-versions", "--inputs", str(path), "--out", str(Path(d) / "out")]),
                                 1)

    def assertNothingWritten(self, directory):
        self.assertFalse((Path(directory) / "out").exists())
        self.assertEqual([p.name for p in Path(directory).iterdir()], ["inputs.json"])      # no staging folder left

    def test_inputs_that_any_rule_refuses_leave_the_destination_untouched(self):
        # Nit N2 of the independent check. The schema, the populated status and the gate pass these inputs, and
        # a ledger rule refuses them: an eligible family carries an A20 reason. Every rule runs on staged files,
        # so nothing is published, and the corrected inputs then use the same destination.
        families = populated_families()
        families[0]["a20_reason"] = "exempt under A16"
        with temp_dir() as d:
            path, out = Path(d) / "inputs.json", Path(d) / "out"
            path.write_text(json.dumps(dict(self.INPUTS, eligibility_ledger_families=families)), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "nothing was written.*only an excluded or unresolved family"):
                mf.write_first_versions(path, out)
            self.assertNothingWritten(d)
            self.assertEqual(mf.main(["first-versions", "--inputs", str(path), "--out", str(out)]), 1)
            self.assertNothingWritten(d)
            path.write_text(json.dumps(self.INPUTS), encoding="utf-8")
            lines, report, unexpected = mf.write_first_versions(path, out)
            self.assertEqual((report.errors, unexpected, len(lines)), ([], [], 3))
            self.assertEqual(sorted(p.name for p in out.iterdir()),
                             ["correction_log.v0001.json", "eligibility_ledger.v0001.json", "review_queue.v0001.json"])

    def test_inputs_that_a_cross_record_rule_refuses_leave_the_destination_untouched(self):
        # A queued review that names no entry of the correction log: a rule across two records.
        item = {"item_id": "RQ-0001", "opened_utc": "2098-12-31T00:00:00Z",
                "subject": {"kind": "correction", "family": None, "correction_log_entry_id": "CL-0001",
                            "exclusion_id": None, "description": "self-test matter"},
                "responsible_reviewer": {"role": "correction_reviewer", "session": "self-test session"},
                "next_review_date": "2099-01-05", "pending_state": "pending", "pending_detail": "awaiting",
                "unresolved_objections": [], "closed_utc": None}
        with temp_dir() as d:
            path = Path(d) / "inputs.json"
            path.write_text(json.dumps(dict(self.INPUTS, review_queue_items=[item])), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "the review names no entry of the correction log"):
                mf.write_first_versions(path, Path(d) / "out")
            self.assertNothingWritten(d)

    def test_the_checks_builder_probe_writes_nothing(self):
        # The check's own inputs (scratch/builder_invalid_inputs.json): an excluded family with no proposal.
        # Before the repair the builder left three files behind and then failed.
        families = mf.ledger_families(2)
        families[1]["exclusions"] = []
        inputs = dict(self.INPUTS, created_utc=mf.t(5), eligibility_ledger_families=families)
        with temp_dir() as d:
            path = Path(d) / "inputs.json"
            path.write_text(json.dumps(inputs), encoding="utf-8")
            self.assertEqual(mf.main(["first-versions", "--inputs", str(path), "--out", str(Path(d) / "out")]), 1)
            self.assertNothingWritten(d)

    def test_an_existing_file_stops_the_builder_before_any_other_is_written(self):
        with temp_dir() as d:
            path, out = Path(d) / "inputs.json", Path(d) / "out"
            path.write_text(json.dumps(self.INPUTS), encoding="utf-8")
            out.mkdir()
            (out / "review_queue.v0001.json").write_bytes(b"kept")
            with self.assertRaises(FileExistsError):
                mf.write_first_versions(path, out)
            self.assertEqual([p.name for p in out.iterdir()], ["review_queue.v0001.json"])
            self.assertEqual((out / "review_queue.v0001.json").read_bytes(), b"kept")
            self.assertEqual(mf.main(["first-versions", "--inputs", str(path), "--out", str(out)]), 1)

    def test_the_builder_writes_a_ledger_with_a_remedied_family(self):
        # Fix after update 6: a reviewed, unapproved proposal on a family that is eligible does not stop the
        # builder, and the files pass in real mode as the versions current at adoption.
        review = {"reviewer": {"role": "correction_reviewer", "session": "self-test session"},
                  "reviewed_utc": "2098-12-31T12:00:00Z", "justification_review": "reviewed",
                  "remedy_review": "remedied", "outcome": "unresolved"}
        families = populated_families()
        families[0]["exclusions"] = [{"exclusion_id": "EX-0001", "failed_element": "freeze",
                                      "evidence_sha256": "3" * 64, "dated_utc": "2098-12-31T00:00:00Z",
                                      "cause": "self-test cause", "earlier_discretionary_decision": None,
                                      "remedies_available": [], "review": review}]
        with temp_dir() as d:
            path = Path(d) / "inputs.json"
            path.write_text(json.dumps(dict(self.INPUTS, eligibility_ledger_families=families)), encoding="utf-8")
            lines, report, unexpected = mf.write_first_versions(path, Path(d) / "out")
            self.assertEqual((report.errors, report.unchecked, report.breaches, unexpected), ([], [], [], []))
            self.assertEqual(len(lines), 3)

    def test_a_missing_input_is_refused(self):
        for key in mf.FIRST_INPUT_KEYS:
            inputs = dict(self.INPUTS)
            inputs[key] = None
            with self.assertRaisesRegex(ValueError, key):
                mf.first_version_payloads(inputs)
        with self.assertRaisesRegex(ValueError, "created_utc"):
            mf.first_version_payloads(mf.first_version_template())

    def test_the_template_is_the_committed_file(self):
        committed = v.loads_strict((FIRST / "first_version_inputs.TEMPLATE.json").read_text(encoding="utf-8"))
        self.assertEqual(committed, mf.first_version_template())
        self.assertEqual(set(committed), set(mf.FIRST_INPUT_KEYS))

    def test_real_mode_refuses_an_unnamed_owner_and_a_null_schema_commit(self):
        inputs = dict(self.INPUTS, schema_commit="0" * 40, review_queue_owner="UNNAMED: to be named")
        with temp_dir() as d:
            files = {n: v.sealed_bytes(p) for n, p in mf.first_version_payloads(inputs).items()}
            report = v.check_documents(write_files(d, files), fixture=False, schemas=SCHEMAS)
        joined = "\n".join(report.errors)
        self.assertEqual(joined.count("schema_binding.commit is the null commit"), 3)
        self.assertEqual(joined.count("the record owner is not named"), 1)
        self.assertEqual(len(report.errors), 4)

    def test_committed_draft_candidates_fail_only_on_their_open_inputs(self):
        # Drafts 4 and 6: no candidate of the eligibility ledger exists, because its version current at adoption is
        # populated from eligibility evidence that only the adoption can supply.
        draft = FIRST / "draft6_candidate"
        paths = sorted(draft.glob("*.v0001.json"))
        self.assertEqual([p.name for p in paths], ["correction_log.v0001.json", "review_queue.v0001.json"])
        report = v.check_documents(paths, fixture=False, schemas=SCHEMAS)
        self.assertEqual(len(report.errors), 4)
        for line in report.errors:
            self.assertTrue(any(fragment in line for fragment in mf.DRAFT_ERRORS), line)
        self.assertEqual(report.unchecked, [])
        inputs = v.loads_strict((FIRST / "first_version_inputs.draft6.json").read_text(encoding="utf-8"))
        self.assertIsNone(inputs["eligibility_ledger_families"])
        with self.assertRaisesRegex(ValueError, "eligibility_ledger_families"):
            mf.first_version_payloads(inputs)
        for name, payload in mf.first_version_payloads(inputs, draft=True).items():
            self.assertEqual((draft / name).read_bytes(), v.sealed_bytes(payload), name)
        recorded = (draft / "SHA256SUMS.txt").read_text(encoding="utf-8")
        for path in paths:
            self.assertIn("%s  %s" % (hashlib.sha256(path.read_bytes()).hexdigest(), path.name), recorded)


if __name__ == "__main__":
    unittest.main(verbosity=1)

"""Self-tests for validate_seed_reservation.py on synthetic fixtures.

Run:  python -I -B seed_reservation_selftest.py        (give the run an explicit timeout)
The file name does not match pytest's default patterns, so a repository-wide pytest run does not collect it.

Every rule has one invalid case in fixtures/seed_reservation/make_seed_reservation_fixtures.py (CASES). Each
case is tested twice: rebuilt in memory, and read from the committed files under fixtures/seed_reservation/.
Temporary files go under the directory named by A21_SELFTEST_TMP when it is set, otherwise under the system default.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures" / "seed_reservation"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(FIXTURES))
import validate_seed_reservation as v  # noqa: E402
import make_seed_reservation_fixtures as mf  # noqa: E402

SCHEMAS = v.schemas()
TMP_BASE = os.environ.get("A21_SELFTEST_TMP") or None
VALUE_LEAK = re.compile(r"SYNTHETIC|[0-9a-f]{16}|[0-9]{6}")


def temp_dir():
    return tempfile.TemporaryDirectory(dir=TMP_BASE)


def check(files):
    with temp_dir() as folder:
        paths = []
        for name, data in files.items():
            path = Path(folder) / name
            path.write_bytes(data)
            paths.append(path)
        return v.check_documents(paths, SCHEMAS)[0]


def cli(*args):
    return subprocess.run([sys.executable, "-I", "-B", str(HERE / "validate_seed_reservation.py"), *args],
                          capture_output=True, text=True, timeout=120)


class Valid(unittest.TestCase):
    def test_the_valid_set_passes_in_memory_and_from_the_committed_files(self):
        self.assertEqual(check(mf.valid_files()), [])
        paths = sorted((FIXTURES / "valid").glob("*.json"))
        self.assertEqual(len(paths), 4)
        self.assertEqual(v.check_documents(paths, SCHEMAS), ([], 4))

    def test_each_valid_file_passes_alone(self):
        for name, data in mf.valid_files().items():
            self.assertEqual(check({name: data}), [], name)

    def test_the_committed_fixtures_are_the_ones_the_generator_builds(self):
        manifest = json.loads((FIXTURES / "MANIFEST.json").read_text(encoding="ascii"))
        built = {"valid/" + name: data for name, data in mf.valid_files().items()}
        for case in mf.CASES:
            built.update({"invalid/%s/%s" % (case["name"], name): data for name, data in mf.materialise(case).items()})
        self.assertEqual(sorted(manifest), sorted(built))
        for name, data in built.items():
            self.assertEqual(manifest[name], hashlib.sha256(data).hexdigest(), name)
            self.assertEqual((FIXTURES / name).read_bytes(), data, name)

    def test_a_record_file_is_exactly_the_sealed_form(self):
        data = mf.valid_files()["seed_reservation_record.v0001.json"]
        envelope = json.loads(data.decode("ascii"))
        self.assertEqual(set(envelope), {"payload", "sha256"})
        self.assertEqual(data, v.canonical(envelope) + b"\n")
        self.assertEqual(envelope["sha256"], v.digest(envelope["payload"]))


class Invalid(unittest.TestCase):
    def assertCase(self, case, errors):
        joined = "\n".join(errors)
        self.assertIn(case["expect"], joined, "%s: expected %r; got:\n%s" % (case["name"], case["expect"], joined))
        for line in errors:
            self.assertIsNone(VALUE_LEAK.search(line), "a message echoes a document value: " + line)

    def test_every_case_in_memory(self):
        self.assertGreaterEqual(len(mf.CASES), 25)
        for case in mf.CASES:
            self.assertCase(case, check(mf.materialise(case)))

    def test_every_case_from_the_committed_files(self):
        for case in mf.CASES:
            paths = sorted((FIXTURES / "invalid" / case["name"]).glob("*.json"))
            self.assertTrue(paths, case["name"])
            self.assertCase(case, v.check_documents(paths, SCHEMAS)[0])

    def test_the_cases_the_round_names_are_present(self):
        names = {case["name"] for case in mf.CASES}
        for wanted in ("record_unsalted", "record_edited_after_sealing", "record_duplicated_seed", "record_dropped_seed",
                       "pointer_names_another_record", "pointer_holds_a_seed_list", "pointer_holds_a_count"):
            self.assertIn(wanted, names)


class Salt(unittest.TestCase):
    """Why the record holds a salt: the pointer publishes the record's file sha256."""

    def test_an_unsalted_record_is_rebuilt_from_its_other_fields_alone(self):
        # Everything but the salt follows from the manifest and the public code. Two parties who hold the same
        # seed lists build the same unsalted bytes, so its hash would confirm a guessed seed list.
        def unsalted():
            payload = mf.record_payload()
            payload.pop("salt")
            return v.sealed_bytes(payload)
        self.assertEqual(hashlib.sha256(unsalted()).hexdigest(), hashlib.sha256(unsalted()).hexdigest())
        self.assertIn("holds no salt", "\n".join(check({"seed_reservation_record.v0001.json": unsalted()})))

    def test_with_a_salt_the_same_seed_lists_give_unrelated_hashes(self):
        first = v.sealed_bytes(mf.record_payload(salt=hashlib.sha256(os.urandom(32)).hexdigest()))
        second = v.sealed_bytes(mf.record_payload(salt=hashlib.sha256(os.urandom(32)).hexdigest()))
        self.assertEqual(json.loads(first)["payload"]["job_seeds"], json.loads(second)["payload"]["job_seeds"])
        self.assertNotEqual(hashlib.sha256(first).hexdigest(), hashlib.sha256(second).hexdigest())
        self.assertNotEqual(json.loads(first)["sha256"], json.loads(second)["sha256"])

    def test_the_pointer_carries_no_field_of_the_record_but_its_hash(self):
        record = mf.valid_files()["seed_reservation_record.v0001.json"]
        pointer = json.loads(mf.valid_files()["seed_reservation_pointer.v0001.json"])["payload"]
        self.assertFalse(v.holds_seed_or_count(pointer))
        text = json.dumps(pointer)
        payload = json.loads(record)["payload"]
        self.assertNotIn(payload["salt"], text)
        self.assertNotIn(json.loads(record)["sha256"], text)           # not even the record's inner seal
        for value in payload["job_seeds"] + payload["configuration_test_seeds"]:
            self.assertNotIn(str(value), text)
        self.assertIn(hashlib.sha256(record).hexdigest(), text)


class Pointer(unittest.TestCase):
    def arguments(self, out):
        h = mf.h
        record = mf.valid_files()["seed_reservation_record.v0001.json"]
        return ["seal-pointer", "--out", str(out), "--manifest-sha256", h("second manifest file"),
                "--reservation-sha256", hashlib.sha256(record).hexdigest(), "--base-history-sha256", h("base history file"),
                "--found-program-sha256", h("audit program of the failed attempt"), "--found-run-date", "2026-12-09",
                "--found-public-lines-sha256", h("public lines of the failed attempt"), "--pass-record-sha256", h("pass record"),
                "--pass-program-sha256", h("audit program"), "--pass-run-date", "2026-12-10",
                "--created-utc", "2026-12-11T09:00:00Z"]

    def test_seal_pointer_writes_the_fixture_once_and_never_replaces_it(self):
        with temp_dir() as folder:
            out = Path(folder) / "seed_reservation_pointer.v0001.json"
            done = cli(*self.arguments(out))
            self.assertEqual((done.returncode, done.stdout.strip()), (0, "PASS pointer written"), done.stderr)
            self.assertEqual(out.read_bytes(), mf.valid_files()["seed_reservation_pointer.v0001.json"])
            again = cli(*self.arguments(out))
            self.assertEqual(again.returncode, 1)
            self.assertIn("was not written", again.stdout)
            self.assertEqual(out.read_bytes(), mf.valid_files()["seed_reservation_pointer.v0001.json"])

    def test_seal_pointer_refuses_arguments_that_are_no_hashes(self):
        with temp_dir() as folder:
            out = Path(folder) / "pointer.json"
            arguments = self.arguments(out)
            arguments[arguments.index("--reservation-sha256") + 1] = "not a hash"
            done = cli(*arguments)
            self.assertEqual(done.returncode, 1)
            self.assertFalse(out.exists())

    def test_a_second_version_names_the_first(self):
        with temp_dir() as folder:
            first = Path(folder) / "seed_reservation_pointer.v0001.json"
            second = Path(folder) / "seed_reservation_pointer.v0002.json"
            self.assertEqual(cli(*self.arguments(first)).returncode, 0)
            arguments = self.arguments(second) + ["--previous", str(first)]
            arguments[arguments.index("--created-utc") + 1] = "2026-12-12T09:00:00Z"
            self.assertEqual(cli(*arguments).returncode, 0)
            payload = json.loads(second.read_bytes())["payload"]
            self.assertEqual(payload["record_version"], 2)
            self.assertEqual(payload["previous_version"]["sha256"], hashlib.sha256(first.read_bytes()).hexdigest())
            self.assertEqual(v.check_documents([first, second], SCHEMAS)[0], [])


class Cli(unittest.TestCase):
    def test_check_prints_pass_and_no_value(self):
        done = cli("check", *[str(p) for p in sorted((FIXTURES / "valid").glob("*.json"))])
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "PASS 4 documents"), done.stderr)

    def test_check_fails_with_fixed_lines(self):
        done = cli("check", str(FIXTURES / "invalid" / "record_unsalted" / "seed_reservation_record.v0001.json"))
        self.assertEqual(done.returncode, 1)
        for line in done.stdout.strip().splitlines():
            self.assertTrue(line.startswith("ERROR "))
            self.assertIsNone(VALUE_LEAK.search(line.replace("v0001", "")), line)

    def test_a_missing_file_is_an_error(self):
        done = cli("check", str(FIXTURES / "valid" / "no_such_file.json"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("cannot be read", done.stdout)


class Schemas(unittest.TestCase):
    def test_the_schemas_use_only_the_keywords_of_the_committed_a21_validator(self):
        # validate_a21_records.py loads every *.schema.json of the schemas folder and refuses a keyword it does
        # not implement (its ASSERTION_KEYWORDS and ANNOTATION_KEYWORDS). Both new files must load there.
        allowed = {"$ref", "type", "enum", "const", "properties", "required", "additionalProperties", "items", "minItems",
                   "maxItems", "uniqueItems", "minLength", "pattern", "minimum", "maximum", "oneOf", "anyOf", "allOf", "not",
                   "format", "$schema", "$id", "$defs", "title", "description"}

        def walk(node):
            self.assertLessEqual(set(node), allowed)
            for key, value in node.items():
                if key in ("properties", "$defs"):
                    for sub in value.values():
                        walk(sub)
                elif key == "items" or (key == "additionalProperties" and isinstance(value, dict)):
                    walk(value)
                elif key == "oneOf":
                    for sub in value:
                        walk(sub)
        for schema in SCHEMAS.values():
            walk(schema.doc)
            self.assertTrue(schema.doc["$id"].startswith("urn:lineage-v3:a21-records:seed-reservation-"))

    def test_an_unsupported_keyword_is_refused(self):
        with temp_dir() as folder:
            path = Path(folder) / "x.schema.json"
            path.write_text(json.dumps({"type": "object", "patternProperties": {}}), encoding="ascii")
            with self.assertRaises(ValueError):
                v.Schema(path)


if __name__ == "__main__":
    unittest.main(verbosity=1)

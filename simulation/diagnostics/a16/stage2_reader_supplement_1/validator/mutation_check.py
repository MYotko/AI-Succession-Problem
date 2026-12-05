#!/usr/bin/env python3
"""Checks that the control suite can fail: each deliberately broken copy of the validator must be caught.

Usage: python -B -I mutation_check.py <specification-set folder> <FREEZE_RECORD.json> <freeze record sha256>
                                     <scratch folder>

Each mutant is a copy of this folder with one edit to validate_diagnosis.py, run through run_controls.py
with the same arguments. A mutant is caught when run_controls.py reports at least one MISMATCH. Prints
MUTATION_CHECK_PASS only if every mutant is caught. The copies are made under <scratch> and removed at the
end. Drafted 2026-12-04; the freeze record sha256 argument and the last two mutants added 2026-12-05 (N4).
"""

import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

MUTANTS = {
    "no_class_duplicate_check": [
        ('    if len(set(report["class"])) != len(report["class"]):\n        raise Outcome("class_duplicate")\n', "")],
    "match_not_fullmatch_event_id": [
        ('match = EVENT_ID.fullmatch(report["event_id"])', 'match = EVENT_ID.match(report["event_id"])')],
    "echo_presence_value": [
        ('    parts = ["DIAGNOSIS_VALIDATION", kind, "code=%d" % code, "outcome=" + name]',
         '    parts = ["DIAGNOSIS_VALIDATION", kind, "code=%d" % code, "outcome=" + name, ctx.get("echo", "")]'),
        ('    if report["presence"] not in PRESENCE_VALUES:',
         '    ctx["echo"] = str(report["presence"]).replace(" ", "_")\n    if report["presence"] not in PRESENCE_VALUES:')],
    "echo_extra_key_name": [
        ('    if len(report) != len(FIELDS):\n        raise Outcome("field_extra")',
         '    if len(report) != len(FIELDS):\n        raise Outcome("field_extra", sorted(set(report) - set(FIELDS))[0])'),
        ("    if field is not None and field in FIELDS:", "    if field is not None:")],
    "no_line_present_check": [
        ('    if int(match.group("line")) > env["lines"][key]:\n        raise Outcome("location_line")\n', "")],
    "unicode_digits_allowed": [
        (r'EVENT_ID = re.compile(r"E([0-9]{4})([0-9]{2})([0-9]{2})-[1-9][0-9]*", re.ASCII)',
         r'EVENT_ID = re.compile(r"E(\d{4})(\d{2})(\d{2})-[1-9][0-9]*")')],
    "tools_in_source_list": [
        ('    return {"draft_lines": draft_lines, "headings": headings, "lines": lines}',
         '    lines[("A", "values_compare.py")] = 10 ** 6\n'
         '    return {"draft_lines": draft_lines, "headings": headings, "lines": lines}')],
    "no_seal_check": [
        (r'if canonical(document) + b"\n" != raw or digest(document["payload"]) != document["sha256"]:',
         r'if canonical(document) + b"\n" != raw:')],
    "no_canonical_form_check": [
        (r'if canonical(document) + b"\n" != raw or digest(document["payload"]) != document["sha256"]:',
         r'if digest(document["payload"]) != document["sha256"]:')],
    "duplicate_keys_allowed": [
        ("report = json.loads(text, object_pairs_hook=_pairs_without_duplicates, parse_constant=_reject_constant,",
         "report = json.loads(text, parse_constant=_reject_constant,")],
    "letter_allowed_on_draft_lines": [
        ('found = match.group("letter") is None and int(match.group("line")) <= env["draft_lines"]',
         'found = int(match.group("line")) <= env["draft_lines"]')],
    "empty_class_rejected": [
        ('    if not all(letter in CLASS_LETTERS for letter in report["class"]):',
         '    if not report["class"] or not all(letter in CLASS_LETTERS for letter in report["class"]):')],
    "no_spec_hash_check": [
        ('        if sha256_hex(data) != entry["sha256"]:\n            raise Outcome("specification_set")\n', "")],
    "no_expected_record_check": [
        ('    if ctx["freeze_record_sha256"] != expected_freeze_sha256:\n'
         '        raise Outcome("freeze_record_not_expected")\n', "")],
    "no_expected_sha256_form_check": [
        ("        if len(argv) != 4 or not HEX64.fullmatch(argv[2]):", "        if len(argv) != 4:")],
}


def main(argv):
    if len(argv) != 4:
        print("usage: mutation_check.py <specification-set folder> <FREEZE_RECORD.json> <freeze record sha256> "
              "<scratch folder>")
        return 2
    spec, freeze, record_sha, scratch = argv
    source = (HERE / "validate_diagnosis.py").read_text(encoding="utf-8")
    root = Path(scratch).resolve() / "mutation_check"
    if root.exists():
        shutil.rmtree(root)
    missed = []
    try:
        for name, edits in MUTANTS.items():
            text = source
            for old, new in edits:
                if text.count(old) != 1:
                    print("MUTANT %s could not be applied" % name)
                    missed.append(name)
                    break
                text = text.replace(old, new)
            else:
                copy = root / name / "validator"
                shutil.copytree(HERE, copy, ignore=shutil.ignore_patterns("RUN_CONTROLS_RESULT.txt",
                                                                          "MUTATION_CHECK_RESULT.txt"))
                (copy / "validate_diagnosis.py").write_bytes(text.encode("utf-8"))
                proc = subprocess.run([sys.executable, "-B", "-I", str(copy / "run_controls.py"), spec, freeze,
                                       record_sha, str(root / name / "scratch")], stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, timeout=590)
                lines = proc.stdout.decode("utf-8", "replace").splitlines()
                caught = [line.split(":")[0][len("MISMATCH "):] for line in lines if line.startswith("MISMATCH ")]
                print("MUTANT %-30s run_controls_exit=%d caught_by=%s"
                      % (name, proc.returncode, ",".join(caught) if caught else "NOTHING"))
                if not caught or proc.returncode == 0:
                    missed.append(name)
    finally:
        if root.exists():
            shutil.rmtree(root)
    print("MUTATION_CHECK %d of %d mutants caught" % (len(MUTANTS) - len(missed), len(MUTANTS)))
    print("MUTATION_CHECK_PASS" if not missed else "MUTATION_CHECK_FAIL")
    return 0 if not missed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

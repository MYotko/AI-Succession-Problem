#!/usr/bin/env python3
"""Runs every control of controls/EXPECTED.json through validate_diagnosis.py and checks every outcome.

Usage: python -B -I run_controls.py <specification-set folder> <FREEZE_RECORD.json> <freeze record sha256>
                                    <scratch folder>

<freeze record sha256> is passed to the validator as the sha256 to expect of the freeze record (its third
argument), as the go would pass it; the report controls run with it unchanged.

For each report control it checks: the control file's sha256 against EXPECTED.json; the exit code; the
outcome, code and field tokens of line 1; exactly two stdout lines and an empty stderr; that line 1's code
equals the exit code; that no canary string from the control appears in stdout or stderr; and that a second
run prints the same bytes. Then it runs environment controls, built in a fresh folder under <scratch> from a
copy of the frozen files, each with the valid control pass_01 as the report: a bad argument list and folder,
and an expected sha256 that is not 64 lower-case hex digits (2); a tampered, a non-canonical and a missing
freeze record (3), the first two given their own sha256 as the one to expect so that the seal and the form
checks are what catch them; a changed and a missing specification document (4); a changed and a missing
source file (5); the wrong record (6): the tampered record, a re-sealed later record, a re-sealed record
whose build A source list names its tools, a supplement in the freeze record's place, each with the freeze
record's sha256 to expect, and the unchanged record with another sha256 to expect; a supplement given its own
sha256 to expect (3, not a freeze record); and the unchanged copy (0). The scratch folder it made is removed
at the end. Prints RUN_CONTROLS_PASS and exits 0 only if every check holds.
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VALIDATOR = HERE / "validate_diagnosis.py"
CONTROLS = HERE / "controls"
TIMEOUT_S = 120


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("utf-8")


def sealed(payload):
    """A record in the freeze record's form, canonical(seal(payload)) + newline."""
    return canonical({"payload": payload, "sha256": sha(canonical(payload))}) + b"\n"


def run(args):
    proc = subprocess.run([sys.executable, "-B", "-I", str(VALIDATOR)] + [str(a) for a in args],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIMEOUT_S)
    return proc.returncode, proc.stdout, proc.stderr


def parse(stdout):
    lines = stdout.split(b"\n")
    if len(lines) != 3 or lines[2] != b"":
        return None
    tokens = {}
    words = lines[0].decode("ascii", "replace").split(" ")
    if words[:1] != ["DIAGNOSIS_VALIDATION"]:
        return None
    tokens["kind"] = words[1] if len(words) > 1 else None
    for word in words[2:]:
        if "=" in word:
            key, value = word.split("=", 1)
            tokens[key] = value
    return tokens


def check(name, args, code, outcome, field, canaries, problems):
    rc, out, err = run(args)
    rc2, out2, err2 = run(args)
    tokens = parse(out)
    bad = []
    if tokens is None:
        bad.append("stdout is not exactly two lines starting DIAGNOSIS_VALIDATION")
    else:
        if rc != code:
            bad.append("exit %d, expected %d" % (rc, code))
        if tokens.get("code") != str(rc):
            bad.append("printed code differs from the exit code")
        if tokens.get("outcome") != outcome:
            bad.append("outcome %s, expected %s" % (tokens.get("outcome"), outcome))
        if tokens.get("field") != field:
            bad.append("field %s, expected %s" % (tokens.get("field"), field))
    if err or err2:
        bad.append("stderr is not empty")
    if (rc, out) != (rc2, out2):
        bad.append("a second run differs")
    for canary in canaries:
        if canary.encode("utf-8") in out + err + out2 + err2:
            bad.append("canary echoed")
    if bad:
        problems.append(name)
        print("MISMATCH %s: %s" % (name, "; ".join(bad)))
    else:
        print("OK %s code=%d outcome=%s%s" % (name, rc, outcome, (" field=" + field) if field else ""))


def main(argv):
    if len(argv) != 4 or not re.fullmatch(r"[0-9a-f]{64}", argv[2], re.ASCII):
        print("usage: run_controls.py <specification-set folder> <FREEZE_RECORD.json> <freeze record sha256> "
              "<scratch folder>")
        return 2
    spec_dir = Path(argv[0]).resolve()
    freeze = Path(argv[1]).resolve()
    record_sha = argv[2]
    scratch_parent = Path(argv[3]).resolve()
    expected = json.loads((CONTROLS / "EXPECTED.json").read_bytes())
    print("RUN_CONTROLS validator_sha256=%s expected_json_sha256=%s freeze_record_sha256=%s "
          "expected_freeze_record_sha256=%s"
          % (sha(VALIDATOR.read_bytes()), sha((CONTROLS / "EXPECTED.json").read_bytes()), sha(freeze.read_bytes()),
             record_sha))
    problems = []
    report_controls = expected["controls"]
    listed = {c["file"] for c in report_controls if c["file_sha256"] is not None}
    present = {p.name for p in CONTROLS.iterdir() if p.name != "EXPECTED.json"}
    if listed != present:
        problems.append("controls folder")
        print("MISMATCH controls folder: files present and files listed differ")
    for control in report_controls:
        path = CONTROLS / control["file"]
        if control["file_sha256"] is None:
            if path.exists():
                problems.append(control["name"])
                print("MISMATCH %s: the file meant to be absent exists" % control["name"])
                continue
        elif sha(path.read_bytes()) != control["file_sha256"]:
            problems.append(control["name"])
            print("MISMATCH %s: control file sha256 differs from EXPECTED.json" % control["name"])
            continue
        check(control["name"], [spec_dir, freeze, record_sha, path], control["expect_code"],
              control["expect_outcome"], control["expect_field"], control["canaries"], problems)

    # Environment controls, on a copy of the frozen files.
    good_report = CONTROLS / [c["file"] for c in report_controls if c["name"] == "pass_01_typical"][0]
    payload = json.loads(freeze.read_bytes())["payload"]
    scratch_parent.mkdir(parents=True, exist_ok=True)
    work = scratch_parent / "run_controls_env"
    if work.exists():
        shutil.rmtree(work)
    env_total = 0

    def fresh(tag):
        root = work / tag
        spec = root.joinpath("simulation", "diagnostics", "a16", "stage2_reader")
        spec.mkdir(parents=True)
        for doc in payload["specification_set"]["documents"]:
            shutil.copyfile(spec_dir / doc["name"], spec / doc["name"])
        shutil.copyfile(freeze, spec / "FREEZE_RECORD.json")
        source_root = spec_dir.parents[3]
        for build in ("A", "B"):
            package = payload["readers"][build]["package"]
            rel = package["r_copy"][2:].strip("/").split("/")
            (root.joinpath(*rel)).mkdir(parents=True)
            for f in package["files"]:
                shutil.copyfile(source_root.joinpath(*rel, f["path"]), root.joinpath(*rel, f["path"]))
        return root, spec

    try:
        cases = []
        root, spec = fresh("unchanged")
        unchanged_spec = spec
        cases.append(("env_unchanged_copy", [spec, spec / "FREEZE_RECORD.json", record_sha, good_report], 0, "pass"))
        cases.append(("env_usage_no_arguments", [], 2, "usage"))
        cases.append(("env_usage_wrong_folder", [CONTROLS, freeze, record_sha, good_report], 2, "usage"))
        cases.append(("env_usage_old_three_arguments", [spec, spec / "FREEZE_RECORD.json", good_report], 2, "usage"))
        assert record_sha.upper() != record_sha
        cases.append(("env_usage_expected_sha256_upper_case",
                      [spec, spec / "FREEZE_RECORD.json", record_sha.upper(), good_report], 2, "usage"))
        cases.append(("env_usage_expected_sha256_short",
                      [spec, spec / "FREEZE_RECORD.json", record_sha[:63], good_report], 2, "usage"))
        root, spec = fresh("freeze_tampered")
        tampered_spec = spec
        data = (spec / "FREEZE_RECORD.json").read_bytes()
        # A value no other check reads, so only the seal can catch the change.
        assert data.count(b'"assembled":"2026-11-23"') == 1
        (spec / "FREEZE_RECORD.json").write_bytes(data.replace(b'"assembled":"2026-11-23"', b'"assembled":"2026-11-24"'))
        # Told to expect the tampered file's own sha256, so that the seal is what catches it.
        cases.append(("env_freeze_record_tampered", [spec, spec / "FREEZE_RECORD.json",
                                                     sha((spec / "FREEZE_RECORD.json").read_bytes()), good_report],
                      3, "freeze_record"))
        root, spec = fresh("freeze_not_canonical")
        doc = json.loads((spec / "FREEZE_RECORD.json").read_bytes())
        (spec / "FREEZE_RECORD.json").write_bytes((json.dumps(doc, indent=1, sort_keys=True) + "\n").encode("utf-8"))
        # Told to expect its own sha256, so that the canonical form check is what catches it.
        cases.append(("env_freeze_record_not_canonical", [spec, spec / "FREEZE_RECORD.json",
                                                          sha((spec / "FREEZE_RECORD.json").read_bytes()), good_report],
                      3, "freeze_record"))
        cases.append(("env_freeze_record_missing", [spec_dir, work / "no_such_freeze_record.json", record_sha,
                                                    good_report], 3, "freeze_record"))
        root, spec = fresh("spec_changed")
        with open(spec / "ADDENDUM_6.md", "ab") as handle:
            handle.write(b" ")
        cases.append(("env_specification_document_changed", [spec, spec / "FREEZE_RECORD.json", record_sha,
                                                             good_report], 4, "specification_set"))
        root, spec = fresh("spec_missing")
        (spec / "ADDENDUM_11.md").unlink()
        cases.append(("env_specification_document_missing", [spec, spec / "FREEZE_RECORD.json", record_sha,
                                                             good_report], 4, "specification_set"))
        root, spec = fresh("source_changed")
        with open(root.joinpath("simulation", "reading_stage2_b", "gates.py"), "ab") as handle:
            handle.write(b"\n")
        cases.append(("env_source_file_changed", [spec, spec / "FREEZE_RECORD.json", record_sha, good_report],
                      5, "sources"))
        root, spec = fresh("source_missing")
        root.joinpath("simulation", "reading_stage2_a", "reader.py").unlink()
        cases.append(("env_source_file_missing", [spec, spec / "FREEZE_RECORD.json", record_sha, good_report],
                      5, "sources"))

        # The wrong record (N4): each is refused before it is parsed, because its sha256 is not the one expected.
        cases.append(("env_wrong_record_tampered", [tampered_spec, tampered_spec / "FREEZE_RECORD.json", record_sha,
                                                    good_report], 6, "freeze_record_not_expected"))
        root, spec = fresh("later_record")
        later = json.loads((spec / "FREEZE_RECORD.json").read_bytes())["payload"]
        assert canonical(later).count(b'"assembled":"2026-11-23"') == 1
        later_bytes = sealed(json.loads(canonical(later).replace(b'"assembled":"2026-11-23"',
                                                                 b'"assembled":"2026-11-24"')))
        assert later_bytes != (spec / "FREEZE_RECORD.json").read_bytes()
        (spec / "FREEZE_RECORD.json").write_bytes(later_bytes)
        cases.append(("env_wrong_record_later_resealed", [spec, spec / "FREEZE_RECORD.json", record_sha, good_report],
                      6, "freeze_record_not_expected"))
        # The same well-formed later record passes when it is the one named: the expected sha256 is the only thing
        # that tells it from the frozen record, so the go must take that value from the supplement.
        cases.append(("env_later_record_named_as_expected", [spec, spec / "FREEZE_RECORD.json", sha(later_bytes),
                                                             good_report], 0, "pass"))
        root, spec = fresh("forged_sources")
        forged = json.loads((spec / "FREEZE_RECORD.json").read_bytes())["payload"]
        forged["readers"]["A"]["package"]["files"] = forged["readers"]["A"]["tools"]["files"]
        (spec / "FREEZE_RECORD.json").write_bytes(sealed(forged))
        cases.append(("env_wrong_record_tools_as_sources", [spec, spec / "FREEZE_RECORD.json", record_sha,
                                                            good_report], 6, "freeze_record_not_expected"))
        supplement = work / "supplement" / "FREEZE_RECORD_SUPPLEMENT_1.json"
        supplement.parent.mkdir(parents=True)
        supplement.write_bytes(sealed({"schema": "a10-stage2-freeze-record-supplement-1",
                                       "status": "a synthetic control, not a supplement",
                                       "supplements": {"freeze_record_json": {"sha256": record_sha}}}))
        cases.append(("env_wrong_record_supplement", [unchanged_spec, supplement, record_sha, good_report],
                      6, "freeze_record_not_expected"))
        cases.append(("env_supplement_named_as_expected", [unchanged_spec, supplement, sha(supplement.read_bytes()),
                                                           good_report], 3, "freeze_record"))
        cases.append(("env_wrong_expected_sha256", [unchanged_spec, unchanged_spec / "FREEZE_RECORD.json",
                                                    sha(b""), good_report], 6, "freeze_record_not_expected"))
        for name, args, code, outcome in cases:
            env_total += 1
            check(name, args, code, outcome, None, [], problems)
    finally:
        if work.exists():
            shutil.rmtree(work)

    total = len(report_controls) + env_total
    print("RUN_CONTROLS %d of %d as expected (%d report controls, %d environment controls); each run twice"
          % (total - len(problems), total, len(report_controls), env_total))
    if problems:
        print("RUN_CONTROLS_FAIL")
        return 1
    print("RUN_CONTROLS_PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

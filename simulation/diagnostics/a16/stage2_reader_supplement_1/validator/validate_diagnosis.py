#!/usr/bin/env python3
"""The A6.6 diagnosis-report validator, drafted 2026-12-04 for freeze record supplement 1.

What it implements: ADDENDUM_6.md (sha256 6d6ea4a3...ec13) section A6.6, lines 222 to 237, "Its report".
A report, DIAGNOSIS.json, must hold exactly eight fields, with no other field and no free text:

    schema                 the string "a10-stage2-diagnosis-1"
    event_id               A6.2's id, E<yyyymmdd>-<n>
    component              "A10", "A6" or "both"
    class                  a list of A6.4's class letters, a to i
    presence               "none", "some", "all" or "not_applicable"
    fields_involved        a list drawn only from A6.6's set of 33 names
    specification_clause   D:<n> or A<k>.<n>, optionally followed by one letter; it must exist in the
                           specification set the freeze record lists
    code_location          <build>/<file>:<line>; the file must be in the freeze record's source list for that
                           build, and the line must be present in it

Usage (standard library only; run it with -B -I):

    python -B -I validate_diagnosis.py <specification-set folder> <FREEZE_RECORD.json>
                                       <freeze record sha256> <DIAGNOSIS.json>

The specification-set folder is <checkout>/simulation/diagnostics/a16/stage2_reader. The reader sources are
found under the same <checkout>, at each build's r_copy path in the freeze record (R/ standing for <checkout>).
<freeze record sha256> is the sha256 the validator is told to expect of the file given as <FREEZE_RECORD.json>,
64 lower-case hex digits; for freeze record supplement 1 it is the sha256 that supplement names (repair of
2026-12-05, the second check's N4).

Before it reads the report, it checks its own inputs, so that those outcomes never depend on the report:
  - the file given as the freeze record has the expected sha256, so that no other record, however well formed
    and sealed (a later freeze record, a forgery, or a supplement in the freeze record's place), is used;
  - the freeze record is in sealed canonical form (canonical(seal(payload)) + newline), its seal is
    v3.artifacts.digest(payload), its schema is a10-stage2-freeze-record-1, and its specification-set digest
    is the digest of its document list;
  - every document of that list is in the folder with the listed sha256;
  - every file of each build's source list is under the checkout with the listed sha256.

Output: exactly two lines on stdout, nothing on stderr. Line 1 is
    DIAGNOSIS_VALIDATION <PASS|FAIL|ERROR> code=<n> outcome=<name> [field=<schema field name>]
    report_sha256=<hex|none> validator_sha256=<hex> freeze_record_sha256=<hex|none>
    specification_set_digest=<hex|none>
(one line, shown wrapped here), and line 2 is a fixed message for the outcome. Nothing from the report's
content is printed: no value, no element, no position, no extra key's name, no parser message. A field is
named only when it is one of A6.6's own eight names. The exit code equals code=<n>; each outcome has one
fixed code (see OUTCOMES). PASS is 0. FAIL (10 to 32) means the report is not valid and is rewritten
(A6.6: "A failing report is not read"). ERROR (2 to 9) means the report was not judged.

Checks run in a fixed order and the first failure is reported: read, UTF-8, strict JSON, duplicate keys,
top-level object, missing fields (in A6.6's order), extra fields, value types (in A6.6's order), list element
types, then each field's content rules in A6.6's order.

Interpretations where A6.6's text is silent (each is stated in REPORT.md and the supplement):
  I1  A list may be empty. An event may fit no class (A6.4 step 2), and a defect may involve no listed field.
  I2  A list may not repeat an element. "Drawn only from this set" is read as a subset; repetition would also
      let a list carry free text through counts.
  I3  Numbers in event_id, D:<n>, A<k>.<n> and <line> are canonical decimal: ASCII digits, no leading zero.
      The date in event_id must be a real calendar date. No range is imposed on it, so the result never
      depends on the day the validator runs.
  I4  Class letters are the bare letters a to i, without parentheses.
  I5  The optional letter may follow either form syntactically. D:<n> exists when the draft has line n;
      the draft has no lettered clauses, so D:<n><letter> never exists. A<k>.<n>[letter] exists when
      ADDENDUM_<k>.md of the set has a heading whose first word is exactly that clause (outside code fences).
  I6  <build> is a key of the freeze record's "readers" that has a "package" (A or B); <file> is a path in that
      build's package.files. The tools and the shared v3 modules are not in that list, so they cannot be named.
  I7  "Line present" means 1 <= line <= the file's line count (newline-terminated lines, plus a final
      unterminated one). A blank line is present.
  I8  Strict JSON: no NaN or Infinity literal, no byte order mark, no duplicate key in any object. JSON
      whitespace and key order are not content and are not checked.
"""

import datetime
import hashlib
import json
import re
import sys
from pathlib import Path

REPORT_SCHEMA = "a10-stage2-diagnosis-1"
FREEZE_RECORD_SCHEMA = "a10-stage2-freeze-record-1"
SPEC_DIR_SUFFIX = ("simulation", "diagnostics", "a16", "stage2_reader")
DRAFT_NAME = "STAGE2_READER_SPEC_DRAFT.md"

# A6.6's eight fields, in A6.6's order.
FIELDS = ("schema", "event_id", "component", "class", "presence", "fields_involved",
          "specification_clause", "code_location")
LIST_FIELDS = ("class", "fields_involved")

COMPONENTS = frozenset(("A10", "A6", "both"))
CLASS_LETTERS = frozenset(("a", "b", "c", "d", "e", "f", "g", "h", "i"))
PRESENCE_VALUES = frozenset(("none", "some", "all", "not_applicable"))

# fields_involved: A6.6 lines 228 to 233.
FLAT_RECORD_KEYS = ("job_id", "component", "category", "grid", "arm", "variant", "rr", "alpha", "capability",
                    "kappa", "theta", "crowding", "steps", "k_star", "g", "final_population", "fired")  # A6.4a, 17
FIELDS_INVOLVED_SET = frozenset(
    FLAT_RECORD_KEYS
    + ("job", "code_hash", "status", "output_hash")
    + ("steps", "final_population", "survived_threshold_30", "population_path", "fixture_tables", "yield_events")
    + ("diagnostics.time", "diagnostics.population", "diagnostics.capability", "diagnostics.allocation_evaluated",
       "diagnostics.survival_first", "diagnostics.unavailable_rules")
    + ("continuation_availability.allocation_steps", "a13_decision_incidence"))

EVENT_ID = re.compile(r"E([0-9]{4})([0-9]{2})([0-9]{2})-[1-9][0-9]*", re.ASCII)
CLAUSE = re.compile(r"(?:D:(?P<line>[1-9][0-9]*)|A(?P<k>[1-9][0-9]*)\.(?P<n>[1-9][0-9]*))(?P<letter>[A-Za-z])?",
                    re.ASCII)
LOCATION = re.compile(r"(?P<build>[^/:\s]+)/(?P<file>[^:\s]+):(?P<line>[1-9][0-9]*)", re.ASCII)
ADDENDUM_NAME = re.compile(r"ADDENDUM_([1-9][0-9]*)\.md", re.ASCII)
HEADING = re.compile(r" {0,3}#{1,6}[ \t]+(\S+)")
HEX64 = re.compile(r"[0-9a-f]{64}", re.ASCII)

# name: (exit code, kind, fixed message). One code per outcome.
OUTCOMES = {
    "pass": (0, "PASS", "the report satisfies every A6.6 rule; it may now be read"),
    "usage": (2, "ERROR", "usage: validate_diagnosis.py <specification-set folder ending in "
                          "simulation/diagnostics/a16/stage2_reader> <FREEZE_RECORD.json> <freeze record sha256, "
                          "64 lower-case hex digits> <DIAGNOSIS.json>"),
    "freeze_record": (3, "ERROR", "the freeze record is unreadable, not in sealed canonical form, or lacks a part "
                                  "the validator needs; the report was not judged"),
    "freeze_record_not_expected": (6, "ERROR", "the freeze record's sha256 is not the sha256 the validator was told "
                                               "to expect; the report was not judged"),
    "specification_set": (4, "ERROR", "a specification-set document is missing or differs from the freeze "
                                      "record's sha256; the report was not judged"),
    "sources": (5, "ERROR", "a file of a build's source list is missing or differs from the freeze record's "
                            "sha256; the report was not judged"),
    "internal": (9, "ERROR", "the validator failed internally; the report was not judged"),
    "report_unreadable": (10, "FAIL", "the report file cannot be read"),
    "report_not_utf8": (11, "FAIL", "the report is not UTF-8"),
    "report_not_json": (12, "FAIL", "the report is not one strict JSON document"),
    "report_duplicate_key": (13, "FAIL", "a JSON object in the report holds the same key twice"),
    "report_not_object": (14, "FAIL", "the report's top level is not a JSON object"),
    "field_missing": (15, "FAIL", "a required A6.6 field is absent"),
    "field_extra": (16, "FAIL", "a field outside A6.6's eight is present"),
    "field_type": (17, "FAIL", "a field's value has the wrong JSON type"),
    "element_type": (18, "FAIL", "a list field holds an element that is not a string"),
    "schema_value": (20, "FAIL", "schema is not a10-stage2-diagnosis-1"),
    "event_id_form": (21, "FAIL", "event_id is not E<yyyymmdd>-<n> with a real date and a canonical n"),
    "component_value": (22, "FAIL", "component is not A10, A6 or both"),
    "class_value": (23, "FAIL", "class holds an element that is not one of A6.4's class letters a to i"),
    "class_duplicate": (24, "FAIL", "class repeats a letter"),
    "presence_value": (25, "FAIL", "presence is not none, some, all or not_applicable"),
    "fields_value": (26, "FAIL", "fields_involved holds an element outside A6.6's set"),
    "fields_duplicate": (27, "FAIL", "fields_involved repeats an element"),
    "clause_form": (28, "FAIL", "specification_clause is not D:<n> or A<k>.<n>, optionally followed by one letter"),
    "clause_not_found": (29, "FAIL", "specification_clause does not exist in the specification set"),
    "location_form": (30, "FAIL", "code_location is not <build>/<file>:<line>"),
    "location_file": (31, "FAIL", "code_location names no file of the freeze record's source list"),
    "location_line": (32, "FAIL", "code_location's line is not present in that file"),
}


class Outcome(Exception):
    def __init__(self, name, field=None):
        Exception.__init__(self, name)
        self.name = name
        self.field = field


class _DuplicateKey(Exception):
    pass


class _Number(object):
    """Stands for any JSON number in the report. No field takes a number, so none is ever converted."""


def _pairs_without_duplicates(pairs):
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise _DuplicateKey()
        seen.add(key)
    return dict(pairs)


def _reject_constant(_name):
    raise ValueError("non-standard JSON constant")


def _number(_text):
    return _Number()


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    """v3.artifacts.canonical, restated in the standard library (artifacts.py:98-99 at 33816e9e)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("utf-8")


def digest(value):
    return sha256_hex(canonical(value))


def line_count(data):
    if not data:
        return 0
    newlines = data.count(b"\n")
    return newlines if data.endswith(b"\n") else newlines + 1


def clause_ids(data):
    """The first word of every Markdown heading outside fenced code, from a specification document's bytes."""
    found = set()
    fence = None
    for raw in data.decode("utf-8").split("\n"):
        line = raw[:-1] if raw.endswith("\r") else raw
        stripped = line.lstrip(" ")
        indented = len(line) - len(stripped) <= 3
        if fence is None:
            if indented and (stripped.startswith("```") or stripped.startswith("~~~")):
                fence = stripped[:3]
                continue
        else:
            if indented and stripped.startswith(fence):
                fence = None
            continue
        match = HEADING.match(line)
        if match:
            found.add(match.group(1))
    return found


def load_environment(spec_dir_arg, freeze_arg, expected_freeze_sha256, ctx):
    spec_dir = Path(spec_dir_arg)
    try:
        resolved = spec_dir.resolve()
        is_dir = resolved.is_dir()
    except (OSError, RuntimeError, ValueError):
        raise Outcome("usage")
    if not is_dir or tuple(resolved.parts[-4:]) != SPEC_DIR_SUFFIX:
        raise Outcome("usage")
    root = resolved.parents[3]

    # The freeze record: sealed canonical form, seal, schema.
    try:
        raw = Path(freeze_arg).read_bytes()
    except (OSError, ValueError):
        raise Outcome("freeze_record")
    ctx["freeze_record_sha256"] = sha256_hex(raw)
    if ctx["freeze_record_sha256"] != expected_freeze_sha256:
        raise Outcome("freeze_record_not_expected")
    try:
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs_without_duplicates,
                              parse_constant=_reject_constant)
        if not (isinstance(document, dict) and set(document) == {"payload", "sha256"}):
            raise Outcome("freeze_record")
        if canonical(document) + b"\n" != raw or digest(document["payload"]) != document["sha256"]:
            raise Outcome("freeze_record")
        payload = document["payload"]
        if payload.get("schema") != FREEZE_RECORD_SCHEMA:
            raise Outcome("freeze_record")
        spec = payload["specification_set"]
        documents = spec["documents"]
        if not (isinstance(documents, list) and documents):
            raise Outcome("freeze_record")
        for entry in documents:
            if not (isinstance(entry, dict) and set(entry) == {"name", "sha256"} and isinstance(entry["name"], str)
                    and isinstance(entry["sha256"], str) and HEX64.fullmatch(entry["sha256"])):
                raise Outcome("freeze_record")
            name = entry["name"]
            if not name or "/" in name or "\\" in name or name in (".", ".."):
                raise Outcome("freeze_record")
        names = [entry["name"] for entry in documents]
        if len(set(names)) != len(names) or DRAFT_NAME not in names:
            raise Outcome("freeze_record")
        if not isinstance(spec["digest"], str) or digest(documents) != spec["digest"]:
            raise Outcome("freeze_record")
        builds = {}
        for key in sorted(payload["readers"]):
            entry = payload["readers"][key]
            if not (isinstance(entry, dict) and "package" in entry):
                continue
            package = entry["package"]
            r_copy = package["r_copy"]
            if not (isinstance(key, str) and key and isinstance(r_copy, str) and r_copy.startswith("R/")):
                raise Outcome("freeze_record")
            folder = [part for part in r_copy[2:].split("/") if part]
            if not folder or any(part in (".", "..") or "\\" in part for part in folder):
                raise Outcome("freeze_record")
            files = {}
            for item in package["files"]:
                path, digest_hex = item["path"], item["sha256"]
                if not (isinstance(path, str) and path and isinstance(digest_hex, str) and HEX64.fullmatch(digest_hex)):
                    raise Outcome("freeze_record")
                parts = path.split("/")
                if any(part in ("", ".", "..") or "\\" in part for part in parts) or path in files:
                    raise Outcome("freeze_record")
                files[path] = digest_hex
            if not files:
                raise Outcome("freeze_record")
            builds[key] = (folder, files)
        if not builds:
            raise Outcome("freeze_record")
    except Outcome:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, _DuplicateKey):
        raise Outcome("freeze_record")
    ctx["specification_set_digest"] = spec["digest"]

    # The specification set, by the freeze record's sha256.
    texts = {}
    for entry in documents:
        try:
            data = (resolved / entry["name"]).read_bytes()
        except (OSError, ValueError):
            raise Outcome("specification_set")
        if sha256_hex(data) != entry["sha256"]:
            raise Outcome("specification_set")
        texts[entry["name"]] = data
    try:
        draft_lines = line_count(texts[DRAFT_NAME])
        headings = {}
        for name, data in texts.items():
            match = ADDENDUM_NAME.fullmatch(name)
            if match:
                headings[int(match.group(1))] = clause_ids(data)
    except UnicodeDecodeError:
        raise Outcome("specification_set")

    # Each build's source list, by the freeze record's sha256.
    lines = {}
    for key, (folder, files) in builds.items():
        base = root.joinpath(*folder)
        for path, digest_hex in files.items():
            try:
                data = base.joinpath(*path.split("/")).read_bytes()
            except (OSError, ValueError):
                raise Outcome("sources")
            if sha256_hex(data) != digest_hex:
                raise Outcome("sources")
            lines[(key, path)] = line_count(data)
    return {"draft_lines": draft_lines, "headings": headings, "lines": lines}


def check_report(report_arg, env, ctx):
    try:
        raw = Path(report_arg).read_bytes()
    except (OSError, ValueError):
        raise Outcome("report_unreadable")
    ctx["report_sha256"] = sha256_hex(raw)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Outcome("report_not_utf8")
    try:
        report = json.loads(text, object_pairs_hook=_pairs_without_duplicates, parse_constant=_reject_constant,
                            parse_int=_number, parse_float=_number)
    except _DuplicateKey:
        raise Outcome("report_duplicate_key")
    except (ValueError, RecursionError):
        raise Outcome("report_not_json")
    if not isinstance(report, dict):
        raise Outcome("report_not_object")

    # The exact field set.
    for field in FIELDS:
        if field not in report:
            raise Outcome("field_missing", field)
    if len(report) != len(FIELDS):
        raise Outcome("field_extra")

    # Types: every string field a JSON string, every list field a JSON array of strings.
    for field in FIELDS:
        wanted = list if field in LIST_FIELDS else str
        if not isinstance(report[field], wanted):
            raise Outcome("field_type", field)
    for field in LIST_FIELDS:
        if not all(isinstance(element, str) for element in report[field]):
            raise Outcome("element_type", field)

    # Content rules, in A6.6's order.
    if report["schema"] != REPORT_SCHEMA:
        raise Outcome("schema_value")

    match = EVENT_ID.fullmatch(report["event_id"])
    if not match:
        raise Outcome("event_id_form")
    try:
        datetime.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        raise Outcome("event_id_form")

    if report["component"] not in COMPONENTS:
        raise Outcome("component_value")

    if not all(letter in CLASS_LETTERS for letter in report["class"]):
        raise Outcome("class_value")
    if len(set(report["class"])) != len(report["class"]):
        raise Outcome("class_duplicate")

    if report["presence"] not in PRESENCE_VALUES:
        raise Outcome("presence_value")

    if not all(name in FIELDS_INVOLVED_SET for name in report["fields_involved"]):
        raise Outcome("fields_value")
    if len(set(report["fields_involved"])) != len(report["fields_involved"]):
        raise Outcome("fields_duplicate")

    clause = report["specification_clause"]
    match = CLAUSE.fullmatch(clause)
    if not match:
        raise Outcome("clause_form")
    if match.group("line") is not None:
        found = match.group("letter") is None and int(match.group("line")) <= env["draft_lines"]
    else:
        found = clause in env["headings"].get(int(match.group("k")), ())
    if not found:
        raise Outcome("clause_not_found")

    match = LOCATION.fullmatch(report["code_location"])
    if not match:
        raise Outcome("location_form")
    key = (match.group("build"), match.group("file"))
    if key not in env["lines"]:
        raise Outcome("location_file")
    if int(match.group("line")) > env["lines"][key]:
        raise Outcome("location_line")
    return "pass"


def finish(name, ctx, field=None):
    code, kind, message = OUTCOMES[name]
    parts = ["DIAGNOSIS_VALIDATION", kind, "code=%d" % code, "outcome=" + name]
    if field is not None and field in FIELDS:
        parts.append("field=" + field)
    for key in ("report_sha256", "validator_sha256", "freeze_record_sha256", "specification_set_digest"):
        parts.append("%s=%s" % (key, ctx.get(key, "none")))
    out = (" ".join(parts) + "\n" + message + "\n").encode("ascii")
    stream = getattr(sys.stdout, "buffer", None)
    if stream is not None:
        stream.write(out)
        stream.flush()
    else:
        sys.stdout.write(out.decode("ascii"))
        sys.stdout.flush()
    return code


def main(argv):
    ctx = {"report_sha256": "none", "validator_sha256": "none", "freeze_record_sha256": "none",
           "specification_set_digest": "none"}
    try:
        try:
            ctx["validator_sha256"] = sha256_hex(Path(__file__).read_bytes())
        except (OSError, NameError, ValueError):
            pass
        if len(argv) != 4 or not HEX64.fullmatch(argv[2]):
            return finish("usage", ctx)
        env = load_environment(argv[0], argv[1], argv[2], ctx)
        return finish(check_report(argv[3], env, ctx), ctx)
    except Outcome as outcome:
        if outcome.name in OUTCOMES and OUTCOMES[outcome.name][1] == "ERROR":
            ctx["report_sha256"] = "none"
        return finish(outcome.name, ctx, outcome.field)
    except BaseException:
        ctx["report_sha256"] = "none"
        return finish("internal", ctx)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

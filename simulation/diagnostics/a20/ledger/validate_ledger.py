#!/usr/bin/env python3
"""Validate A20 ledger records: A20 items 2, 4 and 8, coherence decisions F-05, F-11, F-12 and F-13
(with question 4), and the placements of Amendment A20.1.

Standard library only. It reads only the record files it is given and the schema files beside it. It never
opens the claims register, a reading output, a table or a label record, and it imports no repository code.
Messages name files, JSON paths, identifiers and rules. They never echo a document's values.

Usage:
  python -I -B validate_ledger.py check [--fixture] [--complete] FILE [FILE ...]
  python -I -B validate_ledger.py seal PAYLOAD_JSON OUT_FILE
  python -I -B validate_ledger.py variant-keys
  python -I -B validate_ledger.py render-limitations LEDGER_FILE CLAIM_ID
  python -I -B validate_ledger.py mirror-check LEDGER_FILE CLAIM_ID NOTES_FILE

Exit status 0 means no error was found in what was checked. Bindings to records that were not supplied
are listed as UNCHECKED; with --complete they are errors.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA_DIR = HERE / "schemas"
LEDGER_REPO_PREFIX = "simulation/diagnostics/a20/ledger/"
SCHEMA_REPO_PREFIX = LEDGER_REPO_PREFIX + "schemas/"
# Committed beside this validator. Both ledgers bind them by path and SHA-256 (F-11).
COMMITTED_FILES = {"treatment_rules": "TREATMENT_RULES.md", "mapping_procedure": "CLASS_MAPPING_PROCEDURE.md"}

RECORD_FILES = {
    "a20-assessment-record-1": "a20_assessment_record.schema.json",
    "a20-share-record-1": "a20_share_record.schema.json",
    "a20-claims-ledger-1": "a20_claims_ledger.schema.json",
    "a20-class-claims-ledger-1": "class_claims_ledger.schema.json",
    "a20-class-side-status-record-1": "class_side_status_record.schema.json",
    "a20-field-verification-record-1": "field_verification_record.schema.json",
    "a20-status-approval-list-1": "status_approval_list.schema.json",
}

# ---------------------------------------------------------------- registered constants
# The stage 2 A6 component's quantity keys, as the frozen reader B's registry forms them
# (reading_stage2_b/registry.py, quantity_keys) and as Addendum 8 counts them (A8.5: 54 in A6).
R1_GRID = (0.055, 0.056, 0.057, 0.058, 0.059, 0.06, 0.062, 0.064, 0.066)
SIGMA_GRID = (0.059, 0.06, 0.062, 0.064, 0.066)
ALPHAS = (0.5, 0.75, 1.0, 1.25, 1.5)
VARIANT_ARMS = {"crowding": R1_GRID, "sigma_squared_x10": SIGMA_GRID, "sigma_squared_x0.1": SIGMA_GRID}
CAPSTAR_ARMS = ("crowding",)
VARIANT_FAMILIES = tuple(VARIANT_ARMS)
ARM_NAMES = {
    "crowding": ("crowding",),
    "sigma_squared_x10": ("sigma_squared_x10", "σ0² x10", "σ0² ×10", "sigma0^2 x10"),
    "sigma_squared_x0.1": ("sigma_squared_x0.1", "σ0² x0.1", "σ0² ×0.1", "sigma0^2 x0.1"),
}


def variant_quantities():
    """Every A6 stage 2 quantity key, mapped to (arm, kind)."""
    keys = {}
    for arm, grid in VARIANT_ARMS.items():
        keys["A6.boundary.%s" % arm] = (arm, "boundary")
        keys["A6.boundary_point.%s" % arm] = (arm, "boundary_point")
        for rr in grid:
            keys["A6.survival.%s.%r" % (arm, rr)] = (arm, "survival")
            keys["A6.survival_difference.%s.%r" % (arm, rr)] = (arm, "survival_difference")
        if arm in CAPSTAR_ARMS:
            for a in ALPHAS:
                keys["A6.capstar.%s.%r" % (arm, a)] = (arm, "capstar")
                keys["A6.capstar_point.%s.%r" % (arm, a)] = (arm, "capstar_point")
    return keys


VARIANT_KEYS = variant_quantities()
assert len(VARIANT_KEYS) == 54, "A8.5 counts 54 A6 quantity keys"
VERDICT_KINDS = ("boundary", "capstar")


def sides_for(kind):
    return ("arm",) if kind == "survival" else ("arm", "nominal")


EMPIRICAL_TYPES = {"simulation_run", "registered_reading", "comparison_verdict", "prediction_outcome",
                   "descriptive_controller_diagnostic", "realized_table_validation_count",
                   "exploratory_run_output"}
PROOF_STATUSES = {"proven", "proven_conditional"}
NOT_ASSESSED = "not assessed"
VIOLATION = "assessed, violation disclosed"
CLEAN = "assessed, no violation in looked-up rows"
FAILED = "incomplete or failed"

A20_LIMITATIONS = tuple("A20-L%d" % n for n in range(1, 7))
F01_CONTROLLER = tuple("F01-B%d" % n for n in range(2, 7))
F01_OFFLINE = ("F01-B2", "F01-B4", "F01-B3-INTERVAL")
CONTROLLER_CLASSES = {"C1", "C2", "C3", "C4a", "C4b", "C4c", "C7a", "C7b", "EXP-A10"}
PER_SIDE_CLASSES = {"C1", "C2", "C3", "C4a", "C4b", "C7a", "C7b"}
PROOF_CLASSES = {"C5", "C6a", "C6b"}
ADDRESSED_RULES = ("Q0", "F-01", "F-02", "F-03", "F-04", "F-05", "F-06", "F-07", "F-08", "F-09", "F-11",
                   "F-12", "F-13", "F-14", "A20.1")
R4_STATEMENTS = ("RW-R4-NO-LABELS", "RW-R4-EMPTY-DISCLOSURE", "RW-R4-MAPPING", "RW-R4-HISTORICAL-SCOPE")

FULL_LIST_UNITS = {"table", "figure with caption", "abstract", "summary", "README", "site summary",
                   "derivative summary", "separately released excerpt"}
NO_PLAIN_WORDS_UNITS = {"front limitations section", "appendix"}

# A20 item 6 and F-07: wording that must not appear in released or ledger text.
ERRATA_PATTERNS = (
    re.compile(r"each\s+holds?\s+at\s+0\.95", re.IGNORECASE),
    re.compile(r"family[\s-]?wise\s+error\s+is\s+at\s+most\s+0\.05", re.IGNORECASE),
)
CROWDING_PHRASE = "is a sensitivity, not robustness"
ROBUST_PHRASE = "implemented approximate-table controller"
UNRESOLVED_PHRASE = "not resolved at the registered seeds"

# Frozen stage 2 reader fields (D:501-521; A1.5; A2.7; A8.5; A9.1; A9.2) and the uses A20 item 1 permits.
_FAMILY = r"(?:nominal|sqrt|crowding|sigma_squared_x10|sigma_squared_x0\.1)"
_Q = r"(?:A10arm|A6)\.(?:boundary|boundary_point|capstar|capstar_point|survival|survival_difference)\.[a-z0-9_.]+"
_INCIDENCE = {"A13/A16 availability and admission"}
_VALUE = {"frozen value", "availability"}
STAGE2_FIELDS = (
    ("disclosure.<quantity>", r"^disclosure\." + _Q + "$",
     {"nominal-side A5 disclosure", "labelled-side A5 disclosure"}),
    ("incidence.<quantity>", r"^incidence\." + _Q + "$", _INCIDENCE),
    ("incidence_status.<quantity>", r"^incidence_status\." + _Q + "$", _INCIDENCE),
    ("incidence_counts.<quantity>", r"^incidence_counts\." + _Q + "$", _INCIDENCE),
    ("family.<name>.status", r"^family\." + _FAMILY + r"\.status$", {"availability"}),
    ("family.<name>.labels", r"^family\." + _FAMILY + r"\.labels$", {"frozen input policy"}),
    ("family.<name>.admission", r"^family\." + _FAMILY + r"\.admission$", _INCIDENCE),
    ("family_error.<name>.statement", r"^family_error\." + _FAMILY + r"\.statement$",
     {"plain-tier error statement"}),
    ("family_error.<name>.<parameter>",
     r"^family_error\." + _FAMILY + r"\.(?:P|M|alpha|E|E2|extension_error_bound|tests_round1|tests_round2)$",
     {"plain-tier error statement"}),
    ("label.comparator", r"^label\.comparator$", {"comparator provenance label"}),
    ("family_size.<F>", r"^family_size\.(?:A10arm|A6)$", {"family size"}),
    ("<F>.boundary.<arm>", r"^(?:A10arm|A6)\.boundary\.[a-z0-9_.]+$",
     {"registered verdict", "frozen value", "nominal level", "availability"}),
    ("<F>.capstar.<arm>.<a>", r"^(?:A10arm|A6)\.capstar\.[a-z0-9_.]+$",
     {"registered verdict", "frozen value", "nominal level", "availability"}),
    ("<F>.boundary_point.<arm>", r"^(?:A10arm|A6)\.boundary_point\.[a-z0-9_.]+$", _VALUE),
    ("<F>.capstar_point.<arm>.<a>", r"^(?:A10arm|A6)\.capstar_point\.[a-z0-9_.]+$", _VALUE),
    ("<F>.survival.<arm>.<rr>", r"^(?:A10arm|A6)\.survival\.[a-z0-9_.]+$", _VALUE),
    ("<F>.survival_difference.<arm>.<rr>", r"^(?:A10arm|A6)\.survival_difference\.[a-z0-9_.]+$", _VALUE),
)
STAGE2_READERS = {"stage2-A", "stage2-B"}

# ---------------------------------------------------------------- sealing


def canonical(value):
    """v3.artifacts.canonical: sorted keys, compact separators, ASCII, no NaN or infinity."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def sealed_bytes(payload):
    return canonical({"payload": payload, "sha256": digest(payload)}) + b"\n"


def _pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate JSON key %r" % key)
        out[key] = value
    return out


def _no_constant(name):
    raise ValueError("non-finite JSON number")


def loads_strict(text):
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=_no_constant)


def parse_utc(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- JSON Schema subset

ANNOTATION_KEYWORDS = {"$schema", "$id", "$defs", "title", "description"}
ASSERTION_KEYWORDS = {"$ref", "type", "enum", "const", "properties", "required", "additionalProperties",
                      "items", "minItems", "maxItems", "uniqueItems", "minLength", "pattern", "minimum",
                      "maximum", "oneOf", "anyOf", "allOf", "not", "format"}
FORMATS = {"utc-seconds"}


def json_equal(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def _type_ok(value, name):
    if name == "null":
        return value is None
    if name == "boolean":
        return isinstance(value, bool)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "string":
        return isinstance(value, str)
    if name == "array":
        return isinstance(value, list)
    if name == "object":
        return isinstance(value, dict)
    raise ValueError("unknown type name")


class SchemaSet:
    """The ledger schemas, loaded strictly. A keyword this validator does not implement is refused."""

    def __init__(self, directory=SCHEMA_DIR):
        self.directory = Path(directory)
        self.docs, self.files = {}, {}
        for path in sorted(self.directory.glob("*.schema.json")):
            doc = loads_strict(path.read_text(encoding="utf-8"))
            self._check(doc, path.name)
            if doc.get("$id") in self.docs:
                raise ValueError("duplicate $id in %s" % path.name)
            self.docs[doc["$id"]] = doc
            self.files[path.name] = (doc, hashlib.sha256(path.read_bytes()).hexdigest())
        for schema_id, name in RECORD_FILES.items():
            if name not in self.files:
                raise ValueError("schema file missing: %s" % name)

    def _check(self, node, where):
        if not isinstance(node, dict):
            raise ValueError("%s: a schema must be an object" % where)
        for key, value in node.items():
            if key not in ANNOTATION_KEYWORDS | ASSERTION_KEYWORDS:
                raise ValueError("%s: unsupported schema keyword %s" % (where, key))
            if key in ("properties", "$defs"):
                for name, sub in value.items():
                    self._check(sub, where + "/" + key + "/" + name)
            elif key in ("items", "not") or (key == "additionalProperties" and isinstance(value, dict)):
                self._check(value, where + "/" + key)
            elif key in ("oneOf", "anyOf", "allOf"):
                for n, sub in enumerate(value):
                    self._check(sub, "%s/%s/%d" % (where, key, n))
            elif key == "format" and value not in FORMATS:
                raise ValueError("%s: unsupported format %s" % (where, value))

    def resolve(self, ref, base):
        doc_id, _, fragment = ref.partition("#")
        doc_id = doc_id or base
        node = self.docs[doc_id]
        for part in [p for p in fragment.split("/") if p]:
            node = node[part.replace("~1", "/").replace("~0", "~")]
        return node, doc_id

    def validate(self, value, schema_file):
        doc, _ = self.files[schema_file]
        errors = []
        self._validate(value, doc, doc["$id"], "$", errors)
        return errors

    def _validate(self, value, schema, base, path, errors):
        if "$ref" in schema:
            target, target_base = self.resolve(schema["$ref"], base)
            self._validate(value, target, target_base, path, errors)
        if "type" in schema:
            names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
            if not any(_type_ok(value, n) for n in names):
                errors.append("%s: wrong JSON type" % path)
                return
        if "const" in schema and not json_equal(value, schema["const"]):
            errors.append("%s: differs from the required constant" % path)
        if "enum" in schema and not any(json_equal(value, e) for e in schema["enum"]):
            errors.append("%s: not one of the allowed values" % path)
        if isinstance(value, str):
            if len(value) < schema.get("minLength", 0):
                errors.append("%s: too short" % path)
            if "pattern" in schema and not re.search(schema["pattern"], value):
                errors.append("%s: does not match the required pattern" % path)
            if schema.get("format") == "utc-seconds":
                try:
                    parse_utc(value)
                except ValueError:
                    errors.append("%s: not a UTC time in YYYY-MM-DDTHH:MM:SSZ form" % path)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in schema and value < schema["minimum"]:
                errors.append("%s: below the minimum" % path)
            if "maximum" in schema and value > schema["maximum"]:
                errors.append("%s: above the maximum" % path)
        if isinstance(value, list):
            if len(value) < schema.get("minItems", 0):
                errors.append("%s: too few items" % path)
            if "maxItems" in schema and len(value) > schema["maxItems"]:
                errors.append("%s: too many items" % path)
            if schema.get("uniqueItems"):
                for i in range(len(value)):
                    if any(json_equal(value[i], value[j]) for j in range(i)):
                        errors.append("%s: duplicate items" % path)
                        break
            if "items" in schema:
                for n, item in enumerate(value):
                    self._validate(item, schema["items"], base, "%s[%d]" % (path, n), errors)
        if isinstance(value, dict):
            for key in schema.get("required", []):
                if key not in value:
                    errors.append("%s: missing required key %s" % (path, key))
            props = schema.get("properties", {})
            for key, item in value.items():
                if key in props:
                    self._validate(item, props[key], base, "%s.%s" % (path, key), errors)
                elif schema.get("additionalProperties") is False:
                    errors.append("%s: key not allowed: %s" % (path, key))
                elif isinstance(schema.get("additionalProperties"), dict):
                    self._validate(item, schema["additionalProperties"], base, "%s.%s" % (path, key), errors)
        for keyword in ("oneOf", "anyOf", "allOf"):
            if keyword not in schema:
                continue
            results = []
            for sub in schema[keyword]:
                sub_errors = []
                self._validate(value, sub, base, path, sub_errors)
                results.append(sub_errors)
            passed = sum(1 for r in results if not r)
            if keyword == "allOf":
                for r in results:
                    errors.extend(r)
            elif keyword == "anyOf" and passed == 0:
                errors.append("%s: matches none of the alternatives" % path)
            elif keyword == "oneOf" and passed != 1:
                if passed == 0 and value is not None:
                    non_null = [r for sub, r in zip(schema[keyword], results) if sub != {"type": "null"}]
                    if len(non_null) == 1:
                        errors.extend(non_null[0])
                        continue
                errors.append("%s: must match exactly one alternative, matches %d" % (path, passed))
        if "not" in schema:
            sub_errors = []
            self._validate(value, schema["not"], base, path, sub_errors)
            if not sub_errors:
                errors.append("%s: matches a forbidden form" % path)


# ---------------------------------------------------------------- documents


class Document:
    def __init__(self, path, raw, envelope):
        self.path = Path(path)
        self.raw = raw
        self.envelope = envelope
        self.payload = envelope.get("payload") if isinstance(envelope, dict) else None
        self.file_sha256 = hashlib.sha256(raw).hexdigest()
        self.schema = self.payload.get("schema") if isinstance(self.payload, dict) else None

    @property
    def seal(self):
        return self.envelope.get("sha256")

    @property
    def name(self):
        return self.path.name


class Report:
    def __init__(self):
        self.errors, self.unchecked = [], []

    def error(self, where, message):
        self.errors.append("%s: %s" % (where, message))

    def note_unchecked(self, where, message):
        self.unchecked.append("%s: %s" % (where, message))


def load_document(path, report):
    path = Path(path)
    try:
        raw = path.read_bytes()
        envelope = loads_strict(raw.decode("utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        report.error(path.name, "cannot be read as strict JSON (%s)" % type(exc).__name__)
        return None
    doc = Document(path, raw, envelope)
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "sha256"}:
        report.error(doc.name, "envelope must hold exactly payload and sha256")
        return None
    if not isinstance(doc.payload, dict):
        report.error(doc.name, "payload must be an object")
        return None
    try:
        expected = sealed_bytes(doc.payload)
    except ValueError:
        report.error(doc.name, "payload cannot be canonicalised")
        return None
    if envelope["sha256"] != digest(doc.payload):
        report.error(doc.name, "seal does not verify: sha256 differs from the payload digest")
    if raw != expected:
        report.error(doc.name, "file is not in sealed canonical form (canonical envelope plus one LF)")
    return doc


# ---------------------------------------------------------------- per-record checks


def check_header(doc, report, fixture, schemas):
    p, where = doc.payload, doc.name
    if p.get("fixture") is not fixture:
        report.error(where, "fixture flag does not match the mode (fixture documents only with --fixture)")
    if (p.get("record_version") == 1) != (p.get("previous_version") is None):
        report.error(where, "record_version 1 exactly when previous_version is null")
    prev = p.get("previous_version")
    if isinstance(prev, dict) and prev.get("record_version") != p.get("record_version", 0) - 1:
        report.error(where, "previous_version must be the immediately preceding version")
    binding = p.get("schema_binding") or {}
    expected_file = RECORD_FILES.get(doc.schema)
    if expected_file and binding.get("path") != SCHEMA_REPO_PREFIX + expected_file:
        report.error(where, "schema_binding.path must name %s%s" % (SCHEMA_REPO_PREFIX, expected_file))
    if expected_file and not fixture and binding.get("sha256") != schemas.files[expected_file][1]:
        report.error(where, "schema_binding.sha256 differs from the schema file this validator holds")
    if doc.schema in ("a20-claims-ledger-1", "a20-class-claims-ledger-1"):
        for key, name in COMMITTED_FILES.items():
            bound = p["bindings"][key]
            if bound["path"] != LEDGER_REPO_PREFIX + name:
                report.error(where, "bindings.%s.path must name %s%s" % (key, LEDGER_REPO_PREFIX, name))
            if not fixture and bound["sha256"] != _committed_sha256(name):
                report.error(where, "bindings.%s.sha256 differs from the committed %s beside this validator, or "
                                    "that file cannot be read" % (key, name))


def _committed_sha256(name):
    """SHA-256 of a committed file beside this validator, or None if it cannot be read."""
    try:
        return hashlib.sha256((HERE / name).read_bytes()).hexdigest()
    except OSError:
        return None


def _entries_by_id(entries, report, where, prefix):
    out = {}
    for n, e in enumerate(entries):
        eid = e.get("entry_id")
        if not eid.startswith(prefix):
            report.error(where, "entries[%d]: entry_id must start with %s" % (n, prefix))
        if eid in out:
            report.error(where, "duplicate entry_id %s" % eid)
        out[eid] = e
    return out


def _check_side_entry(e, report, where, variant_regime, family_records, lookup_sets):
    eid, status, avail = e["entry_id"], e["status"], e["availability"]
    w = "%s %s" % (where, eid)
    if avail["state"] == "not run":
        if e["side"] != "arm":
            report.error(w, "only an arm side can be not run; the nominal family keeps its own availability")
        if status is not None or e["reason"] is not None:
            report.error(w, "a not-run side has no assessment status (A20 line 27)")
        if avail["registered_reason"] is None:
            report.error(w, "a not-run side needs its registered reason")
        if e["annotations"] or e["violations"] or e["accepted_record"] is not None:
            report.error(w, "a not-run side carries no annotation, violation or accepted record")
    else:
        if status is None:
            report.error(w, "a side that ran has exactly one assessment status (A20 line 29)")
        if avail["registered_reason"] is not None:
            report.error(w, "registered_reason applies only to a not-run side")
        if e["bindings"]["lookup_set_id"] is None:
            report.error(w, "a side that ran needs its configured lookup-set identity")
    if status in (VIOLATION, CLEAN):
        if e["accepted_record"] is None:
            report.error(w, "an assessed status needs an accepted record (A20 lines 30 and 36)")
        if e["reason"] is not None:
            report.error(w, "an assessed status carries no not-assessed reason")
    if status == VIOLATION and not e["violations"]:
        report.error(w, "violation disclosed needs the violating rows, cells and exposure")
    if status != VIOLATION and e["violations"]:
        report.error(w, "violations are listed only under assessed, violation disclosed")
    if status != CLEAN and e["annotations"]:
        report.error(w, "annotations attach only to assessed, no violation in looked-up rows (A20 line 38)")
    if status == FAILED:
        phase = e["phase"]
        if phase is None or phase["state"] is None:
            report.error(w, "incomplete or failed needs the phase and its state (A20 line 31)")
        if e["accepted_record"] is not None or e["reason"] is not None:
            report.error(w, "incomplete or failed carries no accepted record and no not-assessed reason")
    if status == NOT_ASSESSED:
        if e["reason"] is None:
            report.error(w, "not assessed needs its reason (A20 line 32)")
        if e["accepted_record"] is not None:
            report.error(w, "not assessed carries no accepted record")
        if e["reason"] == "commissioned, with preparation not yet begun":
            if e["phase"] is None or e["phase"]["state"] is not None:
                report.error(w, "commissioned, with preparation not yet begun names the phase with no state")
        elif e["phase"] is not None:
            report.error(w, "not assessed carries a phase only when commissioned, with preparation not yet begun")
        if e["reason"] == "exempt under A16":
            if not variant_regime or e["side"] != "arm" or e["family"] not in VARIANT_FAMILIES:
                report.error(w, "exempt under A16 applies only to a variant family's arm side")
    history = e["status_history"]
    if any(h["status"] == FAILED for h in history) and status == NOT_ASSESSED:
        report.error(w, "a side once incomplete or failed is never reclassified as not assessed (A20 line 34)")
    if history and status is not None and history[-1]["status"] != status:
        report.error(w, "the last status_history item must equal the current status")
    for n in range(1, len(history)):
        if parse_utc(history[n]["from_utc"]) < parse_utc(history[n - 1]["from_utc"]):
            report.error(w, "status_history must be in time order")
    rec = e["accepted_record"]
    if rec is not None:
        if rec["bound_table_sha256"] != e["bindings"]["table_sha256"]:
            report.error(w, "accepted record is not bound to this side's published table")
        if rec["bound_calibration_sha256"] != e["bindings"]["calibration_sha256"]:
            report.error(w, "accepted record is not bound to this side's calibration")
        if variant_regime and e["family"] in VARIANT_FAMILIES and rec["item7_confirmatory"] is not True:
            report.error(w, "label work on a published variant family needs item 7 confirmatory standing")
    fam = family_records.get(e["family"])
    if fam is None:
        report.error(w, "family has no shared family record")
    else:
        if fam["availability"]["state"] != avail["state"]:
            report.error(w, "availability differs from the shared family record")
        if e["phase"] is not None and not any(json_equal(e["phase"], ph) for ph in fam["phases"]):
            report.error(w, "the side's phase is not among the shared family record's phases (A20 line 31)")
        for key in ("table_sha256", "table_seal", "calibration_sha256", "calibration_seal"):
            if fam[key] != e["bindings"][key]:
                report.error(w, "bindings.%s differs from the shared family record" % key)
        if rec is not None and not any(json_equal(rec, r) for r in fam["accepted_a5_records"]):
            report.error(w, "accepted record is not among the family record's accepted A5 records")
        if avail["state"] == "run":
            applicable = [r for r in fam["accepted_a5_records"]
                          if r["bound_table_sha256"] == e["bindings"]["table_sha256"]]
            begun = [ph for ph in fam["phases"] if ph["state"] is not None]
            if applicable and status not in (VIOLATION, CLEAN):
                report.error(w, "an accepted record covers this family's published table, so rule 1 assigns an "
                                "assessed status (A20 line 30)")
            elif not applicable and begun and status != FAILED:
                report.error(w, "a commissioned phase has begun with no accepted record, so rule 2 assigns "
                                "incomplete or failed (A20 line 31)")
    lsid = e["bindings"]["lookup_set_id"]
    if lsid is not None:
        ls = lookup_sets.get(lsid)
        if ls is None:
            report.error(w, "lookup_set_id does not resolve")
        elif (ls["quantity"], ls["side"], ls["family"]) != (e["quantity"], e["side"], e["family"]):
            report.error(w, "lookup set belongs to another quantity, side or family")


def expected_headline(arm_status, nominal_status):
    statuses = (arm_status, nominal_status)
    if VIOLATION in statuses:
        return "violation disclosed"
    if FAILED in statuses:
        return "incomplete or failed"
    if NOT_ASSESSED in statuses:
        return "not assessed"
    return "no violation in looked-up rows"


def _check_comparisons(p, entries, two_sided, report, where):
    seen = {}
    for c in p["comparisons"]:
        q = c["quantity"]
        if q in seen:
            report.error(where, "duplicate combined headline for %s" % q)
        seen[q] = c
        if q not in two_sided:
            report.error(where, "combined headline for a quantity that is not two-sided: %s" % q)
            continue
        arm, nom = entries.get(c["arm_entry_id"]), entries.get(c["nominal_entry_id"])
        if arm is None or nom is None or arm["quantity"] != q or nom["quantity"] != q \
                or arm["side"] != "arm" or nom["side"] != "nominal":
            report.error(where, "headline for %s must reference its own arm and nominal entries" % q)
            continue
        if arm["availability"]["state"] == "not run":
            if c["headline"] is not None:
                report.error(where, "%s: a comparison that did not run receives no combined headline" % q)
        elif c["headline"] != expected_headline(arm["status"], nom["status"]):
            report.error(where, "%s: combined headline does not follow A20 lines 42 to 46" % q)
    for q in two_sided:
        if q not in seen:
            report.error(where, "missing combined headline record for %s" % q)


def check_assessment_record(doc, report):
    p, where = doc.payload, doc.name
    families = {}
    for f in p["families"]:
        if f["family"] in families:
            report.error(where, "duplicate family record %s" % f["family"])
        families[f["family"]] = f
    lookup_sets = {}
    for ls in p["lookup_sets"]:
        if ls["lookup_set_id"] in lookup_sets:
            report.error(where, "duplicate lookup_set_id %s" % ls["lookup_set_id"])
        lookup_sets[ls["lookup_set_id"]] = ls
    entries = _entries_by_id(p["entries"], report, where, "AS-")
    found = {}
    for e in entries.values():
        q = e["quantity"]
        if q not in VARIANT_KEYS:
            report.error(where, "%s: quantity is not an A6 stage 2 quantity key" % e["entry_id"])
            continue
        arm, kind = VARIANT_KEYS[q]
        if e["side"] not in sides_for(kind):
            report.error(where, "%s: %s has no %s side" % (e["entry_id"], q, e["side"]))
        expected_family = arm if e["side"] == "arm" else "nominal"
        if e["family"] != expected_family:
            report.error(where, "%s: side family must be %s" % (e["entry_id"], expected_family))
        if (q, e["side"]) in found:
            report.error(where, "two entries for %s %s side" % (q, e["side"]))
        found[(q, e["side"])] = e
        _check_side_entry(e, report, where, True, families, lookup_sets)
    for q, (arm, kind) in VARIANT_KEYS.items():
        for side in sides_for(kind):
            if (q, side) not in found:
                report.error(where, "missing entry for %s %s side (A20 line 50)" % (q, side))
    by_arm = {}
    for (q, side), e in found.items():
        if side == "arm":
            by_arm.setdefault(VARIANT_KEYS[q][0], set()).add(e["availability"]["state"])
    for arm, states in by_arm.items():
        if len(states) > 1:
            report.error(where, "arm %s is recorded both run and not run" % arm)
    two_sided = {q for q, (arm, kind) in VARIANT_KEYS.items() if kind != "survival"}
    _check_comparisons(p, entries, two_sided, report, where)


def check_class_side_record(doc, report):
    p, where = doc.payload, doc.name
    results = {}
    for r in p["results"]:
        if r["result_id"] in results:
            report.error(where, "duplicate result %s" % r["result_id"])
        results[r["result_id"]] = r
    families = {f["family"]: f for f in p["families"]}
    lookup_sets = {ls["lookup_set_id"]: ls for ls in p["lookup_sets"]}
    entries = _entries_by_id(p["entries"], report, where, "CS-")
    found = {}
    for e in entries.values():
        r = results.get(e["quantity"])
        if r is None:
            report.error(where, "%s: quantity is not a listed result" % e["entry_id"])
            continue
        if not r["two_sided"] and e["side"] != "arm":
            report.error(where, "%s: a one-sided result has only its own side" % e["entry_id"])
        if (e["quantity"], e["side"]) in found:
            report.error(where, "two entries for one result side: %s" % e["entry_id"])
        found[(e["quantity"], e["side"])] = e
        if r["class"] == "C7a":
            if e["reason"] == "exempt under A16":
                report.error(where, "%s: an R4-era arm cites the historical A6 no-label policy, not the A16 "
                                    "exemption (F-04)" % e["entry_id"])
            if e["status"] == NOT_ASSESSED and e["policy_note"] != "historical A6 no-label policy" \
                    and e["side"] == "arm":
                report.error(where, "%s: identify the historical A6 no-label policy (F-04)" % e["entry_id"])
        _check_side_entry(e, report, where, False, families, lookup_sets)
    for rid, r in results.items():
        for side in (("arm", "nominal") if r["two_sided"] else ("arm",)):
            if (rid, side) not in found:
                report.error(where, "missing %s side for result %s (F-05 clause 2)" % (side, rid))
    _check_comparisons(p, entries, {rid for rid, r in results.items() if r["two_sided"]}, report, where)


def check_share_record(doc, report):
    p, where = doc.payload, doc.name
    if parse_utc(p["computed_utc"]) < parse_utc(p["opening_go_utc"]):
        report.error(where, "shares are computed only at or after the opening go (A20 line 74)")
    fams = {}
    for n, f in enumerate(p["family_shares"]):
        if f["family"] in fams:
            report.error(where, "duplicate family share %s" % f["family"])
        fams[f["family"]] = f
        _check_share_value(f, report, "%s family_shares[%d]" % (where, n), None)
    for fam in VARIANT_FAMILIES:
        if fam not in fams:
            report.error(where, "missing family primary-source FV share for %s" % fam)
    rows = {}
    for n, s in enumerate(p["row_shares"]):
        w = "%s row_shares[%d]" % (where, n)
        q = s["quantity"]
        if q not in VARIANT_KEYS:
            report.error(w, "quantity is not an A6 stage 2 quantity key")
            continue
        arm, kind = VARIANT_KEYS[q]
        if s["side"] not in sides_for(kind):
            report.error(w, "quantity has no such side")
        if s["family"] != (arm if s["side"] == "arm" else "nominal"):
            report.error(w, "family does not match the side")
        if (q, s["side"]) in rows:
            report.error(w, "two shares for one side; sides are never pooled or repeated")
        rows[(q, s["side"])] = s
        _check_share_value(s, report, w, s.get("unavailable_configured_rows"))
        if s["state"] == "available" and (s["lookup_set_id"] is None or s["configured_row_keys_sha256"] is None):
            report.error(w, "an available configured-row share binds its lookup set")
    for q, (arm, kind) in VARIANT_KEYS.items():
        for side in sides_for(kind):
            if (q, side) not in rows:
                report.error(where, "missing configured-row share for %s %s side (A20 line 72)" % (q, side))


def _check_share_value(s, report, w, unavailable_rows):
    state = s["state"]
    if state == "available":
        num, den = s["numerator"], s["denominator"]
        if num is None or den is None or den <= 0 or num > den:
            report.error(w, "an available share needs integer numerator <= positive denominator")
        elif s["value"] is None or s["value"] != num / den:
            report.error(w, "value must equal numerator / denominator exactly")
        if unavailable_rows is not None and num is not None and den is not None and num + unavailable_rows > den:
            report.error(w, "unavailable configured rows stay in the denominator")
        if s["reason"] is not None:
            report.error(w, "an available share carries no reason")
    else:
        if s["value"] is not None or s["numerator"] is not None:
            report.error(w, "an unavailable or not-applicable share has no value; it is never zero")
        if s["reason"] is None:
            report.error(w, "an unavailable or not-applicable share needs its reason")
        if state == "not applicable" and s["denominator"] not in (None, 0):
            report.error(w, "not applicable is for an empty set or an arm that did not run")


def check_field_verification_record(doc, report):
    p, where = doc.payload, doc.name
    seen = set()
    for e in p["entries"]:
        w = "%s %s" % (where, e["verification_id"])
        if e["verification_id"] in seen:
            report.error(w, "duplicate verification_id")
        seen.add(e["verification_id"])
        if (e["result"] == "verified") != bool(e["permitted_uses"]):
            report.error(w, "only a verified field has permitted uses, and a verified field names them")
        if not e["independent_of"] or e["verifier"]["role"] in e["independent_of"]:
            report.error(w, "the verifier is independent of the named roles and names at least one")
        if e["reader"]["name"] in STAGE2_READERS and not any(r[0] == e["field_pattern"] for r in STAGE2_FIELDS):
            report.error(w, "field_pattern is not a frozen stage 2 reader field form")
        # Item 1's scope follows the field form, whatever the reader label.
        name, allowed = _pattern_rule(e["field_pattern"])
        if name is not None and not set(e["permitted_uses"]) <= allowed:
            report.error(w, "permitted uses exceed A20 item 1's scope for this field")


def _limitations_index(claim, report, w):
    index = {}
    for lim in claim["limitations"]:
        if lim["id"] in index:
            report.error(w, "duplicate limitation %s" % lim["id"])
        index[lim["id"]] = lim
        if lim["applies"]:
            if not lim["text"].strip() or lim["inapplicable_reason"] is not None:
                report.error(w, "%s: an applicable limitation has text and no inapplicability reason" % lim["id"])
            if "\n" in lim["text"] or "\r" in lim["text"]:
                report.error(w, "%s: limitation text is one line, so the register mirror is exact" % lim["id"])
        elif lim["inapplicable_reason"] is None:
            report.error(w, "%s: an inapplicable limitation records its reason" % lim["id"])
    return index


def _require_limitations(index, required, report, w):
    for lid in required:
        if lid not in index:
            report.error(w, "limitation %s is neither stated nor recorded as inapplicable" % lid)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def _check_common_claim(claim, report, w, ledger, register_versions, applicable_ids, plain_words=True):
    status = claim["proposed_status"]
    types = set(claim["evidence_types"])
    if status in PROOF_STATUSES and types & EMPIRICAL_TYPES:
        report.error(w, "an empirical claim is never proposed proven or proven_conditional (A20 line 54; F-02)")
    if status in PROOF_STATUSES and _rests_on_evidence(claim):
        report.error(w, "rests_on gives a quantity or result as its evidence, so the claim is empirical and is "
                        "never proposed proven or proven_conditional (A20 line 54; F-02)")
    if status in PROOF_STATUSES and claim["kind"] == "design_requirement":
        report.error(w, "a design requirement is never proven")
    if status in PROOF_STATUSES and claim["certification_support"] is None:
        report.error(w, "a proof status keeps the register's certification requirements")
    support = claim["certification_support"]
    if support is not None:
        if support["kind"] == "two derivations" and not any(c["derivations"] == 2
                                                            for c in support["certifications"]):
            report.error(w, "certification support needs a certification with two derivations")
        if support["kind"] == "external theorem" and support["external_theorem"] is None:
            report.error(w, "external theorem support needs the exact citation")
    substantive = [c for c in claim["conditions"] if c["kind"] == "substantive premise"]
    if status == "proven_conditional" and not substantive:
        report.error(w, "proven_conditional needs substantive conditions; A5 violations and limitations "
                        "never supply them (F-13; question 2)")
    if status == "empirical_measured" and (not claim["evidence"] or not types & EMPIRICAL_TYPES):
        report.error(w, "empirical_measured needs nonempty evidence of an empirical type")
    if status is not None:
        prop = claim["status_proposal"]
        if prop is None:
            report.error(w, "a proposed status needs its status_proposal record (A20 line 106)")
        else:
            rv = register_versions.get(prop["register_version_id"])
            if rv is None:
                report.error(w, "status_proposal names an unrecorded register version")
            elif parse_utc(rv["recorded_utc"]) > parse_utc(prop["proposed_utc"]):
                report.error(w, "the register version is recorded before the status is proposed")
            if prop["rendered_text_verified"] is not True:
                report.error(w, "the exact proposition and rendered text are verified before proposal (F-13)")
    lim_texts = {_norm(l["text"]) for l in claim["limitations"] if _norm(l["text"])}
    for n, cond in enumerate(claim["conditions"]):
        a5 = cond["kind"] == "A5 violation"
        fields = (cond["row"], cond["violated_cells"], cond["total_exposure"])
        if a5 and any(f is None for f in fields):
            report.error(w, "conditions[%d]: an A5 violation condition names row, cells and exposure" % n)
        if not a5 and any(f is not None for f in fields):
            report.error(w, "conditions[%d]: a substantive premise carries no A5 violation fields" % n)
        if _norm(cond["text"]) in lim_texts or re.search(r"\[(A20-L|F01-)", cond["text"], re.IGNORECASE):
            report.error(w, "conditions[%d]: a limitation is never filed as a condition (F-13)" % n)
    _check_errata(claim, ("text", "scope", "limitations", "required_statements", "plain_words", "conditions"),
                  report, w)
    ex = claim["exploratory"]
    if ex["is_exploratory"]:
        if ex["label"] is None or "exploratory" not in ex["label"].lower() or ex["operator_approval_utc"] is None:
            report.error(w, "an exploratory finding is labelled exploratory and has the operator's approval")
    elif types == {"exploratory_run_output"}:
        report.error(w, "a claim resting on exploratory evidence alone is an exploratory finding (A20 line 102)")
    _check_placements(claim, report, w, applicable_ids, plain_words)


def _norm(text):
    """Text without case, punctuation or spacing differences, for the limitation-as-condition test (F-13)."""
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def _rests_on_evidence(claim):
    """The claim's own rests_on gives a quantity or result as its evidence and names no other claim (F-02).
    `via` is recorded per claim, not per item, so a claim that rests on another claim as well as on a quantity
    or result cannot be attributed here; that mixed case is the interpreter's (LEDGER_DESIGN.md section 5)."""
    r = claim["rests_on"]
    return "evidence" in r["via"] and not r["claims"] and bool(r.get("quantities") or r.get("results"))


def _check_errata(item, keys, report, w):
    for text in _strings({k: item[k] for k in keys}):
        if any(p.search(text) for p in ERRATA_PATTERNS):
            report.error(w, "contains wording that A20 item 6 or F-07 corrects")
            return


def _check_reported_result(item, rid, required_limitations, report, w, plain_words=True):
    """A result reported in a release: its own limitations, plain words and placements (A20 line 106; A20.1)."""
    if not item["reported"]:
        if item["placements"]:
            report.error(w, "an unreported result has no placements")
        return
    index = _limitations_index(item, report, w)
    _require_limitations(index, required_limitations, report, w)
    for lim in item["limitations"]:
        if lim["concerns"] != [rid]:
            report.error(w, "%s concerns another result" % lim["id"])
    if plain_words and (item["plain_words"] is None or rid not in item["plain_words"]["covers"]):
        report.error(w, "item 5's plain words stand beside each reported result")
    if not item["placements"]:
        report.error(w, "a reported result records every place it will appear (A20 line 106)")
    applicable = {l["id"] for l in item["limitations"] if l["applies"]}
    _check_placements(item, report, w, applicable, plain_words)
    _check_errata(item, ("limitations", "required_statements", "plain_words"), report, w)


def _check_placements(claim, report, w, applicable_ids, require_plain_words=True):
    ids = {l["id"] for l in claim["limitations"]}
    releases = {}
    for n, pl in enumerate(claim["placements"]):
        pw = "%s placements[%d]" % (w, n)
        releases.setdefault(pl["release_id"], []).append(pl)
        unknown = set(pl["limitation_ids"]) - ids
        if unknown:
            report.error(pw, "names limitations the claim does not record")
        full = applicable_ids <= set(pl["limitation_ids"])
        unit, form = pl["unit"], pl["form"]
        if (unit == "front limitations section") != (form == "front limitations section"):
            report.error(pw, "only the front limitations section takes that form")
        if unit in FULL_LIST_UNITS or pl["standalone"]:
            if form != "full local list" or not full:
                report.error(pw, "this unit carries its full applicable limitations (A20.1, amended line 56)")
        if form in ("front limitations section", "full local list") and not full:
            report.error(pw, "a full list must hold every applicable limitation")
        if form == "local qualification and reference" and pl["front_section_anchor"] is None:
            report.error(pw, "a local qualification carries a precise reference to the front section")
        if require_plain_words and unit not in NO_PLAIN_WORDS_UNITS and not pl["plain_words"]:
            report.error(pw, "item 5's plain words appear beside the result here")
    for release, items in releases.items():
        units = {pl["unit"] for pl in items}
        if not units - NO_PLAIN_WORDS_UNITS:
            report.error(w, "release %s places the claim only in an appendix or the front section" % release)
        anchors = {pl["locator"] for pl in items if pl["unit"] == "front limitations section"}
        for pl in items:
            if pl["form"] == "local qualification and reference" and pl["front_section_anchor"] not in anchors:
                report.error(w, "release %s: the reference does not resolve to the claim's front-section entry"
                             % release)


def _field_rule(field):
    for name, pattern, uses in STAGE2_FIELDS:
        if re.match(pattern, field):
            return name, uses
    return None, None


def _pattern_rule(pattern):
    """The stage 2 field form that a verification entry's field_pattern names, or a concrete field's form."""
    for name, _, uses in STAGE2_FIELDS:
        if pattern == name:
            return name, uses
    return _field_rule(pattern)


def _pattern_regex(pattern):
    parts = re.split(r"(<[^>]+>)", pattern)
    return "^" + "".join(r"[^\s]+" if part.startswith("<") else re.escape(part) for part in parts) + "$"


def check_field_uses(claim, report, w, fv_doc, variant_regime):
    entries = {e["verification_id"]: e for e in fv_doc.payload["entries"]} if fv_doc else None
    for n, use in enumerate(claim["frozen_field_uses"]):
        uw = "%s frozen_field_uses[%d]" % (w, n)
        if variant_regime and use["reader"] not in STAGE2_READERS:
            report.error(uw, "a variant claim's frozen field use names reader stage2-A or stage2-B exactly "
                             "(A20 item 1)")
        # Item 1's field rules follow the field form, whatever the reader label.
        name, allowed = _field_rule(use["field"])
        if name is None and use["reader"] in STAGE2_READERS:
            report.error(uw, "not a frozen stage 2 reader field")
            continue
        if name is not None:
            if use["use"] not in allowed:
                report.error(uw, "this use of %s is outside A20 item 1's scope" % name)
            if variant_regime and name == "disclosure.<quantity>" and \
                    (use["side"] != "nominal" or use["use"] != "nominal-side A5 disclosure"):
                report.error(uw, "for a variant quantity the disclosure fields speak for the nominal side only")
        if entries is None:
            continue
        entry = entries.get(use["verification_id"])
        if entry is None:
            report.error(uw, "names no entry of the bound field verification record")
            continue
        if entry["result"] != "verified":
            report.error(uw, "the field is not verified; unverified fields are not used (F-12)")
        if parse_utc(entry["verified_utc"]) > parse_utc(use["used_utc"]):
            report.error(uw, "the field is verified before it is used (F-12)")
        if use["use"] not in entry["permitted_uses"]:
            report.error(uw, "this use is not among the verified permitted uses")
        if entry["reader"]["name"] != use["reader"]:
            report.error(uw, "the verification covers another reader")
        if not re.match(_pattern_regex(entry["field_pattern"]), use["field"]):
            report.error(uw, "the verification covers another field")
        if use["side"] not in entry["sides"] and "both" not in entry["sides"]:
            report.error(uw, "the verification does not cover this side")


def _register_versions(p, report, where):
    out = {}
    for rv in p["bindings"]["register_versions"]:
        if rv["register_version_id"] in out:
            report.error(where, "duplicate register version %s" % rv["register_version_id"])
        out[rv["register_version_id"]] = rv
    return out


def _check_chronology(p, report, where):
    ch = p["chronology"]
    go = ch["opening_go_utc"]
    if go is not None and parse_utc(go) < parse_utc(ch["coherence_review_completed_utc"]) \
            and ch["disclosure"] is None:
        report.error(where, "the opening go preceded review completion; disclose the chronology (A20 line 125)")


def check_variant_ledger(doc, report, docs_by_seal):
    p, where = doc.payload, doc.name
    roles = sorted(r["role"] for r in p["bindings"]["frozen_readings"])
    if roles != ["A", "B"]:
        report.error(where, "both frozen readings, A and B, are bound")
    for r in p["bindings"]["frozen_readings"]:
        if r["package"] != "simulation/reading_stage2_%s" % r["role"].lower():
            report.error(where, "reader %s is bound to the wrong package" % r["role"])
    _check_chronology(p, report, where)
    register_versions = _register_versions(p, report, where)
    assessment = _resolve(p["bindings"]["assessment_record"], "a20-assessment-record-1", docs_by_seal, report,
                          where, "bindings.assessment_record")
    shares = _resolve(p["bindings"]["share_record"], "a20-share-record-1", docs_by_seal, report, where,
                      "bindings.share_record")
    uses_fields = any(c["frozen_field_uses"] for c in p["claims"])
    fv = _resolve(p["bindings"]["field_verification_record"], "a20-field-verification-record-1", docs_by_seal,
                  report, where, "bindings.field_verification_record", needed=uses_fields)
    if uses_fields and p["bindings"]["field_verification_record"] is None:
        report.error(where, "claims use frozen fields only with the field verification record bound (F-12)")
    if p["claims"] and p["bindings"]["share_record"] is None:
        report.error(where, "claims rest on variant results only with the item 4 share record bound")
    if p["claims"] and p["chronology"]["opening_go_utc"] is None:
        report.error(where, "claims on variant results are recorded after the opening go, which is dated")
    if shares is not None and shares.payload["opening_go_utc"] != p["chronology"]["opening_go_utc"]:
        report.error(where, "the opening go differs from the bound share record's (A20 line 74)")
    a_entries = {e["entry_id"]: e for e in assessment.payload["entries"]} if assessment else None
    quantities = {}
    for n, q in enumerate(p["quantities"]):
        qw = "%s quantities[%d]" % (where, n)
        key = q["quantity"]
        if key in quantities:
            report.error(qw, "duplicate quantity")
        quantities[key] = q
        if key not in VARIANT_KEYS:
            report.error(qw, "not an A6 stage 2 quantity key")
            continue
        arm, kind = VARIANT_KEYS[key]
        if sorted(v["reader_role"] for v in q["frozen_values"]) != ["A", "B"]:
            report.error(qw, "frozen values from both readers are bound")
        digests = set()
        for v in q["frozen_values"]:
            if v["key"] != key:
                report.error(qw, "frozen value key differs from the quantity")
            try:
                d = digest(v["value"])
            except ValueError:
                report.error(qw, "frozen value cannot be canonicalised")
                continue
            if d != v["value_sha256"]:
                report.error(qw, "value_sha256 does not match the frozen value")
            digests.add(d)
        if len(digests) > 1:
            report.error(qw, "the two readers' frozen values differ")
        value = q["frozen_values"][0]["value"] if q["frozen_values"] else None
        if kind in VERDICT_KINDS:
            if q["verdict"] is None:
                report.error(qw, "a headline comparison carries its exact registered verdict")
            elif isinstance(value, dict) and value.get("verdict") != q["verdict"]:
                report.error(qw, "verdict differs from the frozen value")
        elif q["verdict"] is not None:
            report.error(qw, "only a headline comparison has a verdict")
        if isinstance(value, dict) and "status" in value and value["status"] != q["status"]:
            report.error(qw, "status differs from the frozen value")
        if a_entries is not None:
            ids = set(q["assessment_entry_ids"])
            expected = {eid for eid, e in a_entries.items() if e["quantity"] == key}
            if ids != expected:
                report.error(qw, "assessment_entry_ids must name every side entry of this quantity")
            arm_entries = [a_entries[i] for i in ids & expected if a_entries[i]["side"] == "arm"]
            if arm_entries and arm_entries[0]["availability"]["state"] != q["status"]:
                report.error(qw, "status differs from the assessment record's availability")
    for key, q in quantities.items():
        if key in VARIANT_KEYS:
            qw = "%s %s" % (where, key)
            _check_reported_result(q, key, A20_LIMITATIONS, report, qw)
            if q["reported"]:
                _check_verdict_wording(q, {key}, quantities, report, qw)
                if any(l["id"] == "A20-L1" and not l["applies"] for l in q["limitations"]):
                    report.error(qw, "A20-L1 applies beside every reported variant result (amended item 5; "
                                     "A20 line 57)")
    claims = {}
    for c in p["claims"]:
        if c["claim_id"] in claims:
            report.error(where, "duplicate claim %s" % c["claim_id"])
        claims[c["claim_id"]] = c
    for cid, c in claims.items():
        w = "%s %s" % (where, cid)
        closure = _closure(cid, claims, report, w)
        if not closure:
            report.error(w, "rests on no variant quantity, directly or through another claim")
        for key in closure:
            if key not in quantities:
                report.error(w, "rests on %s, which the ledger does not record" % key)
            elif not quantities[key]["reported"]:
                report.error(w, "rests on %s, which is not marked reported" % key)
        if c["proposed_status"] == "proven":
            report.error(w, "no claim resting on a variant result is recorded as proven (A20 line 52)")
        index = _limitations_index(c, report, w)
        _require_limitations(index, A20_LIMITATIONS, report, w)
        for lim in c["limitations"]:
            if not set(lim["concerns"]) <= closure | {cid}:
                report.error(w, "%s concerns a result the claim does not rest on" % lim["id"])
        applicable = {l["id"] for l in c["limitations"] if l["applies"]}
        _check_common_claim(c, report, w, p, register_versions, applicable)
        missing_cover = set(c["rests_on"]["quantities"]) - set(c["plain_words"]["covers"])
        if missing_cover:
            report.error(w, "item 5's plain words cover every directly cited result")
        _check_verdict_wording(c, closure, quantities, report, w)
        check_field_uses(c, report, w, fv, True)
        if a_entries is not None:
            _check_a5_conditions(c, closure, a_entries, report, w)
    seen = set()
    for item in p["checks_log"]:
        if item["check_id"] in seen:
            report.error(where, "duplicate check %s" % item["check_id"])
        seen.add(item["check_id"])


def _closure(cid, claims, report, w):
    """Variant quantities a claim rests on, directly or through other claims."""
    out, stack, visited = set(), [cid], set()
    while stack:
        current = stack.pop()
        if current in visited:
            continue
        visited.add(current)
        claim = claims.get(current)
        if claim is None:
            report.error(w, "rests on claim %s, which the ledger does not record" % current)
            continue
        out.update(claim["rests_on"]["quantities"])
        for other in claim["rests_on"]["claims"]:
            if other == cid:
                report.error(w, "claim dependencies form a cycle")
            stack.append(other)
    return out


def _statement_texts(claim, rule, quantity):
    return [s["text"] for s in claim["required_statements"] if s["rule"] == rule and s["quantity"] == quantity]


def _names_arm(text, arm):
    return any(name in text for name in ARM_NAMES[arm])


def _check_verdict_wording(claim, closure, quantities, report, w):
    arms = set()
    for key in sorted(closure):
        if key not in quantities or key not in VARIANT_KEYS:
            continue
        arm, kind = VARIANT_KEYS[key]
        arms.add(arm)
        q = quantities[key]
        if q["status"] == "not run":
            texts = _statement_texts(claim, "RW-NOT-RUN", key)
            if not any("not run" in t for t in texts):
                report.error(w, "%s: report 'not run' with its registered reason (A20 line 27)" % key)
            continue
        verdict = q["verdict"]
        if kind not in VERDICT_KINDS or verdict is None:
            continue
        if verdict == "robust":
            if not any(ROBUST_PHRASE in t for t in _statement_texts(claim, "RW-ROBUST-SCOPE", key)):
                report.error(w, "%s: scope the robust verdict to the implemented approximate-table "
                                "controller (A20 line 66)" % key)
        elif verdict.startswith("moves_materially"):
            if not any(_names_arm(t, arm) for t in _statement_texts(claim, "RW-MOVES-SENSITIVITY", key)):
                report.error(w, "%s: carry the arm's name as a sensitivity (A20 line 66)" % key)
        else:
            texts = _statement_texts(claim, "RW-UNRESOLVED", key)
            if not any(UNRESOLVED_PHRASE in t and _names_arm(t, arm) for t in texts):
                report.error(w, "%s: report 'sensitivity to [arm] not resolved at the registered seeds' "
                                "(A20 line 66)" % key)
    if "crowding" in arms:
        texts = [s["text"] for s in claim["required_statements"] if s["rule"] == "RW-CROWDING"]
        if not any(CROWDING_PHRASE in t for t in texts):
            report.error(w, "a crowding result carries 'is a sensitivity, not robustness' (DN 237)")


def _check_a5_conditions(claim, closure, a_entries, report, w):
    needed = []
    for e in a_entries.values():
        if e["quantity"] in closure and e["status"] == VIOLATION:
            needed.extend(e["violations"])
    have = [(c["row"], c["violated_cells"], c["total_exposure"]) for c in claim["conditions"]
            if c["kind"] == "A5 violation"]
    for v in needed:
        if (v["row"], v["violated_cells"], v["total_exposure"]) not in have:
            report.error(w, "a claim resting on a violating row carries that violation as a condition "
                            "(DN 1253; question 2)")
            break


def check_class_ledger(doc, report, docs_by_seal):
    p, where = doc.payload, doc.name
    _check_chronology(p, report, where)
    register_versions = _register_versions(p, report, where)
    cites_sides = any(r["per_side_entry_ids"] for r in p["results"]) or \
        any(c["per_side_entry_ids"] for c in p["claims"])
    sides = _resolve(p["bindings"]["class_side_status_record"], "a20-class-side-status-record-1", docs_by_seal,
                     report, where, "bindings.class_side_status_record", needed=cites_sides)
    if cites_sides and p["bindings"]["class_side_status_record"] is None:
        report.error(where, "results and claims cite per-side entries only with the class side status record "
                            "bound (F-05)")
    uses_fields = any(c["frozen_field_uses"] for c in p["claims"])
    fv = _resolve(p["bindings"]["field_verification_record"], "a20-field-verification-record-1", docs_by_seal,
                  report, where, "bindings.field_verification_record", needed=uses_fields)
    if uses_fields and p["bindings"]["field_verification_record"] is None:
        report.error(where, "claims use frozen fields only with the field verification record bound (F-12)")
    side_entries = {e["entry_id"]: e for e in sides.payload["entries"]} if sides else None
    completed = parse_utc(p["chronology"]["coherence_review_completed_utc"])
    results = set()
    for n, r in enumerate(p["results"]):
        rw = "%s results[%d]" % (where, n)
        rid, cls = r["result_id"], r["class"]
        if rid in results:
            report.error(rw, "duplicate result")
        results.add(rid)
        required = F01_CONTROLLER if cls in CONTROLLER_CLASSES else F01_OFFLINE if cls == "C5" else ()
        _check_reported_result(r, rid, required, report, rw, cls not in ("C6a", "C6b"))
        if r["reported"] and cls == "C7a":
            _check_r4_statements(r, {rid}, report, rw)
        if r["reported"] and cls in PER_SIDE_CLASSES:
            _check_per_side(r["per_side_entry_ids"], {rid}, side_entries, cls, report, rw)
    claims = {}
    for c in p["claims"]:
        if c["claim_id"] in claims:
            report.error(where, "duplicate claim %s" % c["claim_id"])
        claims[c["claim_id"]] = c
    for cid, c in claims.items():
        w = "%s %s" % (where, cid)
        cls, status, types = c["class"], c["proposed_status"], set(c["evidence_types"])
        for other in c["rests_on"]["claims"]:
            if other not in claims or other == cid:
                report.error(w, "rests on an unrecorded claim or on itself")
        m = c["mapping"]
        if m["procedure_sha256"] != p["bindings"]["mapping_procedure"]["sha256"]:
            report.error(w, "mapped under a procedure other than the bound mapping procedure")
        if m["verified_by"] is not None and (m["verified_utc"] is None or
                                             parse_utc(m["verified_utc"]) < parse_utc(m["mapped_utc"])):
            report.error(w, "mapping verification is dated, and after the mapping")
        if status is not None and m["verified_by"] is None:
            report.error(w, "a status is proposed only on a verified mapping (F-11)")
        rules = {}
        for r in c["governing_rules"]:
            if r["rule"] in rules:
                report.error(w, "rule %s listed twice" % r["rule"])
            rules[r["rule"]] = r
            if r["applies"] == (r["inapplicable_reason"] is not None):
                report.error(w, "rule %s: an inapplicable rule records its reason, an applicable one none"
                             % r["rule"])
        for rule in ADDRESSED_RULES:
            if rule not in rules:
                report.error(w, "rule %s is neither applied nor recorded as inapplicable (F-11)" % rule)
        must_apply = set()
        if cls in CONTROLLER_CLASSES or cls == "C5":
            must_apply.add("F-01")
        if types & EMPIRICAL_TYPES:
            must_apply.add("F-02")
        if cls == "C7a":
            must_apply.add("F-04")
        if cls in PER_SIDE_CLASSES:
            must_apply.add("F-05")
        if c["frozen_field_uses"]:
            must_apply.add("F-12")
        if c["placements"]:
            must_apply.add("A20.1")
        for rule in sorted(must_apply):
            if rule in rules and not rules[rule]["applies"]:
                report.error(w, "rule %s applies to this claim" % rule)
        index = _limitations_index(c, report, w)
        if cls in CONTROLLER_CLASSES:
            _require_limitations(index, F01_CONTROLLER, report, w)
        elif cls == "C5":
            _require_limitations(index, F01_OFFLINE, report, w)
        result_ids = {r["result_id"] for r in c["rests_on"]["results"]}
        for lim in c["limitations"]:
            if not set(lim["concerns"]) <= result_ids | {cid}:
                report.error(w, "%s concerns a result the claim does not rest on" % lim["id"])
        if cls == "C7a":
            _check_r4_statements(c, result_ids, report, w)
        if cls in PER_SIDE_CLASSES and result_ids:
            _check_per_side(c["per_side_entry_ids"], result_ids, side_entries, cls, report, w)
        if status in PROOF_STATUSES:
            _check_f03(c, report, w)
            prop = c["status_proposal"]
            if status == "proven" and prop is not None and parse_utc(prop["proposed_utc"]) < completed:
                report.error(w, "no move into proven before the coherence review completes (A20 line 124)")
        if c["existing_register_status"] in PROOF_STATUSES and types & EMPIRICAL_TYPES \
                and status not in ("empirical_measured", "withdrawn"):
            report.error(w, "an existing proof status on empirical evidence is proposed for empirical_measured "
                            "or withdrawal (F-02)")
        applicable = {l["id"] for l in c["limitations"] if l["applies"]}
        _check_common_claim(c, report, w, p, register_versions, applicable, cls not in ("C6a", "C6b"))
        missing_cover = result_ids - set(c["plain_words"]["covers"])
        if missing_cover and cls not in ("C6a", "C6b"):
            report.error(w, "plain words cover every directly cited result (F-08)")
        check_field_uses(c, report, w, fv, False)


def _check_r4_statements(item, result_ids, report, w):
    for rule in R4_STATEMENTS:
        if not any(s["rule"] == rule for s in item["required_statements"]):
            report.error(w, "an R4-era arm result carries the F-04 statement %s" % rule)
    if any("crowding" in r.lower() for r in result_ids) and not any(
            s["rule"] == "RW-CROWDING" and CROWDING_PHRASE in s["text"] for s in item["required_statements"]):
        report.error(w, "a crowding result carries 'is a sensitivity, not robustness' (F-04)")


def _check_per_side(entry_ids, result_ids, side_entries, cls, report, w):
    if not entry_ids:
        report.error(w, "a cited %s result has its per-side record before use (F-05)" % cls)
        return
    if side_entries is None:
        return
    for eid in entry_ids:
        e = side_entries.get(eid)
        if e is None or e["quantity"] not in result_ids:
            report.error(w, "per-side entry %s does not cover a result cited here" % eid)
    covered = {side_entries[e]["quantity"] for e in entry_ids if e in side_entries}
    if result_ids - covered:
        report.error(w, "some cited results have no per-side entry")


def _check_f03(c, report, w, status=None):
    """F-03 for a proof status: the claim's proposed status, or the final status an approval list gives it."""
    status = c["proposed_status"] if status is None else status
    f = c["f03_conditions"]
    # Condition (4), read from the record's own conditions list, never from a declared counter.
    if status == "proven" and c["conditions"]:
        report.error(w, "a claim carrying a conditions entry is never proven: premises carried as conditions make "
                        "the status proven_conditional (F-03 condition 4)")
    if c["class"] not in PROOF_CLASSES:
        report.error(w, "a proof status is open only to C6a, C6b and C5 propositions about the tests (F-03)")
    if set(c["evidence_types"]) != {"derivation_independent_of_outputs"}:
        report.error(w, "a proof's truth does not depend on any run output or reading (F-03 condition 2)")
    if f is None:
        report.error(w, "a proof status records F-03 conditions (1) to (6)")
        return
    for key in ("c1_register_prerequisites", "c1_not_design_requirement", "c2_truth_independent_of_outputs",
                "c3_text_states_only_proved_proposition", "c4_unproved_premises_written_or_carried"):
        if f[key] is not True:
            report.error(w, "F-03 condition %s is not met" % key)
    v = f["c5_independent_verification"]
    if v is None:
        report.error(w, "F-03 condition (5): independent verification is recorded")
    else:
        if v["verifier_model_family"].strip().lower() == v["drafter_model_family"].strip().lower():
            report.error(w, "F-03 condition (5): the verifier is of a model family other than the drafter's")
        if v["blind_to_all_results"] is not True:
            report.error(w, "F-03 condition (5): the verifier is blind to all stage 1 and stage 2 results")
    # Condition (6), the operator's approval, is the approval list's act (check_approval_list).
    carried = sum(1 for x in c["conditions"] if x["kind"] == "substantive premise")
    if f["c4_carried_as_conditions"] != carried:
        report.error(w, "F-03 condition (4): c4_carried_as_conditions differs from the substantive premises "
                        "carried in conditions")


def check_approval_list(doc, report, docs_by_seal):
    p, where = doc.payload, doc.name
    if p["items_sha256"] != digest(p["items"]):
        report.error(where, "items_sha256 is not the digest of the items (hash-bound list, F-13)")
    if parse_utc(p["approval_act"]["utc"]) < parse_utc(p["release_check"]["passed_utc"]):
        report.error(where, "approval follows the release check that verified the entries (F-13)")
    ledgers = {}
    for n, ref in enumerate(p["ledgers"]):
        led = docs_by_seal.get(ref["sha256"])
        if led is None:
            report.note_unchecked(where, "ledger %d not supplied; entries not compared" % n)
            continue
        if led.schema != ref["schema"] or led.payload["record_version"] != ref["record_version"]:
            report.error(where, "ledgers[%d] names a different record or version" % n)
        ledgers[ref["sha256"]] = led
    ledger_seals = {ref["sha256"] for ref in p["ledgers"]}
    exceptions = {}
    for ex in p["exceptions"]:
        if ex["claim_id"] in exceptions:
            report.error(where, "two exceptions for %s" % ex["claim_id"])
        exceptions[ex["claim_id"]] = ex
    seen = set()
    for n, item in enumerate(p["items"]):
        w = "%s items[%d]" % (where, n)
        if item["claim_id"] in seen:
            report.error(w, "claim listed twice")
        seen.add(item["claim_id"])
        if item["ledger_sha256"] not in ledger_seals:
            report.error(w, "names a ledger the list does not bind")
            continue
        ex = exceptions.get(item["claim_id"])
        if ex is not None and ex["disposition"] == "excluded from this approval":
            report.error(w, "an excluded claim is not in the approved items")
        led = ledgers.get(item["ledger_sha256"])
        if led is None:
            continue
        entry = next((c for c in led.payload["claims"] if c["claim_id"] == item["claim_id"]), None)
        if entry is None:
            report.error(w, "claim is not in the bound ledger version")
            continue
        if digest(entry) != item["entry_sha256"]:
            report.error(w, "entry_sha256 does not match the ledger entry")
        if item["register_id"] != entry["register_id"]:
            report.error(w, "register_id differs from the ledger entry")
        if item["final_status"] != entry["proposed_status"] and (ex is None or
                                                                 ex["disposition"] != "approved with stated difference"):
            report.error(w, "final status differs from the proposed status without a stated exception")
        status = item["final_status"]
        if led.schema == "a20-claims-ledger-1" and status == "proven":
            report.error(w, "no claim resting on a variant result is approved as proven (A20 line 52)")
        if status in PROOF_STATUSES and (set(entry["evidence_types"]) & EMPIRICAL_TYPES or
                                         _rests_on_evidence(entry)):
            report.error(w, "an empirical claim is never approved into a proof status (F-02)")
        if led.schema == "a20-class-claims-ledger-1" and status in PROOF_STATUSES:
            guard = p["register_validator_guard"]
            if not guard["present"] or guard["commit"] is None or guard["validator_sha256"] is None:
                report.error(w, "the register validator guard exists before a class claim is approved into a "
                                "proof status (F-13)")
            _check_f03(entry, report, w, status)
    for cid in exceptions:
        if exceptions[cid]["disposition"] == "approved with stated difference" and cid not in seen:
            report.error(where, "an exception approving %s with a difference names an unlisted claim" % cid)


def _resolve(ref, schema, docs_by_seal, report, where, label, needed=False):
    if ref is None:
        if needed:
            report.note_unchecked(where, "%s is null, but the ledger's claims or results need it; the checks "
                                         "against it did not run" % label)
        return None
    doc = docs_by_seal.get(ref["sha256"])
    if doc is None:
        report.note_unchecked(where, "%s not supplied" % label)
        return None
    if doc.schema != schema:
        report.error(where, "%s names a record of another type" % label)
        return None
    if doc.payload["record_version"] != ref["record_version"] or doc.file_sha256 != ref["file_sha256"]:
        report.error(where, "%s: version or file hash differs from the bound record" % label)
    return doc


def check_share_against_assessment(shares, assessment, report):
    entries = {(e["quantity"], e["side"]): e for e in assessment.payload["entries"]}
    sets = {ls["lookup_set_id"]: ls for ls in assessment.payload["lookup_sets"]}
    for n, s in enumerate(shares.payload["row_shares"]):
        w = "%s row_shares[%d]" % (shares.name, n)
        e = entries.get((s["quantity"], s["side"]))
        if e is None:
            continue
        if e["availability"]["state"] == "not run" and s["state"] == "available":
            report.error(w, "an arm that did not run has no available share (A20 line 74)")
        if s["state"] == "available":
            if s["lookup_set_id"] != e["bindings"]["lookup_set_id"]:
                report.error(w, "share is computed on another lookup set than the assessment record's")
            ls = sets.get(s["lookup_set_id"])
            if ls is not None:
                if s["configured_row_keys_sha256"] != ls["row_keys_sha256"]:
                    report.error(w, "configured row keys differ from the assessment record's lookup set")
                if s["denominator"] != ls["row_count"]:
                    report.error(w, "denominator is the number of distinct configured row keys on that side")
                if ls["row_count"] == 0:
                    report.error(w, "an empty lookup set makes the share not applicable, not zero")


def check_chain(versions, report):
    versions = sorted(versions, key=lambda d: d.payload["record_version"])
    for older, newer in zip(versions, versions[1:]):
        prev = newer.payload["previous_version"]
        if newer.payload["record_version"] != older.payload["record_version"] + 1:
            report.note_unchecked(newer.name, "version gap; chain not checked across it")
            continue
        if prev is None or prev["sha256"] != older.seal or prev["file_sha256"] != older.file_sha256:
            report.error(newer.name, "previous_version does not bind the preceding version's seal and file")
        if newer.schema == "a20-assessment-record-1":
            old = {(e["quantity"], e["side"]): e for e in older.payload["entries"]}
            for e in newer.payload["entries"]:
                o = old.get((e["quantity"], e["side"]))
                if o is None:
                    continue
                was_failed = o["status"] == FAILED or any(h["status"] == FAILED for h in o["status_history"])
                if was_failed and e["status"] == NOT_ASSESSED:
                    report.error(newer.name, "%s: once incomplete or failed, never not assessed (A20 line 34)"
                                 % e["entry_id"])
                if len(e["status_history"]) < len(o["status_history"]) or \
                        not all(json_equal(a, b) for a, b in zip(o["status_history"], e["status_history"])):
                    report.error(newer.name, "%s: status history is kept, never rewritten" % e["entry_id"])
        if newer.schema in ("a20-claims-ledger-1", "a20-class-claims-ledger-1"):
            old_ids = {c["check_id"]: c for c in older.payload["checks_log"]}
            new_ids = {c["check_id"]: c for c in newer.payload["checks_log"]}
            for cid, item in old_ids.items():
                if cid not in new_ids or not json_equal(item, new_ids[cid]):
                    report.error(newer.name, "check %s is kept unchanged: failed and adverse checks are never "
                                             "dropped (A20 line 106)" % cid)


CHECKS = {
    "a20-assessment-record-1": lambda d, r, s: check_assessment_record(d, r),
    "a20-share-record-1": lambda d, r, s: check_share_record(d, r),
    "a20-claims-ledger-1": check_variant_ledger,
    "a20-class-claims-ledger-1": check_class_ledger,
    "a20-class-side-status-record-1": lambda d, r, s: check_class_side_record(d, r),
    "a20-field-verification-record-1": lambda d, r, s: check_field_verification_record(d, r),
    "a20-status-approval-list-1": check_approval_list,
}


def check_documents(paths, fixture=False, schemas=None):
    """Validate the given record files together. Returns a Report."""
    schemas = schemas or SchemaSet()
    report = Report()
    docs = [d for d in (load_document(p, report) for p in paths) if d is not None]
    valid = []
    for doc in docs:
        if doc.schema not in RECORD_FILES:
            report.error(doc.name, "payload.schema names no ledger record type")
            continue
        errors = schemas.validate(doc.envelope, RECORD_FILES[doc.schema])
        for e in errors:
            report.error(doc.name, e)
        if not errors:
            check_header(doc, report, fixture, schemas)
            valid.append(doc)
    by_seal = {}
    for doc in valid:
        if doc.seal in by_seal:
            report.error(doc.name, "the same record was supplied twice")
        by_seal[doc.seal] = doc
    for doc in valid:
        CHECKS[doc.schema](doc, report, by_seal)
    assessments = [d for d in valid if d.schema == "a20-assessment-record-1"]
    for ledger in [d for d in valid if d.schema == "a20-claims-ledger-1"]:
        a = by_seal.get(ledger.payload["bindings"]["assessment_record"]["sha256"])
        s_ref = ledger.payload["bindings"]["share_record"]
        s = by_seal.get(s_ref["sha256"]) if s_ref else None
        if a is not None and s is not None and a in assessments:
            check_share_against_assessment(s, a, report)
    groups = {}
    for doc in valid:
        key = (doc.schema, doc.payload.get("name"), doc.payload.get("release_id"))
        groups.setdefault(key, []).append(doc)
    for versions in groups.values():
        if len(versions) > 1:
            numbers = [d.payload["record_version"] for d in versions]
            if len(set(numbers)) != len(numbers):
                report.error(versions[0].name, "two different documents claim the same record version")
            else:
                check_chain(versions, report)
    return report


# ---------------------------------------------------------------- register mirror (F-13)


def render_limitations(limitations):
    """The exact `Limitations:` block mirrored into a register entry's notes (F-13)."""
    lines = ["Limitations:"]
    for lim in limitations:
        if lim["applies"]:
            lines.append("- [%s] %s" % (lim["id"], lim["text"]))
    return "\n".join(lines)


def _claim_from(path, claim_id):
    report = Report()
    doc = load_document(path, report)
    if doc is None or report.errors:
        raise SystemExit("REFUSED: the ledger file does not load and verify by its seal")
    for claim in doc.payload.get("claims", []):
        if claim.get("claim_id") == claim_id:
            return claim
    raise SystemExit("REFUSED: no such claim in the ledger")


# ---------------------------------------------------------------- command line


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="validate record files together")
    check.add_argument("files", nargs="+", type=Path)
    check.add_argument("--fixture", action="store_true", help="accept only synthetic fixture documents")
    check.add_argument("--complete", action="store_true", help="treat unsupplied bound records as errors")
    seal = sub.add_parser("seal", help="write a payload as a sealed record file, never overwriting")
    seal.add_argument("payload", type=Path)
    seal.add_argument("out", type=Path)
    sub.add_parser("variant-keys", help="print the 54 A6 stage 2 quantity keys")
    render = sub.add_parser("render-limitations", help="print a claim's register Limitations: block")
    render.add_argument("ledger", type=Path)
    render.add_argument("claim_id")
    mirror = sub.add_parser("mirror-check", help="check that register notes hold the exact Limitations: block")
    mirror.add_argument("ledger", type=Path)
    mirror.add_argument("claim_id")
    mirror.add_argument("notes", type=Path)
    args = parser.parse_args(argv)

    if args.command == "variant-keys":
        for key in sorted(VARIANT_KEYS):
            print(key)
        return 0
    if args.command == "seal":
        payload = loads_strict(args.payload.read_text(encoding="utf-8"))
        data = sealed_bytes(payload)
        with open(args.out, "xb") as handle:
            handle.write(data)
        print("sealed: payload sha256 %s, file sha256 %s" % (digest(payload), hashlib.sha256(data).hexdigest()))
        return 0
    if args.command == "render-limitations":
        print(render_limitations(_claim_from(args.ledger, args.claim_id)["limitations"]))
        return 0
    if args.command == "mirror-check":
        block = render_limitations(_claim_from(args.ledger, args.claim_id)["limitations"])
        notes = args.notes.read_bytes().decode("utf-8").replace("\r\n", "\n")
        if block in notes:
            print("MIRROR OK: the notes hold the exact Limitations: block")
            return 0
        print("MIRROR MISMATCH: the notes do not hold the exact Limitations: block", file=sys.stderr)
        return 1
    report = check_documents(args.files, fixture=args.fixture)
    for line in report.unchecked:
        print("UNCHECKED: " + line)
    for line in report.errors:
        print("ERROR: " + line, file=sys.stderr)
    if args.complete and report.unchecked:
        print("ERROR: --complete: %d binding(s) not checked" % len(report.unchecked), file=sys.stderr)
        return 1
    if report.errors:
        print("FAIL: %d error(s)" % len(report.errors), file=sys.stderr)
        return 1
    print("PASS: %d file(s); schema, seal, canonical form, A20 and coherence-decision rules checked"
          % len(args.files))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

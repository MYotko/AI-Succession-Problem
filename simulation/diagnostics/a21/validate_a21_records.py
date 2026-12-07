#!/usr/bin/env python3
"""Validate the three A21 records: the eligibility ledger (A21 item 4), the correction log and the review
queue (A21 item 21, A20 item 7).

Standard library only. It reads only the record files it is given, the schema files beside it and the A20
ledger's committed common.schema.json, which it pins by SHA-256. It imports no repository code and never
opens a table, a plan, a label record, a reading or the claims register. Messages name files, JSON paths,
identifiers and rules. They never echo a document's values.

Usage:
  python -I -B validate_a21_records.py check [--fixture] [--complete] [--at-adoption] [--a20-common PATH]
                                              FILE [FILE ...]
  python -I -B validate_a21_records.py seal PAYLOAD_JSON OUT_FILE
  python -I -B validate_a21_records.py vocabulary [--a20-common PATH]

The A20 common schema is found, in this order: --a20-common, the environment variable A21_A20_COMMON_SCHEMA,
then ../a20/ledger/schemas/common.schema.json beside this package.

With --at-adoption the latest supplied version of each record is checked as the version current at adoption
(A21 items 4.6 and 21.2, and "At adoption"): it names no adoption, and the eligibility ledger is populated.
Under the adoption gate of A21 draft 6 it also holds no "unresolved" determination, and every family that is
not eligible is excluded by at least one exclusion the reviewer approved. With the flag each failure of those
is an error. The
gate is by family: a proposal left on a family that is eligible, with every element passing, does not block,
and neither does a further proposal on a family that an approved exclusion already excludes.

Without the flag, a chain that shows an adoption made over such a ledger is not refused, because item 4.3
keeps the later resolution of a question recorded as unresolved at adoption. It is a breach of the gate, and
each trace of it is printed as a BREACH line.

Exit status 0 means no error and no breach was found in what was checked. Checks that needed a record that
was not supplied are listed as UNCHECKED; with --complete they are errors. Exit status 1 means an error.
Exit status 2 means the validator refused to start (schemas or the A20 vocabulary did not load). Exit
status 3 means no error was found and the records show a breach of the adoption gate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA_DIR = HERE / "schemas"
PACKAGE_REPO_PREFIX = "simulation/diagnostics/a21/"
SCHEMA_REPO_PREFIX = PACKAGE_REPO_PREFIX + "schemas/"
A20_COMMON_ID = "urn:lineage-v3:a20-ledger:common:1"
A21_COMMON_ID = "urn:lineage-v3:a21-records:common:1"
# SHA-256 of a20/ledger/schemas/common.schema.json as committed (LF bytes). A21's state strings must agree
# with this file's status vocabulary, so a different file is refused, never silently accepted.
A20_COMMON_SHA256 = "d67f80976449904980cd7217f59e4c97fde597cd2d41c8af02ff90cae6e3ba83"
A20_COMMON_ENV = "A21_A20_COMMON_SCHEMA"

RECORD_FILES = {
    "a21-eligibility-ledger-1": "eligibility_ledger.schema.json",
    "a21-correction-log-1": "correction_log.schema.json",
    "a21-review-queue-1": "review_queue.schema.json",
}
# Write-once file names in lineage_v3_cert under a20_ledger/a21/ (A21 items 4.6 and 21.2).
RECORD_STEMS = {
    "a21-eligibility-ledger-1": "eligibility_ledger",
    "a21-correction-log-1": "correction_log",
    "a21-review-queue-1": "review_queue",
}
LEDGER, LOG, QUEUE = "a21-eligibility-ledger-1", "a21-correction-log-1", "a21-review-queue-1"
FILE_NAME = re.compile(r"^(eligibility_ledger|correction_log|review_queue)\.v([0-9]{4})\.json$")
NULL_COMMIT = "0" * 40
UNNAMED_OWNER = re.compile(r"^\s*UNNAMED", re.IGNORECASE)

# ---------------------------------------------------------------- A21's fixed vocabulary
FAMILIES = ("crowding", "sigma_squared_x10", "sigma_squared_x0.1")
# The eleven elements of A21 item 3, in item order.
ELEMENTS = ("kernel certification", "publication identity", "plan and source identity", "freeze", "probe root",
            "calibration identity", "calibration chain", "crowding kernel", "cost strata",
            "prospective seed audit", "standalone range audit")
CROWDING_ONLY = "crowding kernel"          # element 8: "For crowding only"
KERNEL_ELEMENT = "kernel certification"

# A20 strings that A21 uses. Each is checked against the pinned common.schema.json when the schemas load.
NOT_ASSESSED = "not assessed"
FAILED = "incomplete or failed"
R_NOT_BEGUN = "commissioned, with preparation not yet begun"
R_EXEMPT = "exempt under A16"
R_KERNEL = ("kernel certification found that A5 does not carry", "kernel certification could not decide")
R_INPUTS = "inputs not retained"
PS_CANCELLED = "cancelled under item 7"
PS_DEMOTED = "demoted to exploratory under item 7"
PS_SEED, PS_HASH, PS_RANGE = ("preparation halt: seed collision", "preparation halt: hash mismatch",
                              "preparation halt: out-of-range value")
PS_EXEC, PS_CEILING, PS_RECHECK, PS_INVALID, PS_PUBLICATION = (
    "halt during execution", "exceeded its declared ceiling", "failed its recheck", "invalid evidence",
    "publication refused")
PS_IN_PROGRESS, PS_AWAITING = "in progress", "awaiting verification"
# A20's whole phase-state list. An excluded or unresolved family whose preparation began keeps its A20 status
# "incomplete or failed" with whichever of these its assessment history holds (item 4.4).
A20_PHASE_STATES = (PS_SEED, PS_HASH, PS_RANGE, PS_IN_PROGRESS, PS_AWAITING, PS_EXEC, PS_CEILING, PS_RECHECK,
                    PS_INVALID, PS_PUBLICATION, PS_CANCELLED, PS_DEMOTED)

RESUMABLE, RESTORATION, INTEGRITY, EXECUTION, CEILING, UNDETERMINED = (
    "resumable interruption", "restoration or repeat before any draw", "terminal integrity failure",
    "terminal execution failure", "ceiling or projection end", "undetermined")
_INVALID_OR_HASH = (PS_INVALID, PS_HASH)
# Item 13: each category, its stop class, and the phase states item 13.2's mapping paragraph allows for it.
# An empty tuple means the stop is not terminal and carries no phase state.
CATEGORY_RULES = {
    # 13.1
    "loss of host": (RESUMABLE, ()), "loss of power": (RESUMABLE, ()), "loss of network": (RESUMABLE, ()),
    "loss of coordinator": (RESUMABLE, ()), "loss of worker": (RESUMABLE, ()),
    "operator interruption": (RESUMABLE, ()), "memory wait": (RESUMABLE, ()),
    "worker killed for memory": (RESUMABLE, ()), "mode change": (RESUMABLE, ()),
    "failed operational gate repaired under 13.3": (RESUMABLE, ()),
    # 13.3
    "deployed input restored to its exact authenticated bytes": (RESTORATION, ()),
    "gate repeated after operational repair": (RESTORATION, ()),
    "registered prepare repeated": (RESTORATION, ()),
    # 13.2
    "verified seed collision": (INTEGRITY, (PS_SEED, PS_INVALID)),
    "out-of-range flow, value or bin": (INTEGRITY, (PS_RANGE, PS_EXEC)),
    "failed plan audit predicate": (INTEGRITY, _INVALID_OR_HASH),
    # Draft 4, item 13.2: an out-of-range failure in the plan range audit is the category above; any other
    # failed predicate of that audit maps to "invalid evidence" and to nothing else.
    "failed plan range audit predicate other than a range value": (INTEGRITY, (PS_INVALID,)),
    "wrong-family calibration": (INTEGRITY, _INVALID_OR_HASH),
    "calibration loader failure that cannot be restored": (INTEGRITY, _INVALID_OR_HASH),
    "nondeterminism mismatch in the recheck": (INTEGRITY, (PS_RECHECK,)),
    "plan carries a settings override": (INTEGRITY, _INVALID_OR_HASH),
    "completeness or identity defect at or after the completion gate": (INTEGRITY, (PS_PUBLICATION,)),
    "mismatch in the authenticated scientific inputs": (INTEGRITY, _INVALID_OR_HASH),
    "completed label job used unauthenticated bytes": (INTEGRITY, _INVALID_OR_HASH),
    # 13.5
    "latched halt, cause outside 13.2": (EXECUTION, (PS_EXEC,)),
    # 13.4
    # Item 13.2: "exceeded its declared ceiling" only when a dispatch stop was actually reached. A projection
    # refusal that could not be cured maps to "halt during execution".
    "projection refusal not cured in time": (CEILING, (PS_EXEC,)),
    "dispatch stop reached with jobs or rechecks outstanding after the drain": (CEILING, (PS_CEILING,)),
}
# Correction-log kinds that A21 sends to the reviewer (items 4.5, 13.3, 14.3, 15.8).
K_CHECK, K_FOLLOW, K_CORRECTION, K_DEFECT, K_REPEAT, K_CANCEL, K_ACCESS, K_REVIEW = (
    "exploratory check", "declined or deferred follow-up", "correction", "post-adoption defect",
    "restoration, repeat or retry", "discretionary cancellation or omission", "unauthorized access", "review")
# Kinds that exist because items 13.2, 14.3 and 18.1 keep these records in the ledger and in the log.
K_CLASS, K_DEMOTE = "failure classification", "demotion or breach record"
REVIEWED_KINDS = (K_DEFECT, K_REPEAT, K_CANCEL, K_ACCESS)
POST_ADOPTION_KINDS = (K_DEFECT, K_CLASS, K_CANCEL, K_DEMOTE)
TERMINAL_CLASSES = (INTEGRITY, EXECUTION, CEILING)
B_ACCESS, B_OPENED = ("reading or assessment result accessed",
                      "reduced scope opened without completing the cancelled or omitted family")
REVIEWER_ROLE = "correction_reviewer"       # A21 item 20.2
CANCELLATION_FIELDS = ("act", "decided_utc", "reason", "preparation_had_begun", "resulting_side_status",
                       "reading_or_assessment_result_accessed")
DEMOTION_FIELDS = ("basis", "preparation_had_begun", "resulting_side_status")
Q_EXCLUSION, Q_UNKNOWN = "proposed exclusion", "unknown or ambiguous failure cause"
# The A20 status of a family that is not covered and whose preparation began (item 4.4). The ledger's schema
# has a not-assessed reason and no status field, so the status and its phase state are bound as one entry of
# the ledger's `external_records`: this exact label, and the SHA-256 of the A20 record that holds the status.
STATUS_PREFIX = "A20 status of "
STATUS_LABEL = re.compile(r"^%s(%s): %s; phase state: (.+)$"
                          % (re.escape(STATUS_PREFIX), "|".join(re.escape(f) for f in FAMILIES), re.escape(FAILED)))


def status_label(family, phase_state):
    """The label of the external record that binds a prepared family's A20 status and phase state."""
    return "%s%s: %s; phase state: %s" % (STATUS_PREFIX, family, FAILED, phase_state)
QUEUE_KINDS_NEEDING_LOG_ENTRY = ("correction", K_DEFECT, K_REPEAT, K_CANCEL, K_ACCESS)

# ---------------------------------------------------------------- sealing (LEDGER_DESIGN.md section 3)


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
            raise ValueError("duplicate JSON key")
        out[key] = value
    return out


def _no_constant(name):
    raise ValueError("non-finite JSON number")


def loads_strict(text):
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=_no_constant)


def parse_utc(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")


def parse_date(text):
    return datetime.strptime(text, "%Y-%m-%d")


# ---------------------------------------------------------------- JSON Schema subset (as validate_ledger.py)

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


def locate_a20_common(explicit=None):
    """The A20 ledger's common.schema.json: explicit path, then the environment, then the sibling package."""
    if explicit:
        return Path(explicit)
    env = os.environ.get(A20_COMMON_ENV)
    if env:
        return Path(env)
    return HERE.parent / "a20" / "ledger" / "schemas" / "common.schema.json"


class SchemaSet:
    """The A21 schemas and the pinned A20 common schema, loaded strictly. A keyword this validator does not
    implement is refused, and so is an A20 common schema whose bytes differ from the pin."""

    def __init__(self, directory=SCHEMA_DIR, a20_common=None, check_pin=True):
        self.directory = Path(directory)
        self.docs, self.files = {}, {}
        common_path = locate_a20_common(a20_common)
        try:
            raw = common_path.read_bytes()
        except OSError:
            raise ValueError("the A20 common schema cannot be read; pass --a20-common or set %s" % A20_COMMON_ENV)
        self.a20_common_sha256 = hashlib.sha256(raw).hexdigest()
        if check_pin and self.a20_common_sha256 != A20_COMMON_SHA256:
            raise ValueError("the A20 common schema differs from the pinned committed file")
        common = loads_strict(raw.decode("utf-8"))
        self._check(common, "a20 common.schema.json")
        if common.get("$id") != A20_COMMON_ID:
            raise ValueError("the A20 common schema has an unexpected $id")
        self.docs[A20_COMMON_ID] = common
        for path in sorted(self.directory.glob("*.schema.json")):
            data = path.read_bytes()
            doc = loads_strict(data.decode("utf-8"))
            self._check(doc, path.name)
            if doc.get("$id") in self.docs:
                raise ValueError("duplicate $id in %s" % path.name)
            self.docs[doc["$id"]] = doc
            self.files[path.name] = (doc, hashlib.sha256(data).hexdigest())
        for name in list(RECORD_FILES.values()) + ["a21_common.schema.json"]:
            if name not in self.files:
                raise ValueError("schema file missing: %s" % name)
        self._check_refs()
        check_vocabulary(common, self.docs[A21_COMMON_ID])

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

    def _check_refs(self):
        """Every $ref resolves, so a renamed A20 definition is refused at load and not at first use."""
        def walk(node, base):
            if isinstance(node, dict):
                if isinstance(node.get("$ref"), str):
                    try:
                        self.resolve(node["$ref"], base)
                    except (KeyError, TypeError):
                        raise ValueError("unresolvable $ref in %s" % base)
                for value in node.values():
                    walk(value, base)
            elif isinstance(node, list):
                for value in node:
                    walk(value, base)
        for doc_id, doc in self.docs.items():
            walk(doc, doc_id)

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

    def _kind_of(self, sub, base):
        """The `kind` constant of a oneOf alternative, following one $ref, or None."""
        try:
            if "$ref" in sub:
                sub, base = self.resolve(sub["$ref"], base)
            return sub["properties"]["kind"]["const"]
        except (KeyError, TypeError):
            return None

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
                    if isinstance(value, dict) and isinstance(value.get("kind"), str):
                        named = [r for sub, r in zip(schema[keyword], results)
                                 if self._kind_of(sub, base) == value["kind"]]
                        if len(named) == 1:
                            errors.extend(named[0])
                            continue
                errors.append("%s: must match exactly one alternative, matches %d" % (path, passed))
        if "not" in schema:
            sub_errors = []
            self._validate(value, schema["not"], base, path, sub_errors)
            if not sub_errors:
                errors.append("%s: matches a forbidden form" % path)


def check_vocabulary(a20_common, a21_common):
    """Every state string this validator and the A21 schemas use agrees with A20's committed vocabulary,
    and the validator's item 13 table equals the A21 schema's category list. Raises ValueError otherwise."""
    defs = a20_common["$defs"]
    statuses = set(defs["assessment_status"]["enum"])
    reasons = set(defs["not_assessed_reason"]["enum"])
    states = set(defs["phase_state"]["enum"])
    used_states = {PS_CANCELLED, PS_DEMOTED, PS_SEED, PS_HASH, PS_RANGE, PS_EXEC, PS_CEILING, PS_RECHECK,
                   PS_INVALID, PS_PUBLICATION}
    for _, allowed in CATEGORY_RULES.values():
        used_states |= set(allowed)
    if not {NOT_ASSESSED, FAILED} <= statuses:
        raise ValueError("an assessment status A21 uses is not in A20's committed vocabulary")
    if not ({R_NOT_BEGUN, R_EXEMPT, R_INPUTS} | set(R_KERNEL)) <= reasons:
        raise ValueError("a not-assessed reason A21 uses is not in A20's committed vocabulary")
    if not used_states <= states:
        raise ValueError("a phase state A21 uses is not in A20's committed vocabulary")
    if set(A20_PHASE_STATES) != states or len(set(A20_PHASE_STATES)) != len(A20_PHASE_STATES):
        raise ValueError("the validator's phase-state list differs from A20's committed vocabulary")
    if "no tested cells in family" not in defs["annotation"]["enum"]:
        raise ValueError("the annotation A21 item 6.5 uses is not in A20's committed vocabulary")
    try:
        defs["adverse_evidence"]["properties"]["state"]["enum"]
    except KeyError:
        raise ValueError("A20's adverse evidence states are missing")
    if REVIEWER_ROLE not in defs["actor"]["properties"]["role"]["enum"]:
        raise ValueError("the reviewer's role of A21 item 20.2 is not in A20's committed actor.role list")
    a21 = a21_common["$defs"]
    if tuple(a21["family"]["enum"]) != FAMILIES or tuple(a21["element"]["enum"]) != ELEMENTS:
        raise ValueError("the A21 schema's families or elements differ from the validator's")
    categories = [c for alt in a21["classification"]["properties"]["category"]["oneOf"]
                  for c in alt.get("enum", [])]
    if set(categories) != set(CATEGORY_RULES):
        raise ValueError("the A21 schema's item 13 categories differ from the validator's table")
    classes = set(a21["classification"]["properties"]["stop_class"]["enum"])
    if classes != {cls for cls, _ in CATEGORY_RULES.values()} | {UNDETERMINED}:
        raise ValueError("the A21 schema's stop classes differ from the validator's table")
    if a21["a20_common_binding"]["properties"]["sha256"]["const"] != A20_COMMON_SHA256:
        raise ValueError("the A21 schema pins another A20 common schema than the validator")
    return {"assessment_status": sorted(statuses), "not_assessed_reason": sorted(reasons),
            "phase_state": sorted(states), "phase_states_used_by_a21": sorted(used_states)}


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

    @property
    def version(self):
        return self.payload["record_version"]


class Report:
    def __init__(self):
        self.errors, self.unchecked, self.breaches = [], [], []

    def error(self, where, message):
        self.errors.append("%s: %s" % (where, message))

    def breach(self, where, message):
        """A state that item 4.3 keeps valid and that the adoption gate forbade. Never an error, never silent."""
        self.breaches.append("%s: %s" % (where, message))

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


# ---------------------------------------------------------------- header


def adoption_of(payload):
    return payload["a21"]["adoption"]


def bound(payload):
    """True when this version names the adoption commit and the external adoption record (item 4.6)."""
    return adoption_of(payload) is not None


def check_header(doc, report, fixture, schemas):
    p, where = doc.payload, doc.name
    if p["fixture"] is not fixture:
        report.error(where, "fixture flag does not match the mode (fixture documents only with --fixture)")
    if (p["record_version"] == 1) != (p["previous_version"] is None):
        report.error(where, "record_version 1 exactly when previous_version is null")
    prev = p["previous_version"]
    if isinstance(prev, dict) and prev["record_version"] != p["record_version"] - 1:
        report.error(where, "previous_version must be the immediately preceding version")
    match = FILE_NAME.match(doc.name)
    if not match or match.group(1) != RECORD_STEMS[doc.schema]:
        report.error(where, "file name must be %s.vNNNN.json (A21 items 4.6 and 21.2)" % RECORD_STEMS[doc.schema])
    elif int(match.group(2)) != p["record_version"]:
        report.error(where, "the file name's version differs from record_version")
    binding = p["schema_binding"]
    expected_file = RECORD_FILES[doc.schema]
    if binding["path"] != SCHEMA_REPO_PREFIX + expected_file:
        report.error(where, "schema_binding.path must name %s%s" % (SCHEMA_REPO_PREFIX, expected_file))
    if binding["sha256"] != schemas.files[expected_file][1]:
        report.error(where, "schema_binding.sha256 differs from the schema file this validator holds")
    if not fixture:
        if binding["commit"] == NULL_COMMIT:
            report.error(where, "schema_binding.commit is the null commit; a record binds the committed schema")
        if UNNAMED_OWNER.search(p["record_owner"]):
            report.error(where, "the record owner is not named (A21 items 4.6 and 21.2)")
    if bound(p) and p["record_version"] == 1:
        report.error(where, "the version current at adoption cannot name the adoption commit or the external "
                            "adoption record; the first later version names both (items 4.6, 21.2)")


# ---------------------------------------------------------------- classification (item 13)


def check_classification(c, report, w):
    cls, cat, state, latched = c["stop_class"], c["category"], c["phase_state"], c["latched_halt"]
    if cls == UNDETERMINED:
        if cat is not None or state is not None or latched:
            report.error(w, "an unknown or ambiguous cause carries no category, phase state or latch until the "
                            "reviewer determines it (item 13)")
        return
    if cat is None:
        report.error(w, "a determined stop names its item 13 category")
        return
    rule_class, allowed = CATEGORY_RULES[cat]
    if rule_class != cls:
        report.error(w, "the category belongs to another item 13 stop class")
        return
    if cls in (RESUMABLE, RESTORATION):
        if state is not None or latched:
            report.error(w, "a resumable interruption or a restoration is not terminal: it carries no phase "
                            "state and no latched halt (items 13.1, 13.3)")
        return
    if cls == EXECUTION and not latched:
        report.error(w, "a terminal execution failure is a latched halt (item 13.5)")
    if cls == CEILING and latched:
        report.error(w, "a ceiling or projection end is not a latched halt (item 13.4)")
    # Draft 4: a latched halt whose cause is listed in 13.2 maps to that cause's state, not to the latch's.
    if state not in allowed:
        report.error(w, "the phase state is not one item 13.2's mapping allows for this category")


# ---------------------------------------------------------------- eligibility ledger


def _applicable(family, element):
    return not (element == CROWDING_ONLY and family != "crowding")


def all_pass(fam):
    return all(e["result"] == "pass" for e in fam["elements"] if _applicable(fam["family"], e["element"]))


def terminal(fam):
    """A family with a defect classified as a terminal failure under item 13."""
    return any(d["classification"] is not None and d["classification"]["stop_class"] in TERMINAL_CLASSES
               for d in fam["post_adoption_defects"])


def unpopulated(payload):
    """The families that keep a ledger payload from being the populated version of item 4.6."""
    out = []
    for fam in payload["families"]:
        results = [e["result"] for e in fam["elements"] if _applicable(fam["family"], e["element"])]
        if fam["determination"] is None or any(r not in ("pass", "refusal") for r in results):
            out.append(fam["family"])
    return out


GATE_UNRESOLVED = ('the eligibility ledger version current at adoption holds no "unresolved" entry: no published '
                   "variant family is left unresolved at adoption (item 4.6; At adoption)")
GATE_UNAPPROVED = ("at adoption a family that is not eligible is excluded by an exclusion that is "
                   "one the reviewer approved under item 4 before the adoption commit (At adoption)")


def approved_exclusions(fam):
    """The exclusions of a family that the reviewer approved, whatever the element records now say."""
    return [x for x in fam["exclusions"] if x["review"] is not None and x["review"]["outcome"] == "approved"]


def applicable_exclusions(fam):
    """The approved exclusions that still apply: each rests on an element now recorded as a refusal. An approved
    exclusion whose element was remedied later is superseded and is history (items 2 and 4.2)."""
    results = {e["element"]: e["result"] for e in fam["elements"]}
    return [x for x in approved_exclusions(fam) if results.get(x["failed_element"]) == "refusal"]


def status_bindings(payload):
    """The A20 statuses a ledger version binds for prepared families, as {family: [phase state, ...]}, and the
    number of external records whose label starts as such a binding and is not one."""
    bound_states, malformed = {}, 0
    for record in payload["external_records"]:
        match = STATUS_LABEL.match(record["label"])
        if match and match.group(2) in A20_PHASE_STATES:
            bound_states.setdefault(match.group(1), []).append(match.group(2))
        elif record["label"].startswith(STATUS_PREFIX):
            malformed += 1
    return bound_states, malformed


def closure_superseded(old, new, frozen):
    """True when a later version may drop a family's recorded closure: before adoption, when every approved
    exclusion that excluded the family has been remedied. Only disposition (a) can be recorded before adoption.
    The exclusion stood in the older version and none stands in the newer one, where each approved exclusion's
    element passes on a check dated no earlier than the approval (check_ledger refuses any other). The earlier
    sealed versions keep the closure. After adoption a recorded closure is fixed, whatever its disposition."""
    return not frozen and new["closure"] is None and bool(applicable_exclusions(old)) \
        and not applicable_exclusions(new)


def adoption_gate(payload):
    """What the adoption gate of draft 6 forbids in the ledger version current at adoption, as (family, rule)
    pairs: an "unresolved" determination, and a family that is not eligible and has no applicable exclusion
    that the reviewer approved.

    The gate is by family, as A21 words it ("At adoption": each family is eligible, or excluded by an exclusion
    the reviewer approved). A family whose determination is eligible passes, provided that every element of
    that family passes, whatever proposals it still carries. A family that is not eligible passes with at least
    one approved exclusion that rests on a refusal. Its other proposals stay in the ledger and do not block:
    the gate does not ask that every historical proposal be approved."""
    out = []
    for fam in payload["families"]:
        if fam["determination"] == "unresolved":
            out.append((fam["family"], GATE_UNRESOLVED))
        if fam["determination"] is None or (fam["determination"] == "eligible" and all_pass(fam)):
            continue      # a family with no determination is refused as unpopulated, by its own rule
        if not applicable_exclusions(fam):
            out.append((fam["family"], GATE_UNAPPROVED))
    return out


def check_cancellation(d, report, w):
    """Item 14.3: the sides of a cancelled or omitted family."""
    if not json_equal(d["resulting_side_status"], expected_side_status(d["preparation_had_begun"], True)):
        report.error(w, "the cancelled family's sides follow item 14.3: incomplete or failed with "
                        "cancelled under item 7 if preparation had begun, otherwise not assessed with "
                        "commissioned, with preparation not yet begun; never exempt under A16")


def check_demotion(d, cancellation, report, w):
    """Item 14.3: a demotion or breach record against the cancellation or omission it follows from."""
    if not json_equal(d["resulting_side_status"], expected_side_status(d["preparation_had_begun"], False)):
        report.error(w, "a demoted family's sides follow item 14.3: incomplete or failed with "
                        "demoted to exploratory under item 7 if preparation had begun, otherwise "
                        "not assessed")
    if cancellation is not None and \
            (d["basis"] == B_ACCESS) != cancellation["reading_or_assessment_result_accessed"]:
        report.error(w, "the basis of a demotion or breach record agrees with whether a reading or an "
                        "assessment result had been accessed (item 14.3)")


RATCHET = ("preparation, once a record of the family establishes it, is never reversed: a later record of the "
           "same family says preparation had not begun, or returns its sides to not assessed (Definitions; "
           "items 14.3, 18.2)")


STATUS_RESET = ("a family whose preparation an earlier record establishes is not returned to a not-assessed "
                "reason, whatever its eligibility was in between: no earlier status ratchet is reversed "
                "(Definitions; item 4.4)")


def check_ratchet(events, report):
    """Reconcile a family's preparation history by event time. `events` holds (time, begun, where) for one
    family: its cancellations and omissions by the date of the act, its demotion and breach records by their
    record, a terminal failure by its classification, which establishes preparation because item 4.5 has
    the check that finds it begin preparation, and a bound A20 status "incomplete or failed" by the sealing
    time of the first ledger version that binds it. No record at or after the first that establishes
    preparation may say that preparation had not begun. Each record's side status follows its own flag under
    item 14.3, so a record refused here is also the one that would return the sides to "not assessed"."""
    established = False
    for when, begun, w in sorted(events, key=lambda ev: (ev[0], not ev[1])):
        if begun:
            established = True
        elif established:
            report.error(w, RATCHET)


def preparation_records(doc):
    """The dated records of one ledger or log version that say whether a family's preparation had begun, as
    (family, event time, begun, where)."""
    out = []
    if doc.schema == LEDGER:
        for fam in doc.payload["families"]:
            name, w = fam["family"], "%s %s" % (doc.name, fam["family"])
            out += [(name, parse_utc(d["decided_utc"]), d["preparation_had_begun"], "%s %s" % (w, d["decision_id"]))
                    for d in fam["discretionary_decisions"]]
            out += [(name, parse_utc(d["recorded_utc"]), d["preparation_had_begun"], "%s %s" % (w, d["demotion_id"]))
                    for d in fam["demotions"]]
            out += [(name, parse_utc(d["classification"]["classified_utc"]), True, "%s %s" % (w, d["defect_id"]))
                    for d in fam["post_adoption_defects"]
                    if d["classification"] is not None and d["classification"]["stop_class"] in TERMINAL_CLASSES]
    elif doc.schema == LOG:
        for e in doc.payload["entries"]:
            w = "%s %s" % (doc.name, e["entry_id"])
            if e["kind"] == K_CANCEL:
                out.append((e["family"], parse_utc(e["decided_utc"]), e["preparation_had_begun"], w))
            elif e["kind"] == K_DEMOTE:
                out.append((e["family"], parse_utc(e["recorded_utc"]), e["preparation_had_begun"], w))
            elif e["kind"] == K_CLASS and e["classification"]["stop_class"] in TERMINAL_CLASSES:
                out.append((e["family"], parse_utc(e["classification"]["classified_utc"]), True, w))
    return out


def check_preparation(docs, report):
    """The preparation ratchet over every supplied version of the eligibility ledger and of the correction log
    together. The evidence that a family's preparation began is kept for the whole of both chains, whatever
    the family's eligibility does afterward: a bound A20 status stays evidence after a remedy drops the
    binding, and a record of one chain is evidence against a record of the other.

    Dated records (cancellations, omissions, demotions, breach records, terminal classifications) are
    reconciled by event time, with a bound status dated by the sealing of the first version that binds it,
    since the ledger holds no earlier date for it. A record dated before the establishing event keeps its own
    truth. A not-assessed reason is a statement of the ledger version that carries it, so it is refused in
    every version after the first that binds the family's status, by version order, and in every version
    sealed at or after the first dated record that establishes preparation."""
    ledgers = sorted((d for d in docs if d.schema == LEDGER), key=lambda d: d.version)
    events, first_bound, first_dated = {}, {}, {}
    for doc in docs:
        for family, when, begun, w in preparation_records(doc):
            events.setdefault(family, []).append((when, begun, w))
            if begun and (family not in first_dated or when < first_dated[family]):
                first_dated[family] = when
    for doc in ledgers:
        for family in status_bindings(doc.payload)[0]:
            if family not in first_bound:
                first_bound[family] = doc.version
                events.setdefault(family, []).append((parse_utc(doc.payload["created_utc"]), True, doc.name))
    for family_events in events.values():
        check_ratchet(family_events, report)
    for doc in ledgers:
        created = parse_utc(doc.payload["created_utc"])
        for fam in doc.payload["families"]:
            name = fam["family"]
            if fam["a20_reason"] is not None and (
                    (name in first_bound and doc.version > first_bound[name])
                    or (name in first_dated and created >= first_dated[name])):
                report.error("%s %s" % (doc.name, name), STATUS_RESET)


def check_ledger(doc, report):
    p, where = doc.payload, doc.name
    adopted = bound(p)
    created = parse_utc(p["created_utc"])
    decisions = {d["decision_id"]: (f["family"], d) for f in p["families"] for d in f["discretionary_decisions"]}
    if tuple(f["family"] for f in p["families"]) != FAMILIES:
        report.error(where, "the ledger holds the three published variant families, once each, in the fixed "
                            "order (item 4.1)")
    seen_ids = set()
    statuses, malformed = status_bindings(p)
    if malformed:
        report.error(where, "an external record labelled as an A20 status binding names one of the three "
                            "families, the status \"incomplete or failed\" and one of A20's phase states "
                            "(item 4.4)")

    def unique(identifier, w):
        if identifier in seen_ids:
            report.error(w, "duplicate identifier in the ledger")
        seen_ids.add(identifier)

    for fam in p["families"]:
        name = fam["family"]
        w = "%s %s" % (where, name)
        if tuple(e["element"] for e in fam["elements"]) != ELEMENTS:
            report.error(w, "each family records the eleven elements of item 3, once each, in item order")
            continue
        results = {}
        for e in fam["elements"]:
            ew = "%s element %d" % (w, ELEMENTS.index(e["element"]) + 1)
            results[e["element"]] = e["result"]
            fields = (e["evidence_sha256"], e["checked_utc"], e["checked_by"])
            if e["result"] in ("pass", "refusal"):
                if any(f is None for f in fields):
                    report.error(ew, "a pass or refusal has its evidence hash, its date and who ran the check "
                                     "(item 4.1)")
                elif parse_utc(e["checked_utc"]) > created:
                    report.error(ew, "an element's check is dated no later than the version that records it")
            elif any(f is not None for f in fields):
                report.error(ew, "an element with no pass or refusal carries no evidence, date or checker")
            if e["result"] == "not applicable" and _applicable(name, e["element"]):
                report.error(ew, "only the crowding kernel element, on a sigma family, is not applicable "
                                 "(item 3.8)")
            if not _applicable(name, e["element"]) and e["result"] != "not applicable":
                report.error(ew, "the crowding kernel element applies to crowding only (item 3.8)")
        det = fam["determination"]
        # Only an approved exclusion that still rests on a refusal excludes the family. One whose element was
        # remedied before adoption is superseded: it stays in the ledger with its review, as history.
        approved = applicable_exclusions(fam)
        passed = all_pass(fam)
        if det is None and adopted:
            report.error(w, "coverage is fixed at adoption: every family is eligible, excluded or unresolved "
                            "(item 2)")
        if det == "eligible" and not passed:
            report.error(w, "a family is eligible only if every element of item 3 passed (item 2)")
        if det in ("excluded", "unresolved") and passed:
            report.error(w, "a family whose every element passed is eligible (item 2: if and only if)")
        if det == "excluded" and not approved:
            report.error(w, "an excluded family has a proposed exclusion that the reviewer approved (item 4.2) "
                            "and that rests on an element recorded as a refusal")
        if det != "excluded" and approved:
            report.error(w, "an approved exclusion that rests on a refusal makes the family excluded")
        if det == "unresolved" and adopted:
            report.breach(w, "the family is recorded as unresolved in a version that names the adoption: the "
                             "adoption breached the gate, and the family is not closed until the reviewer "
                             "resolves the question under item 4.3 (items 4.3, 4.6; At adoption)")
        reason, predicate = fam["a20_reason"], fam["predicate_elements"]
        status = statuses.get(name, [])
        if len(status) > 1:
            report.error(w, "a family's A20 status is bound once (item 4.4)")
        if det in ("excluded", "unresolved"):
            # Item 4.4's "applicable A20 reason" is read as the A20 status entry that applies. For a family
            # whose preparation had not begun that is "not assessed" with its reason. For a family whose
            # preparation began it is "incomplete or failed" with its preserved phase state, which carries no
            # reason: the reason is then null, and the status and phase state are bound as an external record.
            if (reason is None) == (not status) or not predicate:
                report.error(w, "an excluded or unresolved family gives its exact predicate and the A20 entry "
                                "that applies, one and not both: its not-assessed reason, or for a family "
                                "whose preparation began the bound status \"incomplete or failed\" with its "
                                "phase state (item 4.4)")
            # "commissioned, with preparation not yet begun" is allowed here. A21's Definitions keep a separate
            # commissioning made before adoption as it happened, and item 4.4 asks for the applicable A20
            # reason. The commissioning record and the A20 assessment history are verified outside this
            # validator (RECORDS_DESIGN.md section 6).
            if reason is not None and (KERNEL_ELEMENT in predicate) != (reason in R_KERNEL):
                report.error(w, "the kernel-certification reason is used exactly when that element is the "
                                "predicate (item 4.4)")
            if any(results.get(el) == "pass" for el in predicate):
                report.error(w, "the predicate names an element that passed")
            if det == "excluded" and approved and set(predicate) != {x["failed_element"] for x in approved}:
                report.error(w, "an excluded family's predicate is the failed element of its approved exclusion")
        elif reason is not None or predicate or status:
            report.error(w, "only an excluded or unresolved family carries an A20 reason and predicate here, "
                            "or binds an A20 status here")
        for x in fam["exclusions"]:
            xw = "%s %s" % (w, x["exclusion_id"])
            unique(x["exclusion_id"], xw)
            review = x["review"]
            if review is not None:
                if parse_utc(review["reviewed_utc"]) < parse_utc(x["dated_utc"]):
                    report.error(xw, "the review follows the proposal")
                if parse_utc(review["reviewed_utc"]) > created:
                    report.error(xw, "a review is dated no later than the version that records it (items 4.2, "
                                     "4.5)")
                if review["outcome"] == "approved" and results.get(x["failed_element"]) != "refusal":
                    # Superseded before adoption: the element now passes, on a check dated no earlier than
                    # the approval. Anything else is an approval of an exclusion that never applied.
                    record = next(e for e in fam["elements"] if e["element"] == x["failed_element"])
                    if record["result"] != "pass" or record["checked_utc"] is None \
                            or parse_utc(record["checked_utc"]) < parse_utc(review["reviewed_utc"]):
                        report.error(xw, "an approved exclusion rests on an element recorded as a refusal, or "
                                         "is superseded by a pass of that element dated no earlier than the "
                                         "approval (items 2, 4.2)")
        for d in fam["post_adoption_defects"]:
            dw = "%s %s" % (w, d["defect_id"])
            unique(d["defect_id"], dw)
            if not adopted:
                report.error(dw, "a post-adoption defect is recorded only in a version that names the adoption "
                                 "(item 4.5)")
            if det != "eligible":
                report.error(dw, "post-adoption defects are recorded for covered families (item 4.5)")
            if d["classification"] is not None:
                check_classification(d["classification"], report, dw)
                if parse_utc(d["classification"]["classified_utc"]) < parse_utc(d["recorded_utc"]):
                    report.error(dw, "the classification follows the defect's record")
        for d in fam["discretionary_decisions"]:
            dw = "%s %s" % (w, d["decision_id"])
            unique(d["decision_id"], dw)
            if not adopted:
                report.error(dw, "a cancellation or omission of a covered family is recorded only in a version "
                                 "that names the adoption (item 14.3)")
            if det != "eligible":
                report.error(dw, "only a covered family can be cancelled or omitted; an uncovered family is "
                                 "excluded or unresolved under item 4 (item 14.3)")
            check_cancellation(d, report, dw)
        named = set()
        for d in fam["demotions"]:
            dw = "%s %s" % (w, d["demotion_id"])
            unique(d["demotion_id"], dw)
            if not adopted:
                report.error(dw, "a demotion or breach record is recorded only in a version that names the "
                                 "adoption (item 14.3)")
            if det != "eligible":
                report.error(dw, "only a covered family is demoted to exploratory (item 14.3)")
            if terminal(fam):
                report.error(dw, "a family already in a terminal failure under item 13 keeps its recorded "
                                 "failure state and is not demoted (item 14.3)")
            owner, cancellation = decisions.get(d["decision_id"], (None, None))
            if cancellation is None or owner == name or d["decision_id"] in named:
                report.error(dw, "a demotion or breach record names one cancellation or omission of another "
                                 "family than the cancelled or omitted one, once (item 14.3)")
            named.add(d["decision_id"])
            check_demotion(d, cancellation, report, dw)
        closure = fam["closure"]
        if closure is not None:
            cw = "%s closure" % w
            disposition = closure["disposition"]
            if parse_utc(closure["closed_utc"]) > created:
                report.error(cw, "a closure is dated no later than the version that records it (Definitions)")
            if det in (None, "unresolved"):
                report.error(cw, "an unresolved eligibility question is not closure (Definitions)")
            elif det == "excluded" and disposition != "a":
                report.error(cw, "an excluded family closes only under disposition (a) (Definitions)")
            elif det == "excluded" and approved and parse_utc(closure["closed_utc"]) < \
                    min(parse_utc(x["review"]["reviewed_utc"]) for x in approved):
                # `approved` holds the applicable exclusions only: a superseded approval closes nothing.
                report.error(cw, "a closure under disposition (a) is dated no earlier than the reviewer's "
                                 "approval of the exclusion, and is never backdated (Definitions; item 4.5)")
            elif det == "eligible":
                if disposition == "a":
                    report.error(cw, "a covered family closes only under disposition (b) or (c) (Definitions)")
                elif not adopted:
                    report.error(cw, "dispositions (b) and (c) are recorded only in a version that names the "
                                     "adoption (Definitions)")
                elif disposition == "c" and not terminal(fam):
                    report.error(cw, "disposition (c) needs a terminal failure classified under item 13 in "
                                     "this ledger (Definitions)")
                elif disposition == "b" and terminal(fam):
                    report.error(cw, "a family in a terminal failure does not close by publication "
                                     "(Definitions; item 13.2)")
            if fam["discretionary_decisions"]:
                report.error(cw, "a family cancelled or omitted in breach of item 14.3 is not closed "
                                 "(Definitions)")
    closures = [f["closure"] for f in p["families"]]
    close = p["campaign_close"]
    if (close is not None) != all(c is not None for c in closures):
        report.error(where, "the campaign's close is recorded exactly when all three families' closures are "
                            "(Definitions)")
    elif close is not None and close["closed_utc"] != max(c["closed_utc"] for c in closures):
        report.error(where, "the campaign's close is dated as the third family's closure (Definitions)")


# ---------------------------------------------------------------- correction log


def expected_side_status(begun, cancelled):
    """Item 14.3: the status of a cancelled family's sides, or of a demoted family's sides."""
    if begun:
        return {"status": FAILED, "reason": None, "phase_state": PS_CANCELLED if cancelled else PS_DEMOTED}
    return {"status": NOT_ASSESSED, "reason": R_NOT_BEGUN, "phase_state": None}


def check_log(doc, report):
    p, where = doc.payload, doc.name
    adopted = bound(p)
    demoted = set()
    seen = {}
    last = None
    for n, e in enumerate(p["entries"]):
        eid, kind = e["entry_id"], e["kind"]
        w = "%s %s" % (where, eid)
        if eid in seen:
            report.error(w, "duplicate entry_id")
        recorded = parse_utc(e["recorded_utc"])
        if last is not None and recorded < last:
            report.error(w, "entries are appended in time order")
        last = recorded
        if recorded > parse_utc(p["created_utc"]):
            report.error(w, "an entry is recorded no later than the version that holds it")
        if kind in POST_ADOPTION_KINDS and not adopted:
            report.error(w, "this kind of entry exists only in a version that names the adoption (items 4.5, "
                            "13, 14.3)")
        if kind == K_CHECK:
            for r in e["results"]:
                if (r["outcome"] == "adverse") != (r["adverse_state"] is not None):
                    report.error(w, "an adverse result, and only an adverse result, carries A20's adverse "
                                    "evidence state (A20 item 2)")
        elif kind == K_CANCEL:
            if e["act"] == "omission" and e["decided_utc"] != e["recorded_utc"]:
                report.error(w, "an omission has no single act and is dated by its record (item 14.3)")
            if parse_utc(e["decided_utc"]) > recorded:
                report.error(w, "the act is dated no later than its record")
            check_cancellation(e, report, w)
        elif kind == K_DEMOTE:
            cancellation = seen.get(e["cancellation_entry_id"])
            if cancellation is None or cancellation["kind"] != K_CANCEL \
                    or cancellation["ledger_decision_id"] != e["ledger_decision_id"]:
                report.error(w, "a demotion or breach record names the earlier cancellation or omission entry "
                                "it follows from (item 14.3)")
                cancellation = None
            elif cancellation["family"] == e["family"] or (e["cancellation_entry_id"], e["family"]) in demoted:
                report.error(w, "a demotion or breach record names another family than the cancelled or "
                                "omitted one, once (item 14.3)")
            demoted.add((e["cancellation_entry_id"], e["family"]))
            check_demotion(e, cancellation, report, w)
        elif kind == K_CLASS:
            c = e["classification"]
            check_classification(c, report, w)
            if parse_utc(c["classified_utc"]) > recorded:
                report.error(w, "the classification is dated no later than its record")
            if not any(o["kind"] == K_DEFECT and o["family"] == e["family"]
                       and o["ledger_defect_id"] == e["ledger_defect_id"] for o in seen.values()):
                report.error(w, "a failure classification names an earlier post-adoption defect entry of the "
                                "same family (items 4.5, 13)")
        elif kind == K_ACCESS:
            if parse_utc(e["occurred_utc"]) > recorded:
                report.error(w, "the access is recorded with its actual time, which precedes its record "
                                "(item 15.8)")
        elif kind == K_REVIEW:
            target = seen.get(e["of_entry_id"])
            if target is None:
                report.error(w, "a review names an earlier entry")
            elif target["kind"] == K_REVIEW:
                report.error(w, "a review reviews an entry, not another review")
            elif parse_utc(e["reviewed_utc"]) < parse_utc(target["recorded_utc"]):
                report.error(w, "a review follows the entry it reviews")
            if parse_utc(e["reviewed_utc"]) > recorded:
                report.error(w, "the review is dated no later than its record")
        seen[eid] = e


# ---------------------------------------------------------------- review queue


def check_queue(doc, report):
    p, where = doc.payload, doc.name
    seen = set()
    for item in p["items"]:
        w = "%s %s" % (where, item["item_id"])
        if item["item_id"] in seen:
            report.error(w, "duplicate item_id")
        seen.add(item["item_id"])
        opened = parse_utc(item["opened_utc"])
        subject = item["subject"]
        if subject["kind"] == Q_EXCLUSION and (subject["exclusion_id"] is None or subject["family"] is None):
            report.error(w, "a proposed exclusion's review names the family and the exclusion")
        if subject["kind"] != Q_EXCLUSION and subject["exclusion_id"] is not None:
            report.error(w, "only a proposed exclusion's review names an exclusion")
        if subject["kind"] in QUEUE_KINDS_NEEDING_LOG_ENTRY and subject["correction_log_entry_id"] is None:
            report.error(w, "this review names the correction-log entry it concerns")
        objections = set()
        for o in item["unresolved_objections"]:
            if o["objection_id"] in objections:
                report.error(w, "duplicate objection_id")
            objections.add(o["objection_id"])
            if (o["state"] == "resolved") != (o["resolution"] is not None):
                report.error(w, "an objection is resolved exactly when its resolution is recorded")
        open_objection = any(o["state"] == "unresolved" for o in item["unresolved_objections"])
        if item["pending_state"] == "pending":
            if item["next_review_date"] is None or item["pending_detail"] is None:
                report.error(w, "a pending review has its next review date and its pending state (A20 item 7)")
            else:
                try:
                    if parse_date(item["next_review_date"]) < parse_date(item["opened_utc"][:10]):
                        report.error(w, "the next review date is not before the item was opened")
                except ValueError:
                    report.error(w, "next_review_date is not a calendar date")
            if item["closed_utc"] is not None:
                report.error(w, "a pending review has no closing time")
        else:
            if item["closed_utc"] is None or parse_utc(item["closed_utc"]) < opened:
                report.error(w, "a closed review has its closing time, at or after its opening")
            if item["next_review_date"] is not None:
                report.error(w, "a closed review has no next review date")
            if open_objection:
                # A convention of this package. A20 item 7 bars bypassing an unresolved material concern at
                # release. The records hold no materiality, so no review closes over any unresolved objection.
                report.error(w, "a review is not closed over an unresolved objection (a convention of this "
                                "package, stricter than A20 item 7, which names a material concern at release)")


# ---------------------------------------------------------------- version chain


def _by(items, key):
    return {i[key]: i for i in items}


FLOOR = ("a post-adoption record is dated before the version current at adoption was sealed (items 4.5, "
         "14.3)")


def _chain_ledger(older, newer, report, current=None, floor=None):
    # The last version without the adoption binding is the ledger as it stood at adoption, so the freeze
    # applies from the first version that binds the adoption. `current` is that version when it was supplied.
    # `floor` is the latest sealing time of the versions current at adoption among the records supplied. It is
    # carried through every later version, so a record added in any of them is held to it.
    frozen = bound(newer.payload)
    first = frozen and not bound(older.payload)
    if first and unpopulated(older.payload):
        report.error(older.name, "the eligibility ledger version current at adoption is a populated version, "
                                 "never an empty initial record: every family has its element records and is "
                                 "eligible, excluded or unresolved (item 4.6)")
    if first:
        # Draft 6: the gate forbade this adoption. Item 4.3 still lets the question be resolved afterward, so
        # the chain is not refused. The breach is reported every time the chain is checked.
        for subject, rule in adoption_gate(older.payload):
            report.breach("%s %s" % (older.name, subject), "the adoption was made over a ledger that the "
                          "adoption gate forbids: " + rule)
    old_fams = _by(older.payload["families"], "family")
    # A closure superseded before adoption reopens the campaign with it: the close is recorded exactly when all
    # three closures are, so it is dropped in the same version and in no other case.
    reopened = newer.payload["campaign_close"] is None and any(
        f["family"] in old_fams and old_fams[f["family"]]["closure"] is not None
        and closure_superseded(old_fams[f["family"]], f, frozen) for f in newer.payload["families"])
    if older.payload["campaign_close"] is not None and not reopened and \
            not json_equal(older.payload["campaign_close"], newer.payload["campaign_close"]):
        report.error(newer.name, "the recorded close of the campaign is kept unchanged (Definitions)")
    for fam in newer.payload["families"]:
        o = old_fams.get(fam["family"])
        if o is None:
            continue
        w = "%s %s" % (newer.name, fam["family"])
        if frozen:
            if not json_equal(o["elements"], fam["elements"]):
                report.error(w, "element records are fixed at adoption (item 2)")
            if first and o["determination"] != fam["determination"]:
                report.error(w, "the first version that names the adoption carries the determinations of the "
                                "version current at adoption forward unchanged (item 4.6)")
            elif o["determination"] != fam["determination"] and \
                    (o["determination"], fam["determination"]) != ("unresolved", "excluded"):
                report.error(w, "coverage is fixed at adoption: only an unresolved question may later be "
                                "resolved as an exclusion (items 2, 4.3, 4.5)")
            elif o["determination"] != fam["determination"]:
                # Unresolved to excluded, after adoption. By the rule above a family is unresolved in a version
                # that names the adoption only if it was recorded so in the version current at adoption.
                report.breach(w, "an unresolved question is resolved as an exclusion after adoption under item "
                                 "4.3: valid only for a question recorded as unresolved at adoption, which the "
                                 "adoption gate forbade (items 4.3, 4.5; At adoption)")
                if current is not None and any(
                        x["review"] is not None and x["review"]["outcome"] == "approved"
                        and parse_utc(x["review"]["reviewed_utc"]) < parse_utc(current.payload["created_utc"])
                        for x in fam["exclusions"]):
                    report.error(w, "a later approval is dated when it occurs and is never backdated: it is "
                                    "not dated before the version current at adoption was sealed (item 4.5)")
            if set(_by(fam["exclusions"], "exclusion_id")) - set(_by(o["exclusions"], "exclusion_id")):
                report.error(w, "no new exclusion is proposed after adoption (item 4.3)")
            if floor is not None:
                for kind, key, ident in (("post_adoption_defects", "recorded_utc", "defect_id"),
                                         ("discretionary_decisions", "decided_utc", "decision_id"),
                                         ("demotions", "recorded_utc", "demotion_id")):
                    for d in fam[kind]:
                        if parse_utc(d[key]) < floor:
                            report.error("%s %s" % (w, d[ident]), FLOOR)
                # Dispositions (b) and (c) are events after adoption: publication, or a terminal failure.
                if fam["closure"] is not None and fam["closure"]["disposition"] in ("b", "c") \
                        and parse_utc(fam["closure"]["closed_utc"]) < floor:
                    report.error("%s closure" % w, FLOOR)
        else:
            old_results = {e["element"]: e["result"] for e in o["elements"]}
            for e in fam["elements"]:
                if old_results.get(e["element"]) is not None and e["result"] is None:
                    report.error(w, "a recorded pass or refusal is never withdrawn to no record")
        new_x = _by(fam["exclusions"], "exclusion_id")
        for xid, x in _by(o["exclusions"], "exclusion_id").items():
            n = new_x.get(xid)
            if n is None:
                report.error(w, "%s: a proposed exclusion stays in the ledger (item 4.1)" % xid)
            elif not json_equal({k: v for k, v in x.items() if k != "review"},
                                {k: v for k, v in n.items() if k != "review"}) or \
                    (x["review"] is not None and x["review"]["outcome"] != "unresolved"
                     and not json_equal(x["review"], n["review"])) or \
                    (x["review"] is not None and n["review"] is None):
                report.error(w, "%s: a recorded exclusion and its review are kept unchanged; only an unresolved "
                                "question may later be resolved (item 4.3)" % xid)
        new_d = _by(fam["post_adoption_defects"], "defect_id")
        for did, d in _by(o["post_adoption_defects"], "defect_id").items():
            n = new_d.get(did)
            if n is None:
                report.error(w, "%s: a recorded defect is never dropped (item 4.5)" % did)
                continue
            settled = d["classification"] is not None and d["classification"]["stop_class"] != UNDETERMINED
            if not json_equal({k: v for k, v in d.items() if k != "classification"},
                              {k: v for k, v in n.items() if k != "classification"}) or \
                    (settled and not json_equal(d["classification"], n["classification"])) or \
                    (d["classification"] is not None and n["classification"] is None):
                report.error(w, "%s: a recorded defect and its determined classification are kept unchanged"
                             % did)
        new_dd = _by(fam["discretionary_decisions"], "decision_id")
        for did, d in _by(o["discretionary_decisions"], "decision_id").items():
            if did not in new_dd or not json_equal(d, new_dd[did]):
                report.error(w, "%s: a recorded discretionary decision is kept unchanged (item 14.3)" % did)
        new_dm = _by(fam["demotions"], "demotion_id")
        for did, d in _by(o["demotions"], "demotion_id").items():
            if did not in new_dm or not json_equal(d, new_dm[did]):
                report.error(w, "%s: a recorded demotion or breach record is kept unchanged (item 14.3)" % did)
        if o["closure"] is not None and not json_equal(o["closure"], fam["closure"]) \
                and not closure_superseded(o, fam, frozen):
            report.error(w, "a recorded closure is kept unchanged; only a closure under disposition (a) whose "
                            "exclusion is remedied before adoption is superseded, by a version that records no "
                            "closure (Definitions; items 2, 3)")


def _chain_log(older, newer, report, current=None, floor=None):
    old, new = older.payload["entries"], newer.payload["entries"]
    if len(new) < len(old) or not all(json_equal(a, b) for a, b in zip(old, new)):
        report.error(newer.name, "the correction log is append-only: every earlier entry is kept unchanged and "
                                 "in place (A20 item 7)")
    elif bound(newer.payload) and floor is not None:
        for e in new:
            if e["kind"] not in POST_ADOPTION_KINDS:
                continue
            # The record's own date, and for a cancellation the date of the act it records.
            dates = [e["recorded_utc"]] + ([e["decided_utc"]] if e["kind"] == K_CANCEL else [])
            if any(parse_utc(d) < floor for d in dates):
                report.error("%s %s" % (newer.name, e["entry_id"]), FLOOR)


def _chain_queue(older, newer, report, current=None, floor=None):
    new_items = _by(newer.payload["items"], "item_id")
    for iid, o in _by(older.payload["items"], "item_id").items():
        n = new_items.get(iid)
        w = "%s %s" % (newer.name, iid)
        if n is None:
            report.error(w, "a queued review is never dropped (A20 item 7)")
            continue
        if o["opened_utc"] != n["opened_utc"] or not json_equal(o["subject"], n["subject"]):
            report.error(w, "a queued review keeps its opening date and subject")
        if o["pending_state"] == "closed" and not json_equal(o, n):
            report.error(w, "a closed review is kept unchanged; a reopened matter is a new item")
        new_obj = _by(n["unresolved_objections"], "objection_id")
        for oid, ob in _by(o["unresolved_objections"], "objection_id").items():
            nb = new_obj.get(oid)
            if nb is None or (ob["raised_utc"], ob["text"]) != (nb["raised_utc"], nb["text"]) or \
                    (ob["state"] == "resolved" and not json_equal(ob, nb)):
                report.error(w, "%s: an objection is kept; it is resolved on the record, never removed" % oid)


CHAIN = {LEDGER: _chain_ledger, LOG: _chain_log, QUEUE: _chain_queue}


def current_at_adoption(versions):
    """The version current at adoption: the one whose immediate successor is the first to name the adoption.
    None when the supplied versions do not hold that pair."""
    versions = sorted(versions, key=lambda d: d.version)
    return next((older for older, newer in zip(versions, versions[1:])
                 if newer.version == older.version + 1 and bound(newer.payload) and not bound(older.payload)),
                None)


def check_chain(versions, report, floor=None):
    versions = sorted(versions, key=lambda d: d.version)
    if versions[0].version != 1:
        report.note_unchecked(versions[0].name, "earlier versions not supplied; the chain is not checked back "
                                                "to version 1")
    current = current_at_adoption(versions)
    for older, newer in zip(versions, versions[1:]):
        if newer.version != older.version + 1:
            report.note_unchecked(newer.name, "version gap; chain not checked across it")
            continue
        prev = newer.payload["previous_version"]
        if prev is None or prev["sha256"] != older.seal or prev["file_sha256"] != older.file_sha256:
            report.error(newer.name, "previous_version does not bind the preceding version's seal and file")
        if parse_utc(newer.payload["created_utc"]) < parse_utc(older.payload["created_utc"]):
            report.error(newer.name, "a later version is not created before its predecessor")
        old_a21, new_a21 = older.payload["a21"], newer.payload["a21"]
        if old_a21["adoption"] is not None and not json_equal(old_a21, new_a21):
            report.error(newer.name, "the adoption binding, once recorded, is kept unchanged")
        if old_a21["adoption"] is None and new_a21["adoption"] is not None \
                and old_a21["sha256"] != new_a21["sha256"]:
            report.error(newer.name, "the first version that names the adoption binds the same A21 file as the "
                                     "version current at adoption, which binds the final text (At adoption)")
        CHAIN[newer.schema](older, newer, report, current, floor)


# ---------------------------------------------------------------- cross-record rules


def _open_items(queue):
    return [i for i in queue.payload["items"] if i["pending_state"] == "pending"]


def _same(a, b, fields):
    return all(json_equal(a[k], b[k]) for k in fields)


def review_family(item, entries):
    """The family a queued review concerns: the one its subject names or, when the subject names none, the one
    of the correction-log entry it references. A review entry is followed to the entry it reviews."""
    subject = item["subject"]
    if subject["family"] is not None:
        return subject["family"]
    entry = entries.get(subject["correction_log_entry_id"])
    if entry is not None and entry["kind"] == K_REVIEW:
        entry = entries.get(entry["of_entry_id"])
    return entry.get("family") if entry is not None else None


def check_cross(ledger, log, queue, report):
    """The rules A21 states across records, on the latest supplied version of each."""
    present = [d for d in (ledger, log, queue) if d is not None]
    for other in present[1:]:
        a, b = present[0].payload["a21"], other.payload["a21"]
        if a["sha256"] != b["sha256"] or (a["adoption"] and b["adoption"]
                                          and not json_equal(a["adoption"], b["adoption"])):
            report.error(other.name, "the records bind different A21 texts or adoptions")
    fams = _by(ledger.payload["families"], "family") if ledger else {}
    entries = _by(log.payload["entries"], "entry_id") if log else {}

    # Items 4.5 and 14.3: a defect or a discretionary decision is in both the ledger and the correction log.
    if ledger is not None:
        defects = [(f["family"], d) for f in fams.values() for d in f["post_adoption_defects"]]
        decisions = [(f["family"], d) for f in fams.values() for d in f["discretionary_decisions"]]
        demotions = [(f["family"], d) for f in fams.values() for d in f["demotions"]]
        if log is None:
            if defects or decisions or demotions:
                report.note_unchecked(ledger.name, "correction log not supplied; items 4.5, 13.2 and 14.3 not "
                                                   "checked against it")
        else:
            for family, d in defects:
                e = entries.get(d["correction_log_entry_id"])
                if e is None or e["kind"] != K_DEFECT or e["family"] != family \
                        or e["ledger_defect_id"] != d["defect_id"]:
                    report.error("%s %s" % (ledger.name, d["defect_id"]),
                                 "the defect has no matching post-adoption defect entry in the correction log "
                                 "(item 4.5)")
                if d["classification"] is not None:
                    logged = [x for x in entries.values() if x["kind"] == K_CLASS and x["family"] == family
                              and x["ledger_defect_id"] == d["defect_id"]]
                    if not logged or not json_equal(logged[-1]["classification"], d["classification"]):
                        report.error("%s %s" % (ledger.name, d["defect_id"]),
                                     "the item 13 classification is kept in both the eligibility ledger and the "
                                     "correction log, and the two agree (items 13.2, 18.1)")
            for family, d in decisions:
                e = entries.get(d["correction_log_entry_id"])
                if e is None or e["kind"] != K_CANCEL or e["family"] != family \
                        or e["ledger_decision_id"] != d["decision_id"] or not _same(e, d, CANCELLATION_FIELDS):
                    report.error("%s %s" % (ledger.name, d["decision_id"]),
                                 "the discretionary decision has no matching entry in the correction log "
                                 "(items 14.3, 18.1)")
            for family, d in demotions:
                e = entries.get(d["correction_log_entry_id"])
                if e is None or e["kind"] != K_DEMOTE or e["family"] != family \
                        or e["ledger_demotion_id"] != d["demotion_id"] \
                        or e["ledger_decision_id"] != d["decision_id"] or not _same(e, d, DEMOTION_FIELDS):
                    report.error("%s %s" % (ledger.name, d["demotion_id"]),
                                 "the demotion or breach record has no matching entry in the correction log "
                                 "(items 14.3, 18.1)")
    if log is not None:
        both = [e for e in entries.values() if e["kind"] in POST_ADOPTION_KINDS]
        if ledger is None:
            if both:
                report.note_unchecked(log.name, "eligibility ledger not supplied; items 4.5, 13.2 and 14.3 not "
                                                "checked against it")
        else:
            for e in both:
                w = "%s %s" % (log.name, e["entry_id"])
                fam = fams.get(e["family"])
                if fam is None:
                    continue
                if e["kind"] == K_DEFECT:
                    if not any(d["defect_id"] == e["ledger_defect_id"]
                               and d["correction_log_entry_id"] == e["entry_id"]
                               for d in fam["post_adoption_defects"]):
                        report.error(w, "a failure recorded here does not appear in the eligibility ledger "
                                        "for the same family (item 4.5)")
                elif e["kind"] == K_CLASS:
                    latest = [x for x in entries.values() if x["kind"] == K_CLASS and x["family"] == e["family"]
                              and x["ledger_defect_id"] == e["ledger_defect_id"]][-1]
                    if not any(d["defect_id"] == e["ledger_defect_id"]
                               and json_equal(d["classification"], latest["classification"])
                               for d in fam["post_adoption_defects"]):
                        report.error(w, "a classification recorded here does not appear in the eligibility "
                                        "ledger for the same family and defect (items 13.2, 18.1)")
                elif e["kind"] == K_CANCEL:
                    if not any(d["decision_id"] == e["ledger_decision_id"]
                               and d["correction_log_entry_id"] == e["entry_id"]
                               for d in fam["discretionary_decisions"]):
                        report.error(w, "a cancellation or omission recorded here does not appear in the "
                                        "eligibility ledger for the same family (item 14.3)")
                    if fam["determination"] != "eligible":
                        report.error(w, "only a covered family can be cancelled or omitted (item 14.3)")
                else:
                    if not any(d["demotion_id"] == e["ledger_demotion_id"]
                               and d["correction_log_entry_id"] == e["entry_id"] for d in fam["demotions"]):
                        report.error(w, "a demotion or breach record here does not appear in the eligibility "
                                        "ledger for the same family (items 14.3, 18.1)")
                    if fam["determination"] != "eligible":
                        report.error(w, "only a covered family is demoted to exploratory (item 14.3)")

    # Items 4.5, 13.3, 14.3, 15.8: each such entry is reviewed, or its review is queued.
    if log is not None:
        reviewed = {e["of_entry_id"] for e in entries.values() if e["kind"] == K_REVIEW}
        queued = {i["subject"]["correction_log_entry_id"] for i in queue.payload["items"]} if queue else set()
        for e in entries.values():
            if e["kind"] in REVIEWED_KINDS and e["entry_id"] not in reviewed:
                w = "%s %s" % (log.name, e["entry_id"])
                if queue is None:
                    report.note_unchecked(w, "not yet reviewed, and the review queue was not supplied")
                elif e["entry_id"] not in queued:
                    report.error(w, "the entry is neither reviewed nor in the review queue (items 4.5, 13.3, "
                                    "14.3, 15.8)")
    if queue is not None:
        for item in queue.payload["items"]:
            w = "%s %s" % (queue.name, item["item_id"])
            ref = item["subject"]["correction_log_entry_id"]
            if ref is not None:
                if log is None:
                    report.note_unchecked(w, "correction log not supplied; the entry reference is not resolved")
                elif ref not in entries:
                    report.error(w, "the review names no entry of the correction log")
                elif item["subject"]["family"] not in (None, entries[ref].get("family")):
                    report.error(w, "the review names another family than the entry it concerns")
            xid = item["subject"]["exclusion_id"]
            if xid is not None:
                if ledger is None:
                    report.note_unchecked(w, "eligibility ledger not supplied; the exclusion reference is not "
                                             "resolved")
                else:
                    fam = fams.get(item["subject"]["family"])
                    if fam is None or xid not in _by(fam["exclusions"], "exclusion_id"):
                        report.error(w, "the review names no exclusion of that family in the eligibility ledger")
    if ledger is not None:
        pending_exclusions = [(f["family"], x) for f in fams.values() for x in f["exclusions"]
                              if x["review"] is None]
        undetermined = [(f["family"], d) for f in fams.values() for d in f["post_adoption_defects"]
                        if d["classification"] is not None and d["classification"]["stop_class"] == UNDETERMINED]
        closed = [f["family"] for f in fams.values() if f["closure"] is not None]
        closed_at = {f["family"]: parse_utc(f["closure"]["closed_utc"]) for f in fams.values()
                     if f["closure"] is not None}
        if queue is None:
            if pending_exclusions or undetermined or closed:
                report.note_unchecked(ledger.name, "review queue not supplied; pending reviews not checked "
                                                   "against it")
        else:
            open_items = _open_items(queue)
            concerns = {i["item_id"]: review_family(i, entries) for i in queue.payload["items"]}
            for family in closed:
                # "A pending review is not closure" means a review the disposition requires. The queue keeps
                # every item with its opening and closing times, so its latest version shows which reviews of
                # the family were open when it closed. Each of those is complete no later than the closure,
                # and one that closed afterward does not make the closure valid in retrospect. A review opened
                # after the closure, such as a claim consequence after the authorized opening, is a later
                # matter: it stays in the queue with its family and does not touch the closure.
                for i in queue.payload["items"]:
                    if concerns[i["item_id"]] != family or parse_utc(i["opened_utc"]) > closed_at[family]:
                        continue
                    if i["pending_state"] == "pending":
                        report.error("%s %s" % (ledger.name, family),
                                     "a pending review is not closure: a review of the family opened no later "
                                     "than its closure is pending in the review queue (Definitions)")
                    elif i["closed_utc"] is not None and closed_at[family] < parse_utc(i["closed_utc"]):
                        report.error("%s %s" % (ledger.name, family),
                                     "a review open at the family's closure closes no later than that closure: "
                                     "a queued review of the family was still pending when the family closed "
                                     "(Definitions; item 13)")
            for family, x in pending_exclusions:
                if not any(i["subject"]["kind"] == Q_EXCLUSION and i["subject"]["family"] == family
                           and i["subject"]["exclusion_id"] == x["exclusion_id"] for i in open_items):
                    report.error("%s %s" % (ledger.name, x["exclusion_id"]),
                                 "an unreviewed proposed exclusion has a pending item in the review queue "
                                 "(item 4.2; A20 item 7)")
            for family, d in undetermined:
                if not any(i["subject"]["kind"] == Q_UNKNOWN and concerns[i["item_id"]] == family
                           and i["subject"]["correction_log_entry_id"] == d["correction_log_entry_id"]
                           for i in open_items):
                    report.error("%s %s" % (ledger.name, d["defect_id"]),
                                 "an unknown or ambiguous cause is pending with the reviewer in the review "
                                 "queue (item 13)")


# ---------------------------------------------------------------- driver

CHECKS = {LEDGER: check_ledger, LOG: check_log, QUEUE: check_queue}


def check_at_adoption(latest, report):
    """Items 4.6 and 21.2 and "At adoption": the latest version of each record, as the one to be named in the
    external adoption record."""
    for schema, stem in RECORD_STEMS.items():
        doc = latest.get(schema)
        if doc is None:
            report.note_unchecked(stem, "not supplied; at adoption a sealed version of each of the three records "
                                        "is current (items 4.6, 21.2)")
            continue
        if bound(doc.payload):
            report.error(doc.name, "the version current at adoption cannot name the adoption commit or the "
                                   "external adoption record (item 4.6)")
        if schema == LEDGER and unpopulated(doc.payload):
            report.error(doc.name, "the eligibility ledger version current at adoption is a populated version, "
                                   "never an empty initial record: every family has its element records and is "
                                   "eligible, excluded or unresolved (item 4.6)")
        if schema == LEDGER:
            for subject, rule in adoption_gate(doc.payload):
                report.error("%s %s" % (doc.name, subject), rule)


def check_documents(paths, fixture=False, schemas=None, at_adoption=False):
    """Validate the given record files together. Returns a Report."""
    schemas = schemas or SchemaSet()
    report = Report()
    docs = [d for d in (load_document(p, report) for p in paths) if d is not None]
    valid = []
    for doc in docs:
        if doc.schema not in RECORD_FILES:
            report.error(doc.name, "payload.schema names no A21 record type")
            continue
        errors = schemas.validate(doc.envelope, RECORD_FILES[doc.schema])
        for e in errors:
            report.error(doc.name, e)
        if not errors:
            check_header(doc, report, fixture, schemas)
            valid.append(doc)
    for doc in valid:
        CHECKS[doc.schema](doc, report)
    latest, chains = {}, {}
    for schema in RECORD_FILES:
        versions = [d for d in valid if d.schema == schema]
        if not versions:
            continue
        numbers = [d.version for d in versions]
        if len(set(numbers)) != len(numbers):
            # Write-once: one version number, one file. Two different files, or one supplied twice.
            report.error(versions[0].name, "two documents claim the same record version (write-once)")
            continue
        chains[schema] = versions
    # The adoption follows the sealing of all three versions current at adoption ("At adoption", before
    # adoption), so the latest of their sealing times is a floor for every post-adoption record in any record.
    # A record whose version current at adoption was not supplied adds nothing to the floor, and its chain is
    # already listed as UNCHECKED back to version 1.
    sealed = [parse_utc(c.payload["created_utc"])
              for c in (current_at_adoption(versions) for versions in chains.values()) if c is not None]
    floor = max(sealed) if sealed else None
    for schema, versions in chains.items():
        check_chain(versions, report, floor)
        latest[schema] = max(versions, key=lambda d: d.version)
    # Preparation evidence is kept for each family across every supplied version of the ledger and the log.
    check_preparation(valid, report)
    if latest:
        check_cross(latest.get(LEDGER), latest.get(LOG), latest.get(QUEUE), report)
    if at_adoption:
        check_at_adoption(latest, report)
    return report


def seal_file(payload_path, out_path):
    """Write a payload as a sealed record file. Exclusive create: an existing file is never overwritten."""
    payload = loads_strict(Path(payload_path).read_text(encoding="utf-8"))
    data = sealed_bytes(payload)
    with open(out_path, "xb") as handle:
        handle.write(data)
    return digest(payload), hashlib.sha256(data).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="validate record files together")
    check.add_argument("files", nargs="+", type=Path)
    check.add_argument("--fixture", action="store_true", help="accept only synthetic fixture documents")
    check.add_argument("--complete", action="store_true", help="treat unchecked bindings as errors")
    check.add_argument("--at-adoption", action="store_true",
                       help="check the latest versions as those current at adoption (A21 items 4.6, 21.2), "
                            "under the adoption gate: no unresolved family, and every family that is not "
                            "eligible excluded by an approved exclusion")
    check.add_argument("--a20-common", type=Path, default=None)
    seal = sub.add_parser("seal", help="write a payload as a sealed record file, never overwriting")
    seal.add_argument("payload", type=Path)
    seal.add_argument("out", type=Path)
    vocab = sub.add_parser("vocabulary", help="check A21's state strings against A20's committed vocabulary")
    vocab.add_argument("--a20-common", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.command == "seal":
        try:
            seal_sha, file_sha = seal_file(args.payload, args.out)
        except FileExistsError:
            print("REFUSED: the output file exists; a record version is written once", file=sys.stderr)
            return 1
        print("sealed: payload sha256 %s, file sha256 %s" % (seal_sha, file_sha))
        return 0
    try:
        schemas = SchemaSet(a20_common=args.a20_common)
    except (ValueError, OSError) as exc:
        print("REFUSED: %s" % exc, file=sys.stderr)
        return 2
    if args.command == "vocabulary":
        print("VOCABULARY OK: A21's status, reason and phase-state strings are in the pinned A20 common schema "
              "(sha256 %s)" % schemas.a20_common_sha256)
        return 0
    report = check_documents(args.files, fixture=args.fixture, schemas=schemas, at_adoption=args.at_adoption)
    for line in report.unchecked:
        print("UNCHECKED: " + line)
    for line in report.breaches:
        print("BREACH: " + line, file=sys.stderr)
    for line in report.errors:
        print("ERROR: " + line, file=sys.stderr)
    if report.errors:
        print("FAIL: %d error(s)" % len(report.errors), file=sys.stderr)
        return 1
    if args.complete and report.unchecked:
        print("ERROR: --complete: %d check(s) not run" % len(report.unchecked), file=sys.stderr)
        return 1
    if report.breaches:
        print("BREACH STATE: no error in %d file(s), and %d line(s) above record a breach of the adoption gate "
              "(A21 items 4.3 and 4.6, and At adoption)" % (len(args.files), len(report.breaches)),
              file=sys.stderr)
        return 3
    print("PASS: %d file(s); schema, seal, canonical form, file name, version chain and A21 rules checked"
          % len(args.files))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

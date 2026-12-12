"""Validator for the sealed seed reservation record and its public seedless pointer (A21 item 7; seed audit line 0.44).

Standard library only. It prints fixed lines and never a value of a document: no seed, no count, no hash.

  python -I -B validate_seed_reservation.py check FILE [FILE ...]
      Each file is a reservation record or a pointer, told apart by its payload's schema. Each is checked on
      its own: the sealed form of LEDGER_DESIGN.md section 3 (exactly canonical(envelope) + LF), its committed
      schema, and the rules a schema cannot state. Files given together are also checked against each other:
      the versions of one record form a chain, and a pointer must name the reservation record given with it.
  python -I -B validate_seed_reservation.py seal-pointer --out PATH --manifest-sha256 H --reservation-sha256 H
          --base-history-sha256 H --found-program-sha256 H --found-run-date D --found-public-lines-sha256 H
          --pass-record-sha256 H --pass-program-sha256 H --pass-run-date D [--created-utc T] [--previous FILE]
      Writes one pointer with exclusive create and refuses an existing file. A change is a new version.

Exit status: 0 every file passed, 1 an error, 2 the validator refused to start.

The reservation record holds seeds and stays sealed. `check` on it is run only where the record may be read
(inside sealed storage, by a reviewed tool or its custodian). The seed audit itself applies the same rules to
the record it writes and to the record a cutoff repeat is given.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA_DIR = HERE / "schemas"
RECORD_SCHEMA = "v3-A10-stage2-seed-reservation-sealed-1"
POINTER_SCHEMA = "v3-A10-stage2-seed-reservation-pointer-1"
SCHEMA_FILES = {RECORD_SCHEMA: "seed_reservation_record.schema.json", POINTER_SCHEMA: "seed_reservation_pointer.schema.json"}
MANIFEST_KEY = "rerun_manifest_v3_registered"
STATEMENT = ("the base seed history lacks every job seed of the second rerun manifest the construction record names; "
             "those seeds and the configuration test seeds of its profiles are held in a sealed reservation record")
HELD = "sealed, not published"
WIDE_FLOOR = 1 << 128           # artifacts.stable_job sets bit 128 on every job seed
WIDE_LIMIT = 1 << 129           # and adds 128 bits of a digest below it
COUNT_WORDS = ("seed", "count", "total", "jobs", "number")
HEX64 = re.compile(r"\A[0-9a-f]{64}\Z")
UTC = "%Y-%m-%dT%H:%M:%SZ"
ASSERTIONS = {"$ref", "type", "enum", "const", "properties", "required", "additionalProperties", "items", "minItems",
              "uniqueItems", "minLength", "pattern", "minimum", "maximum", "oneOf", "format"}
ANNOTATIONS = {"$schema", "$id", "$defs", "title", "description"}


# ---------------------------------------------------------------- sealing (LEDGER_DESIGN.md section 3)

def canonical(value):
    """v3.artifacts.canonical: sorted keys, compact separators, ASCII, no NaN or infinity."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("utf-8")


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


def exact(value):
    """An exact integer: no bool, no float."""
    return type(value) is int


# ---------------------------------------------------------------- JSON Schema subset (as validate_a21_records.py)

def json_equal(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def _type_ok(value, name):
    return {"null": value is None, "boolean": isinstance(value, bool),
            "integer": isinstance(value, int) and not isinstance(value, bool),
            "string": isinstance(value, str), "array": isinstance(value, list), "object": isinstance(value, dict)}[name]


class Schema:
    """One committed schema file, loaded strictly. A keyword this validator does not implement is refused."""

    def __init__(self, path):
        data = Path(path).read_bytes()
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.doc = loads_strict(data.decode("utf-8"))
        self._check(self.doc)

    def _check(self, node):
        if not isinstance(node, dict):
            raise ValueError("a schema must be an object")
        for key, value in node.items():
            if key not in ASSERTIONS | ANNOTATIONS:
                raise ValueError("unsupported schema keyword")
            if key in ("properties", "$defs"):
                for sub in value.values():
                    self._check(sub)
            elif key == "items" or (key == "additionalProperties" and isinstance(value, dict)):
                self._check(value)
            elif key == "oneOf":
                for sub in value:
                    self._check(sub)

    def resolve(self, ref):
        if not ref.startswith("#/"):
            raise ValueError("only local references are supported")
        node = self.doc
        for part in ref[2:].split("/"):
            node = node[part]
        return node

    def validate(self, value):
        errors = []
        self._validate(value, self.doc, "$", errors)
        return errors

    def _validate(self, value, schema, path, errors):
        if "$ref" in schema:
            self._validate(value, self.resolve(schema["$ref"]), path, errors)
        if "type" in schema and not _type_ok(value, schema["type"]):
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
                    time.strptime(value, UTC)
                except ValueError:
                    errors.append("%s: not a UTC time" % path)
        if isinstance(value, int) and not isinstance(value, bool):
            if "minimum" in schema and value < schema["minimum"]:
                errors.append("%s: below the minimum" % path)
            if "maximum" in schema and value > schema["maximum"]:
                errors.append("%s: above the maximum" % path)
        if isinstance(value, list):
            if len(value) < schema.get("minItems", 0):
                errors.append("%s: too few items" % path)
            if schema.get("uniqueItems") and len({canonical(item) for item in value}) != len(value):
                errors.append("%s: duplicate items" % path)
            if "items" in schema:
                for n, item in enumerate(value):
                    before = len(errors)
                    self._validate(item, schema["items"], "%s[]" % path, errors)
                    if len(errors) > before:
                        break                     # one message for a list, never one per seed
        if isinstance(value, dict):
            for key in schema.get("required", []):
                if key not in value:
                    errors.append("%s: missing required key %s" % (path, key))
            props = schema.get("properties", {})
            for key, item in value.items():
                if key in props:
                    self._validate(item, props[key], "%s.%s" % (path, key), errors)
                elif schema.get("additionalProperties") is False:
                    errors.append("%s: a key is not allowed" % path)
                elif isinstance(schema.get("additionalProperties"), dict):
                    self._validate(item, schema["additionalProperties"], "%s.*" % path, errors)
        if "oneOf" in schema:
            results = []
            for sub in schema["oneOf"]:
                sub_errors = []
                self._validate(value, sub, path, sub_errors)
                results.append(sub_errors)
            if sum(1 for r in results if not r) != 1:
                errors.append("%s: must match exactly one alternative" % path)


def schemas(directory=SCHEMA_DIR):
    return {name: Schema(Path(directory) / file) for name, file in SCHEMA_FILES.items()}


# ---------------------------------------------------------------- documents

class Document:
    def __init__(self, path, data, payload, seal):
        self.path, self.data, self.payload, self.seal = Path(path), data, payload, seal
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.kind = payload.get("schema")


def load(path, errors):
    """A document in the sealed form, or None with one error. No value of the file is echoed."""
    name = Path(path).name
    try:
        data = Path(path).read_bytes()
    except OSError:
        errors.append("%s: the file cannot be read" % name)
        return None
    try:
        envelope = loads_strict(data.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        errors.append("%s: not strict ASCII JSON" % name)
        return None
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "sha256"} or not isinstance(envelope["payload"], dict):
        errors.append("%s: not a sealed envelope of payload and sha256" % name)
        return None
    try:
        sound = digest(envelope["payload"]) == envelope["sha256"] and sealed_bytes(envelope["payload"]) == data
    except (ValueError, TypeError):
        sound = False
    if not sound:
        errors.append("%s: the seal does not verify, or the bytes are not exactly canonical(envelope) + LF" % name)
        return None
    return Document(path, data, envelope["payload"], envelope["sha256"])


def increasing(values):
    return (isinstance(values, list) and all(exact(v) for v in values)
            and all(a < b for a, b in zip(values, values[1:])))


def previous_ok(payload):
    version, previous = payload.get("record_version"), payload.get("previous_version")
    if not exact(version) or version < 1:
        return False
    if version == 1:
        return previous is None
    return isinstance(previous, dict) and previous.get("record_version") == version - 1


def check_record(doc, errors):
    """The rules of a reservation record that its schema cannot state."""
    name, p = doc.path.name, doc.payload
    salt = p.get("salt")
    if "salt" not in p:
        errors.append("%s: the record holds no salt: its sha256 would confirm a guessed seed list" % name)
    elif not isinstance(salt, str) or not HEX64.match(salt) or len(set(salt)) < 2:
        errors.append("%s: the salt is not 64 lowercase hex characters, or is one character repeated" % name)
    for field in ("job_seeds", "configuration_test_seeds"):
        values = p.get(field)
        if not increasing(values):
            errors.append("%s: %s is not a strictly increasing list of exact integers (a duplicate, or unsorted)" % (name, field))
        elif any(not WIDE_FLOOR <= v < WIDE_LIMIT for v in values):
            errors.append("%s: %s holds a value outside the job seed namespace of bit 128" % (name, field))
    counts = p.get("counts") if isinstance(p.get("counts"), dict) else {}
    if isinstance(p.get("job_seeds"), list) and isinstance(p.get("configuration_test_seeds"), list):
        if (counts.get("job_seeds") != len(p["job_seeds"]) or counts.get("jobs") != counts.get("job_seeds")
                or counts.get("rerun_design") != counts.get("jobs")
                or counts.get("configuration_test_seeds") != len(p["configuration_test_seeds"])):
            errors.append("%s: a count differs from its list, from the number of jobs or from the rerun design count" % name)
    links = p.get("links") if isinstance(p.get("links"), dict) else {}
    latest = links.get("latest_predecessor_addendum")
    if exact(latest):
        wanted = {"extends_history_sha256", "registry_sha256_unchanged", "latest_predecessor_addendum"}
        wanted |= {"extends_addendum_%d_sha256" % n for n in range(1, latest + 1)}
        if set(links) != wanted:
            errors.append("%s: the links are not exactly the base history, every addendum up to the latest predecessor "
                          "and the registry" % name)
    if not previous_ok(p):
        errors.append("%s: version 1 names no predecessor, and a later version names the version before it" % name)
    bounds = p.get("bounds") if isinstance(p.get("bounds"), dict) else {}
    if not isinstance(bounds.get("profiles"), dict) or not bounds.get("profiles"):
        errors.append("%s: the bounds name no profile" % name)


def holds_seed_or_count(payload):
    """True if a pointer's payload could carry a seed or a count."""
    stack = [(None, payload)]
    while stack:
        key, item = stack.pop()
        if isinstance(item, dict):
            if any(any(word in str(name).lower() for word in COUNT_WORDS) for name in item):
                return True
            stack.extend(item.items())
        elif isinstance(item, (list, float)):
            return True
        elif isinstance(item, bool):
            continue
        elif isinstance(item, int) and not (key == "record_version" and 1 <= item <= 9999):
            return True
    return False


def check_pointer(doc, errors):
    name = doc.path.name
    if holds_seed_or_count(doc.payload):
        errors.append("%s: the pointer holds a seed or a count: an integer other than a record version, a float, a list, "
                      "or a key that names one" % name)
    if not previous_ok(doc.payload):
        errors.append("%s: version 1 names no predecessor, and a later version names the version before it" % name)


def check_chain(versions, errors):
    """Versions of one record, given together: no version twice, and each names its predecessor's seal and file sha256."""
    by_version = {}
    for doc in versions:
        version = doc.payload.get("record_version")
        if version in by_version:
            errors.append("%s: two documents claim one version" % doc.path.name)
        by_version[version] = doc
    for version, doc in sorted((v, d) for v, d in by_version.items() if exact(v)):
        previous = doc.payload.get("previous_version")
        older = by_version.get(version - 1)
        if older is not None and isinstance(previous, dict):
            if previous.get("seal") != older.seal or previous.get("sha256") != older.sha256:
                errors.append("%s: the link to the previous version does not match that version's seal and file sha256"
                              % doc.path.name)
            if doc.payload.get("created_utc", "") < older.payload.get("created_utc", ""):
                errors.append("%s: a later version is dated before its predecessor" % doc.path.name)


def check_pair(pointer, record, errors):
    """A pointer and the reservation record given with it."""
    name, p, r = pointer.path.name, pointer.payload, record.payload
    try:
        named = p["reservation_record"]["sha256"]
        same_manifest = p["manifest"]["sha256"] == r["manifest"]["sha256"]
        same_history = p["omission"]["base_history_sha256"] == r["links"]["extends_history_sha256"]
        ordered = p["created_utc"] >= r["created_utc"]
    except (KeyError, TypeError):
        errors.append("%s: the pointer and the record cannot be compared" % name)
        return
    if named != record.sha256:
        errors.append("%s: the pointer names another reservation record than the one given (stale, or edited after sealing)" % name)
    if not same_manifest:
        errors.append("%s: the pointer and the record name different manifests" % name)
    if not same_history:
        errors.append("%s: the pointer and the record name different base history files" % name)
    if not ordered:
        errors.append("%s: the pointer is dated before the record it names" % name)


def check_documents(paths, schema_set=None):
    """(errors, the number of documents read). Every message is a fixed text with a file name."""
    schema_set = schema_set or schemas()
    errors, docs = [], []
    for path in paths:
        doc = load(path, errors)
        if doc is None:
            continue
        if doc.kind not in schema_set:
            errors.append("%s: the payload names no schema of this package" % doc.path.name)
            continue
        docs.append(doc)
        for message in schema_set[doc.kind].validate({"payload": doc.payload, "sha256": doc.seal}):
            errors.append("%s: schema: %s" % (doc.path.name, message))
        (check_record if doc.kind == RECORD_SCHEMA else check_pointer)(doc, errors)
    records = [d for d in docs if d.kind == RECORD_SCHEMA]
    pointers = [d for d in docs if d.kind == POINTER_SCHEMA]
    check_chain(records, errors)
    check_chain(pointers, errors)
    if records and pointers:
        latest_record = max(records, key=lambda d: d.payload.get("record_version") if exact(d.payload.get("record_version")) else 0)
        latest_pointer = max(pointers, key=lambda d: d.payload.get("record_version") if exact(d.payload.get("record_version")) else 0)
        check_pair(latest_pointer, latest_record, errors)
    return errors, len(docs)


# ---------------------------------------------------------------- the pointer

def pointer_payload(manifest_sha256, reservation_sha256, base_history_sha256, found_program_sha256, found_run_date,
                    found_public_lines_sha256, pass_record_sha256, pass_program_sha256, pass_run_date, created_utc,
                    previous=None):
    return {"schema": POINTER_SCHEMA, "record_version": 1 if previous is None else previous["record_version"] + 1,
            "previous_version": previous, "created_utc": created_utc,
            "omission": {"statement": STATEMENT, "base_history_sha256": base_history_sha256,
                         "found_by": {"program_sha256": found_program_sha256, "line": "0.44", "run_date": found_run_date,
                                      "public_lines_sha256": found_public_lines_sha256}},
            "manifest": {"construction_record_key": MANIFEST_KEY, "sha256": manifest_sha256},
            "reservation_record": {"schema": RECORD_SCHEMA, "sha256": reservation_sha256, "held": HELD},
            "audit_pass_record": {"sha256": pass_record_sha256, "program_sha256": pass_program_sha256, "run_date": pass_run_date}}


def write_new(path, data):
    """Exclusive create. An existing file is never replaced."""
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def seal_pointer(args):
    previous = None
    if args.previous:
        errors = []
        older = load(args.previous, errors)
        if older is None or older.kind != POINTER_SCHEMA or not exact(older.payload.get("record_version")):
            print("ERROR the previous version is no pointer in the sealed form")
            return 1
        previous = {"record_version": older.payload["record_version"], "seal": older.seal, "sha256": older.sha256}
    created = args.created_utc or time.strftime(UTC, time.gmtime())
    payload = pointer_payload(args.manifest_sha256, args.reservation_sha256, args.base_history_sha256,
                              args.found_program_sha256, args.found_run_date, args.found_public_lines_sha256,
                              args.pass_record_sha256, args.pass_program_sha256, args.pass_run_date, created, previous)
    data = sealed_bytes(payload)
    errors = schemas()[POINTER_SCHEMA].validate({"payload": payload, "sha256": digest(payload)})
    if errors or holds_seed_or_count(payload):
        print("ERROR the arguments do not form a pointer of the schema")
        return 1
    try:
        write_new(args.out, data)
    except OSError:
        print("ERROR the pointer was not written: the path exists already or cannot be created")
        return 1
    print("PASS pointer written")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(add_help=True, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", allow_abbrev=False)
    check.add_argument("files", nargs="+")
    seal = commands.add_parser("seal-pointer", allow_abbrev=False)
    for name in ("out", "manifest-sha256", "reservation-sha256", "base-history-sha256", "found-program-sha256",
                 "found-run-date", "found-public-lines-sha256", "pass-record-sha256", "pass-program-sha256", "pass-run-date"):
        seal.add_argument("--" + name, required=True)
    seal.add_argument("--created-utc")
    seal.add_argument("--previous")
    try:
        args = parser.parse_args(argv)
        schemas()
    except SystemExit:
        return 2
    except (OSError, ValueError, KeyError):
        print("REFUSED a schema file of this package cannot be read")
        return 2
    if args.command == "seal-pointer":
        return seal_pointer(args)
    errors, read = check_documents(args.files)
    for message in errors:
        print("ERROR " + message)
    if not errors:
        print("PASS %d document%s" % (read, "" if read == 1 else "s"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

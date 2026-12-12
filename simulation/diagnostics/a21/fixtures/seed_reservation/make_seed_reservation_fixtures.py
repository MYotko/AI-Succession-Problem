"""Synthetic fixtures for validate_seed_reservation.py. Nothing here is a real seed, hash or count.

Run:  python -I -B make_seed_reservation_fixtures.py        (rewrites valid/, invalid/ and MANIFEST.json beside this file)

Every value is derived from a fixed text by SHA-256, so the files are reproducible byte for byte. A "seed" is
(1 << 128) | the first 128 bits of sha256("SYNTHETIC FIXTURE seed <tag> <i>"): the form of a job seed, of no job.
CASES holds one invalid case for each rule. Each case names the message fragment the validator must print.
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
import validate_seed_reservation as v  # noqa: E402

JOBS = 6
CONFIGURATION = 9


def h(text):
    return hashlib.sha256(("SYNTHETIC FIXTURE " + text).encode("ascii")).hexdigest()


def seed(tag, i):
    return (1 << 128) | int(h("seed %s %d" % (tag, i))[:32], 16)


def record_payload(version=1, previous=None, salt=None, created="2026-12-10T12:00:00Z"):
    links = {"extends_history_sha256": h("base history file"), "registry_sha256_unchanged": h("registry file"),
             "latest_predecessor_addendum": 13}
    for n in range(1, 14):
        links["extends_addendum_%d_sha256" % n] = h("addendum %d file" % n)
    return {"schema": v.RECORD_SCHEMA, "designation": "addendum 14, sealed", "sealed": True, "published": False,
            "record_version": version, "previous_version": previous, "created_utc": created,
            "manifest": {"construction_record_key": v.MANIFEST_KEY, "construction_record_sha256": h("construction record"),
                         "host_path": "/home/yotko/SYNTHETIC_FIXTURE/rerun_manifest.json",
                         "sha256": h("second manifest file"), "seal": h("second manifest seal")},
            "extraction_rule": {"program": "seed_superset_audit.py", "program_sha256": h("audit program"),
                                "code_identity": h("code identity"), "line": "0.44",
                                "code_lines": ["SYNTHETIC FIXTURE: no code line"]},
            "job_seeds": sorted(seed("job", i) for i in range(JOBS)),
            "configuration_test_seeds": sorted(seed("configuration", i) for i in range(CONFIGURATION)),
            "counts": {"jobs": JOBS, "job_seeds": JOBS, "configuration_test_seeds": CONFIGURATION, "rerun_design": JOBS},
            "bounds": {"profiles": {"rerun": {"kind": "rerun", "configs": 1, "rounds": 2, "job_counts": [4],
                                              "worker_dependent": False, "highest_index": 7}},
                       "forms": ["runner", "prototype", "phase prototype"], "worker_bound": 64},
            "links": links, "salt": salt or h("salt, which a real record draws from the operating system")}


def sealed(payload):
    return v.sealed_bytes(payload)


def link(data):
    envelope = json.loads(data.decode("ascii"))
    return {"record_version": envelope["payload"]["record_version"], "seal": envelope["sha256"],
            "sha256": hashlib.sha256(data).hexdigest()}


def pointer_payload(record_data, version=1, previous=None, created="2026-12-11T09:00:00Z", **changes):
    payload = v.pointer_payload(h("second manifest file"), hashlib.sha256(record_data).hexdigest(), h("base history file"),
                                h("audit program of the failed attempt"), "2026-12-09", h("public lines of the failed attempt"),
                                h("pass record"), h("audit program"), "2026-12-10", created, previous)
    payload["record_version"] = version
    payload.update(changes)
    return payload


def valid_files():
    record1 = sealed(record_payload())
    record2 = sealed(record_payload(2, link(record1), h("salt of version 2"), "2026-12-12T08:00:00Z"))
    pointer1 = sealed(pointer_payload(record1))
    pointer2 = sealed(pointer_payload(record2, 2, link(pointer1), "2026-12-12T09:00:00Z"))
    return {"seed_reservation_record.v0001.json": record1, "seed_reservation_record.v0002.json": record2,
            "seed_reservation_pointer.v0001.json": pointer1, "seed_reservation_pointer.v0002.json": pointer2}


def edited(fn, reseal=True, base=None):
    """One record file whose payload fn has changed, resealed or not."""
    payload = record_payload() if base is None else base
    original = sealed(payload)
    changed = copy.deepcopy(payload)
    fn(changed)
    if reseal:
        return sealed(changed)
    return v.canonical({"payload": changed, "sha256": json.loads(original.decode("ascii"))["sha256"]}) + b"\n"


def record_case(fn, reseal=True):
    return lambda: {"seed_reservation_record.v0001.json": edited(fn, reseal)}


def pair_case(pointer_fn=None, record_fn=None, reseal_pointer=True, **pointer_changes):
    def build():
        record = sealed(record_payload()) if record_fn is None else edited(record_fn)
        payload = pointer_payload(sealed(record_payload()), **pointer_changes)
        if pointer_fn is not None:
            pointer_fn(payload)
        pointer = sealed(payload)
        if not reseal_pointer:
            pointer = pointer.replace(b'"held":"sealed, not published"', b'"held":"sealed, not  published"')
        return {"seed_reservation_record.v0001.json": record, "seed_reservation_pointer.v0001.json": pointer}
    return build


def chain_case():
    record1 = sealed(record_payload())
    wrong = link(record1)
    wrong["sha256"] = h("another file")
    return {"seed_reservation_record.v0001.json": record1,
            "seed_reservation_record.v0002.json": sealed(record_payload(2, wrong, h("salt of version 2"), "2026-12-12T08:00:00Z"))}


def drop_seed(p):
    p["job_seeds"].pop()


def duplicate_seed(p):
    p["job_seeds"][1] = p["job_seeds"][0]


def pretty():
    payload = record_payload()
    return {"seed_reservation_record.v0001.json":
            json.dumps({"payload": payload, "sha256": v.digest(payload)}, indent=1, sort_keys=True).encode("ascii") + b"\n"}


CASES = [
    {"name": "record_unsalted", "expect": "holds no salt", "build": record_case(lambda p: p.pop("salt"))},
    {"name": "record_salt_one_character", "expect": "one character repeated", "build": record_case(lambda p: p.update(salt="0" * 64))},
    {"name": "record_edited_after_sealing", "expect": "the seal does not verify", "build": record_case(drop_seed, reseal=False)},
    {"name": "record_not_canonical_bytes", "expect": "not exactly canonical", "build": pretty},
    {"name": "record_duplicated_seed", "expect": "not a strictly increasing list", "build": record_case(duplicate_seed)},
    {"name": "record_unsorted_seeds", "expect": "not a strictly increasing list", "build": record_case(lambda p: p["configuration_test_seeds"].reverse())},
    {"name": "record_dropped_seed", "expect": "a count differs from its list", "build": record_case(drop_seed)},
    {"name": "record_seed_outside_namespace", "expect": "outside the job seed namespace",
     "build": record_case(lambda p: p["job_seeds"].insert(0, 12345))},
    {"name": "record_seed_is_a_float", "expect": "schema: $.payload.job_seeds[]: wrong JSON type",
     "build": record_case(lambda p: p["job_seeds"].__setitem__(0, 1.5))},
    {"name": "record_links_lack_a_predecessor", "expect": "the links are not exactly",
     "build": record_case(lambda p: p["links"].pop("extends_addendum_7_sha256"))},
    {"name": "record_latest_predecessor_below_13", "expect": "schema: $.payload.links.latest_predecessor_addendum: below the minimum",
     "build": record_case(lambda p: p["links"].update(latest_predecessor_addendum=12))},
    {"name": "record_extra_field", "expect": "schema: $.payload: a key is not allowed", "build": record_case(lambda p: p.update(note="x"))},
    {"name": "record_marked_published", "expect": "schema: $.payload.published: differs from the required constant",
     "build": record_case(lambda p: p.update(published=True))},
    {"name": "record_version_2_without_predecessor", "expect": "a later version names the version before it",
     "build": record_case(lambda p: p.update(record_version=2))},
    {"name": "record_without_bounds", "expect": "the bounds name no profile", "build": record_case(lambda p: p["bounds"].update(profiles={}))},
    {"name": "record_chain_broken", "expect": "the link to the previous version does not match", "build": chain_case},
    {"name": "pointer_holds_a_seed_list", "expect": "the pointer holds a seed or a count",
     "build": pair_case(lambda p: p["reservation_record"].update(seeds=[seed("job", 0)]))},
    {"name": "pointer_holds_a_count", "expect": "the pointer holds a seed or a count",
     "build": pair_case(lambda p: p["manifest"].update(job_count="six"))},
    {"name": "pointer_holds_an_integer", "expect": "the pointer holds a seed or a count",
     "build": pair_case(lambda p: p["omission"].update(statement=seed("job", 0)))},
    {"name": "pointer_names_another_record", "expect": "names another reservation record",
     "build": pair_case(record_fn=lambda p: p.update(salt=h("another salt")))},
    {"name": "pointer_names_another_manifest", "expect": "name different manifests",
     "build": pair_case(lambda p: p["manifest"].update(sha256=h("another manifest")))},
    {"name": "pointer_names_another_history", "expect": "name different base history files",
     "build": pair_case(lambda p: p["omission"].update(base_history_sha256=h("another history")))},
    {"name": "pointer_dated_before_the_record", "expect": "dated before the record", "build": pair_case(created="2026-12-01T00:00:00Z")},
    {"name": "pointer_statement_changed", "expect": "schema: $.payload.omission.statement: differs from the required constant",
     "build": pair_case(lambda p: p["omission"].update(statement="the history is complete"))},
    {"name": "pointer_edited_after_sealing", "expect": "the seal does not verify", "build": pair_case(reseal_pointer=False)},
]


def materialise(case):
    return case["build"]()


def write_all():
    manifest = {}
    for folder, files in [("valid", valid_files())] + [("invalid/" + case["name"], materialise(case)) for case in CASES]:
        for name, data in files.items():
            path = HERE / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            manifest[folder + "/" + name] = hashlib.sha256(data).hexdigest()
    (HERE / "MANIFEST.json").write_bytes(json.dumps(manifest, indent=1, sort_keys=True).encode("ascii") + b"\n")
    return manifest


if __name__ == "__main__":
    print("%d fixture files written" % len(write_all()))

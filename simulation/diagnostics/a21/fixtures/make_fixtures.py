"""Build the synthetic, outcome-free fixtures for validate_a21_records.py, and the first record versions.

Every fixture value is invented: hashes are digests of labels, times use an artificial 2099 timeline, and
every pass, refusal, exclusion, defect, cancellation and review below is synthetic and says nothing about
any family of the study.

  python -I -B make_fixtures.py                 writes ./valid, ./invalid, ./breach, ./adoptable and ./probes
                                                (refuses to overwrite)
  python -I -B make_fixtures.py --check         rebuilds in memory and compares with those five folders
  python -I -B make_fixtures.py first-versions --inputs FILE --out DIR [--draft]
                                                writes the three v0001 records from named inputs, as the
                                                versions current at adoption (A21 item 4.6: the eligibility
                                                ledger is populated and, under the adoption gate of draft 6,
                                                holds no unresolved family, and every family that is not
                                                eligible is excluded by an approved exclusion). The files
                                                are validated in a staging folder first, and nothing is
                                                written to DIR unless they pass
  python -I -B make_fixtures.py template        prints an unfilled first-version inputs file

The A20 common schema is located as validate_a21_records.py locates it (A21_A20_COMMON_SCHEMA, or the
sibling a20 package).
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import validate_a21_records as v  # noqa: E402

VALID = HERE / "valid"
INVALID = HERE / "invalid"
BREACH = HERE / "breach"
ADOPTABLE = HERE / "adoptable"
PROBES = HERE / "probes"
S = "SYNTHETIC FIXTURE: "
A20 = {"commit": "f69e02ca040d30634c3a9686ccbc0272b9e463d2",
       "path": "simulation/diagnostics/a20/A20_READING_AND_CLAIMS.md",
       "sha256": "c77f509e056fa874d60ad0ee0a1ef9ba64f4006e34255213eb37fcbcd68589f2"}
A20_COMMON = {"path": "simulation/diagnostics/a20/ledger/schemas/common.schema.json",
              "sha256": v.A20_COMMON_SHA256}
A21_PATH = "simulation/diagnostics/a21/A21_VARIANT_LABELS.md"
NAMES = {"ledger": (v.LEDGER, "eligibility_ledger"), "log": (v.LOG, "correction_log"),
         "queue": (v.QUEUE, "review_queue")}
KEYS = ("ledger1", "ledger2", "ledger3", "ledger4", "log1", "log2", "log3", "queue1", "queue2", "queue3")


def h(label):
    return hashlib.sha256(("fixture:" + label).encode("utf-8")).hexdigest()


def g(label):
    return h("git:" + label)[:40]


def t(day, hour=0):
    return "2099-01-%02dT%02d:00:00Z" % (day, hour)


def party(role):
    return {"role": role, "session": S + role + " session"}


def reviewer():
    return {"role": v.REVIEWER_ROLE, "session": S + "reviewer session"}


# The fixture timeline places the adoption on day 10. No record holds that time: a version names the adoption
# commit and the external adoption record, and nothing else (A21 item 4.6).
ADOPTION = {"commit": g("adoption"), "external_adoption_record_sha256": h("external adoption record")}


def schema_sha(schema):
    return hashlib.sha256((v.SCHEMA_DIR / v.RECORD_FILES[schema]).read_bytes()).hexdigest()


def header(kind, version, previous, created, adopted, fixture=True):
    schema, _ = NAMES[kind]
    return {
        "schema": schema,
        "fixture": fixture,
        "record_version": version,
        "previous_version": previous,
        "created_utc": created,
        "created_by": party("executor"),
        "record_owner": S + kind + " record owner",
        "schema_binding": {"path": v.SCHEMA_REPO_PREFIX + v.RECORD_FILES[schema], "commit": g("schema commit"),
                           "sha256": schema_sha(schema)},
        "a20_common": dict(A20_COMMON),
        "a20": dict(A20),
        "a21": {"path": A21_PATH, "sha256": h("A21 text"), "adoption": copy.deepcopy(ADOPTION) if adopted else None},
        "external_records": ([{"label": S + "external adoption record", "location": S + "location",
                               "sha256": h("external adoption record")}] if adopted else []),
    }


# ---------------------------------------------------------------- eligibility ledger


def element(family, name, result):
    if name == v.CROWDING_ONLY and family != "crowding":
        result = "not applicable"
    checked = result in ("pass", "refusal")
    return {"element": name, "result": result,
            "evidence_sha256": h("evidence:%s:%s" % (family, name)) if checked else None,
            "checked_utc": t(2) if checked else None,
            "checked_by": party("executor") if checked else None}


def empty_family(family):
    return {"family": family, "elements": [element(family, e, None) for e in v.ELEMENTS], "determination": None,
            "a20_reason": None, "predicate_elements": [], "exclusions": [], "post_adoption_defects": [],
            "discretionary_decisions": [], "demotions": [], "closure": None}


EXCLUSION = {
    "exclusion_id": "EX-0001", "failed_element": "standalone range audit",
    "evidence_sha256": h("exclusion evidence"), "dated_utc": t(3), "cause": S + "cause of the refusal",
    "earlier_discretionary_decision": None, "remedies_available": [S + "a remedy that was considered"],
    "review": {"reviewer": reviewer(), "reviewed_utc": t(4), "justification_review": S + "justification reviewed",
               "remedy_review": S + "remediability reviewed", "outcome": "approved"}}
DEFECT = {"defect_id": "DF-0001", "recorded_utc": t(12), "summary": S + "a deployed input was found missing",
          "evidence_sha256": [h("defect evidence")], "correction_log_entry_id": "CL-0004", "classification": None}
CLASSIFICATION = {"stop_class": v.RESTORATION, "category": "deployed input restored to its exact authenticated bytes",
                  "latched_halt": False, "phase_state": None, "evidence_sha256": [h("classification evidence")],
                  "classified_utc": t(13)}
DECISION = {"decision_id": "DD-0001", "act": "cancellation", "decided_utc": t(15),
            "reason": S + "the operator's stated reason", "preparation_had_begun": False,
            "resulting_side_status": v.expected_side_status(False, True),
            "reading_or_assessment_result_accessed": False, "correction_log_entry_id": "CL-0008"}


def closure(disposition, day):
    return {"disposition": disposition, "closed_utc": t(day),
            "reviewer_record_sha256": h("reviewer record for closure " + disposition)}


def ledger_families(stage):
    if stage == 1:
        return [empty_family(f) for f in v.FAMILIES]
    fams = []
    for family in v.FAMILIES:
        refused = "standalone range audit" if family == "sigma_squared_x10" else None
        fam = empty_family(family)
        fam["elements"] = [element(family, e, "refusal" if e == refused else "pass") for e in v.ELEMENTS]
        fam["determination"] = "excluded" if refused else "eligible"
        if refused:
            fam["a20_reason"] = "no assessment commissioned"
            fam["predicate_elements"] = [refused]
            fam["exclusions"] = [copy.deepcopy(EXCLUSION)]
            fam["closure"] = closure("a", 4)
        fams.append(fam)
    if stage >= 3:
        fams[0]["post_adoption_defects"] = [copy.deepcopy(DEFECT)]
        fams[2]["discretionary_decisions"] = [copy.deepcopy(DECISION)]
    if stage >= 4:
        fams[0]["post_adoption_defects"][0]["classification"] = copy.deepcopy(CLASSIFICATION)
    return fams


# ---------------------------------------------------------------- correction log


def log_entry(n, kind, day, family=None, **detail):
    out = {"entry_id": "CL-%04d" % n, "kind": kind, "recorded_utc": t(day), "recorded_by": party("executor")}
    if family is not None:
        out["family"] = family
    out.update(detail)
    return out


def review_entry(n, of, day):
    return log_entry(n, v.K_REVIEW, day, of_entry_id="CL-%04d" % of, reviewer=reviewer(), reviewed_utc=t(day),
                     finding=S + "the reviewer's finding", evidence_sha256=[h("review evidence %d" % n)])


def log_entries(stage):
    if stage == 1:
        return []
    entries = [
        log_entry(1, v.K_CHECK, 11, request_or_trigger=S + "trigger", scope=S + "scope",
                  attempts=[S + "attempt"], failures=[S + "a failed attempt"],
                  results=[{"outcome": "null", "adverse_state": None, "summary_ref": S + "summary reference",
                            "evidence_sha256": h("check evidence")},
                           {"outcome": "adverse", "adverse_state": "pending verification",
                            "summary_ref": S + "second summary reference", "evidence_sha256": None}]),
        log_entry(2, v.K_FOLLOW, 11, follow_up=S + "a follow-up", disposition="deferred",
                  reason=S + "reason for deferral"),
        log_entry(3, v.K_CORRECTION, 12, proposition=S + "exact proposition", prior_support=S + "prior support",
                  current_support=S + "current support", reason=S + "reason", consequence=S + "consequence"),
        log_entry(4, v.K_DEFECT, 12, family="crowding", ledger_defect_id="DF-0001",
                  summary=S + "a deployed input was found missing", evidence_sha256=[h("defect evidence")]),
        review_entry(5, 4, 13),
        log_entry(6, v.K_REPEAT, 13, family="crowding", action="restoration",
                  subject=S + "the deployed input", evidence_sha256=[h("restoration evidence")]),
        review_entry(7, 6, 14),
        log_entry(8, v.K_CANCEL, 15, family="sigma_squared_x0.1", ledger_decision_id="DD-0001",
                  **{k: copy.deepcopy(DECISION[k]) for k in v.CANCELLATION_FIELDS}),
        log_entry(9, v.K_ACCESS, 16, occurred_utc=t(15, 12), party=S + "a party",
                  material_category=S + "a category of sealed material"),
        # Items 13.2 and 18.1: the item 13 category is kept in the log as well as in the ledger.
        log_entry(10, v.K_CLASS, 16, family="crowding", ledger_defect_id="DF-0001",
                  classification=copy.deepcopy(CLASSIFICATION)),
    ]
    if stage >= 3:
        entries.append(review_entry(11, 8, 21))
    return entries


# ---------------------------------------------------------------- review queue


def queue_item(n, kind, opened_day, family=None, entry=None, exclusion=None, closed_day=None, objections=()):
    return {"item_id": "RQ-%04d" % n, "opened_utc": t(opened_day),
            "subject": {"kind": kind, "family": family, "correction_log_entry_id": entry, "exclusion_id": exclusion,
                        "description": S + "matter under review"},
            "responsible_reviewer": reviewer(),
            "next_review_date": None if closed_day else "2099-01-25",
            "pending_state": "closed" if closed_day else "pending",
            "pending_detail": S + ("closed" if closed_day else "awaiting the reviewer"),
            "unresolved_objections": list(objections),
            "closed_utc": t(closed_day) if closed_day else None}


def objection(state):
    return {"objection_id": "OB-0001", "raised_utc": t(12), "text": S + "an objection", "state": state,
            "resolution": S + "how it was resolved" if state == "resolved" else None}


def queue_items(stage):
    if stage == 1:
        return []
    return [
        queue_item(1, v.Q_EXCLUSION, 3, family="sigma_squared_x10", exclusion="EX-0001", closed_day=4),
        queue_item(2, v.K_CANCEL, 15, family="sigma_squared_x0.1", entry="CL-0008",
                   closed_day=21 if stage >= 3 else None),
        queue_item(3, v.K_ACCESS, 16, entry="CL-0009", objections=[objection("unresolved")]),
        queue_item(4, "shared operational cause wait", 12, closed_day=13, objections=[objection("resolved")]),
    ]


# ---------------------------------------------------------------- the set

# key: (record kind, version, created day, adoption bound)
PLAN = {"ledger1": ("ledger", 1, 1, False), "ledger2": ("ledger", 2, 5, False), "ledger3": ("ledger", 3, 16, True),
        "ledger4": ("ledger", 4, 20, True),
        "log1": ("log", 1, 1, False), "log2": ("log", 2, 20, True), "log3": ("log", 3, 22, True),
        "queue1": ("queue", 1, 1, False), "queue2": ("queue", 2, 20, True), "queue3": ("queue", 3, 22, True)}
BODY = {"ledger": ("families", ledger_families), "log": ("entries", log_entries), "queue": ("items", queue_items)}


def file_name(key):
    kind, version = PLAN[key][0], PLAN[key][1]
    return "%s.v%04d.json" % (NAMES[kind][1], version)


def build_all(overrides=None):
    """Every fixture payload, keyed by file name. An override edits one payload after its predecessor link is
    set and before it is sealed, so later versions bind the edited one."""
    overrides = overrides or {}
    built, previous = {}, {}
    for key in KEYS:
        kind, version, day, adopted = PLAN[key]
        payload = header(kind, version, previous.get(kind), t(day), adopted)
        field, builder = BODY[kind]
        payload[field] = builder(version)
        if kind == "ledger":
            payload["campaign_close"] = None
        if key in overrides:
            overrides[key](payload)
        data = v.sealed_bytes(payload)
        previous[kind] = {"record_version": version, "sha256": v.digest(payload),
                          "file_sha256": hashlib.sha256(data).hexdigest()}
        built[file_name(key)] = payload
    return built


def append_version(built, stem, day):
    """A further version of one record: a copy of its latest payload with the next number, created on `day`."""
    latest = max(n for n in built if n.startswith(stem + "."))
    payload = copy.deepcopy(built[latest])
    payload["record_version"] += 1
    payload["created_utc"] = t(day)
    built["%s.v%04d.json" % (stem, payload["record_version"])] = payload
    return payload


def seal_chain(built, fixture=True):
    """The files of a set of payloads, as {name: bytes}, with every predecessor link set again from the
    payloads as they now stand. `fixture` is written into each payload, so one set serves both modes."""
    built = copy.deepcopy(built)
    previous, files = {}, {}
    for name, payload in sorted(built.items()):
        payload["fixture"] = fixture
        payload["previous_version"] = copy.deepcopy(previous.get(payload["schema"]))
        data = v.sealed_bytes(payload)
        files[name] = data
        previous[payload["schema"]] = {"record_version": payload["record_version"], "sha256": v.digest(payload),
                                       "file_sha256": hashlib.sha256(data).hexdigest()}
    return files


# ---------------------------------------------------------------- edit helpers for the invalid cases


def fam(p, name):
    return next(f for f in p["families"] if f["family"] == name)


def el(p, family, name):
    return next(e for e in fam(p, family)["elements"] if e["element"] == name)


def ent(p, n):
    return next(e for e in p["entries"] if e["entry_id"] == "CL-%04d" % n)


def item(p, n):
    return next(i for i in p["items"] if i["item_id"] == "RQ-%04d" % n)


def cls(p):
    return fam(p, "crowding")["post_adoption_defects"][0]["classification"]


def on(keys, fn):
    return {k: fn for k in keys.split()}


def merge(*edit_sets):
    """Several edit sets as one. Edits of the same payload run in the order given."""
    out = {}
    for edits in edit_sets:
        for key, fn in edits.items():
            out[key] = (lambda a, b: lambda p: (a(p), b(p)))(out[key], fn) if key in out else fn
    return out


def set_cls(**kw):
    """Edit the item 13 classification where it is kept: the ledger's defect and the log's entry CL-0010."""
    return merge(on("ledger4", lambda p: cls(p).update(kw)),
                 on("log2 log3", lambda p: ent(p, 10)["classification"].update(kw)))


def _cancel(**kw):
    """Edit the cancellation record where it is kept: the log's entry CL-0008 and the ledger's decision."""
    return merge(on("log2 log3", lambda p: ent(p, 8).update(copy.deepcopy(kw))),
                 on("ledger3 ledger4", lambda p: fam(p, X01)["discretionary_decisions"][0].update(copy.deepcopy(kw))))


def _close(family, disposition, day):
    def edit(p):
        fam(p, family)["closure"] = closure(disposition, day)
    return edit


def _envelope(payload, **extra):
    env = {"payload": payload, "sha256": v.digest(payload)}
    env.update(extra)
    return env


def _raw_seal_tamper(built):
    name = "review_queue.v0002.json"
    env = _envelope(copy.deepcopy(built[name]))
    env["payload"]["items"][0]["subject"]["description"] = "changed after sealing"
    return {name: v.canonical(env) + b"\n"}


def _raw_pretty(built):
    name = "correction_log.v0001.json"
    return {name: json.dumps(_envelope(built[name]), indent=2).encode("ascii")}


def _raw_extra_envelope_key(built):
    name = "correction_log.v0001.json"
    return {name: v.canonical(_envelope(built[name], note="x")) + b"\n"}


def _raw_second_v2(built):
    other = copy.deepcopy(built["eligibility_ledger.v0002.json"])
    other["record_owner"] = S + "another owner"
    return {"alt/eligibility_ledger.v0002.json": v.sealed_bytes(other)}


def _mv(p, src, dst, field):
    fam(p, dst)[field] = fam(p, src)[field]
    fam(p, src)[field] = []


def _pending_exclusion(p):
    x10 = fam(p, "sigma_squared_x10")
    x10["exclusions"][0]["review"] = None
    x10["determination"] = "unresolved"
    x10["closure"] = None


def _unresolved_review(p):
    """The reviewer could not resolve the proposed exclusion of sigma_squared_x10: the family is unresolved."""
    x10 = fam(p, "sigma_squared_x10")
    x10["exclusions"][0]["review"]["outcome"] = "unresolved"
    x10["determination"] = "unresolved"
    x10["closure"] = None


def _approve_later(day):
    """Item 4.3 after adoption: the reviewer approves the exclusion on `day`, and the family closes that day."""
    def edit(p):
        x10 = fam(p, "sigma_squared_x10")
        x10["exclusions"][0]["review"] = dict(copy.deepcopy(EXCLUSION["review"]), reviewed_utc=t(day))
        x10["closure"] = closure("a", day)
    return edit


def _stale_proposal(p):
    """The remedied family: a proposed exclusion of crowding that the reviewer did not approve. The impediment
    was remedied, every element of the family passes and the family is eligible. The proposal stays in the
    ledger, because no recorded proposal is dropped."""
    proposal = copy.deepcopy(EXCLUSION)
    proposal.update(exclusion_id="EX-0002", failed_element="freeze")
    proposal["review"]["outcome"] = "unresolved"
    fam(p, "crowding")["exclusions"].append(proposal)


def _second_proposal(p):
    """An excluded family with its approved exclusion and a second proposal that the reviewer did not approve."""
    proposal = copy.deepcopy(EXCLUSION)
    proposal.update(exclusion_id="EX-0002", failed_element="freeze")
    proposal["review"]["outcome"] = "unresolved"
    fam(p, "sigma_squared_x10")["exclusions"].append(proposal)


def _unapproved_exclusion(p):
    """A family recorded as excluded whose only exclusion the reviewer did not approve."""
    fam(p, "sigma_squared_x10")["exclusions"][0]["review"]["outcome"] = "unresolved"


def _superseded(p):
    """The approved exclusion of sigma_squared_x10 is superseded before adoption: its element passes on a later
    check, the family is eligible, and the exclusion stays in the ledger with its review."""
    record = element("sigma_squared_x10", "standalone range audit", "pass")
    record["checked_utc"] = t(5)
    el(p, "sigma_squared_x10", "standalone range audit").update(record)
    fam(p, "sigma_squared_x10").update(determination="eligible", a20_reason=None, predicate_elements=[],
                                       closure=None)


def _later(ledger_edit, *entries):
    """A record first made in the latest versions: `ledger_edit` on ledger version 4, and the given log entries
    appended to log version 3 on day 21. Each entry is (number, kind, family, detail); for a review, detail is
    the number of the entry it reviews."""
    def log_edit(p):
        for n, kind, family, detail in entries:
            if kind == v.K_REVIEW:
                p["entries"].append(review_entry(n, detail, 21))
            else:
                p["entries"].append(log_entry(n, kind, 21, family=family, **copy.deepcopy(detail)))
    return merge(on("ledger4", ledger_edit), on("log3", log_edit))


def _decision(decision_id, entry, day, begun=False, act="cancellation", accessed=False):
    return dict(copy.deepcopy(DECISION), decision_id=decision_id, act=act, decided_utc=t(day),
                preparation_had_begun=begun, resulting_side_status=v.expected_side_status(begun, True),
                reading_or_assessment_result_accessed=accessed, correction_log_entry_id="CL-%04d" % entry)


def _later_decision(family, day, begun=False, act="cancellation"):
    """A second discretionary decision, DD-0002, of `family`, dated `day`, with its log entry CL-0012 and the
    review of that entry, CL-0013."""
    d = _decision("DD-0002", 12, day, begun, act)
    return _later(lambda p: fam(p, family)["discretionary_decisions"].append(copy.deepcopy(d)),
                  (12, v.K_CANCEL, family, dict({k: d[k] for k in v.CANCELLATION_FIELDS},
                                                ledger_decision_id="DD-0002")),
                  (13, v.K_REVIEW, None, 12))


def _later_defect(day):
    d = dict(copy.deepcopy(DEFECT), defect_id="DF-0002", recorded_utc=t(day), correction_log_entry_id="CL-0012")
    return _later(lambda p: fam(p, CROWD)["post_adoption_defects"].append(copy.deepcopy(d)),
                  (12, v.K_DEFECT, CROWD, dict(ledger_defect_id="DF-0002", summary=d["summary"],
                                               evidence_sha256=d["evidence_sha256"])),
                  (13, v.K_REVIEW, None, 12))


def _later_demotion(family, of_decision, of_entry, day, begun, entry=12):
    """A breach record of `family`, first made in the latest versions and dated `day` in the ledger."""
    record = {"basis": v.B_OPENED, "preparation_had_begun": begun,
              "resulting_side_status": v.expected_side_status(begun, False)}
    return _later(lambda p: fam(p, family)["demotions"].append(
        dict(copy.deepcopy(record), demotion_id="DM-0001", decision_id=of_decision, recorded_utc=t(day),
             correction_log_entry_id="CL-%04d" % entry)),
        (entry, v.K_DEMOTE, family, dict(record, ledger_demotion_id="DM-0001", ledger_decision_id=of_decision,
                                         cancellation_entry_id="CL-%04d" % of_entry)))


def _cause_review(family, closed_day=None, opened_day=18):
    """Queue item RQ-0005: the reviewer's review of the cause of crowding's terminal failure, CL-0010."""
    return queue_item(5, "terminal failure cause", opened_day, entry="CL-0010", family=family, closed_day=closed_day)


def _queue_add(keys, family, **kw):
    return on(keys, lambda p: p["items"].append(_cause_review(family, **kw)))


def _demote(family, begun, status=None, basis=v.B_ACCESS, accessed=True):
    """A demotion or breach record of `family` after the cancellation DD-0001, in the log and in the ledger."""
    record = {"basis": basis, "preparation_had_begun": begun,
              "resulting_side_status": status or v.expected_side_status(begun, False)}

    def log_edit(p):
        entry = log_entry(12, v.K_DEMOTE, 17, family=family, ledger_demotion_id="DM-0001",
                          ledger_decision_id="DD-0001", cancellation_entry_id="CL-0008", **copy.deepcopy(record))
        # Version 2 ends with it; version 3 holds it in the same place, before its own later review entry.
        p["entries"].insert(10, entry)

    def ledger_edit(p):
        fam(p, family)["demotions"].append(dict(copy.deepcopy(record), demotion_id="DM-0001", decision_id="DD-0001",
                                                recorded_utc=t(17), correction_log_entry_id="CL-0012"))
    return merge(_cancel(reading_or_assessment_result_accessed=accessed), on("log2 log3", log_edit),
                 on("ledger4", ledger_edit))


def _edit(path_fn, **kw):
    def edit(p):
        path_fn(p).update(kw)
    return edit


def _remove_item(n):
    def edit(p):
        p["items"] = [i for i in p["items"] if i["item_id"] != "RQ-%04d" % n]
    return edit


X10, X01, CROWD, RANGE = "sigma_squared_x10", "sigma_squared_x0.1", "crowding", "standalone range audit"
ALL_LEDGERS_FROM_2 = "ledger2 ledger3 ledger4"
# The versions current at adoption in the fixture set: the populated ledger, with the empty log and queue.
AT_ADOPTION_FILES = ("eligibility_ledger.v0001.json", "eligibility_ledger.v0002.json", "correction_log.v0001.json",
                     "review_queue.v0001.json")
LEDGER_FILES = tuple("eligibility_ledger.v%04d.json" % n for n in (1, 2, 3, 4))
PLAN_RANGE_OTHER = "failed plan range audit predicate other than a range value"
MAPPING = "not one item 13.2's mapping allows for this category"
TERMINAL = set_cls(stop_class=v.INTEGRITY, category="verified seed collision", phase_state=v.PS_INVALID)
LOG_FILES = tuple("correction_log.v%04d.json" % n for n in (1, 2, 3))
BEGUN = _cancel(preparation_had_begun=True, resulting_side_status=v.expected_side_status(True, True))
CLOSED_C = merge(TERMINAL, on("ledger4", lambda p: _close(CROWD, "c", 19)(p)))
RATCHET = "preparation, once a record of the family establishes it, is never reversed"
FLOOR = "dated before the version current at adoption was sealed"


def _campaign(p):
    """No cancellation, and (in version 4) every family closed, so the campaign closes."""
    fam(p, X01)["discretionary_decisions"] = []
    if p["record_version"] == 4:
        _close(CROWD, "b", 18)(p)
        _close(X01, "b", 19)(p)
        p["campaign_close"] = {"closed_utc": t(19)}


CAMPAIGN = on("ledger3 ledger4", _campaign)


# ---------------------------------------------------------------- repair round 2 (the delta check's findings)

PREPARED = "one and not both: its not-assessed reason, or for a family whose preparation began"
CLOSURE_KEPT = "a recorded closure is kept unchanged"


def status_record(family, phase_state=v.PS_IN_PROGRESS, label=None):
    """The external record that binds the A20 status of a family that is not covered and whose preparation
    began: "incomplete or failed" with its phase state, and the hash of the A20 record that holds it."""
    return {"label": label or v.status_label(family, phase_state), "location": S + "A20 assessment record",
            "sha256": h("A20 assessment record of " + family)}


def _prepared(p, phase_state=v.PS_IN_PROGRESS):
    """sigma_squared_x10 is excluded and its preparation began: no not-assessed reason, and the status bound."""
    fam(p, X10)["a20_reason"] = None
    p["external_records"].append(status_record(X10, phase_state))


def _prepared_as(phase_state):
    return lambda p: _prepared(p, phase_state)


def _remedy(f, check_day=6):
    """The refused range audit of a family passes on a later check, and the family is eligible and open."""
    record = element(f["family"], RANGE, "pass")
    record["checked_utc"] = t(check_day)
    f["elements"][-1] = record
    f.update(determination="eligible", a20_reason=None, predicate_elements=[], closure=None)


def _p_closed_remedied(edit=None, check_day=6, adopt=False):
    """The version current at adoption holds sigma_squared_x10 excluded and closed under (a). A further version
    before adoption, sealed on day 7, records the remedy and no closure. `edit` changes that version; with
    `adopt` a version that names the adoption follows it."""
    def build():
        b = _at_adoption(build_all())
        p = append_version(b, "eligibility_ledger", 7)
        _remedy(fam(p, X10), check_day)
        if edit:
            edit(p)
        if adopt:
            later = append_version(b, "eligibility_ledger", 16)
            later["a21"]["adoption"] = copy.deepcopy(ADOPTION)
            later["external_records"] = header("ledger", 4, None, t(16), True)["external_records"]
        return b
    return build


def _p_closure_dropped():
    """The closure is dropped before adoption while the exclusion still stands."""
    b = _at_adoption(build_all())
    fam(append_version(b, "eligibility_ledger", 7), X10)["closure"] = None
    return b


def _p_second_exclusion_stands():
    """Two approved exclusions excluded the family. One is remedied, the other stands, and the closure is
    dropped."""
    b = _at_adoption(build_all())
    f = fam(_ledger(b, 2), X10)
    f["elements"][3] = element(X10, "freeze", "refusal")
    f["exclusions"].append(dict(copy.deepcopy(EXCLUSION), exclusion_id="EX-0002", failed_element="freeze"))
    f["predicate_elements"] = ["freeze", RANGE]
    g2 = fam(append_version(b, "eligibility_ledger", 7), X10)
    record = element(X10, RANGE, "pass")
    record["checked_utc"] = t(6)
    g2["elements"][-1] = record
    g2.update(predicate_elements=["freeze"], closure=None)
    return b


def _p_all_closed(remedy=True, keep_campaign=False, drop_campaign_only=False):
    """Every family is excluded and closed under (a) before adoption, so the campaign's close is recorded. A
    further version before adoption remedies sigma_squared_x10, which reopens the family and the campaign."""
    def build():
        b = _at_adoption(build_all())
        p = _ledger(b, 2)
        for n, family in enumerate((CROWD, X01)):
            f = fam(p, family)
            f["elements"][-1] = element(family, RANGE, "refusal")
            f.update(determination="excluded", a20_reason="no assessment commissioned", predicate_elements=[RANGE],
                     exclusions=[dict(copy.deepcopy(EXCLUSION), exclusion_id="EX-%04d" % (n + 2))],
                     closure=closure("a", 4))
        p["campaign_close"] = {"closed_utc": t(4)}
        later = append_version(b, "eligibility_ledger", 7)
        if drop_campaign_only:
            later["campaign_close"] = None
        elif remedy:
            _remedy(fam(later, X10))
            if not keep_campaign:
                later["campaign_close"] = None
        return b
    return build


def _p_closed_campaign(stage):
    """The delta check's closed campaign (additional_probes.py, clean_closed_campaign): no cancellation,
    crowding and sigma_squared_x0.1 closed by publication on day 19, the campaign closed, and one restoration
    reviewed before publication. Stage 1 adds a claim-consequence review of crowding opened on day 21, after
    the closure, and still pending. Stage 2 names the same review through its log entry and not by family.
    Stage 3 closes it on day 23 in a further queue version."""
    def build():
        original = build_all()
        b = {name: copy.deepcopy(p) for name, p in original.items() if name in AT_ADOPTION_FILES}
        for stem, bound_name in (("eligibility_ledger", "eligibility_ledger.v0003.json"),
                                 ("correction_log", "correction_log.v0002.json"),
                                 ("review_queue", "review_queue.v0002.json")):
            append_version(b, stem, 20)["a21"] = copy.deepcopy(original[bound_name]["a21"])
        ledger = _ledger(b, 3)
        for family in (CROWD, X01):
            fam(ledger, family)["closure"] = closure("b", 19)
        ledger["campaign_close"] = {"closed_utc": t(19)}
        b["correction_log.v0002.json"]["entries"] = [
            log_entry(1, v.K_REPEAT, 12, family=CROWD, action="restoration",
                      subject=S + "restored authenticated input", evidence_sha256=[h("restoration")]),
            review_entry(2, 1, 13)]
        if stage >= 1:
            q = queue_item(1, "claim consequence", 21, family=CROWD)
            q["subject"]["description"] = S + "new claim consequence after the authorized opening"
            if stage >= 2:
                q["subject"].update(family=None, correction_log_entry_id="CL-0001")
            append_version(b, "review_queue", 22)["items"].append(q)
        if stage >= 3:
            append_version(b, "review_queue", 24)["items"][0].update(
                pending_state="closed", closed_utc=t(23), next_review_date=None,
                pending_detail=S + "claim consequence reviewed")
        return b
    return build


def _p_prepared_as_supplied(p):
    """The delta check's representation probe as it was supplied: the reason is null and the preparation is
    told only in the free text of the review. Nothing is bound, so it is still refused."""
    f = fam(p, X10)
    f["a20_reason"] = None
    f["exclusions"][0]["review"]["justification_review"] = (
        S + "eligibility refusal predates separate commissioning; subsequent preparation began; "
        "A20 status remains incomplete or failed, phase in progress; inputs retained; kernel certified")


def _p_prepared_bound(p):
    """The same history in the form the repair gives it: the status and phase state are bound."""
    _p_prepared_as_supplied(p)
    p["external_records"].append(status_record(X10))


def _later_review(keys, family, opened_day, entry=None, closed_day=None):
    """Queue item RQ-0005: a claim-consequence review, of `family` or named through a log entry."""
    return on(keys, lambda p: p["items"].append(
        queue_item(5, "claim consequence", opened_day, family=family, entry=entry, closed_day=closed_day)))


# ---------------------------------------------------------------- repair round 3 (the narrow confirmation)
# Preparation evidence is kept for each family across every version of the ledger and of the log.

STATUS_RESET = "is not returned to a not-assessed reason"


def _p_prepared_remedied():
    """Ledger version 2 binds the A20 status of the excluded sigma_squared_x10 as "incomplete or failed". Version
    3, sealed on day 7 before adoption, remedies the exclusion: the family is eligible and the binding is gone."""
    b = _p_closed_remedied()()
    _prepared(_ledger(b, 2))
    return b


def _p_status_reset(rebind=False, quiet_versions=0):
    """After that remedy a fresh refusal on day 8 excludes the family again in a version sealed on day 9, with
    the reason "commissioned, with preparation not yet begun". With `rebind` that version binds the prepared
    status again and gives no reason. `quiet_versions` unchanged versions lie between the remedy and it."""
    def build():
        b = _p_prepared_remedied()
        for _ in range(quiet_versions):
            append_version(b, "eligibility_ledger", 8)
        p = append_version(b, "eligibility_ledger", 9)
        fam(p, X10).update(determination="excluded", a20_reason=v.R_NOT_BEGUN, predicate_elements=[RANGE])
        el(p, X10, RANGE).update(result="refusal", checked_utc=t(8), evidence_sha256=h("new range refusal"))
        if rebind:
            _prepared(p)
        return b
    return build


def _p_direct_status_reset():
    """The bound status of a family that stays excluded is returned to a reason in the next version."""
    b = _at_adoption(build_all())
    _p_prepared_bound(_ledger(b, 2))
    p = append_version(b, "eligibility_ledger", 7)
    p["external_records"] = []
    fam(p, X10)["a20_reason"] = v.R_NOT_BEGUN
    return b


def _p_cancelled_after_binding(begun, bind=True):
    """The prepared family is remedied into coverage, the campaign is adopted on day 12, and the family is
    cancelled on day 11, after the binding was sealed. `begun` is what
    the cancellation says of its preparation, in the ledger and in the log. Without `bind` no status was ever
    bound, so nothing establishes preparation."""
    def build():
        b = _p_prepared_remedied() if bind else _p_closed_remedied()()
        for stem in ("eligibility_ledger", "correction_log", "review_queue"):
            append_version(b, stem, 12)["a21"]["adoption"] = copy.deepcopy(ADOPTION)
        d = dict(copy.deepcopy(DECISION), decided_utc=t(11), correction_log_entry_id="CL-0001",
                 preparation_had_begun=begun, resulting_side_status=v.expected_side_status(begun, True))
        fam(_ledger(b, 4), X10)["discretionary_decisions"] = [d]
        b["correction_log.v0002.json"]["entries"] = [
            log_entry(1, v.K_CANCEL, 11, family=X10, ledger_decision_id="DD-0001",
                      **{k: copy.deepcopy(d[k]) for k in v.CANCELLATION_FIELDS}),
            review_entry(2, 1, 12)]
        return b
    return build


# Each case: name, the rule's error fragment, payload edits, and optionally raw files, renames, a subset of
# files to supply, `unchecked` when the expected line is an UNCHECKED note and not an error, or `at_adoption`
# when the files are checked with --at-adoption.
CASES = [
    # ---- envelope and header
    dict(name="seal_tamper", expect="seal does not verify", raw=_raw_seal_tamper),
    dict(name="not_canonical", expect="not in sealed canonical form", raw=_raw_pretty),
    dict(name="duplicate_json_key", expect="cannot be read as strict JSON",
         raw=lambda b: {"correction_log.v0001.json": b'{"payload":{"a":1,"a":2},"sha256":"00"}\n'}),
    dict(name="envelope_extra_key", expect="envelope must hold exactly payload and sha256",
         raw=_raw_extra_envelope_key),
    dict(name="unknown_payload_key", expect="key not allowed: extra", edits=on("queue1", lambda p: p.update(extra=1))),
    dict(name="unknown_record_type", expect="names no A21 record type",
         edits=on("queue1", lambda p: p.update(schema="a21-unknown-1"))),
    dict(name="a20_binding_changed", expect="$.payload.a20: differs from the required constant",
         edits=on("log1", lambda p: p["a20"].update(sha256="0" * 64))),
    dict(name="a20_common_pin_changed", expect="$.payload.a20_common.sha256: differs from the required constant",
         edits=on("log1", lambda p: p["a20_common"].update(sha256="0" * 64))),
    dict(name="version_one_with_predecessor", expect="record_version 1 exactly when previous_version is null",
         edits=on("log1", lambda p: p.update(previous_version={"record_version": 1, "sha256": "0" * 64,
                                                               "file_sha256": "0" * 64}))),
    dict(name="predecessor_not_adjacent", expect="previous_version must be the immediately preceding version",
         edits=on("ledger3", lambda p: p["previous_version"].update(record_version=1))),
    dict(name="file_name_wrong_stem", expect="file name must be review_queue.vNNNN.json",
         rename={"review_queue.v0001.json": "queue.v0001.json"}),
    dict(name="file_name_wrong_version", expect="the file name's version differs from record_version",
         rename={"correction_log.v0001.json": "correction_log.v0007.json"}),
    dict(name="schema_binding_wrong_path", expect="schema_binding.path must name",
         edits=on("queue1", lambda p: p["schema_binding"].update(path="simulation/diagnostics/a21/schemas/x.json"))),
    dict(name="schema_binding_wrong_hash", expect="schema_binding.sha256 differs from the schema file",
         edits=on("queue1", lambda p: p["schema_binding"].update(sha256="0" * 64))),
    dict(name="adoption_named_in_first_version", expect="cannot name the adoption commit or the external",
         edits=on("log1", lambda p: p["a21"].update(adoption=copy.deepcopy(ADOPTION)))),
    dict(name="adoption_version_binds_another_a21_text",
         expect="binds the same A21 file as the version current at adoption",
         edits=on("queue1", lambda p: p["a21"].update(sha256=h("an earlier A21 draft")))),
    dict(name="actor_role_outside_a20", expect="created_by.role: not one of the allowed values",
         edits=on("log1", lambda p: p["created_by"].update(role="custodian"))),
    dict(name="reviewer_role_not_correction_reviewer",
         expect="responsible_reviewer.role: differs from the required constant",
         edits=on("queue2 queue3", lambda p: item(p, 1)["responsible_reviewer"].update(role="release_reviewer"))),
    # ---- version chain and write-once
    dict(name="chain_link_broken", expect="previous_version does not bind the preceding version's seal and file",
         edits=on("ledger2", lambda p: p["previous_version"].update(sha256="0" * 64))),
    dict(name="chain_file_hash_broken", expect="previous_version does not bind the preceding version's seal and file",
         edits=on("queue3", lambda p: p["previous_version"].update(file_sha256="0" * 64))),
    dict(name="same_version_twice", expect="two documents claim the same record version (write-once)",
         raw=_raw_second_v2),
    dict(name="created_before_predecessor", expect="a later version is not created before its predecessor",
         edits=on("queue1", lambda p: p.update(created_utc=t(25)))),
    dict(name="adoption_binding_changed", expect="the adoption binding, once recorded, is kept unchanged",
         edits=on("ledger4", lambda p: p["a21"]["adoption"].update(commit=g("another adoption")))),
    dict(name="chain_gap", expect="version gap; chain not checked across it", unchecked=True,
         only=("eligibility_ledger.v0001.json", "eligibility_ledger.v0003.json")),
    dict(name="chain_start_missing", expect="earlier versions not supplied", unchecked=True,
         only=("eligibility_ledger.v0004.json", "correction_log.v0003.json", "review_queue.v0003.json")),
    # ---- eligibility ledger
    dict(name="ledger_families_out_of_order", expect="the three published variant families, once each",
         edits=on("ledger1", lambda p: p["families"].reverse())),
    dict(name="ledger_elements_out_of_order", expect="the eleven elements of item 3, once each, in item order",
         edits=on("ledger1", lambda p: fam(p, CROWD)["elements"].reverse())),
    dict(name="element_pass_without_evidence", expect="a pass or refusal has its evidence hash, its date and who",
         edits=on("ledger2", _edit(lambda p: el(p, CROWD, "freeze"), evidence_sha256=None))),
    dict(name="element_unrecorded_with_evidence", expect="carries no evidence, date or checker",
         edits=on("ledger1", _edit(lambda p: el(p, CROWD, "freeze"), evidence_sha256=h("x")))),
    dict(name="element_not_applicable_misused", expect="only the crowding kernel element, on a sigma family",
         edits=on("ledger1", _edit(lambda p: el(p, CROWD, "probe root"), result="not applicable"))),
    dict(name="crowding_kernel_on_sigma_family", expect="the crowding kernel element applies to crowding only",
         edits=on("ledger1", _edit(lambda p: el(p, X10, v.CROWDING_ONLY), result=None))),
    dict(name="element_checked_after_its_version", expect="an element's check is dated no later than the version",
         edits=on(ALL_LEDGERS_FROM_2, _edit(lambda p: el(p, CROWD, "freeze"), checked_utc=t(6)))),
    dict(name="undetermined_family_after_adoption", expect="coverage is fixed at adoption: every family",
         edits=on("ledger3 ledger4", _edit(lambda p: fam(p, X10), determination=None))),
    dict(name="eligible_with_a_refusal", expect="eligible only if every element of item 3 passed",
         edits=on("ledger2", _edit(lambda p: el(p, CROWD, "freeze"), result="refusal"))),
    dict(name="all_passed_but_not_eligible", expect="a family whose every element passed is eligible",
         edits=on("ledger2", _edit(lambda p: fam(p, X01), determination="unresolved",
                                   a20_reason="no assessment commissioned", predicate_elements=["freeze"]))),
    dict(name="excluded_without_approved_exclusion", expect="a proposed exclusion that the reviewer approved",
         edits=on("ledger2", lambda p: fam(p, X10)["exclusions"][0]["review"].update(outcome="unresolved"))),
    dict(name="approved_exclusion_not_excluded",
         expect="an approved exclusion that rests on a refusal makes the family excluded",
         edits=on("ledger2", _edit(lambda p: fam(p, X10), determination="unresolved"))),
    dict(name="excluded_without_reason", expect=PREPARED,
         edits=on("ledger2", _edit(lambda p: fam(p, X10), a20_reason=None))),
    # ---- repair round 2, finding 3: the A20 entry of a family that is not covered and whose preparation began
    dict(name="excluded_without_predicate", expect=PREPARED,
         edits=on("ledger2", _edit(lambda p: fam(p, X10), predicate_elements=[]))),
    dict(name="excluded_with_a_reason_and_a_bound_status", expect=PREPARED,
         edits=on("ledger2", lambda p: p["external_records"].append(status_record(X10)))),
    dict(name="prepared_status_bound_twice", expect="a family's A20 status is bound once",
         edits=on("ledger2", lambda p: (_prepared(p), p["external_records"].append(status_record(X10, v.PS_EXEC))))),
    dict(name="prepared_status_bound_for_a_covered_family", expect="or binds an A20 status here",
         edits=on("ledger2", lambda p: p["external_records"].append(status_record(CROWD)))),
    dict(name="prepared_status_with_a_phase_state_outside_a20", expect="labelled as an A20 status binding",
         expect_also=PREPARED,
         edits=on("ledger2", lambda p: (fam(p, X10).update(a20_reason=None), p["external_records"].append(
             status_record(X10, "preparing"))))),
    dict(name="prepared_status_with_another_status", expect="labelled as an A20 status binding",
         expect_also=PREPARED,
         edits=on("ledger2", lambda p: (fam(p, X10).update(a20_reason=None), p["external_records"].append(
             status_record(X10, label="A20 status of sigma_squared_x10: not assessed; phase state: in progress"))))),
    dict(name="prepared_status_of_an_unknown_family", expect="labelled as an A20 status binding",
         edits=on("ledger2", lambda p: p["external_records"].append(
             status_record(X10, label="A20 status of sigma_squared_x5: incomplete or failed; phase state: "
                                      "in progress")))),
    dict(name="prepared_status_returned_to_a_reason", expect="is not returned to a not-assessed reason",
         edits=on("ledger2", _prepared)),
    # ---- repair round 3: preparation evidence is kept across the whole chain, whatever eligibility does between
    dict(name="prepared_status_reset_after_a_remedy", expect=STATUS_RESET, at_adoption=True,
         build=_p_status_reset()),
    dict(name="prepared_status_reset_after_further_versions", expect=STATUS_RESET, at_adoption=True,
         build=_p_status_reset(quiet_versions=2)),
    dict(name="cancellation_says_not_begun_after_a_bound_status", expect=RATCHET,
         build=_p_cancelled_after_binding(False)),
    # ---- repair round 2, finding 1: a closure under (a) is superseded only by a remedy before adoption
    dict(name="closure_dropped_while_the_exclusion_stands", expect=CLOSURE_KEPT, build=_p_closure_dropped),
    dict(name="closure_dropped_while_a_second_exclusion_stands", expect=CLOSURE_KEPT,
         build=_p_second_exclusion_stands),
    dict(name="closure_changed_when_the_exclusion_is_remedied", expect=CLOSURE_KEPT,
         build=_p_closed_remedied(lambda p: fam(p, X10).update(closure=closure("a", 6)))),
    dict(name="closed_exclusion_remedied_by_an_earlier_check",
         expect="is superseded by a pass of that element dated no earlier than the approval",
         build=_p_closed_remedied(check_day=3)),
    dict(name="campaign_close_dropped_without_a_superseded_closure",
         expect="the recorded close of the campaign is kept unchanged", build=_p_all_closed(drop_campaign_only=True)),
    dict(name="campaign_close_kept_over_a_superseded_closure",
         expect="recorded exactly when all three families' closures are", build=_p_all_closed(keep_campaign=True)),
    dict(name="kernel_reason_without_kernel_predicate", expect="the kernel-certification reason is used exactly",
         edits=on("ledger2", _edit(lambda p: fam(p, X10), a20_reason=v.R_KERNEL[0]))),
    dict(name="predicate_names_a_passed_element", expect="the predicate names an element that passed",
         edits=on("ledger2", _edit(lambda p: fam(p, X10), predicate_elements=[RANGE, "probe root"]))),
    dict(name="predicate_differs_from_exclusion", expect="predicate is the failed element of its approved exclusion",
         edits=on("ledger2", lambda p: (el(p, X10, "probe root").update(result="refusal"),
                                        fam(p, X10).update(predicate_elements=["probe root"])))),
    dict(name="eligible_family_with_reason", expect="only an excluded or unresolved family carries an A20 reason",
         edits=on("ledger2", _edit(lambda p: fam(p, CROWD), a20_reason=v.R_EXEMPT))),
    dict(name="exclusion_proposed_after_adoption", expect="no new exclusion is proposed after adoption",
         edits=on("ledger3 ledger4", lambda p: fam(p, X10)["exclusions"].append(
             dict(copy.deepcopy(EXCLUSION), exclusion_id="EX-0002")))),
    dict(name="exclusion_outcome_outside_draft_4", expect="review.outcome: not one of the allowed values",
         edits=on(ALL_LEDGERS_FROM_2, lambda p: fam(p, X10)["exclusions"][0]["review"].update(outcome="not approved"))),
    dict(name="exclusion_reviewed_before_proposed", expect="the review follows the proposal",
         edits=on("ledger2", lambda p: fam(p, X10)["exclusions"][0]["review"].update(reviewed_utc=t(2)))),
    dict(name="approved_exclusion_on_passed_element", expect="rests on an element recorded as a refusal",
         edits=on("ledger2", lambda p: fam(p, X10)["exclusions"][0].update(failed_element="probe root"))),
    # Repair M6: a pass supersedes an approved exclusion only when its check is dated no earlier than the approval.
    dict(name="approved_exclusion_superseded_by_an_earlier_check",
         expect="is superseded by a pass of that element dated no earlier than the approval",
         edits=on(ALL_LEDGERS_FROM_2, lambda p: (_superseded(p), el(p, X10, RANGE).update(checked_utc=t(3, 12))))),
    dict(name="superseded_exclusion_still_called_excluded",
         expect="a family whose every element passed is eligible",
         expect_also="a proposed exclusion that the reviewer approved",
         edits=on(ALL_LEDGERS_FROM_2, lambda p: (_superseded(p), fam(p, X10).update(
             determination="excluded", a20_reason="no assessment commissioned", predicate_elements=[RANGE])))),
    # After adoption an (a) closure stays fixed as well (repair round 2, finding 1).
    dict(name="exclusion_superseded_after_adoption", expect="element records are fixed at adoption",
         expect_also=CLOSURE_KEPT, edits=on("ledger4", _superseded)),
    dict(name="ledger_duplicate_identifier", expect="duplicate identifier in the ledger",
         edits=on("ledger4", lambda p: fam(p, CROWD)["post_adoption_defects"].append(
             copy.deepcopy(fam(p, CROWD)["post_adoption_defects"][0])))),
    dict(name="defect_before_adoption", expect="dated before the version current at adoption was sealed",
         edits=on("ledger3 ledger4", lambda p: fam(p, CROWD)["post_adoption_defects"][0].update(recorded_utc=t(4)))),
    dict(name="defect_in_version_without_adoption", expect="a post-adoption defect is recorded only in a version",
         edits=on("ledger2", lambda p: fam(p, CROWD)["post_adoption_defects"].append(copy.deepcopy(DEFECT)))),
    dict(name="defect_on_uncovered_family", expect="post-adoption defects are recorded for covered families",
         edits=on("ledger3 ledger4", lambda p: _mv(p, CROWD, X10, "post_adoption_defects"))),
    dict(name="classification_before_defect", expect="the classification follows the defect's record",
         edits=set_cls(classified_utc=t(11))),
    dict(name="decision_before_adoption", expect="dated before the version current at adoption was sealed",
         edits=on("ledger3 ledger4", lambda p: fam(p, X01)["discretionary_decisions"][0].update(decided_utc=t(4)))),
    dict(name="decision_on_uncovered_family", expect="only a covered family can be cancelled or omitted",
         edits=on("ledger3 ledger4", lambda p: _mv(p, X01, X10, "discretionary_decisions"))),
    # ---- the adoption gate (draft 6: item 4.6 and "At adoption"), checked with --at-adoption
    dict(name="at_adoption_unresolved_family", expect='holds no "unresolved" entry', at_adoption=True,
         only=AT_ADOPTION_FILES, edits=on("ledger2", _unresolved_review)),
    # Repair M1: the gate is by family. The one ledger it refuses on this ground alone is a family that is not
    # eligible and has no approved exclusion, which the ledger rules refuse too.
    dict(name="at_adoption_exclusion_not_approved",
         expect="one the reviewer approved under item 4 before the adoption commit", at_adoption=True,
         only=AT_ADOPTION_FILES, edits=on("ledger2", _unapproved_exclusion)),
    # ---- dates of an approval and of the closure that rests on it (item 4.5, draft 6)
    dict(name="exclusion_reviewed_after_its_version", expect="a review is dated no later than the version",
         edits=on(ALL_LEDGERS_FROM_2, lambda p: fam(p, X10)["exclusions"][0]["review"].update(reviewed_utc=t(6)))),
    dict(name="closure_before_the_approval", expect="dated no earlier than the reviewer's approval",
         edits=on(ALL_LEDGERS_FROM_2, _close(X10, "a", 3))),
    dict(name="later_approval_backdated", expect="a later approval is dated when it occurs and is never backdated",
         edits=on("ledger2 ledger3", _unresolved_review)),
    # ---- repair M7: the date floor holds at every version after the adoption, not only at the first
    dict(name="late_version_defect_dated_before_adoption_version", expect=FLOOR, edits=_later_defect(4)),
    dict(name="late_version_decision_dated_before_adoption_version", expect=FLOOR, edits=_later_decision(X01, 4)),
    dict(name="late_version_demotion_dated_before_adoption_version", expect=FLOOR,
         edits=_later_demotion(CROWD, "DD-0001", 8, 4, False)),
    dict(name="late_version_log_act_dated_before_adoption_version", expect=FLOOR, only=LOG_FILES,
         edits=merge(on("log1", lambda p: p.update(created_utc=t(5))), _later_decision(X01, 4))),
    dict(name="closure_by_publication_dated_before_adoption_version", expect=FLOOR,
         edits=on("ledger4", _close(CROWD, "b", 4))),
    # ---- repair M2: the preparation ratchet, by family and event time
    dict(name="preparation_reversed_by_a_later_decision", expect=RATCHET,
         edits=merge(BEGUN, _later_decision(X01, 21, act="omission"))),
    dict(name="preparation_reversed_in_the_ledger_alone", expect=RATCHET, only=LEDGER_FILES,
         edits=merge(BEGUN, _later_decision(X01, 21, act="omission"))),
    dict(name="preparation_reversed_in_the_log_alone", expect=RATCHET, only=LOG_FILES,
         edits=merge(BEGUN, _later_decision(X01, 21, act="omission"))),
    dict(name="preparation_reversed_by_a_later_demotion", expect=RATCHET,
         edits=merge(BEGUN, _later_decision(CROWD, 21), _later_demotion(X01, "DD-0002", 12, 21, False, entry=14))),
    dict(name="preparation_reversed_by_a_later_demotion_in_the_ledger_alone", expect=RATCHET, only=LEDGER_FILES,
         edits=merge(BEGUN, _later_decision(CROWD, 21), _later_demotion(X01, "DD-0002", 12, 21, False, entry=14))),
    dict(name="preparation_reversed_by_a_later_demotion_in_the_log_alone", expect=RATCHET, only=LOG_FILES,
         edits=merge(BEGUN, _later_decision(CROWD, 21), _later_demotion(X01, "DD-0002", 12, 21, False, entry=14))),
    # A terminal failure establishes preparation: item 4.5 has the check that finds it begin preparation.
    dict(name="preparation_not_begun_after_a_terminal_failure", expect=RATCHET,
         edits=merge(TERMINAL, _later_decision(CROWD, 21))),
    dict(name="preparation_not_begun_after_a_terminal_failure_in_the_ledger_alone", expect=RATCHET,
         only=LEDGER_FILES, edits=merge(TERMINAL, _later_decision(CROWD, 21))),
    dict(name="preparation_not_begun_after_a_terminal_failure_in_the_log_alone", expect=RATCHET, only=LOG_FILES,
         edits=merge(TERMINAL, _later_decision(CROWD, 21))),
    # ---- item 13 classification
    dict(name="undetermined_with_category", expect="carries no category, phase state or latch",
         edits=set_cls(stop_class=v.UNDETERMINED)),
    dict(name="determined_without_category", expect="a determined stop names its item 13 category",
         edits=set_cls(stop_class=v.INTEGRITY, category=None)),
    dict(name="category_in_wrong_class", expect="the category belongs to another item 13 stop class",
         edits=set_cls(stop_class=v.RESUMABLE, category="verified seed collision")),
    dict(name="resumable_with_phase_state", expect="is not terminal: it carries no phase state",
         edits=set_cls(stop_class=v.RESUMABLE, category="loss of power", phase_state=v.PS_EXEC)),
    dict(name="execution_failure_not_latched", expect="a terminal execution failure is a latched halt",
         edits=set_cls(stop_class=v.EXECUTION, category="latched halt, cause outside 13.2",
                                     phase_state=v.PS_EXEC)),
    dict(name="ceiling_end_latched", expect="a ceiling or projection end is not a latched halt",
         edits=set_cls(stop_class=v.CEILING, category="projection refusal not cured in time",
                       phase_state=v.PS_EXEC, latched_halt=True)),
    # ---- the two mappings draft 4 settles in item 13.2, and the projection refusal
    dict(name="latched_integrity_failure_mapped_to_the_latch", expect=MAPPING,
         edits=set_cls(stop_class=v.INTEGRITY, category="completed label job used unauthenticated bytes",
                       phase_state=v.PS_EXEC, latched_halt=True)),
    dict(name="plan_range_audit_other_predicate_as_range_halt", expect=MAPPING,
         edits=set_cls(stop_class=v.INTEGRITY, category=PLAN_RANGE_OTHER, phase_state=v.PS_RANGE)),
    dict(name="plan_range_audit_other_predicate_as_hash_halt", expect=MAPPING,
         edits=set_cls(stop_class=v.INTEGRITY, category=PLAN_RANGE_OTHER, phase_state=v.PS_HASH)),
    dict(name="projection_refusal_as_exceeded_ceiling", expect=MAPPING,
         edits=set_cls(stop_class=v.CEILING, category="projection refusal not cured in time",
                       phase_state=v.PS_CEILING)),
    dict(name="phase_state_outside_mapping", expect="not one item 13.2's mapping allows for this category",
         edits=set_cls(stop_class=v.INTEGRITY, category="nondeterminism mismatch in the recheck",
                                     phase_state=v.PS_PUBLICATION)),
    dict(name="phase_state_outside_a20_vocabulary", expect="classification.phase_state: not one of the allowed",
         edits=set_cls(stop_class=v.INTEGRITY, category="verified seed collision",
                                     phase_state="preparation halt: collision")),
    # ---- correction log
    dict(name="log_duplicate_entry", expect="duplicate entry_id",
         edits=on("log3", lambda p: p["entries"].append(copy.deepcopy(p["entries"][-1])))),
    dict(name="log_out_of_time_order", expect="entries are appended in time order",
         edits=on("log2 log3", _edit(lambda p: ent(p, 3), recorded_utc=t(10, 1)))),
    dict(name="log_entry_after_its_version", expect="an entry is recorded no later than the version",
         edits=on("log3", lambda p: p["entries"][-1].update(recorded_utc=t(23), reviewed_utc=t(21)))),
    dict(name="log_post_adoption_entry_dated_before_adoption_version",
         expect="dated before the version current at adoption was sealed",
         edits=on("log1", lambda p: p.update(created_utc=t(14)))),
    dict(name="log_defect_without_adoption", expect="exists only in a version that names the adoption",
         edits=on("log2", lambda p: p["a21"].update(adoption=None))),
    dict(name="log_adverse_without_state", expect="carries A20's adverse evidence state",
         edits=on("log2 log3", lambda p: ent(p, 1)["results"][1].update(adverse_state=None))),
    dict(name="log_adverse_state_outside_a20", expect="adverse_state: not one of the allowed values",
         edits=on("log2 log3", lambda p: ent(p, 1)["results"][1].update(adverse_state="pending"))),
    dict(name="cancelled_family_called_exempt", expect="the cancelled family's sides follow item 14.3",
         edits=on("log2 log3", lambda p: ent(p, 8)["resulting_side_status"].update(reason=v.R_EXEMPT))),
    dict(name="cancelled_after_preparation_kept_not_assessed", expect="the cancelled family's sides follow item 14.3",
         edits=on("log2 log3", _edit(lambda p: ent(p, 8), preparation_had_begun=True))),
    dict(name="cancellation_state_outside_a20", expect="resulting_side_status.phase_state: not one of the allowed",
         edits=on("log2 log3", lambda p: ent(p, 8).update(
             preparation_had_begun=True,
             resulting_side_status={"status": v.FAILED, "reason": None, "phase_state": "cancelled"}))),
    dict(name="omission_not_dated_by_its_record", expect="an omission has no single act and is dated by its record",
         edits=_cancel(act="omission", decided_utc=t(14))),
    dict(name="demotion_basis_contradicts_access", expect="the basis of a demotion or breach record agrees",
         edits=_demote(CROWD, True, accessed=False)),
    dict(name="breach_record_basis_contradicts_access", expect="the basis of a demotion or breach record agrees",
         edits=_demote(CROWD, True, basis=v.B_OPENED)),
    dict(name="demotion_wrong_status", expect="a demoted family's sides follow item 14.3",
         edits=_demote(CROWD, True, v.expected_side_status(True, True))),
    dict(name="demotion_names_cancelled_family", expect="names another family than the cancelled or",
         edits=_demote(X01, False)),
    dict(name="demotion_without_cancellation_entry", expect="names the earlier cancellation or omission entry",
         edits=merge(_demote(CROWD, True), on("log2 log3", _edit(lambda p: ent(p, 12), cancellation_entry_id="CL-0009")))),
    dict(name="demotion_of_family_in_terminal_failure", expect="keeps its recorded failure state and is not demoted",
         edits=merge(_demote(CROWD, True), TERMINAL)),
    dict(name="classification_entry_without_defect_entry",
         expect="a failure classification names an earlier post-adoption defect entry",
         edits=on("log2 log3", _edit(lambda p: ent(p, 10), ledger_defect_id="DF-0099"))),
    dict(name="classification_entry_dated_after_record", expect="the classification is dated no later than its record",
         edits=set_cls(classified_utc=t(17))),
    dict(name="access_time_after_record", expect="recorded with its actual time, which precedes its record",
         edits=on("log2 log3", _edit(lambda p: ent(p, 9), occurred_utc=t(17)))),
    dict(name="cancellation_dated_after_record", expect="the act is dated no later than its record",
         edits=on("log2 log3", _edit(lambda p: ent(p, 8), decided_utc=t(15, 6)))),
    dict(name="review_of_unknown_entry", expect="a review names an earlier entry",
         edits=on("log2 log3", _edit(lambda p: ent(p, 5), of_entry_id="CL-0099"))),
    dict(name="review_of_a_review", expect="a review reviews an entry, not another review",
         edits=on("log2 log3", _edit(lambda p: ent(p, 7), of_entry_id="CL-0005"))),
    dict(name="review_before_entry", expect="a review follows the entry it reviews",
         edits=on("log2 log3", _edit(lambda p: ent(p, 5), reviewed_utc=t(11)))),
    dict(name="review_dated_after_record", expect="the review is dated no later than its record",
         edits=on("log2 log3", _edit(lambda p: ent(p, 5), reviewed_utc=t(13, 6)))),
    dict(name="correction_missing_field", expect="missing required key consequence",
         edits=on("log2 log3", lambda p: ent(p, 3).pop("consequence"))),
    dict(name="defect_entry_without_family", expect="entries[3].family: not one of the allowed values",
         edits=on("log2 log3", _edit(lambda p: ent(p, 4), family=None))),
    # ---- review queue
    dict(name="queue_duplicate_item", expect="duplicate item_id",
         edits=on("queue3", lambda p: p["items"].append(copy.deepcopy(p["items"][0])))),
    dict(name="exclusion_review_without_exclusion", expect="names the family and the exclusion",
         edits=on("queue2 queue3", lambda p: item(p, 1)["subject"].update(exclusion_id=None))),
    dict(name="exclusion_id_on_other_review", expect="only a proposed exclusion's review names an exclusion",
         edits=on("queue2 queue3", lambda p: item(p, 4)["subject"].update(exclusion_id="EX-0001"))),
    dict(name="review_without_log_entry", expect="this review names the correction-log entry it concerns",
         edits=on("queue2 queue3", lambda p: item(p, 3)["subject"].update(correction_log_entry_id=None))),
    dict(name="queue_duplicate_objection", expect="duplicate objection_id",
         edits=on("queue2 queue3", lambda p: item(p, 3)["unresolved_objections"].append(objection("unresolved")))),
    dict(name="objection_resolved_without_resolution", expect="resolved exactly when its resolution is recorded",
         edits=on("queue2 queue3", lambda p: item(p, 4)["unresolved_objections"][0].update(resolution=None))),
    dict(name="pending_without_next_date", expect="a pending review has its next review date",
         edits=on("queue2 queue3", _edit(lambda p: item(p, 3), next_review_date=None))),
    dict(name="next_date_before_opening", expect="the next review date is not before the item was opened",
         edits=on("queue2 queue3", _edit(lambda p: item(p, 3), next_review_date="2099-01-02"))),
    dict(name="next_date_not_a_date", expect="next_review_date is not a calendar date",
         edits=on("queue2 queue3", _edit(lambda p: item(p, 3), next_review_date="2099-13-45"))),
    dict(name="pending_with_closing_time", expect="a pending review has no closing time",
         edits=on("queue2 queue3", _edit(lambda p: item(p, 3), closed_utc=t(18)))),
    dict(name="closed_without_time", expect="a closed review has its closing time",
         edits=on("queue2 queue3", _edit(lambda p: item(p, 4), closed_utc=None))),
    dict(name="closed_with_next_date", expect="a closed review has no next review date",
         edits=on("queue2 queue3", _edit(lambda p: item(p, 4), next_review_date="2099-01-25"))),
    dict(name="closed_over_unresolved_objection", expect="not closed over an unresolved objection",
         edits=on("queue2 queue3", lambda p: item(p, 4)["unresolved_objections"][0].update(
             state="unresolved", resolution=None))),
    # ---- what a later version may not change
    dict(name="chain_element_changed_after_adoption", expect="element records are fixed at adoption",
         edits=on("ledger4", _edit(lambda p: el(p, CROWD, "freeze"), evidence_sha256=h("other")))),
    dict(name="chain_result_withdrawn", expect="a recorded pass or refusal is never withdrawn to no record",
         edits={"ledger1": lambda p: fam(p, CROWD)["elements"].__setitem__(3, element(CROWD, "freeze", "pass")),
                "ledger2": lambda p: (fam(p, CROWD)["elements"].__setitem__(3, element(CROWD, "freeze", None)),
                                      fam(p, CROWD).update(determination=None))}),
    dict(name="chain_coverage_changed_after_adoption", expect="only an unresolved question may later be resolved",
         edits=on("ledger4", lambda p: (el(p, X01, "freeze").update(result="refusal"),
                                        fam(p, X01).update(determination="unresolved",
                                                           a20_reason="no assessment commissioned",
                                                           predicate_elements=["freeze"])))),
    dict(name="chain_family_made_eligible_after_adoption",
         expect="carries the determinations of the version current at adoption forward unchanged",
         edits=on("ledger2", _edit(lambda p: fam(p, CROWD), determination=None))),
    dict(name="chain_elements_first_recorded_after_adoption", expect="never an empty initial record",
         edits=on("ledger2", lambda p: p.update(families=ledger_families(1)))),
    dict(name="chain_exclusion_dropped", expect="a proposed exclusion stays in the ledger",
         edits=on("ledger4", _edit(lambda p: fam(p, X10), exclusions=[]))),
    dict(name="chain_exclusion_altered", expect="a recorded exclusion and its review are kept unchanged",
         edits=on("ledger4", lambda p: fam(p, X10)["exclusions"][0].update(cause=S + "another cause"))),
    dict(name="chain_defect_dropped", expect="a recorded defect is never dropped",
         edits=on("ledger4", _edit(lambda p: fam(p, CROWD), post_adoption_defects=[]))),
    dict(name="chain_defect_altered", expect="a recorded defect and its determined classification are kept",
         edits=on("ledger4", lambda p: fam(p, CROWD)["post_adoption_defects"][0].update(summary=S + "other"))),
    dict(name="chain_classification_rewritten", expect="a recorded defect and its determined classification are kept",
         edits=on("ledger3", lambda p: fam(p, CROWD)["post_adoption_defects"][0].update(classification=dict(
             CLASSIFICATION, category="registered prepare repeated", classified_utc=t(12))))),
    dict(name="chain_decision_altered", expect="a recorded discretionary decision is kept unchanged",
         edits=on("ledger4", lambda p: fam(p, X01)["discretionary_decisions"][0].update(reason=S + "other"))),
    dict(name="chain_approved_review_rewritten", expect="only an unresolved question may later be resolved (item 4.3)",
         edits=on("ledger4", lambda p: fam(p, X10)["exclusions"][0]["review"].update(remedy_review=S + "other"))),
    dict(name="chain_closure_changed", expect="a recorded closure is kept unchanged",
         edits=on("ledger4", _close(X10, "a", 3))),
    # ---- closure (Definitions, draft 4)
    dict(name="closure_of_unresolved_family", expect="an unresolved eligibility question is not closure",
         edits=on(ALL_LEDGERS_FROM_2, lambda p: (_pending_exclusion(p), _close(X10, "a", 4)(p)))),
    dict(name="closure_wrong_disposition_for_excluded", expect="an excluded family closes only under disposition (a)",
         edits=on(ALL_LEDGERS_FROM_2, _close(X10, "b", 4))),
    dict(name="closure_a_for_covered_family", expect="a covered family closes only under disposition (b) or (c)",
         edits=on("ledger4", _close(CROWD, "a", 19))),
    dict(name="closure_c_without_terminal_failure", expect="disposition (c) needs a terminal failure",
         edits=on("ledger4", _close(CROWD, "c", 19))),
    dict(name="closure_b_after_terminal_failure", expect="does not close by publication",
         edits=merge(TERMINAL, on("ledger4", _close(CROWD, "b", 19)))),
    dict(name="closure_of_cancelled_family", expect="cancelled or omitted in breach of item 14.3 is not closed",
         edits=on("ledger4", _close(X01, "b", 19))),
    dict(name="closure_before_adoption_for_covered_family",
         expect="dispositions (b) and (c) are recorded only in a version that names",
         edits=on(ALL_LEDGERS_FROM_2, _close(CROWD, "b", 4))),
    dict(name="closure_dated_after_its_version", expect="a closure is dated no later than the version",
         edits=on(ALL_LEDGERS_FROM_2, _close(X10, "a", 6))),
    dict(name="campaign_close_without_three_closures", expect="recorded exactly when all three families' closures are",
         edits=on("ledger4", lambda p: p.update(campaign_close={"closed_utc": t(19)}))),
    dict(name="campaign_close_date_differs", expect="dated as the third family's closure", only=LEDGER_FILES,
         edits=merge(CAMPAIGN, on("ledger4", lambda p: p.update(campaign_close={"closed_utc": t(18)})))),
    dict(name="chain_log_entry_rewritten", expect="the correction log is append-only",
         edits=on("log3", _edit(lambda p: ent(p, 3), consequence=S + "a softer consequence"))),
    dict(name="chain_log_entry_dropped", expect="the correction log is append-only",
         edits=on("log3", lambda p: p["entries"].pop(1))),
    dict(name="chain_queue_item_dropped", expect="a queued review is never dropped", edits=on("queue3", _remove_item(4))),
    dict(name="chain_queue_subject_changed", expect="a queued review keeps its opening date and subject",
         edits=on("queue3", lambda p: item(p, 3)["subject"].update(description=S + "another matter"))),
    dict(name="chain_closed_review_changed", expect="a closed review is kept unchanged",
         edits=on("queue3", _edit(lambda p: item(p, 1), closed_utc=t(5)))),
    dict(name="chain_objection_removed", expect="an objection is kept; it is resolved on the record, never removed",
         edits=on("queue3", _edit(lambda p: item(p, 3), unresolved_objections=[]))),
    # ---- rules across the three records
    dict(name="cross_different_a21_text", expect="the records bind different A21 texts or adoptions",
         edits=on("queue1 queue2 queue3", lambda p: p["a21"].update(sha256=h("another A21 text")))),
    dict(name="cross_defect_not_in_log", expect="the defect has no matching post-adoption defect entry",
         edits=on("ledger3 ledger4", lambda p: fam(p, CROWD)["post_adoption_defects"][0].update(
             correction_log_entry_id="CL-0001"))),
    dict(name="cross_failure_not_in_ledger",
         expect="a failure recorded here does not appear in the eligibility ledger for the same family (item 4.5)",
         edits=on("ledger3 ledger4", _edit(lambda p: fam(p, CROWD), post_adoption_defects=[]))),
    dict(name="cross_failure_in_ledger_under_another_family",
         expect="a failure recorded here does not appear in the eligibility ledger for the same family (item 4.5)",
         edits=on("log2 log3", _edit(lambda p: ent(p, 4), family=X01))),
    dict(name="cross_decision_not_in_log", expect="the discretionary decision has no matching entry",
         edits=on("ledger3 ledger4", lambda p: fam(p, X01)["discretionary_decisions"][0].update(act="omission"))),
    dict(name="cross_cancellation_not_in_ledger",
         expect="a cancellation or omission recorded here does not appear in the eligibility ledger",
         edits=on("ledger3 ledger4", _edit(lambda p: fam(p, X01), discretionary_decisions=[]))),
    dict(name="cross_cancellation_of_uncovered_family", expect="only a covered family can be cancelled or omitted",
         edits=dict(on("log2 log3", _edit(lambda p: ent(p, 8), family=X10)),
                    **on("queue2 queue3", lambda p: item(p, 2)["subject"].update(family=X10)))),
    dict(name="cross_demotion_of_uncovered_family", expect="only a covered family is demoted to exploratory",
         edits=_demote(X10, False)),
    dict(name="cross_demotion_not_in_ledger", expect="a demotion or breach record here does not appear in the",
         edits=merge(_demote(CROWD, True), on("ledger4", _edit(lambda p: fam(p, CROWD), demotions=[])))),
    dict(name="cross_demotion_not_in_log", expect="the demotion or breach record has no matching entry",
         edits=merge(_demote(CROWD, True), on("ledger4", lambda p: fam(p, CROWD)["demotions"][0].update(
             preparation_had_begun=False, resulting_side_status=v.expected_side_status(False, False))))),
    dict(name="cross_cancellation_record_differs", expect="the discretionary decision has no matching entry",
         edits=on("ledger3 ledger4", lambda p: fam(p, X01)["discretionary_decisions"][0].update(
             preparation_had_begun=True, resulting_side_status=v.expected_side_status(True, True)))),
    dict(name="cross_classification_not_in_log", expect="kept in both the eligibility ledger and the correction log",
         edits=on("log2 log3", lambda p: p["entries"].pop(9))),
    dict(name="cross_classification_differs", expect="kept in both the eligibility ledger and the correction log",
         edits=on("ledger4", lambda p: cls(p).update(classified_utc=t(14)))),
    dict(name="cross_classification_not_in_ledger",
         expect="a classification recorded here does not appear in the eligibility",
         edits=on("ledger4", lambda p: fam(p, CROWD)["post_adoption_defects"][0].update(classification=None))),
    dict(name="cross_closure_over_pending_review", expect="a pending review is not closure",
         edits=merge(on("ledger4", _close(CROWD, "b", 19)),
                     on("queue2 queue3", lambda p: p["items"].append(
                         queue_item(5, "condition discharge", 18, family=CROWD))))),
    # Repair M3: the family of a queued review is resolved through the log entry it names.
    dict(name="cross_closure_over_pending_review_named_by_its_entry", expect="a pending review is not closure",
         edits=merge(CLOSED_C, _queue_add("queue2 queue3", None))),
    # Repair M4: a review open at the family's closure closes no later than that closure.
    dict(name="cross_review_open_at_closure_closed_after_it", expect="closes no later than that closure",
         edits=merge(CLOSED_C, _queue_add("queue2", CROWD), _queue_add("queue3", CROWD, closed_day=21))),
    dict(name="cross_review_named_by_its_entry_closed_after_closure", expect="closes no later than that closure",
         edits=merge(CLOSED_C, _queue_add("queue2", None), _queue_add("queue3", None, closed_day=21))),
    # Repair round 2, finding 2: a review opened at the moment of the closure is one the closure requires.
    dict(name="cross_review_opened_at_the_closure_is_pending", expect="a pending review is not closure",
         edits=merge(CLOSED_C, _later_review("queue2 queue3", CROWD, 19))),
    dict(name="cross_review_opened_at_the_closure_closed_after_it", expect="closes no later than that closure",
         edits=merge(CLOSED_C, _later_review("queue2 queue3", CROWD, 19, closed_day=20))),
    dict(name="cross_entry_neither_reviewed_nor_queued", expect="the entry is neither reviewed nor in the review queue",
         edits=on("queue2 queue3", _remove_item(3))),
    dict(name="cross_queue_names_missing_entry", expect="the review names no entry of the correction log",
         edits=on("queue2 queue3", lambda p: item(p, 3)["subject"].update(correction_log_entry_id="CL-0099"))),
    dict(name="cross_queue_names_other_family", expect="the review names another family than the entry",
         edits=on("queue2 queue3", lambda p: item(p, 2)["subject"].update(family=CROWD))),
    dict(name="cross_queue_names_missing_exclusion", expect="the review names no exclusion of that family",
         edits=on("queue2 queue3", lambda p: item(p, 1)["subject"].update(exclusion_id="EX-0099"))),
    dict(name="cross_pending_exclusion_not_queued", expect="an unreviewed proposed exclusion has a pending item",
         edits=on(ALL_LEDGERS_FROM_2, _pending_exclusion)),
    dict(name="cross_unknown_cause_not_queued", expect="an unknown or ambiguous cause is pending with the reviewer",
         edits=set_cls(stop_class=v.UNDETERMINED, category=None)),
    dict(name="cross_ledger_without_log", expect="correction log not supplied; items 4.5, 13.2 and 14.3 not",
         unchecked=True, expect_also="review queue not supplied; pending reviews not checked", only=LEDGER_FILES),
    dict(name="cross_log_without_ledger_or_queue", expect="eligibility ledger not supplied; items 4.5, 13.2 and 14.3",
         unchecked=True, expect_also="not yet reviewed, and the review queue was not supplied",
         only=tuple("correction_log.v%04d.json" % n for n in (1, 2, 3))),
    dict(name="cross_queue_alone", expect="correction log not supplied; the entry reference is not resolved",
         unchecked=True, expect_also="eligibility ledger not supplied; the exclusion reference is not resolved",
         only=tuple("review_queue.v%04d.json" % n for n in (1, 2, 3))),
]

# Edits that must still pass: valid uses of item 13's mapping and of the state transitions the chain allows.
VALID_VARIANTS = [
    dict(name="seed_collision_after_preparation",
         edits=set_cls(stop_class=v.INTEGRITY, category="verified seed collision",
                                     phase_state=v.PS_INVALID)),
    dict(name="runtime_out_of_range",
         edits=set_cls(stop_class=v.INTEGRITY, category="out-of-range flow, value or bin",
                                     phase_state=v.PS_EXEC)),
    dict(name="latched_integrity_failure_keeps_its_cause_state",
         edits=set_cls(stop_class=v.INTEGRITY, category="completed label job used unauthenticated bytes",
                       phase_state=v.PS_INVALID, latched_halt=True)),
    dict(name="plan_range_audit_other_predicate_is_invalid_evidence",
         edits=set_cls(stop_class=v.INTEGRITY, category=PLAN_RANGE_OTHER, phase_state=v.PS_INVALID)),
    dict(name="plan_range_audit_out_of_range_is_a_preparation_halt",
         edits=set_cls(stop_class=v.INTEGRITY, category="out-of-range flow, value or bin", phase_state=v.PS_RANGE)),
    dict(name="projection_refusal_is_a_halt_during_execution",
         edits=set_cls(stop_class=v.CEILING, category="projection refusal not cured in time", phase_state=v.PS_EXEC)),
    dict(name="latched_execution_failure",
         edits=set_cls(stop_class=v.EXECUTION, category="latched halt, cause outside 13.2",
                                     phase_state=v.PS_EXEC, latched_halt=True)),
    dict(name="ceiling_end",
         edits=set_cls(stop_class=v.CEILING, phase_state=v.PS_CEILING,
                                     category="dispatch stop reached with jobs or rechecks outstanding after the drain")),
    dict(name="resumable_interruption", edits=set_cls(stop_class=v.RESUMABLE, category="loss of power")),
    dict(name="cancellation_after_preparation_began",
         edits=_cancel(preparation_had_begun=True, resulting_side_status=v.expected_side_status(True, True))),
    dict(name="omission_dated_by_its_record", edits=_cancel(act="omission")),
    dict(name="cancellation_after_access_demotes_the_other_covered_family", edits=_demote(CROWD, True)),
    dict(name="demotion_recorded_beside_a_family_whose_preparation_had_not_begun", edits=_demote(CROWD, False)),
    dict(name="breach_record_when_the_reduced_scope_is_opened",
         edits=_demote(CROWD, False, basis=v.B_OPENED, accessed=False)),
    dict(name="publication_closes_a_family", edits=on("ledger4", _close(CROWD, "b", 19))),
    dict(name="terminal_failure_closes_a_family", edits=merge(TERMINAL, on("ledger4", _close(CROWD, "c", 19)))),
    dict(name="campaign_closes_when_the_third_family_closes", edits=CAMPAIGN, only=LEDGER_FILES, unchecked_ok=True),
    # Fix after update 6: the full chain of the remedied family. The adoption was not made over a forbidden
    # ledger, so no version carries a breach.
    dict(name="adopted_with_an_unapproved_proposal_on_a_remedied_family",
         edits=on(ALL_LEDGERS_FROM_2, _stale_proposal)),
    # Repair after the independent check. M1: the full chain of an excluded family with a second proposal the
    # reviewer did not approve. It was a breach case before the repair.
    dict(name="adopted_with_a_second_unapproved_proposal_on_an_excluded_family",
         edits=on(ALL_LEDGERS_FROM_2, _second_proposal)),
    # M5: an excluded family that a separate record commissioned before adoption, with preparation not begun.
    dict(name="excluded_family_separately_commissioned",
         edits=on(ALL_LEDGERS_FROM_2, _edit(lambda p: fam(p, X10), a20_reason=v.R_NOT_BEGUN))),
    # M6: an approved exclusion superseded before adoption. The family is covered from the adoption on.
    dict(name="exclusion_superseded_before_adoption", edits=on(ALL_LEDGERS_FROM_2, _superseded)),
    # M2: later records of a family whose preparation had begun keep saying so, and the order of the acts is
    # what counts: an act dated before preparation began may be recorded afterward.
    dict(name="second_decision_after_preparation_began", edits=merge(BEGUN, _later_decision(X01, 21, begun=True))),
    dict(name="earlier_act_recorded_after_preparation_began", edits=merge(BEGUN, _later_decision(X01, 14))),
    # M4: a review that closes with the family, and one opened and closed after the family closed.
    dict(name="review_closed_on_the_day_the_family_closes",
         edits=merge(CLOSED_C, _queue_add("queue2 queue3", CROWD, closed_day=19))),
    dict(name="review_opened_after_the_family_closed",
         edits=merge(CLOSED_C, _queue_add("queue2 queue3", CROWD, closed_day=21, opened_day=20))),
    dict(name="review_named_by_its_entry_closed_before_the_family",
         edits=merge(CLOSED_C, _queue_add("queue2 queue3", None, closed_day=19))),
    # Repair round 2, finding 2: a review opened after the family closed stays pending in the queue with its
    # family, named by family or through its log entry, and the closure stands.
    dict(name="pending_review_opened_after_the_family_closed",
         edits=merge(CLOSED_C, _later_review("queue3", CROWD, 21))),
    dict(name="pending_review_named_by_its_entry_opened_after_the_family_closed",
         edits=merge(CLOSED_C, _later_review("queue3", None, 21, entry="CL-0010"))),
    # Finding 1: a family closed under (a) is remedied before adoption and is covered from the adoption on;
    # and the same when all three families, and so the campaign, had closed.
    dict(name="closed_exclusion_remedied_then_adopted", build=_p_closed_remedied(adopt=True)),
    dict(name="campaign_reopened_when_a_closed_exclusion_is_remedied", build=_p_all_closed()),
    # Finding 3: an excluded family whose preparation began binds "incomplete or failed" with its phase state.
    dict(name="excluded_family_whose_preparation_began", edits=on(ALL_LEDGERS_FROM_2, _prepared)),
    dict(name="excluded_family_whose_preparation_began_after_adoption",
         edits=merge(on("ledger2 ledger3", _edit(lambda p: fam(p, X10), a20_reason=v.R_NOT_BEGUN)),
                     on("ledger4", _prepared))),
    dict(name="prepared_family_whose_phase_state_moves_on",
         edits=merge(on("ledger2 ledger3", _prepared), on("ledger4", _prepared_as(v.PS_EXEC)))),
    dict(name="prepared_family_remedied_into_coverage",
         build=_p_closed_remedied(), pre=_prepared),
    dict(name="unresolved_family_whose_preparation_began", only=AT_ADOPTION_FILES,
         edits=on("ledger2", lambda p: (_unresolved_review(p), _prepared(p)))),
    dict(name="prepared_exclusion_on_the_kernel_element_carries_no_reason",
         edits=on(ALL_LEDGERS_FROM_2, lambda p: (
             el(p, X10, RANGE).update(element(X10, RANGE, "pass")),
             el(p, X10, v.KERNEL_ELEMENT).update(result="refusal"),
             fam(p, X10)["exclusions"][0].update(failed_element=v.KERNEL_ELEMENT),
             fam(p, X10).update(predicate_elements=[v.KERNEL_ELEMENT]), _prepared(p)))),
    # Repair round 3: a prepared family excluded again binds its status again; one cancelled after coverage says
    # that preparation had begun; and a family whose status was never bound may be cancelled as unprepared.
    dict(name="prepared_family_excluded_again_keeps_its_bound_status", build=_p_status_reset(rebind=True)),
    dict(name="prepared_family_cancelled_after_coverage_says_preparation_began",
         build=_p_cancelled_after_binding(True)),
    dict(name="family_never_bound_is_cancelled_before_preparation", build=_p_cancelled_after_binding(False, bind=False)),
    dict(name="kernel_exclusion_uses_the_kernel_reason",
         edits=on(ALL_LEDGERS_FROM_2, lambda p: (
             el(p, X10, RANGE).update(element(X10, RANGE, "pass")),
             el(p, X10, v.KERNEL_ELEMENT).update(result="refusal"),
             fam(p, X10)["exclusions"][0].update(failed_element=v.KERNEL_ELEMENT),
             fam(p, X10).update(a20_reason=v.R_KERNEL[1], predicate_elements=[v.KERNEL_ELEMENT])))),
]

# Draft 6: states that item 4.3 keeps valid and that the adoption gate forbade. Each must give no error and the
# named BREACH line, and the validator's exit status is 3.
GATE_BREACH = "the adoption was made over a ledger that the adoption gate forbids"
BREACH_CASES = [
    dict(name="adopted_over_an_unresolved_family", expect=GATE_BREACH,
         expect_also="recorded as unresolved in a version that names the adoption",
         edits=on(ALL_LEDGERS_FROM_2, _unresolved_review)),
    dict(name="unresolved_review_later_approved",
         expect="an unresolved question is resolved as an exclusion after adoption under item 4.3",
         expect_also=GATE_BREACH,
         edits=merge(on("ledger2 ledger3", _unresolved_review), on("ledger4", _approve_later(18)))),
    dict(name="unreviewed_exclusion_later_approved",
         expect="an unresolved question is resolved as an exclusion after adoption under item 4.3",
         expect_also="one the reviewer approved under item 4 before the adoption commit",
         edits=merge(on("ledger2 ledger3", _pending_exclusion), on("ledger4", _approve_later(18)),
                     on("queue2", lambda p: item(p, 1).update(
                         next_review_date="2099-01-25", pending_state="pending", closed_utc=None,
                         pending_detail=S + "awaiting the reviewer")),
                     on("queue3", lambda p: item(p, 1).update(closed_utc=t(18))))),
]

# Fix after update 6: ledgers that the adoption gate accepts. The gate follows A21's wording, which is by family.
# Each case is checked with --at-adoption and must give no error, nothing unchecked and no breach.
ADOPTABLE_CASES = [
    dict(name="remedied_family_with_unapproved_proposal", at_adoption=True, only=AT_ADOPTION_FILES,
         edits=on("ledger2", _stale_proposal)),
    # Repair after the independent check (M1, M5, M6).
    dict(name="excluded_family_with_second_unapproved_proposal", at_adoption=True, only=AT_ADOPTION_FILES,
         edits=on("ledger2", _second_proposal)),
    dict(name="excluded_family_separately_commissioned", at_adoption=True, only=AT_ADOPTION_FILES,
         edits=on("ledger2", _edit(lambda p: fam(p, X10), a20_reason=v.R_NOT_BEGUN))),
    dict(name="exclusion_superseded_before_adoption", at_adoption=True, only=AT_ADOPTION_FILES,
         edits=on("ledger2", _superseded)),
    # Repair round 2, finding 3.
    dict(name="excluded_family_whose_preparation_began", at_adoption=True, only=AT_ADOPTION_FILES,
         edits=on("ledger2", _prepared)),
]


# ---------------------------------------------------------------- the independent check's probes
# Every probe of ../schemas_check/out/scratch (probes.py, finish_audit.py, date_probe.py), rebuilt here from
# the same edits. `kind` is what the repaired validator must give: "pass", "error" or "breach". `finding` is
# the check's finding that the probe demonstrated, or "control" for a probe on which the check found the
# validator right. `errors` is the exact number of ERROR lines. `both` marks a probe the check also ran
# outside fixture mode: the self-test reseals the same payloads with the fixture flag off and expects the same.
# The builder probe of nit N2 writes files and is in the self-test (FirstVersions), not here.

def _at_adoption(built):
    return {n: p for n, p in built.items() if n in AT_ADOPTION_FILES}


def _ledger(built, version):
    return built["eligibility_ledger.v%04d.json" % version]


def _p_empty():
    return {n: p for n, p in _at_adoption(build_all()).items() if n != "eligibility_ledger.v0002.json"}


def _p_missing_family():
    b = _at_adoption(build_all())
    _ledger(b, 2)["families"].pop()
    return b


def _p_partly():
    b = _at_adoption(build_all())
    fam(_ledger(b, 2), X10)["elements"][3] = element(X10, "freeze", None)
    return b


def _p_adoption(edit):
    def build():
        b = _at_adoption(build_all())
        edit(_ledger(b, 2))
        return b
    return build


def _p_later_approval(day):
    def build():
        b = build_all()
        for version in (2, 3):
            _unresolved_review(_ledger(b, version))
        _approve_later(day)(_ledger(b, 4))
        return b
    return build


def _p_cancelled_closes():
    b = build_all()
    fam(_ledger(b, 4), X01)["closure"] = closure("b", 19)
    return b


def _p_ratchet():
    b = build_all(_cancel(preparation_had_begun=True, resulting_side_status=v.expected_side_status(True, True)))
    ledger, log = append_version(b, "eligibility_ledger", 24), append_version(b, "correction_log", 24)
    d = _decision("DD-0002", 12, 23, act="omission")
    fam(ledger, X01)["discretionary_decisions"].append(d)
    log["entries"].append(log_entry(12, v.K_CANCEL, 23, family=X01, ledger_decision_id="DD-0002",
                                    **{k: copy.deepcopy(d[k]) for k in v.CANCELLATION_FIELDS}))
    log["entries"].append(review_entry(13, 12, 23))
    return b


def _p_canary(p):
    # An invented number, written as the check wrote it. It is not study data and was never read from one.
    fam(p, X10)["exclusions"][0]["cause"] = (
        "SYNTHETIC ONLY, invented canary, not study data: a pretend sealed table value is 900000007.")


def _p_cause_review(family, closed_in_v3=None):
    def build():
        b = build_all(merge(TERMINAL, on("ledger4", _close(CROWD, "c", 19))))
        b["review_queue.v0002.json"]["items"].append(_cause_review(family))
        b["review_queue.v0003.json"]["items"].append(_cause_review(family, closed_day=closed_in_v3))
        return b
    return build


def _p_remedied(keep_closure):
    def build():
        b = _at_adoption(build_all())
        if not keep_closure:
            fam(_ledger(b, 2), X10)["closure"] = None
        f = fam(append_version(b, "eligibility_ledger", 7), X10)
        f["elements"][-1] = element(X10, RANGE, "pass")
        f["elements"][-1]["checked_utc"] = t(6)
        f.update(determination="eligible", a20_reason=None, predicate_elements=[])
        return b
    return build


def _p_not_yet_closed():
    b = _at_adoption(build_all())
    fam(_ledger(b, 2), X10)["closure"] = None
    return b


def _p_late_defect():
    b = build_all()
    for version in (3, 4):
        fam(_ledger(b, version), CROWD)["post_adoption_defects"] = []
    for version in (2, 3):
        p = b["correction_log.v%04d.json" % version]
        p["entries"] = [e for e in p["entries"] if e["entry_id"] not in ("CL-0004", "CL-0005", "CL-0010")]
    ledger, log = append_version(b, "eligibility_ledger", 24), append_version(b, "correction_log", 24)
    d = dict(copy.deepcopy(DEFECT), recorded_utc=t(2), correction_log_entry_id="CL-0012")
    fam(ledger, CROWD)["post_adoption_defects"].append(d)
    log["entries"].append(log_entry(12, v.K_DEFECT, 23, family=CROWD, ledger_defect_id=d["defect_id"],
                                    summary=d["summary"], evidence_sha256=d["evidence_sha256"]))
    log["entries"].append(review_entry(13, 12, 23))
    return b


def _p_late_cancellation():
    b = build_all()
    ledger, log = append_version(b, "eligibility_ledger", 24), append_version(b, "correction_log", 24)
    d = dict(copy.deepcopy(DECISION), decision_id="DD-0002", decided_utc=t(2), correction_log_entry_id="CL-0012")
    fam(ledger, X01)["discretionary_decisions"].append(d)
    log["entries"].append(log_entry(12, v.K_CANCEL, 23, family=X01, ledger_decision_id="DD-0002",
                                    **{k: copy.deepcopy(d[k]) for k in v.CANCELLATION_FIELDS}))
    log["entries"].append(review_entry(13, 12, 23))
    return b


EMPTY = "never an empty initial record"
NOT_CLOSURE = "a pending review is not closure"
PROBE_CASES = [
    dict(name="baseline_full", kind="pass", finding="control", build=build_all),
    dict(name="baseline_adoption", kind="pass", finding="control", at_adoption=True,
         build=lambda: _at_adoption(build_all())),
    dict(name="empty_at_adoption", kind="error", finding="control", at_adoption=True, expect=EMPTY, errors=1,
         build=_p_empty),
    dict(name="missing_family_at_adoption", kind="error", finding="control", at_adoption=True,
         expect="$.payload.families: too few items", expect_also=EMPTY, errors=2, build=_p_missing_family),
    dict(name="partly_populated_at_adoption", kind="error", finding="control", at_adoption=True, expect=EMPTY,
         errors=1, build=_p_partly),
    dict(name="unresolved_at_adoption", kind="error", finding="control", at_adoption=True,
         expect='holds no "unresolved" entry',
         expect_also="one the reviewer approved under item 4 before the adoption commit", errors=2,
         build=_p_adoption(_unresolved_review)),
    dict(name="excluded_second_remedied_proposal", kind="pass", finding="M1", at_adoption=True, both=True,
         build=_p_adoption(_second_proposal)),
    dict(name="excluded_second_proposal_without_gate", kind="pass", finding="control",
         build=_p_adoption(_second_proposal)),
    dict(name="eligible_remedied_proposal", kind="pass", finding="control", at_adoption=True,
         build=_p_adoption(_stale_proposal)),
    dict(name="backdated_postadoption_approval", kind="error", finding="control",
         expect="a later approval is dated when it occurs and is never backdated", errors=1, breaches=4,
         build=_p_later_approval(4)),
    dict(name="honest_later_approval_breach", kind="breach", finding="control",
         expect="an unresolved question is resolved as an exclusion after adoption under item 4.3",
         expect_also=GATE_BREACH, breaches=4, build=_p_later_approval(18)),
    dict(name="closure_before_approval", kind="error", finding="control", at_adoption=True,
         expect="dated no earlier than the reviewer's approval", errors=1,
         build=_p_adoption(lambda p: fam(p, X10)["closure"].update(closed_utc=t(3)))),
    dict(name="closure_without_disposition", kind="error", finding="control", at_adoption=True,
         expect="closure: missing required key disposition", expect_also=EMPTY, errors=2,
         build=_p_adoption(lambda p: fam(p, X10)["closure"].pop("disposition"))),
    dict(name="cancelled_family_closes", kind="error", finding="control",
         expect="cancelled or omitted in breach of item 14.3 is not closed",
         # Since the repair of M4 a second rule refuses it too: the review of the cancellation was open when
         # the family closed, and closed two days later.
         expect_also="a review open at the family's closure closes no later than that closure", errors=2,
         build=_p_cancelled_closes),
    dict(name="local_not_assessed_after_preparation", kind="error", finding="control",
         expect="the cancelled family's sides follow item 14.3", errors=4,
         build=lambda: build_all(_cancel(preparation_had_begun=True))),
    dict(name="preparation_ratchet_reset_by_new_entry", kind="error", finding="M2", both=True, expect=RATCHET,
         errors=2, build=_p_ratchet),
    dict(name="free_text_sealed_value_canary", kind="pass", finding="control", at_adoption=True, both=True,
         build=_p_adoption(_p_canary)),
    dict(name="pending_cause_review_control", kind="error", finding="control", expect=NOT_CLOSURE, errors=1,
         build=_p_cause_review(CROWD)),
    dict(name="pending_cause_review_null_family_closes", kind="error", finding="M3", both=True,
         expect=NOT_CLOSURE, errors=1, build=_p_cause_review(None)),
    dict(name="family_closes_before_cause_review_closed", kind="error", finding="M4", both=True,
         expect="a review open at the family's closure closes no later than that closure", errors=1,
         build=_p_cause_review(CROWD, closed_in_v3=21)),
    dict(name="excluded_family_separately_commissioned", kind="pass", finding="M5", at_adoption=True, both=True,
         build=_p_adoption(lambda p: fam(p, X10).update(a20_reason=v.R_NOT_BEGUN))),
    dict(name="approved_exclusion_remedied_before_adoption", kind="error", finding="M6", at_adoption=True,
         expect="a covered family closes only under disposition (b) or (c)", errors=1,
         absent=("makes the family excluded", "rests on an element recorded as a refusal"),
         build=_p_remedied(True)),
    dict(name="late_version_backdated_defect", kind="error", finding="M7", both=True, expect=FLOOR, errors=1,
         build=_p_late_defect),
    dict(name="approved_exclusion_not_yet_closed_control", kind="pass", finding="control", at_adoption=True,
         build=_p_not_yet_closed),
    dict(name="approved_exclusion_remedied_no_closure", kind="pass", finding="M6", at_adoption=True, both=True,
         build=_p_remedied(False)),
    dict(name="late_version_backdated_cancellation", kind="error", finding="M7", both=True, expect=FLOOR,
         errors=2, build=_p_late_cancellation),
    # ---- the delta check (../schemas_check2/out/scratch/additional_probes.py), `check` 2. F1 to F3 are its
    # three findings. The pre-repair validator gave one error on each probe marked with a finding.
    dict(name="remedy_after_closed_exclusion", check=2, kind="pass", finding="F1", at_adoption=True, both=True,
         build=_p_closed_remedied()),
    dict(name="closed_campaign_control", check=2, kind="pass", finding="control", build=_p_closed_campaign(0)),
    dict(name="new_review_after_closed_campaign", check=2, kind="pass", finding="F2", both=True,
         build=_p_closed_campaign(1)),
    dict(name="new_review_after_closed_campaign_indirect", check=2, kind="pass", finding="F2", both=True,
         build=_p_closed_campaign(2)),
    dict(name="new_review_after_closed_campaign_completed", check=2, kind="pass", finding="control",
         build=_p_closed_campaign(3)),
    # Finding 3 was a representation finding: the probe as supplied binds nothing and is still refused. The
    # second case is the same history in the form the repair gives it, which the pre-repair validator refused.
    dict(name="excluded_prepared_no_false_reason", check=2, kind="error", finding="control", at_adoption=True,
         expect=PREPARED, errors=1, build=_p_adoption(_p_prepared_as_supplied)),
    dict(name="excluded_prepared_status_bound", check=2, kind="pass", finding="F3", at_adoption=True, both=True,
         build=_p_adoption(_p_prepared_bound)),
    # ---- the narrow confirmation (../schemas_check3/out/scratch/status_probes.py), `check` 3. P1 is its one
    # finding, shown by two counterexamples. The pre-repair validator passed both. The check ran every probe in
    # both modes.
    dict(name="status_reset_after_eligibility", check=3, kind="error", finding="P1", at_adoption=True, both=True,
         expect=STATUS_RESET, errors=1, build=_p_status_reset()),
    dict(name="status_preserved_after_eligibility_control", check=3, kind="pass", finding="control",
         at_adoption=True, both=True, build=_p_status_reset(rebind=True)),
    dict(name="prepared_then_eligible_control", check=3, kind="pass", finding="control", at_adoption=True,
         both=True, build=_p_prepared_remedied),
    dict(name="direct_status_reset_control", check=3, kind="error", finding="control", at_adoption=True,
         both=True, expect=STATUS_RESET, errors=1, build=_p_direct_status_reset),
    dict(name="cancellation_resets_bound_preparation", check=3, kind="error", finding="P1", both=True,
         expect=RATCHET, errors=2, build=_p_cancelled_after_binding(False)),
    dict(name="cancellation_preserves_bound_preparation_control", check=3, kind="pass", finding="control",
         both=True, build=_p_cancelled_after_binding(True)),
]


def materialise(case, fixture=True):
    """The files of one case, as {relative path: bytes}. A probe case builds its own payloads, and its
    predecessor links are set when it is sealed; `fixture` is the mode it is sealed for."""
    if case.get("build"):
        built = case["build"]()
        if case.get("pre"):      # an edit of the populated ledger version alone, after the later ones are built
            case["pre"](built["eligibility_ledger.v0002.json"])
        return seal_chain(built, fixture)
    built = build_all(case.get("edits"))
    files = {name: v.sealed_bytes(payload) for name, payload in built.items()}
    if case.get("raw"):
        files.update(case["raw"](built))
    for old, new in (case.get("rename") or {}).items():
        files[new] = files.pop(old)
    if case.get("only"):
        files = {name: data for name, data in files.items() if name in case["only"]}
    return files


def manifest(cases=None, kind=None):
    return [{"case": c["name"], "expect": c.get("expect"), "expect_also": c.get("expect_also"),
             "expect_kind": kind or ("unchecked" if c.get("unchecked") else "error"),
             "at_adoption": bool(c.get("at_adoption")),
             "files": sorted(materialise(c))} for c in (CASES if cases is None else cases)]


def manifest_bytes(cases=None, kind=None):
    return (json.dumps(manifest(cases, kind), indent=2, ensure_ascii=True) + "\n").encode("ascii")


def probe_manifest_bytes():
    rows = [{"case": c["name"], "check": c.get("check", 1), "finding": c["finding"], "expect_kind": c["kind"],
             "expect": c.get("expect"),
             "expect_also": c.get("expect_also"), "absent": list(c.get("absent", ())), "errors": c.get("errors", 0),
             "breaches": c.get("breaches", 0), "at_adoption": bool(c.get("at_adoption")),
             "also_outside_fixture_mode": bool(c.get("both")), "files": sorted(materialise(c))}
            for c in PROBE_CASES]
    return (json.dumps(rows, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def all_files():
    """Every committed fixture file: {path relative to this directory: bytes}."""
    out = {"valid/" + name: v.sealed_bytes(p) for name, p in build_all().items()}
    for case in CASES:
        for rel, data in materialise(case).items():
            out["invalid/%s/%s" % (case["name"], rel)] = data
    out["invalid/MANIFEST.json"] = manifest_bytes()
    for case in BREACH_CASES:
        for rel, data in materialise(case).items():
            out["breach/%s/%s" % (case["name"], rel)] = data
    out["breach/MANIFEST.json"] = manifest_bytes(BREACH_CASES, "breach")
    for case in ADOPTABLE_CASES:
        for rel, data in materialise(case).items():
            out["adoptable/%s/%s" % (case["name"], rel)] = data
    out["adoptable/MANIFEST.json"] = manifest_bytes(ADOPTABLE_CASES, "pass")
    for case in PROBE_CASES:
        for rel, data in materialise(case).items():
            out["probes/%s/%s" % (case["name"], rel)] = data
    out["probes/MANIFEST.json"] = probe_manifest_bytes()
    return out


# ---------------------------------------------------------------- first versions (no synthetic content)

FIRST_TEXT_KEYS = ("created_utc", "created_by_role", "created_by_session", "schema_commit", "a21_sha256",
                   "eligibility_ledger_owner", "correction_log_owner", "review_queue_owner")
# The record bodies are inputs too. The eligibility ledger's version current at adoption is populated
# (A21 item 4.6), and its element records are evidence this builder never invents.
FIRST_BODY_KEYS = {"ledger": "eligibility_ledger_families", "log": "correction_log_entries",
                   "queue": "review_queue_items"}
# The ledger's external records: empty, or for each family that is not covered and whose preparation began the
# record that binds its A20 status and phase state (item 4.4; validate_a21_records.status_label).
FIRST_EXTERNAL_KEY = "eligibility_ledger_external_records"
FIRST_INPUT_KEYS = FIRST_TEXT_KEYS + tuple(FIRST_BODY_KEYS.values()) + (FIRST_EXTERNAL_KEY,)


def first_version_template():
    """An unfilled inputs file: every named input null, the ledger's three families with no element recorded."""
    out = {k: None for k in FIRST_TEXT_KEYS}
    out.update(eligibility_ledger_families=ledger_families(1), correction_log_entries=[], review_queue_items=[])
    out[FIRST_EXTERNAL_KEY] = []
    return out


def first_version_payloads(inputs, draft=False):
    """The v0001 payloads, built from named inputs and nothing else. None is defaulted. With draft=True a null
    eligibility_ledger_families is allowed and no ledger is built: a draft candidate of the ledger cannot
    exist, because an unpopulated ledger is never the version current at adoption."""
    missing = [k for k in FIRST_TEXT_KEYS if not inputs.get(k)]
    skip_ledger = draft and "eligibility_ledger_families" in inputs and inputs["eligibility_ledger_families"] is None
    missing += [k for kind, k in FIRST_BODY_KEYS.items()
                if not isinstance(inputs.get(k), list) and not (kind == "ledger" and skip_ledger)]
    if not skip_ledger and not isinstance(inputs.get(FIRST_EXTERNAL_KEY), list):
        missing.append(FIRST_EXTERNAL_KEY)
    if missing:
        raise ValueError("first-version inputs missing: " + ", ".join(missing))
    out = {}
    for kind, (schema, stem) in NAMES.items():
        if kind == "ledger" and skip_ledger:
            continue
        payload = {
            "schema": schema,
            "fixture": False,
            "record_version": 1,
            "previous_version": None,
            "created_utc": inputs["created_utc"],
            "created_by": {"role": inputs["created_by_role"], "session": inputs["created_by_session"]},
            "record_owner": inputs[stem + "_owner"],
            "schema_binding": {"path": v.SCHEMA_REPO_PREFIX + v.RECORD_FILES[schema],
                               "commit": inputs["schema_commit"], "sha256": schema_sha(schema)},
            "a20_common": dict(A20_COMMON),
            "a20": dict(A20),
            "a21": {"path": A21_PATH, "sha256": inputs["a21_sha256"], "adoption": None},
            "external_records": [],
        }
        payload[BODY[kind][0]] = copy.deepcopy(inputs[FIRST_BODY_KEYS[kind]])
        if kind == "ledger":
            payload["external_records"] = copy.deepcopy(inputs[FIRST_EXTERNAL_KEY])
            payload["campaign_close"] = None
        out["%s.v0001.json" % stem] = payload
    return out


DRAFT_ERRORS = ("schema_binding.commit is the null commit", "the record owner is not named")


def write_first_versions(inputs_path, out_dir, draft=False):
    """Write the v0001 files (write-once), after validating them in real mode. Outside draft mode they are
    checked as the versions current at adoption.

    Every rule runs on staged copies first: the schemas, the ledger, log and queue rules, the rules across the
    three records and, outside draft mode, the at-adoption check with the gate. The files are published to
    `out_dir` only if nothing is refused, so a refused attempt leaves `out_dir` as it was and the corrected
    inputs can use the same destination. A draft is published with exactly its two open inputs as errors."""
    inputs = v.loads_strict(Path(inputs_path).read_text(encoding="utf-8"))
    payloads = first_version_payloads(inputs, draft)
    for name, payload in payloads.items():      # refuse before anything is written
        errors = v.SchemaSet().validate({"payload": payload, "sha256": v.digest(payload)},
                                        v.RECORD_FILES[payload["schema"]])
        if errors:
            raise ValueError("%s does not match its schema: %s" % (name, errors[0]))
    if not draft and v.unpopulated(payloads["eligibility_ledger.v0001.json"]):
        raise ValueError("the eligibility ledger version current at adoption is a populated version, never an "
                         "empty initial record (A21 item 4.6)")
    if not draft:
        refused = v.adoption_gate(payloads["eligibility_ledger.v0001.json"])
        if refused:
            raise ValueError("%s: %s" % refused[0])
    out_dir = Path(out_dir)
    existing = [name for name in payloads if (out_dir / name).exists()]
    if existing:      # write-once, and all or nothing: refuse before staging rather than publish a part
        raise FileExistsError("a record version is written once; already present: " + ", ".join(existing))
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    # The staging folder is a sibling of the destination, never the machine's temporary-files area. The file
    # names must be the record names, because the validator checks them.
    staging = Path(tempfile.mkdtemp(prefix=out_dir.name + ".staging-", dir=out_dir.parent))
    try:
        staged = []
        for name, payload in payloads.items():
            path = staging / name
            path.write_bytes(v.sealed_bytes(payload))
            staged.append(path)
        report = v.check_documents(staged, fixture=False, at_adoption=not draft)
        unexpected = [e for e in report.errors if not (draft and any(d in e for d in DRAFT_ERRORS))]
        if unexpected:
            raise ValueError("%d rule(s) refuse the first versions, and nothing was written; the first: %s"
                             % (len(unexpected), unexpected[0]))
        out_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for source in staged:
            path = out_dir / source.name
            with open(path, "xb") as handle:      # write-once
                handle.write(source.read_bytes())
            paths.append(path)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    lines = ["%s  seal %s  file %s" % (p.name, v.digest(payloads[p.name]),
                                        hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths]
    return lines, report, unexpected


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "template":
        print(json.dumps(first_version_template(), indent=2, ensure_ascii=True))
        return 0
    if argv and argv[0] == "first-versions":
        draft = "--draft" in argv
        inputs_path, out_dir = argv[argv.index("--inputs") + 1], argv[argv.index("--out") + 1]
        try:
            lines, report, unexpected = write_first_versions(inputs_path, out_dir, draft)
        except (ValueError, FileExistsError) as exc:
            print("REFUSED: %s" % exc, file=sys.stderr)
            return 1
        print("\n".join(lines))
        for e in report.errors:
            print(("DRAFT, STILL OPEN: " if e not in unexpected else "ERROR: ") + e)
        if unexpected:
            return 1
        for line in report.unchecked:
            print("UNCHECKED: " + line)
        print("DRAFT CANDIDATES: not adoptable until the open inputs are filled" if draft
              else "FIRST VERSIONS PASS in real mode as the versions current at adoption")
        return 0
    files = all_files()
    if "--check" in argv:
        bad = [rel for rel, data in files.items()
               if not (HERE / rel).is_file() or (HERE / rel).read_bytes() != data]
        on_disk = {p.relative_to(HERE).as_posix() for d in (VALID, INVALID, BREACH, ADOPTABLE, PROBES)
                   if d.is_dir()
                   for p in d.rglob("*") if p.is_file()}
        bad += sorted(on_disk - set(files))
        if bad:
            print("MISMATCH: " + ", ".join(bad[:20]), file=sys.stderr)
            return 1
        print("fixtures match the builder: %d files, %d invalid cases, %d breach cases, %d adoptable cases, "
              "%d probe cases" % (len(files), len(CASES), len(BREACH_CASES), len(ADOPTABLE_CASES),
                                  len(PROBE_CASES)))
        return 0
    for rel, data in files.items():
        path = HERE / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "xb") as handle:
            handle.write(data)
    print("wrote %d files, %d invalid cases, %d breach cases, %d adoptable cases, %d probe cases"
          % (len(files), len(CASES), len(BREACH_CASES), len(ADOPTABLE_CASES), len(PROBE_CASES)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# The A21 records: eligibility ledger, correction log and review queue

**Status.** Updated 2026-12-07 (UTC) by a blind executor session to A21 draft 6 (file SHA-256 `e81d68fb…2068`), which is not adopted. Its own status line says neither certifier has seen the changes of draft 5 or draft 6. The first form of this note was written against draft 2 and the second against draft 4. A fix after update 6 (2026-12-06, on the interpreter's decision) makes the adoption gate follow A21's wording by family and names the gate check as a step of the adoption procedure (sections 2, 5.1 and 7). A repair after the independent check (2026-12-06; `out/REPAIR_REPORT.md`) changes seven rules and two conventions: the gate asks one approved exclusion of an excluded family (M1), preparation history is reconciled by family and event time (M2), a queued review's family is resolved through the log entry it names (M3), a review open at a family's closure closes no later than it (M4), an excluded family may carry the reason "commissioned, with preparation not yet begun" (M5), an approved exclusion may be superseded before adoption (M6), and the date floor holds at every version after the adoption (M7). No schema changed. Nothing here is populated with a result. Line numbers are those of the draft 6 file, which has the same line numbering as draft 4 [read: `DIFF_v6_vs_draft4.md` reports 11 lines replaced, none inserted and none deleted]. Labels: [read] is read in the cited file; [measured] is the output of a command run for this update; [inferred] is reasoning from those; [choice] is a drafting choice that A21 does not settle and that the interpreter should check.

**In one paragraph.** Three records, one JSON Schema each, plus a small shared definitions file. Every status, reason, phase-state string and actor role is taken by `$ref` from the A20 ledger's committed `common.schema.json`, which the validator pins by SHA-256. The A20 ledger package is not touched. Populated records are sealed, write-once, hash-chained versions in the private `lineage_v3_cert` repository under `a20_ledger/a21/`.

## 1. The records

| Record | Required by | Schema file | Populated path (private `lineage_v3_cert`) | Owner |
|---|---|---|---|---|
| eligibility ledger | A21 Definitions, items 2 to 4, 13.2, 14.3, 18.1; A20 item 7 | `schemas/eligibility_ledger.schema.json` | `a20_ledger/a21/eligibility_ledger.vNNNN.json` | not yet named |
| correction log | A21 items 4.5, 13.2, 13.3, 14.3, 15.8, 18.1, 21; A20 item 7 | `schemas/correction_log.schema.json` | `a20_ledger/a21/correction_log.vNNNN.json` | not yet named |
| review queue | A21 items 14.2, 21; A20 item 7 | `schemas/review_queue.schema.json` | `a20_ledger/a21/review_queue.vNNNN.json` | not yet named |

`schemas/a21_common.schema.json` holds the definitions the three share. `vNNNN` is the four-digit record version, `v0001` first.

**Owners.** Lines 59, 244 and 275 require a named record owner for each record before adoption [read]. No input available to this session names them. Each payload carries `record_owner` as text. Outside fixture mode the validator refuses an owner that begins `UNNAMED` [measured]. A21 does not say whether an owner may change between versions. The schema lets it change [choice].

## 2. Envelope, versions and the adoption

- **Form.** A record file is exactly `canonical(envelope) + LF` with `envelope = {"payload": P, "sha256": digest(P)}`, the form of `LEDGER_DESIGN.md` section 3 [read]. The validator refuses a file that is not byte-identical to that form.
- **File names.** `eligibility_ledger.vNNNN.json`, `correction_log.vNNNN.json`, `review_queue.vNNNN.json`. The validator checks the stem against the record type and `NNNN` against `record_version`.
- **Chain.** Version n+1 names version n's seal and file SHA-256 in `previous_version`. Version 1 names none.
- **Write-once.** `seal` writes with exclusive create and refuses an existing file. `check` refuses two documents that claim one version. An edit to an earlier version after a later one was sealed breaks the later version's link [measured: self-test `WriteOnce`].
- **Header.** `schema`, `fixture`, `record_version`, `previous_version`, `created_utc`, `created_by` (A20's `actor`), `record_owner`, `schema_binding` (path, commit, SHA-256), `a20_common` (the pinned A20 common schema), `a20` (A20's adoption binding, the committed constant), `a21` and `external_records`. In the eligibility ledger one kind of external record has a fixed label and is read by the validator: the binding of the A20 status of a family that is not covered and whose preparation began (section 3.1, row 4.4; section 8, reading 3).
- **The A21 binding.** `a21` holds the path, the file SHA-256 of the A21 text and `adoption`, which is null or `{commit, external_adoption_record_sha256}`.

**The version current at adoption (lines 59, 244, 273, 275).** Draft 4 fixed what draft 2 left open. Draft 6 adds the adoption gate. The package follows both.

1. The version of each record that is current at adoption names no adoption: `a21.adoption` is null, because the external adoption record holds that version's hash. The validator refuses a version 1 that names the adoption.
2. The eligibility ledger's version current at adoption is populated: every family is `eligible`, `excluded` or `unresolved`, and every applicable element carries a pass or a refusal with its evidence hash, date and checker. It is never an empty initial record.
3. The first later version names the adoption commit and the external adoption record. For the ledger it carries the element records and the determinations forward unchanged. It binds the same A21 file hash as its predecessor, which binds the final text.
4. After that, element records never change, no exclusion is added, and the only change of determination is `unresolved` to `excluded` (line 56).
5. **The adoption gate (draft 6, lines 56, 59, 273, 275).** The ledger version current at adoption holds no `unresolved` determination, and each family in it is eligible, or excluded by an exclusion the reviewer approved before the adoption commit. The gate is by family, as line 275 words it. A proposed exclusion that belongs to a family whose determination is `eligible` does not block adoption, provided that every element of that family passes: this is the remedied family, whose proposal stays in the ledger because no recorded proposal is dropped. A family that is not eligible passes with at least one applicable approved exclusion, which is an approved exclusion whose failed element is recorded as a refusal. Its other proposals, unapproved or unreviewed, stay in the ledger and do not block (repair M1). A family that is not eligible and has no such exclusion blocks. `unresolved` stays in the schema, because line 59 still lists it and line 56 still keeps the later resolution of "a question that is nevertheless identified as unresolved at adoption".

6. **Supersession before adoption (repair M6; lines 33, 55, 59).** Until a version names the adoption, element records may still change, and coverage follows the current checks. If the failed element of an approved exclusion later passes, on a check dated no earlier than the approval, the exclusion is superseded. It stays in the ledger with its review, unchanged, and the earlier sealed version keeps the refusal. It no longer excludes the family, and a family whose every element now passes is `eligible`. The schema has no supersession field: the later element record, with its own date and evidence hash, is the explicit record [choice]. An approval whose element passed on a check dated before the approval is still refused. After adoption element records are fixed, so nothing is superseded and coverage is frozen. A family already closed under disposition (a) is reopened by the same remedy: the version that records the pass records no closure, and the campaign's close, if all three families had closed, is dropped in that version too. The earlier sealed versions keep the closure, and the exclusion and its approval stay in every later version. The closure may only be dropped, never changed, and only when no approved exclusion of the family still rests on a refusal. After adoption a closure under (a) is fixed (repair round 2, finding 1; section 8, reading 1).

The validator applies rules 2 and 5 in two places.

- **Before adoption, on request.** `check --at-adoption` treats the latest supplied version of each record as the one about to be named in the external adoption record. It must name no adoption. The ledger must be populated. Under the gate, any family whose determination is `unresolved` is an error, and so is any family that is not eligible and has no applicable approved exclusion. An exclusion of a family that is `eligible` with every element passing is not read by the gate [measured: self-test `test_the_gate_is_by_family_and_passes_a_remedied_family`, fixture `adoptable/remedied_family_with_unapproved_proposal/`]. A second, unapproved proposal on a family that an approved exclusion excludes is not read either [measured: self-test `test_the_gate_asks_one_applicable_approved_exclusion_of_an_excluded_family`, fixture `adoptable/excluded_family_with_second_unapproved_proposal/`]. A record that is not supplied is listed as UNCHECKED [measured: self-test `AtAdoption`]. The first-version builder applies the same gate before it writes a file.
- **After adoption, in the chain.** The predecessor of the first version that names the adoption is the version current at adoption. If it is unpopulated, that is an error, as before. If it holds what the gate forbids, the chain is not refused, because line 56 keeps the path from `unresolved` to `excluded`. It is a breach state, and the validator prints a BREACH line for each trace of it: one for each thing the gate forbade in the version current at adoption, one for each later version that still records the family as `unresolved`, and one in the version where the reviewer resolves the question [measured: self-test `GateBreach`].

**Exit status.** 0: no error and no breach. 1: an error, or an unchecked binding under `--complete`. 2: the validator refused to start. 3: no error, and at least one BREACH line. A chain that carries a breach never returns 0 and never prints PASS, however many later versions are sealed, because the earlier versions are write-once and the breach is a fact about the adoption [choice].

**Dates on the path of line 56 (line 58: "dated when they occur and are never backdated").** A review is dated no later than the version that records it. A closure under disposition (a) is dated no earlier than the approval it rests on. An approval that resolves a question after adoption is not dated before the version current at adoption was sealed. The last rule needs that version, so it is not applied when the chain supplied does not reach back to it, and the validator already lists that gap as UNCHECKED.

No record holds the time of adoption. Draft 2's `adopted_utc` is struck, because line 59 has the later version name the commit and the external record and nothing else. The rules that A21 words "after adoption" are now structural: a defect, a classification, a cancellation, an omission, a demotion or a breach record exists only in a version that names the adoption, and none is dated before the versions current at adoption were sealed [choice].

**The date floor (repair M7).** The adoption follows the sealing of all three versions current at adoption (line 275). The floor is therefore the latest sealing time among the versions current at adoption of the records supplied. It is carried through every later version of the ledger and the log, not only the first that names the adoption. It bounds a defect's record, the date of a cancellation's act in both records, a demotion or breach record, every post-adoption log entry, and a closure under disposition (b) or (c). A record whose version current at adoption is not supplied adds nothing to the floor, and that chain is already listed as UNCHECKED [measured: self-test `RepairedRules`].

## 3. What each record holds, mapped to A21

### 3.1 Eligibility ledger

| A21 (draft 6 line) | Field or rule |
|---|---|
| 4.1 (54): every published variant family stays in the ledger | `families`: exactly `crowding`, `sigma_squared_x10`, `sigma_squared_x0.1`, once each |
| 3, 4.1 (35, 54): each element, its pass or refusal, evidence hash, date, who ran the check | `families[].elements[]`: the eleven elements in item order, each with `result` (null, `pass`, `refusal`, `not applicable`), `evidence_sha256`, `checked_utc`, `checked_by` (A20's `actor`). A check is dated no later than the version that records it |
| 4.1 (54): the kernel element's evidence hash is the seal of one bundle record naming both certification reports | the same single `evidence_sha256`. The schema says what it is. The validator cannot open it |
| 3.8 (46): crowding only | `crowding kernel` is `not applicable` on the two sigma families and nowhere else |
| 2 (33): covered if and only if the entry in the version current at adoption shows every element passed | `determination` (`eligible`, `excluded`, `unresolved`, or null before the ledger is populated). `eligible` exactly when every applicable element is `pass` |
| 4.6, At adoption (59, 273, 275): the version current at adoption holds no "unresolved" entry; each family is eligible, or excluded by an exclusion the reviewer approved before the adoption commit | no new field. `check --at-adoption` refuses a `determination` of `unresolved`, and a family that is not `eligible` with every element passing unless one of its `exclusions[]` has a `review` with `outcome` `approved` and rests on an element recorded as a refusal. Other proposals of that family do not block. An approval is dated no later than the version that records it |
| 2, 4.2 (33, 55): coverage follows the element records of the version current at adoption; remedies are considered | an approved exclusion whose element later passes, on a check dated no earlier than the approval, is superseded before adoption: kept with its review, and no longer excluding the family (section 2, rule 6) |
| 4.2 (55): a proposed exclusion | `exclusions[]`: `failed_element`, `evidence_sha256`, `dated_utc`, `cause`, `earlier_discretionary_decision`, `remedies_available`, and `review` with `reviewer`, `reviewed_utc`, `justification_review`, `remedy_review`, `outcome` |
| 4.3 (56): unresolved is not approved; the gate forbids adoption while a family is unresolved; a question nevertheless unresolved at adoption may be resolved afterward, only to an approved exclusion; no new exclusion | `outcome` is `approved` or `unresolved`. Only `approved` makes the family `excluded`. A review whose outcome is `unresolved` may be replaced in a later version. Any other recorded review is kept unchanged. After adoption the one permitted change of `determination` is `unresolved` to `excluded`, and the validator reports it as a BREACH line, never as a pass |
| 4.5 (58): exclusion is decided before adoption, except under 4.3; a later approval and the resulting closure are dated when they occur and never backdated | `review.reviewed_utc` and `closure.closed_utc`, under the three date rules of section 2 |
| 4.4 (57): the A20 reason and the exact predicate, whether or not the arm ran | `predicate_elements`, and the A20 entry that applies, one and not both. For a family whose preparation had not begun it is `a20_reason` (A20's `not_assessed_reason`, by reference). For a family whose preparation began it is the A20 status "incomplete or failed" with its preserved phase state: `a20_reason` is null, and the ledger version binds the status in `external_records`, with the label `A20 status of <family>: incomplete or failed; phase state: <A20 phase state>`, the location of the A20 record that holds the status and that record's SHA-256. The binding is refused when malformed, when given twice, when given beside a reason, and for a covered family. Once bound it is evidence of preparation for the rest of the chain: no later version gives the family a not-assessed reason, whatever its eligibility was in between, and a remedy that brings the family into coverage drops the binding and not the evidence (repair round 3; section 9). The phase state may move on (repair round 2, finding 3; section 8, reading 3). Both are refused for a covered family. A kernel reason is used exactly when the kernel element is the predicate and a reason is given. "commissioned, with preparation not yet begun" is accepted for a family that a separate record commissioned before adoption (line 12; A20 line 32); the validator does not see that record (section 6, point 14) |
| 4.5 (58): a post-adoption defect is recorded in the ledger and the correction log, and handled under item 13 | `post_adoption_defects[]`: `defect_id`, `recorded_utc`, `summary`, `evidence_sha256`, `correction_log_entry_id`, `classification` |
| 13, 13.2, 18.1 (137, 149, 209): the failure category and cause are kept in the ledger and the log | `classification`: `stop_class`, `category`, `latched_halt`, `phase_state` (A20's, by reference), `evidence_sha256`, `classified_utc`. The correction log holds the same object in a `failure classification` entry |
| 14.3, 18.1 (160, 209): the cancellation or omission record is kept in the ledger and the log | `discretionary_decisions[]`: `decision_id`, `act`, `decided_utc`, `reason`, `preparation_had_begun`, `resulting_side_status`, `reading_or_assessment_result_accessed`, `correction_log_entry_id` |
| 14.3, 18.1 (160, 209): each demotion record and the breach record are kept in the ledger and the log | `demotions[]`, under the demoted family: `demotion_id`, `decision_id`, `basis`, `preparation_had_begun`, `resulting_side_status`, `recorded_utc`, `correction_log_entry_id` |
| Definitions (18, 19): each family's closure with its disposition, date and a reference to the reviewer's record. Disposition (a) is an exclusion approved before adoption or through item 4.3's resolution | `closure`: null or `{disposition: a, b or c; closed_utc; reviewer_record_sha256}`. Disposition (a) is accepted for any excluded family, which is now line 18's own wording |
| Definitions (19): the campaign's close is recorded when the third family's closure is | `campaign_close`: null or `{closed_utc}`, present exactly when all three closures are, and dated as the latest of them |
| 4.6 (59): sealed, versioned, write-once, committed schema, named owner | section 2 |

**The preparation ratchet (repair M2; lines 14, 58, 160, 210, 270).** A family's records are reconciled by event time: a cancellation or omission by the date of its act, a demotion or breach record by its record, and a terminal failure by its classification. A terminal failure establishes preparation, because line 58 has the check that finds it begin preparation. Once any of these establishes preparation, no record of the same family dated at or after it may say that preparation had not begun, which is also the record that would return its sides to "not assessed". A bound A20 status "incomplete or failed" (row 4.4) establishes preparation too, dated by the sealing of the first ledger version that binds it. The evidence is kept for each family across every supplied version of the ledger and of the log together, so a record of one chain is evidence against a record of the other, and it outlives any change of eligibility (repair round 3; section 9). An act dated before preparation began may be entered later [choice; section 7, 3e].

**Closure rules.** An excluded family closes only under (a), dated no earlier than the reviewer's approval. A covered family closes only under (b) or (c), and only in a version that names the adoption. Disposition (c) needs a defect in this ledger classified as a terminal failure. Disposition (b) is refused for a family with such a defect. An unresolved family has no closure. A family with a discretionary cancellation or omission has no closure (line 18). A recorded closure is never changed.

### 3.2 Correction log

Entries are append-only. A review, a classification and a demotion are each their own entry, so no earlier entry is ever edited.

| Source | Entry `kind` and fields |
|---|---|
| A20 item 7 (A20 line 98): every exploratory check | `exploratory check`: `request_or_trigger`, `scope`, `attempts`, `failures`, `results[]` (`outcome`; `adverse_state` from A20's adverse-evidence states; `summary_ref`; `evidence_sha256`) |
| A20 item 7: every declined or deferred follow-up with its reason | `declined or deferred follow-up`: `follow_up`, `disposition`, `reason` |
| A20 item 7: each correction record | `correction`: `proposition`, `prior_support`, `current_support`, `reason`, `consequence` |
| A21 4.5 (58) | `post-adoption defect`: `family`, `ledger_defect_id`, `summary`, `evidence_sha256` |
| A21 13.2, 18.1 (149, 209) | `failure classification`: `family`, `ledger_defect_id`, `classification` |
| A21 13.3 (150) | `restoration, repeat or retry`: `family`, `action`, `subject`, `evidence_sha256` |
| A21 14.3 (160) | `discretionary cancellation or omission`: `family`, `ledger_decision_id`, and the six fields of the ledger's record |
| A21 14.3, 18.1 (160, 209) | `demotion or breach record`: `family` (the demoted one), `ledger_demotion_id`, `ledger_decision_id`, `cancellation_entry_id`, `basis`, `preparation_had_begun`, `resulting_side_status` |
| A21 15.8 (172) | `unauthorized access`: `occurred_utc`, `party`, `material_category` |
| A21 4.5, 13.3, 14.3, 15.8: reviewed by the reviewer | `review`: `of_entry_id`, `reviewer`, `reviewed_utc`, `finding`, `evidence_sha256` |

Every entry also has `entry_id`, `recorded_utc` and `recorded_by` (A20's `actor`).

**Cancellation, omission, demotion and breach (line 160).**
- `resulting_side_status` is `{status, reason, phase_state}`, all three taken from A20's vocabulary by reference. For the cancelled or omitted family: "incomplete or failed" with "cancelled under item 7" if preparation had begun, otherwise "not assessed" with "commissioned, with preparation not yet begun". "Exempt under A16" is refused. "Item 7" in these strings is A20's item 7.
- A cancellation is dated no later than its record. An omission has no single act, so its `decided_utc` equals its entry's `recorded_utc`.
- A demotion or breach record names one cancellation or omission and one other family, once. Its `basis` is "reading or assessment result accessed" exactly when the cancellation records that access, and "reduced scope opened without completing the cancelled or omitted family" otherwise. The second basis is the breach record of line 160.
- The demoted family's sides are "incomplete or failed" with "demoted to exploratory under item 7" if its preparation had begun, otherwise "not assessed" with "commissioned, with preparation not yet begun".
- A family with a defect classified as a terminal failure is not demoted. It keeps its recorded failure state.

### 3.3 Review queue

| Source | Field |
|---|---|
| A20 item 7: a dated queue | `items[].opened_utc`, `closed_utc` |
| the responsible reviewer | `responsible_reviewer`: A20's `actor` with `role` `correction_reviewer` (A21 line 238) |
| the next review date | `next_review_date`, required while pending |
| the pending state | `pending_state` (`pending` or `closed`) and `pending_detail` |
| unresolved objections | `unresolved_objections[]`: `objection_id`, `raised_utc`, `text`, `state`, `resolution` |
| A21 14.2 (159): the wait is entered in the review queue | `subject.kind` "shared operational cause wait" |
| A21 20.3 (239): what the reviewer reviews | `subject.kind` covers proposed exclusions, terminal failure causes, unknown or ambiguous causes, condition discharge, claim consequences, corrections, and the four reviewed correction-log kinds |

### 3.4 Rules across the records

Checked on the latest supplied version of each record.

1. A ledger defect has a matching `post-adoption defect` entry in the log, and the reverse, under the same family (line 58).
2. A defect's classification in the ledger equals the latest `failure classification` entry for that defect in the log, and each such entry has its defect in the ledger (lines 149, 209).
3. A ledger discretionary decision has a log entry with the same family and the same six fields, and the reverse (lines 160, 209).
4. A ledger demotion or breach record has a log entry with the same family, decision, basis and status, and the reverse (lines 160, 209).
5. Only a covered family is cancelled, omitted or demoted (line 160).
6. Each defect, restoration, repeat, retry, cancellation, omission or unauthorized access in the log has a review entry or an item in the queue.
7. An unreviewed proposed exclusion has a pending queue item. An unknown or ambiguous failure cause has a pending queue item (line 137).
8. A closed family has no pending queue item among the reviews opened no later than its closure: a pending review is not closure (line 18), read as a review the disposition requires. A review opened after the closure, such as a claim consequence under item 20, does not touch the closure. It stays in the queue with its family, pending or closed, under the queue's own rules (repair round 2, finding 2; section 8, reading 2). The family a queued review concerns is the one its subject names or, when the subject names none, the family of the log entry it references; a review entry is followed to the entry it reviews (repair M3).
8a. Every queued review of a family that was opened no later than the family's closure has a closing time no later than that closure. The queue keeps every item with its opening and closing times, so its latest version shows this for the whole history. A review that closes later does not make the earlier closure valid (repair M4; lines 18, 137).
9. Queue references to log entries and exclusions resolve. A subject that names a family names the family of the entry it references.
10. The three records bind the same A21 text and adoption.

When a needed record is not supplied, the check is listed as UNCHECKED, and `--complete` turns that into a failure.

## 4. State strings, roles and the A20 vocabulary

- The A21 schemas contain no A20 status, reason, phase-state, annotation or headline string. Each such field is a `$ref` into `urn:lineage-v3:a20-ledger:common:1` [measured: self-test `test_a21_schemas_restate_no_a20_status_string`].
- The validator pins `common.schema.json` at SHA-256 `d67f8097…ba83` and refuses any other bytes [measured].
- **Roles (line 238).** Every actor in the three records is A20's `actor`, with A20's closed `role` list. The reviewer is `correction_reviewer` wherever a record names the reviewer: the exclusion review, the log's review entry and the queue's responsible reviewer. The validator refuses to start if that role is missing from A20's list. Draft 2's own party and reviewer forms are struck. A substitute reviewer under A20 item 7 carries the same role, and the session text says who it is.
- **Item 13.2 mapping (line 149).** The validator holds one table from category to permitted phase states. Draft 4 settles three rows:

| Category | Permitted phase state |
|---|---|
| failed plan range audit predicate other than a range value | "invalid evidence" only |
| any item 13.2 category on a latched halt | that category's own state. The latch adds none |
| projection refusal not cured in time | "halt during execution" only |
| dispatch stop reached with jobs or rechecks outstanding after the drain | "exceeded its declared ceiling" only |

An out-of-range failure in the plan range audit is recorded under "out-of-range flow, value or bin", which permits "preparation halt: out-of-range value" and "halt during execution". A seed collision, a plan-audit failure, a wrong-family calibration, a loader failure, a settings override and unauthenticated inputs each keep the two states line 149 gives them. The records hold no stage, so the validator cannot choose between the two [inferred].

## 5. First versions

`fixtures/make_fixtures.py first-versions --inputs FILE --out DIR` builds the three `v0001` records from twelve named inputs and nothing else: creation time, creator role and session, the schema commit, the A21 file SHA-256, the three owners, the three record bodies (`eligibility_ledger_families`, `correction_log_entries`, `review_queue_items`) and the ledger's `eligibility_ledger_external_records`. That last list is empty unless a family that is not covered had begun preparation; it then holds the record that binds the family's A20 status (repair round 2). It refuses a missing input, a body that does not match its schema, and an unpopulated ledger, before it writes anything. It then seals the three files in a staging folder beside the destination and runs every rule on them in real mode, with the at-adoption check and the rules across the records. Only if nothing is refused does it publish them to the destination with exclusive create, and it prints each seal and file SHA-256. A refused attempt leaves the destination untouched, so the corrected inputs can use it (nit N2 of the independent check) [measured: self-test `FirstVersions`]. It refuses to start if any of the three files already exists there. `make_fixtures.py template` prints an unfilled inputs file.

- The ledger body is an input because the version current at adoption is a populated one, and its element records are eligibility evidence that this builder must never invent.
- Under the gate the builder also refuses a ledger body with an `unresolved` family, or with a family that is not eligible and has no applicable approved exclusion, before it writes anything. It accepts a remedied family [measured: self-test `FirstVersions`].
- `fixtures/first_versions/draft6_candidate/` holds candidates of the correction log and the review queue only, built with `--draft` from `first_version_inputs.draft6.json`. They are not adoptable: the owners are unnamed, the schema commit is the null commit, and the A21 hash they bind is draft 6's, which has open choices. The validator fails each on exactly the two open inputs [measured].
- No candidate of the eligibility ledger exists. The draft 2 package shipped an empty one. Under line 59 an empty ledger sealed at adoption is not the version the amendment requires.

### 5.1 Adoption procedure

The order is line 275's. Commands run from `simulation/diagnostics/a21/`, with `python -B` and an explicit timeout. Step 6 is the adoption gate. It is a named step because nothing in a record marks a version as the one current at adoption until a later version names the adoption, so the gate refuses only if someone runs it (section 6, point 2).

1. **Fix the text.** Fill the open choices and statements of A21. Take the final file's SHA-256.
2. **Name the reviewer and the three record owners.**
3. **Commit the package** in a commit earlier than the adoption commit, record that commit's hash, and rerun the self-test from the committed tree.
4. **Populate the inputs.** `make_fixtures.py template` prints the unfilled file. Every family's `determination` is `eligible` or `excluded`. Every excluded family has at least one exclusion with a review of outcome `approved` that rests on an element recorded as a refusal.
5. **Build and seal the versions current at adoption.** `python -B fixtures/make_fixtures.py first-versions --inputs inputs.json --out DIR`. A run that prints anything but "FIRST VERSIONS PASS" is not adoptable. If a version of a record was sealed earlier, seal its next version by hand with `validate_a21_records.py seal`.
6. **Run the adoption gate.** Place the files in `lineage_v3_cert` under `a20_ledger/a21/`, then run, on the full chains of all three records as placed:

   `python -B validate_a21_records.py check --complete --at-adoption a20_ledger/a21/eligibility_ledger.v*.json a20_ledger/a21/correction_log.v*.json a20_ledger/a21/review_queue.v*.json`

   The validator does not expand file patterns itself. In a shell that passes them through unexpanded (PowerShell), name every file. The step passes only on exit status 0 with a PASS line. Status 1 (an error, or an unchecked binding), 2 (refused to start) or 3 (a breach) stops the adoption. The step is required whether or not step 5's builder ran, because the builder checks only the files it wrote. Keep the command line and its output with the adoption record.
7. **Commit the files** in `lineage_v3_cert`, unchanged since step 6. A file changed after step 6 means step 6 is run again.
8. **Make the adoption commit** of the A21 text.
9. **Write the external adoption record last.** It names the adoption commit and, for each record, the seal and file SHA-256 of the version that step 6 checked as current.
10. **Seal the next version of each record,** naming the adoption commit and the SHA-256 of the external adoption record, then run `validate_a21_records.py check --complete` on the full chains. Exit status 3 here means the adoption was made over a ledger the gate forbids, which a passed step 6 on the same files rules out.

The validator cannot tell whether step 6 was run, or on which files (section 6, points 2 and 3).

## 6. What the validator cannot check

1. That a version was never edited outside git, that prior versions were kept, or that the hashes in the external adoption record equal the files. It never opens that record.
2. Which version was current at adoption, until a later version names the adoption. Before that it checks only what `--at-adoption` is pointed at. The gate is therefore a refusal only if someone runs that flag on the right files before the adoption commit, which is step 6 of the adoption procedure (section 5.1). If nobody does, the validator can only report the breach afterward.
2a. That an approval came "before the adoption commit" (line 275). It checks that the approval is dated no later than the ledger version that records it, and that version is sealed before the commit by the order of line 275. It reads no commit time.
2b. That a question resolved after adoption was resolved "only on evidence from eligibility checks" (line 56), or that the breach was disclosed anywhere outside these records.
3. The order of line 275: that the schema commit is earlier than the adoption commit, and that the versions were sealed before it. It reads no git history and no record holds the adoption time.
4. Any evidence behind a hash: that a pass record exists, that the kernel element's hash is the bundle seal of line 54, or that a closure's reviewer record says what the disposition requires.
5. That an event was recorded "at once" (lines 58, 172), or that every event was recorded at all.
6. The reviewer's independence, model family or blindness (line 238).
7. That a restoration put back the exact authenticated bytes (line 150).
8. That a classification is true to its cause. It checks only that class, category, latch and phase state are consistent with the table.
9. Whether a family's arm ran. That is in `a20_assessment_record` (line 57).
10. That the demotion records of a cancellation are complete, that the reduced scope was in fact opened, or that a cancelled family later stopped being cancelled. Acceptance and the opening are not in these records.
11. That a family closed under (b) was published and has its label identity record.
12. That free text holds no sealed figure (line 173). `summary`, `cause`, `reason`, `finding`, `text`, `description` and `session` fields are free text.
13. Agreement with `a20_assessment_record`, including the duty of line 209 that a phase's `failure_evidence_sha256` include the seals of the ledger and log versions. The two validators do not read each other's records.
14. **For an excluded or unresolved family recorded as "commissioned, with preparation not yet begun" (repair M5), these are verified outside the validator:** that a separate authorization record actually commissioned that family's label execution before A21's adoption (line 12); that the commissioning is recorded at its actual date and is not backdated; that A20 item 2 has governed the family from that event; that no preparation step had begun, in the sense of line 14; and that the family's `a20_assessment_record` history gives the same reason. The ledger holds none of these records.
15. That the later pass which supersedes an approved exclusion (section 2, rule 6) is true, that the remedy changed no target, and that the supersession happened before the adoption commit. The validator checks the date order of the check and the approval and the freeze once a version names the adoption.
16. When preparation actually began. The ratchet reconciles only what the cancellation, omission, demotion, breach and classification records of a family say, and what a bound A20 status says. A bound status carries no date of its own, so it counts from the sealing of the first supplied version that binds it, which is no earlier than the preparation. A version that was not supplied gives no evidence. A preparation step that none of them records is invisible to it, and the status history proper is in `a20_assessment_record`.
17. That every review a closure needed was in the queue at all. Rule 8a of section 3.4 reads the reviews that were queued.
18. **That a closure's date is true (repair round 2).** A closure is dated no later than the version that records it, no earlier than the approval for (a), and no earlier than the floor for (b) and (c). Nothing else bounds it from below. A review counts as one the closure requires when it was opened no later than the closure, so a closure dated earlier than it happened would put a pending review on the later side. The closure's `reviewer_record_sha256` binds the reviewer's record, and the date is verified against that record outside the validator.
19. **That a review opened after a closure is in truth a later matter (repair round 2).** The split is by opening time alone. A cause review or a condition review first queued after the family closed is accepted by the validator, although line 18 has the closure wait for it. That the review the disposition requires was done before the closure is in the reviewer's record behind the closure's hash.
20. **For a family that binds the A20 status "incomplete or failed" (repair round 2), these are verified outside the validator:** that the bound hash is the family's `a20_assessment_record` version; that this record holds that status and that phase state; that preparation began in the sense of line 14, at its actual date; and, for a family that keeps a not-assessed reason, that no preparation had begun. The ledger holds no preparation event for a family that is not covered, so the binding is the only thing in it that shows the preparation.

## 7. Drafting choices the interpreter should check

1. **Element result `null` and determination `null`** exist so that a ledger version can be sealed before it is populated. Neither may appear in the version current at adoption.
2. **A populated ledger needs a pass or a refusal for every applicable element,** for an unresolved family too. Line 59 says "element records under 4.1" and line 54 says "its pass or refusal". A check that could not be run has no form.
3. **Disposition (a) for a family resolved after adoption** is no longer a choice. Draft 6 line 18 admits it in words.
3a. **A breach is exit status 3, not an error and not a pass.** The brief asks that the breach be flagged and not silently accepted, and line 56 keeps the path valid. A caller that tests for exit status 0 will stop on a breach. A caller that must go on reads the BREACH lines and accepts status 3 knowingly.
3b. **The gate is by family (decided by the interpreter, 2026-12-06).** Line 275 words it so: each family is eligible, or excluded by an exclusion the reviewer approved. An unapproved or unreviewed proposal on a family that is `eligible` with every element passing does not block adoption. Before this fix the gate refused every unapproved exclusion, and a remedied family could never be adopted, because the outcome list is `approved` or `unresolved` and no recorded proposal is dropped.
3b-1. **An excluded family with an approved exclusion and a second, unapproved proposal passes the gate (repair M1, on the independent check's reading of line 275).** The quantified unit of line 275 is the family. The proposals stay in the ledger with their review duties. The gate's second ground now fires only for a family that is not eligible and has no applicable approved exclusion. The ledger rules refuse such a family as well, so no ledger that passes every other rule is refused on that ground alone. It is kept as a second barrier, and the fixture `invalid/at_adoption_exclusion_not_approved/` pins it.
3d. **A family closed under disposition (a) is reopened by a remedy before adoption (interpreter's ruling, repair round 2; it replaces the earlier choice).** See section 2, rule 6, and section 8, reading 1.
3e. **The ratchet reads event time [choice].** A cancellation whose act is dated before the family's preparation began may be entered after a record that establishes preparation. It does not reverse the history, because by event time the family's last state is still the later one. An omission is dated by its record and cannot be entered this way.
3f. **A terminal failure establishes preparation [choice, from line 58].** A later record of that family saying preparation had not begun is refused. A resumable stop or a restoration establishes nothing.
3g. **A review opened after a family closed does not touch the closure (interpreter's ruling, repair round 2; it replaces the earlier choice).** See section 3.4, rules 8 and 8a, and section 8, reading 2. The cost the earlier choice guarded against is real and is now a verification outside the validator (section 6, points 18 and 19).
3c. **A later approval is checked against the sealing time of the version current at adoption,** because no record holds the adoption time.
4. **A classification, a demotion and a review are entries of their own** in the log. A21 says they are kept there and does not say how.
5. **Item 13 categories as a closed list of 27.** The strings paraphrase items 13.1 to 13.5. A stop that fits none is recorded `undetermined` and must be pending with the reviewer.
6. **Queue closure over an unresolved objection is refused. This is a convention of this package, not a rule of A20 or A21 (nit N1 of the independent check).** A20 item 7 says an unresolved material concern cannot be bypassed at release. The records hold no materiality, so the package refuses closure over any unresolved objection, at queue closure and not only at release. An immaterial objection is resolved on the record, with its resolution text, before the review closes. The validator's message names the rule as a convention.
7. **`pending_state` is `pending` or `closed`** with free-text detail. A20 says "the pending state" and fixes no vocabulary. Draft 4 leaves this (disposition point 10).
8. **Where the A20 common schema is found.** The sibling `../a20/ledger/schemas/common.schema.json` by default, or `--a20-common`, or the environment variable `A21_A20_COMMON_SCHEMA`.

## 8. Readings of A21 draft 6 that the validator encodes (interpreter's rulings, repair round 2)

The delta check found three places where the validator refused a record that A21 requires or allows. The interpreter ruled that each is a validator fix under A21 draft 6 as written. A21 is not reopened. Each ruling is recorded here as an interpretation: the text does not state it in these words, and the validator now behaves as if it did. No schema changed.

1. **Line 18, disposition (a): "approved before adoption" is a closing disposition only while the exclusion stands at adoption.** Before adoption, an element that later passes on a check dated no earlier than the approval brings the family into coverage under lines 33 and 35. The earlier sealed versions, the approval and the closure stay in history. The current version drops the closure. After adoption a closure under (a) stays fixed.
   - *Encoded as:* `closure_superseded()` in the version chain. A later version may record no closure where its predecessor recorded one only if it does not name the adoption, the predecessor had an approved exclusion resting on a refusal, and the later version has none. The ledger rules already require each approved exclusion that no longer rests on a refusal to be superseded by a pass dated no earlier than its approval.
   - *Choices made in encoding it [choice]:* the closure is dropped and never rewritten; with two approved exclusions the closure stays until both are remedied; and the campaign's close is dropped in the same version when all three families had closed before adoption, because the close is recorded exactly when all three closures are. The ruling does not mention the campaign's close.
2. **Line 18, "a pending review is not closure", means a review the disposition requires.** A review the closure requires (line 18 (b) and (c), and the cause review of line 137) is complete no later than the family's closure. A review opened after the closure, such as a claim-consequence review under lines 238 to 244, does not affect the closure's validity. It stays in the queue with its family, and the closure history is preserved.
   - *Encoded as:* rules 8 and 8a of section 3.4, split at the closure's time. A queued review of the family opened at or before the closure must have closed at or before it. One opened after it is not read against the closure at all.
   - *Choice made in encoding it [choice]:* "a review the closure requires" is every review of the family opened no later than its closure, of any kind. This keeps repair M4 as the interpreter's first repair brief worded it. It is stricter than the reading for a review of another kind that happened to be open at the closure, and it is looser for a required review that was first queued after the closure (section 6, points 18 and 19).
3. **Line 57, "the applicable A20 reason", means the A20 status entry that applies.** For a family that is not covered and whose preparation had not begun, that is "not assessed" with its reason, required as before. For one whose recorded history shows preparation began, it is "incomplete or failed" with its preserved phase state, which carries a phase state and no reason: `a20_reason` is null, and the status and phase state are bound instead.
   - *Encoded as:* the status binding of section 3.1, row 4.4, with `status_bindings()` and `status_label()`.
   - *Choices made in encoding it [choice]:* the binding lives in `external_records` under a fixed label, because the ledger's schema has a reason field and no status field and the brief for this repair says to change no schema where a fix can be made otherwise. The ledger records no preparation event for a family that is not covered, so "recorded history shows preparation began" is the bound A20 record itself, which the validator does not open. The same form serves an unresolved family, because line 57 covers both and an invented reason would be as false there. Any of A20's twelve phase states is accepted.

## 9. Preparation evidence across the whole chain (repair round 3)

The narrow confirmation found that a bound prepared status was checked only against the adjacent ledger version. A remedy dropped the binding, and a later re-exclusion or cancellation could then say "not assessed". A20 lines 31 to 34 and A21 lines 12, 14, 18 and 270 forbid that reversal. No schema changed.

**The rule.** `check_preparation()` runs once over every supplied version of the eligibility ledger and of the correction log together. It replaces the two per-record ratchets and the adjacent-version status rule.

1. **Evidence.** For each family it keeps every record that says preparation began: a cancellation or omission with `preparation_had_begun` true (dated by its act), a demotion or breach record with it true (dated by its record), a terminal classification under item 13 (dated by its classification), and a bound A20 status "incomplete or failed" (dated by the sealing of the first version that binds it). Evidence is never dropped: a later version that omits the binding, or a change of eligibility, leaves it standing.
2. **Dated records.** A cancellation, omission, demotion or breach record that says preparation had not begun is refused when it is dated at or after the earliest evidence of its family, in either record. One dated before it keeps its own truth.
3. **Reasons.** A not-assessed reason is a statement of the ledger version that carries it. It is refused in every version after the first that binds the family's status, by version order, and in every version sealed at or after the earliest dated evidence. A reason in a version before the binding stands, and so does a reason in the version before one sealed at the same time.

**Choices made in encoding it [choice].**
- A bound status has no date in the ledger, so the sealing time of the first binding version stands for it. This is the latest time the preparation can have begun, so the rule can miss a false record dated between the real start and that sealing. It never refuses a true one.
- Two dated records of one moment that disagree: the one that says preparation had not begun is refused, as repair M2 had it.
- The rule reads the versions it is given. Without the version that bound the status nothing shows the preparation; the gap is then listed as UNCHECKED and fails `--complete`.
- A covered family still carries no binding in the ledger (section 3.1, row 4.4). Its prepared status lives in `a20_assessment_record`, and the ledger's earlier sealed versions keep the evidence.

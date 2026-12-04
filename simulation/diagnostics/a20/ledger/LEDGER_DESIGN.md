# The A20 ledger: records, paths, schemas and validator (A20 item 8, with the coherence decisions)

**Status.** Drafted 2026-12-04 (UTC) for the interpreter's checks and the operator's commit go. A separate external record names the commit, the go and the chronology; this file never carries its own commit hash. Nothing here is populated with any result. Labels: [read] is read in the cited file and line; [measured] is the output of a command run for this draft; [inferred] is reasoning from those; [guessed] has no source that settles it.

**In one paragraph.** Seven records, one JSON Schema each, plus a shared definitions file. The schemas, this design, the adopted treatment rules, the class mapping procedure, a standard-library validator, its self-test and synthetic fixtures are committed together to the public repository under `simulation/diagnostics/a20/ledger/`, beside A20 and A20.1. The populated records are written later, as sealed, write-once, hash-chained versions, in the private `lineage_v3_cert` repository under `a20_ledger/`, so that no result-bearing ledger becomes public before the release check of A20 item 9 and no ledger edit ever touches a checkout that runs strict registration or the frozen readers.

## 1. The records

| Record | Required by | Schema file | Populated path (private `lineage_v3_cert`) | Produced by | Verified by |
|---|---|---|---|---|---|
| `a20_assessment_record` | A20 item 2 (lines 25 to 50) | `a20_assessment_record.schema.json` | `a20_ledger/assessment/a20_assessment_record.vNNNN.json` | executor | interpreter (A20 line 50) |
| item 4 share record | A20 item 4 (lines 68 to 76) | `a20_share_record.schema.json` | `a20_ledger/shares/a20_share_record.vNNNN.json` | executor | interpreter |
| claims ledger (variant) | A20 item 8 (lines 106 to 110); F-13; A20.1 | `a20_claims_ledger.schema.json` | `a20_ledger/claims/a20_claims_ledger.vNNNN.json` | executor | interpreter, then the release reviewer |
| comparison-class ledger | F-11; F-13; A20.1 | `class_claims_ledger.schema.json` | `a20_ledger/class/class_claims_ledger.vNNNN.json` | executor | release reviewer under F-11 |
| class per-side status record | F-05; F-04 | `class_side_status_record.schema.json` | `a20_ledger/class_sides/class_side_status_record.vNNNN.json` | executor | release reviewer |
| field verification record | F-12 | `field_verification_record.schema.json` | `a20_ledger/field_verification/field_verification_record.vNNNN.json` | an independent field verifier | interpreter |
| status approval list | F-13; question 4 | `status_approval_list.schema.json` | `a20_ledger/approvals/status_approval_list.<release_id>.vNNNN.json` | operator, one recorded act | release check precedes it |

`vNNNN` is the four-digit record version, `v0001` first. `common.schema.json` holds the shared definitions. Each record's payload names its schema (`a20-assessment-record-1` and so on), so a later schema version is a new file and a new name, and the old one stays.

The item 2 record and the class per-side record share one entry form, `side_assessment`, so a variant side and a class side are assessed by the same rules: availability first, then exactly one status in A20's order, keyed to an accepted record or its explicit absence. Families are described once, in a shared family record, and sides point to an exact lookup-set identity, as F-05 asks ("bind them through a shared family record and exact quantity-to-lookup-set map") [read: TREATMENT_RULES.md, F-05].

**Coverage is fixed in advance.** The stage 2 A6 component has 54 quantity keys [read: ADDENDUM_8.md A8.5], and every one is a variant quantity under A20's definitions, since the A6 component reads only the crowding and two σ0² arms [inferred from A20 lines 10 to 11 and D:181]. The validator forms the 54 keys exactly as frozen reader B does (`reading_stage2_b/registry.py`, `quantity_keys`) [read] and requires an item 2 entry and an item 4 share for each contributing side: 89 sides, since a survival quantity has only its arm side [inferred from D:494 to 497 and A20 line 12].

## 2. Paths, and why

**Committed now, public repository `AI-Succession-Problem`:**

```
simulation/diagnostics/a20/ledger/LEDGER_DESIGN.md
simulation/diagnostics/a20/ledger/TREATMENT_RULES.md
simulation/diagnostics/a20/ledger/CLASS_MAPPING_PROCEDURE.md
simulation/diagnostics/a20/ledger/validate_ledger.py
simulation/diagnostics/a20/ledger/ledger_selftest.py
simulation/diagnostics/a20/ledger/schemas/*.schema.json          (8 files)
simulation/diagnostics/a20/ledger/fixtures/README.md
simulation/diagnostics/a20/ledger/fixtures/make_fixtures.py
simulation/diagnostics/a20/ledger/fixtures/valid/*.json          (8 synthetic files)
```

- **Beside A20 and A20.1,** which are bound by their adoption commits and file SHA-256 and checked at the release gate (A20 line 3; A20.1 line 3) [read]. The ledger binds both as constants in every record.
- **Outside the code identity.** `source_manifest()` hashes `v3/*.py`, the top-level non-test `simulation/*.py` and four JSON records, by non-recursive globs (`simulation/v3/artifacts.py:234-250`) [read]. A file under `simulation/diagnostics/a20/ledger/` is in none of them [inferred]. It is outside both reader packages, whose identities hash their own package files (A20 line 3) [read].
- **Not collected by the repository's tests.** The self-test is named `ledger_selftest.py`, which pytest's default patterns (`test_*.py`, `*_test.py`) do not match, and no pytest configuration was found at the repository root or in `simulation/` [measured]. No repository test found by a search of `simulation/test_*.py` walks the diagnostics tree [measured; that search covered top-level test files only]. The validator calls neither `scoped` nor `write_scoped`, which the call-site inventory test counts [read: `test_v3_stage2_phase2.py:295-345`].
- **Line endings.** `.gitattributes` stores `*.md` and `*.json` with LF [read], so the committed bytes of those files equal the working bytes on any platform. The three `.py` files fall under `core.autocrlf=true` [measured], so their SHA-256 values in the commit plan are those of the LF bytes that git stores.

**Populated later, private repository `lineage_v3_cert`, under `a20_ledger/`** (paths in the table above). Reasons:
- A populated ledger holds exact claim text, frozen values and statuses. Committed to the public repository before the item 9 check, it would itself be a release containing variant results (A20 line 112) [inferred].
- Strict registration refuses any tracked, uncommitted change under `simulation/` (`git diff HEAD -- simulation`, `simulation/v3/artifacts.py:460-466`) [read]. Records that are written and revised over weeks do not belong in a tree that a registered run or a frozen reader verifies [inferred].
- The claims register already lives in `lineage_v3_cert`, whose git history is its audit trail (D14, `decisions/claims_register_design.md`) [read: inputs 04 line 14]. The ledger's register-version bindings point into the same repository.
- At a release, the release check records the exact ledger versions by hash; publishing those files then changes no hash [inferred].

## 3. Versioning and sealing

- **Form.** A record file is exactly `canonical(envelope) + LF`, where `envelope = {"payload": P, "sha256": digest(P)}` and `canonical` is `v3.artifacts.canonical`: sorted keys, `","` and `":"` separators, ASCII, no NaN or infinity (`simulation/v3/artifacts.py:98-102`) [read]. This is the repository's sealed form. The validator refuses a file that is not byte-identical to that form, so one payload has one file and one file hash.
- **Write-once.** `validate_ledger.py seal PAYLOAD OUT` writes with exclusive create and refuses an existing file. A change is a new version, never an edit.
- **Chain.** Version n+1 names version n's seal and file SHA-256 in `previous_version`; version 1 names none. The validator checks the chain across the versions it is given, keeps assessment status histories append-only, and refuses a later ledger version that drops or alters a logged check, so failed and adverse checks stay (A20 line 106) [read].
- **Commits.** Each version is committed in `lineage_v3_cert`, never amended, and never rewritten; the commit is the dated, external evidence of when each version existed [inferred].
- **Schema identity.** Each payload binds the committed schema file by path, commit and SHA-256, and the validator compares that hash with the schema file it holds, outside fixture mode. Both ledgers bind `TREATMENT_RULES.md` and `CLASS_MAPPING_PROCEDURE.md` the same way, and outside fixture mode the validator compares those hashes with the committed files beside it.
- **Hash basis for the register.** The ledger records the register's schema and validator as git blob identifiers and the SHA-256 of the committed blob bytes (`hash_basis: "committed blob bytes"`). The working-tree bytes differ on this workstation: `claims/schema.md` hashes to `e4dee2cc…d171` in the working tree and to `8d85221e…40c2` as committed, the value the register extract recorded [measured]. A binding taken from the working tree would fail to match the extract.
- **What the validator cannot establish:** that a version was never edited after sealing outside git, that prior versions were kept, that a proof is sound, that a frozen value was copied from the right file, or anything in the claims register, which it never opens.

## 4. How each A20 item maps to fields

| A20 | Fields |
|---|---|
| Line 3, line 135: authority by adoption commit and file SHA-256 | `a20` and `a20_1` in every payload, pinned as schema constants: A20 `f69e02ca…` / `c77f509e…`, A20.1 `161b88c9…` / `41c9a654…` [read: A20.1 line 3; COHERENCE_DECISIONS lines 606 to 607] [measured: committed blobs hash to those values]. `external_records` binds the external adoption records by SHA-256. |
| Item 1: what frozen fields mean | `frozen_field_uses[]`: field, reader, side, `use`, verification id, time. The `use` vocabulary contains only uses item 1 permits. The validator maps each stage 2 field form to its permitted uses: `disclosure.<quantity>` speaks for the nominal side only on a variant quantity; `family.<name>.labels` is the frozen input policy; `family_error.<name>.statement` is a plain-tier statement; incidence and admission fields keep A13 and A16 availability and admission meanings. These rules follow the field form whatever the reader label, and a variant claim's field use names reader `stage2-A` or `stage2-B` exactly. No use called "variant-side assessment", "general unconditionality" or "FV certification" exists to choose. |
| Item 2: every side has a status | `a20_assessment_record`: one `side_assessment` per quantity and side; `availability` first; `status` in A20's order with `reason`, `phase`, `accepted_record` (acceptance conditions are constants), `annotations` (at most one, only on a clean assessed side), `unresolved_cells_present`, `violations`, `adverse_evidence`, `completeness_checks`, `status_history`; `bindings` (table, calibration, kernel, lookup set); shared `families` and `lookup_sets`; `comparisons` with the combined headline, which the validator recomputes and which is null for a comparison whose arm did not run. A side's `phase` is one of its family record's `phases`. |
| Item 3: claims | `proposed_status` (never `proven` on a variant claim; never a proof status on empirical evidence), `evidence_types`, `certification_support`, `conditions` (substantive premises and A5 violations, kept apart from limitations), `limitations` A20-L1 to A20-L6 for lines 57 to 62, `required_statements` for line 66's verdict wording and DN 237's crowding sentence. |
| Item 4: route shares | `a20_share_record`: `definitions` pinned to A20 lines 70 and 72; `opening_go_utc`, equal to the ledger's, and `computed_utc` (computed at or after the go); `procedure` (changes no frozen file); `inputs`; `family_shares`; `row_shares`, one per side, never pooled, "unavailable" or "not applicable" never a number. |
| Item 5, as amended by A20.1 | `plain_words` and each placement's `plain_words` flag. A20-L1 (line 57) is never recorded inapplicable beside a reported variant result. |
| Item 6: errata | The validator refuses the corrected wording ("each hold at 0.95"; "family-wise error is at most 0.05") anywhere in a claim's text, scope, limitations, statements, plain words or conditions. |
| Item 7: no selective promotion | `exploratory` (label, what it qualifies or replaces, the operator's approval); `checks_log` keeps failed and adverse checks. The correction log and review queue are item 7 records and are not drafted here. |
| Item 8: the ledger | `a20_claims_ledger.bindings`: both frozen readings' seal hashes and reader identities, an optional committed seal record, the item 2 and item 4 records and the field verification record by version and hash, the register versions; `quantities[]` with both readers' frozen values and their digests, which must agree, the exact verdict, the assessment entries and, for each reported result, its own limitations, verdict statements, plain words and placements ("every place where the claim or result will appear"); `claims[]` with exact text, scope, `rests_on` (direct and indirect), proposed status and its `status_proposal` (register version, time, rendered text verified), limitations and placements. |
| Item 9: the release gate | Not a record here. The approval list binds the release check's hash and must postdate it. A release check record schema is still to be drafted (section 7). |
| Lines 124 to 125: interim rule and chronology | `chronology`: review completion time, opening go time, and a required disclosure if the go came first; no class claim proposed into `proven` before completion. |

## 5. How each coherence decision maps to fields

| Decision | Fields and checks |
|---|---|
| Q0, scope | `class` in the class ledger (C1 to C7b, EXP-A10); mapping steps M2 and M3. |
| F-01 | Limitations F01-B2 to F01-B6 for controller results; F01-B2, F01-B4 and F01-B3-INTERVAL for C5; placement through A20.1. |
| F-02 | `evidence_types`; no proof status on empirical evidence; an existing proof status on empirical evidence is proposed for `empirical_measured` or withdrawal. The validator also reads `rests_on`: a proof status is refused, in the ledger and at approval, when `via` includes `evidence`, `claims` is empty and the claim rests on a quantity or result. `via` is recorded per claim, not per item, so a claim that rests on another claim as well as on a quantity or result cannot be attributed mechanically. That mixed case is left to the interpreter. |
| F-03 | `f03_conditions` (1) to (5); proof statuses only for C5, C6a and C6b on a derivation independent of outputs; condition (6) is the approval list's act; a premise carried as a condition makes the status `proven_conditional`. The validator refuses `proven` whenever any `conditions` entry exists, in the ledger and at approval, and reads the carried count from `conditions`; `c4_carried_as_conditions` must equal it. |
| F-04 | For C7a: statements RW-R4-NO-LABELS, RW-R4-EMPTY-DISCLOSURE, RW-R4-MAPPING, RW-R4-HISTORICAL-SCOPE and, for crowding, RW-CROWDING; per-side entries cite the historical A6 no-label policy, never the A16 exemption. |
| F-05 | `class_side_status_record`; `per_side_entry_ids` required for C1, C2, C3, C4a, C4b, C7b, and C7a by F-04's lifecycle sentence. A null `class_side_status_record` binding is refused, and listed as UNCHECKED, when any result or claim cites per-side entries. |
| F-06 | `exploratory`; `checks_log`. |
| F-07 | The errata check; limitation id F07-ERRATUM-18 is available for the 18-comparison reading. |
| F-08 | `plain_words`; placement rules; statement rule RW-PROVENANCE-LABEL is available for family-provenance labels. |
| F-09 | `quantities[].verdict` must equal the frozen value. Sensitivity naming for paired comparisons and predictions is left to review. |
| F-10 | No class shares. The share record covers variant quantities only. |
| F-11 | `class_claims_ledger` with `results[]` (each reported class result's limitations, statements, plain words, per-side entries and placements) and `claims[]`; `TREATMENT_RULES.md`; `CLASS_MAPPING_PROCEDURE.md` bound by hash in `mapping.procedure_sha256`; `governing_rules` with reasoned inapplicability; a verified mapping before any status proposal. |
| F-12 | `field_verification_record`; every field use names a verified entry dated before the use, for the same reader, field form and side, with the use among its permitted uses. A null `field_verification_record` binding is refused, and listed as UNCHECKED, when any claim uses a frozen field. |
| F-13 | The `limitation` form; `render-limitations` and `mirror-check` produce and check the register's `Limitations:` block exactly; limitations never filed as conditions, compared without case, punctuation or spacing differences or by an `[A20-L` or `[F01-` tag; register versions and status proposals; the status approval list; the validator guard required before a class claim is approved into a proof status. |
| F-14 | No F-01 limitations or controller plain words imposed on C6a and C6b proofs. |
| Questions 1 to 4 | Q1: a variant claim may be proposed `proven_conditional` only on a derivation independent of outputs, with substantive conditions and certification support. Q2: an A5 violation condition never supplies `proven_conditional`. Q3: the proof verifier's and drafter's model families must differ and the verifier is blind; the mapping verifier is recorded. Q4: the approval list. |
| A20.1 | `placements[]` on every claim and every reported result: front limitations section with the full applicable list; a local qualification whose reference resolves to that section; a full local list in every abstract, summary, table, figure with caption, README, site summary, derivative summary, separately released excerpt and standalone unit; never appendix-only. |

## 6. What must be committed before the opening go, and what can wait

**Before the go that opens the stage 2 reading:**
- the paths and schemas of the item 2 record, the item 4 share record and the item 8 claims ledger (A20 line 106) [read];
- the comparison-class ledger schema, the adopted treatment rules and the mapping procedure (F-11) [read];
- the field verification rule's process, here the field verification record schema (F-12: "Fix this rule and its verification process before stage-2 opening") [read];
- the shared family record and quantity-to-lookup-set map of F-05, and the limitations representation of F-13, whose last reversible point the record gives as the ledger schema commit (COHERENCE_DECISIONS lines 574 and 582) [read].

**Before first use or release, not before the go:**
- every populated record; the shares, which are computed only at or after the go (A20 line 74);
- each field verification entry, before the dependent use or release (F-12);
- class ledger entries derived from results, after authorized access and before use or release (F-11), with their per-side entries before the release or entry that cites them (F-05);
- placements, the release check and the approval list, at each release (A20.1; F-11; F-13);
- the register validator guard, before the first approval of a class claim into a proof status; F-13 puts it off the path to the go [read].

The approval list schema is in this commit for completeness. Nothing requires it before the go [inferred].

## 7. Drafting choices the interpreter should check

1. **Review completion time.** Both ledgers and the validator treat 2026-12-03T23:11:57Z as completion, pinned as a schema constant in `common.schema.json`: the operator confirmed the records at 23:11:35Z and gave the three reasons for retained disparities at 23:11:57Z, and a decision with an unstated retained-disparity reason is incomplete under A20 line 125 [inferred].
2. **Combined headlines for every two-sided quantity,** including the point, cap* point and survival-difference keys, not only the eight headline comparisons [inferred from A20 lines 42 and 50; stricter than a reading limited to verdict-bearing comparisons].
3. **All six A20 limitations are addressed per variant claim,** each stated or recorded as inapplicable with a reason. A20 asks for the applicable ones; requiring an explicit record of inapplicability is stricter and makes omission visible.
4. **Family shares** are required for the three variant families; the nominal family's is optional [inferred; A20 line 70 does not say whether the nominal family's primary-source share accompanies a variant comparison].
5. **Mapping tie-breaks** in M1 (a claim on both variant and class results goes in the variant ledger) and M3 (two classes: the stricter for the status sought). Neither is in the decisions.
6. **Wording checks are mechanical reinforcement.** They test for A20's fixed phrases and the arm's name, not for adequate prose. The errata check also refuses a quotation of the corrected wording.
7. **The R4 crowding test in C7a** keys on "crowding" in the result identifier.
8. **The release check record** (item 9 and F-11) has no schema yet. It is needed before the first release, not before the go.
9. **Variant claims use stage 2 reader fields only.** A frozen field use in the variant ledger names reader `stage2-A` or `stage2-B` exactly. A claim that M1 places in the variant ledger because it also rests on a class result binds that result in its evidence, and the validator refuses a stage 1 reader field use in it. Whether such a use can arise needs settling before the go [inferred].

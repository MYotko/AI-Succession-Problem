# Synthetic fixtures for the A20 ledger validator

Every value in `valid/` is invented by `make_fixtures.py`. None is a study result, and none was derived from one. The quantity keys are the registered key names of the stage 2 A6 component, which carry no outcome. Every verdict, status, share, violation row, hash and text is synthetic: text fields begin `SYNTHETIC FIXTURE`, times run on an artificial 2099 timeline, and every payload has `"fixture": true`, which the validator refuses outside `--fixture` mode. The one real time is 2026-12-03T23:11:57Z, which the ledger treats as the coherence review's completion (the operator's three answers that followed his confirmation at 23:11:35Z), a procedural fact. The A20 and A20.1 bindings are the adopted files' real commits and SHA-256 values, which the schemas pin as constants.

- `python -I -B make_fixtures.py --check` rebuilds the set in memory and compares it byte for byte with `valid/`.
- `python -I -B make_fixtures.py` writes the set and refuses to overwrite an existing file.
- `python -I -B ../ledger_selftest.py` runs the positive check on `valid/` and the negative tests, each of which edits synthetic payloads, re-binds and re-seals the set, and names the rule it expects to fail.

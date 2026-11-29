# Replay oracle

The oracle recomputes impact sets from hand-written expectations without ever seeing the analyzer
(plan KTD18). Its container mounts exactly four things, all read-only: this directory (`/oracle/bin`),
`tests/expected/` (`/oracle/expected`), `tests/cases/` (`/oracle/cases`) and
`fixtures/streaming/binding.json` (`/oracle/binding.json`). Its image holds the Python standard
library and nothing else; there is no repo mount and no `src/`.

`check.py` proves that isolation by content (every file in the container is either in the image
manifest with the same SHA-256, or an allowlisted data file under `/oracle`), then checks the
interpreter and the mount table. `manifest.py` is the one walk the image build and `check.py` share.
`make oracle-check` runs it in the oracle container. `replay.py` recomputes every case's impact from the binding and `lineage.json` (the closure of plan KTD14 on the
hand-written edges) and compares it with the hand-written `expected-impact.json`; `check.py` runs it last.

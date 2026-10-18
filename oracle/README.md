# Replay oracle

The oracle recomputes impact sets from hand-written expectations without ever seeing the analyzer
(plan KTD18). Its container mounts exactly four things, all read-only: this directory (`/oracle/bin`),
`tests/expected/` (`/oracle/expected`), `tests/cases/` (`/oracle/cases`) and
`fixtures/streaming/binding.json` (`/oracle/binding.json`). Its image holds the Python standard
library and nothing else; there is no repo mount and no `src/`.

`check.py` proves that isolation by content (every file in the container is either in the image
manifest with the same SHA-256, or an allowlisted data file under `/oracle`), then checks the
interpreter and the mount table. `manifest.py` is the one walk the image build and `check.py` share.
`make oracle-check` runs it in the oracle container. The replay itself is added with the expectations (milestone M2).

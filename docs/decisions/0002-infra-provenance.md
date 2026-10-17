# 0002: Infrastructure provenance

KTD3: the build, check and test infrastructure is adapted from data-contracts-toolkit (master
`4eb0df459c0d81ef7291a1f3b8fd0fbdf2dc78f7`), not rebuilt. The files were read with `git archive`
from that commit; the toolkit repository was not modified. Each row gives the file's path in both
repositories (identical) and the SHA-256 of the toolkit's version at that commit. Every file was then
changed; the changes are listed below the table, and the file in this repository is authoritative.
Nothing here references the toolkit's paths at runtime.

| File | SHA-256 of the toolkit's version |
|---|---|
| `scripts/check_compose.py` | `cc3fa3857628457f9ba6e071f5c2f8c766d024389501cbb495b9855b94cda3f3` |
| `scripts/facts.py` | `0672df45e539e01628b11dff7f7eeaf19b5efc05dca104d348201e326a5703c2` |
| `scripts/docker_facts.sh` | `c11ce04e7ca88968fed67e450a538df7217a818f467df16be0daac384be5e7f6` |
| `scripts/run_project.sh` | `4c10282840c454b796597e2ee0e936e37fa599ed48798fc173910c78c0d0d76d` |
| `scripts/lib_teardown.sh` | `0871fdedcdad9f899e85df54a1ebdc76849e68b69f460ac3c140a38b403017a7` |
| `scripts/run_exclusive.sh` | `0b53a1e13a158d50d118ef71701dce8794d9f4e16fa23f5e4bded24b1247b583` |
| `scripts/scratch.sh` | `11294cb5473f43ce58b95c494715243b5ad218efa9dc22d88c80b3328e8fc650` |
| `scripts/controls.sh` | `225cfd2f0731edbdfbdd891bda2120443e9c54163cf1e072364b7dd09d6eeca5` |
| `scripts/evidence.py` | `be8d0a8564b18583dbf499f179aea0f2b71b786891d231945c438c2acca93015` |
| `oracle/check.py` | `60fe67fd1dbabed5ff4b26bc5e6d173505bb9fd0fedaed50f9c93b4da6be1336` |
| `oracle/manifest.py` | `9256314dd5488dcab657dba9af7249c622ab931bedce6ff63cb96c3e9af7b549` |
| `tests/test_text_hygiene.py` | `a550473b2363b6fcc323346f41ca89620e7cbfdebeb3ef383acede0f616ad5a9` |
| `tests/test_no_line_splitting.py` | `3bc18af64bd79c5d9821d2ce4f4b81f18e6f7680b86cff661c5ca27343528077` |
| `tests/infra/test_check_compose.py` | `236660f502e8a1440d334439ebe20d8426cbefe725a3a9317615fb905d8b550d` |
| `tests/infra/test_evidence.py` | `fcea9795077afb7c7a28a202b1a2ac3e0f3bbe9343a3a089eaf80257e32b65d4` |
| `tests/infra/test_oracle_hardening.py` | `cca6cca54a9ca4ea60c2e7e7787ce200d4871b542225731f410ff8d276619380` |
| `tests/infra/test_control_targets.sh` | `0edf9ab4c495eaf2c4b0cb8728621b1b3adce2e9de672505156810f97ea995f6` |
| `tests/infra/test_errexit.sh` | `988ca1d36d1145b1bc0717294202af096406404d5512cc474d12f6f1c433b985` |
| `tests/infra/test_oracle_isolation.sh` | `0de411e5a2fe7204dbc30453acf2fe4373cca1b9edf98f195306ace7b8b678f2` |
| `tests/infra/test_run_exclusive.sh` | `220f5bd9fa78073478e993cbad8a04740b4bd83ac9d47a1f6dad60eb75ea80be` |
| `tests/infra/test_run_project.sh` | `b3be80b6d416602073990f97ad8ca5fa53d438e7e9eb636da58d69cd193e59df` |
| `tests/infra/test_scratch.sh` | `cbe2fa040e5228408bd75de65565efb5b39de313c1256437337b5c34904bbc8e` |
| `tests/infra/test_teardown.sh` | `c662df096f324a429e00d067be981572479b259651573a3d464a2169be7d413c` |
| `tests/infra/negative/bind_outside_repo.yaml` | `8af4d2462b2c2fba361df5f0f70915782bace6b49b5c7c8a6d2263418f529dd7` |
| `tests/infra/negative/cap_add.yaml` | `e8d91f5956dbb210b7a103700c7849484405bafbbfa339c2c7fc67f01abea5fd` |
| `tests/infra/negative/docker_socket.yaml` | `db10105243a9f77b73fcaa0b2dea8d8a831cd2c1b5a03da0289cced9180ec1e4` |
| `tests/infra/negative/host_network.yaml` | `3dbff686ff519b60e3be16da943c978b03b9f10cc480aee53dfab54ea557fc7b` |
| `tests/infra/negative/oracle_mounts.yaml` | `fb164dabc85e2ffa88bb1a730ba61076b3cabadb686cd5abd3978d2ef142cb3c` |
| `tests/infra/negative/over_budget.yaml` | `b4a1452d772de1cf5ecd347df2f087c0ad19cccfb9c75fc528150a2c2aff0533` |
| `tests/infra/negative/privileged.yaml` | `6faffdc896eb0a3b8421dbe900e66e59dc3af684ddbae64db3d3e31475270b09` |
| `tests/infra/negative/repo_mount.yaml` | `b96e312c3c0eb139c2a051e71f2b1f2e2d80adec463b5f1fb7199b0d4b9ac2b8` |
| `tests/infra/negative/swap_not_capped.yaml` | `1add527a562140980b80e16561c86b106bb38dcdd08e786c15cd7419aec2b7ed` |
| `tests/infra/negative/unlabelled.yaml` | `0841aebb7a6686d1fe5db2dc13bcd8ea0124f50fa99cf347bb3be3b2618570b8` |
| `tests/infra/negative/user_mismatch.yaml` | `1e3a52bdf8659f91a65cd9a61b421ce483655ffaf6746b73a71eac471bd3a53b` |

## Changes made while adapting

- Renamed project (`dc-contract-impact-analyzer`), repo label, `DCT_*` variables (`CIA_*`) and the
  scratch marker.
- `check_compose.py`: services `dev`, `gen`, `oracle` (the toolkit had `builder`). `gen` has no
  network and its mounts are pinned exactly (`gen_mounts`, `gen_network`); the oracle's four mounts
  are pinned (`oracle_mounts`). Two checks the toolkit lacks, both required by the workspace rules
  and following the idea of streaming-reference-platform's checker (its KTD45): the container
  identity baseline (`container_replaced`, `baseline_missing`, `stack_not_running`), and the image
  `jobs.tree` label against HEAD's tree (`stale_image_tree`). The three fact-level negative controls
  are built from the stack's own facts and only count when the real facts do not already show the
  reason.
- `docker_facts.sh` also records HEAD's tree hash and copies the stack baseline.
- `run_exclusive.sh`: a dev container of the caller's own compose project (the run's idle stack) is
  not "another runner".
- `evidence.py`: no locale checks (the analyzer is not locale-sensitive; the plan cuts a locale
  proof), the pins list this project's tools and locks, and the header records the image tree label
  and the toolkit wheel hash.
- `check.py` and `manifest.py` (oracle): the walk, allowlist and mount table follow the oracle's
  four mounts; the differential check is replaced later by the replay. The isolation host test and
  the replay are not part of this milestone.
- `test_control_targets.sh`, `test_check_compose.py`, `test_evidence.py`, `test_run_exclusive.sh`,
  `test_oracle_hardening.py`: updated for the services, mounts and rules above.
- `tests/test_no_line_splitting.py`: the package-coverage assertion names this package.

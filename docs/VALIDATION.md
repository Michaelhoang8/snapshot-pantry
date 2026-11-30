# Validation scope

The retained [native index](../evidence/native-portable/index.json) contains seven actual serial PostgreSQL experiments. Each ZIP preserves its exact native files and accepted manifest; each JSON receipt binds the durable ledger. The original publisher CSV is separately pinned. Native examples are execution evidence, not a simulated database.

The initial [local check record](../evidence/checks.json) records 26 current tests, 12 preserved tests, the TypeScript/Vite build and source formatting checks. Hosted browser harness syntax was checked locally; it was not executed against a local browser.

## Actual browser evidence

The [17-image manifest](screenshots/manifest.json) distinguishes the initial method from the later Linux permission fix. The [actual session record](../evidence/browser-session.json) links browser-created captures/restores, missing-WAL rejection, downloads, keyboard checks and the preserved sample workflow. The current browser restore recovered 20 rows in 1.982151 seconds of observed native execution; this is one local measurement, not a performance guarantee.

Both initial and current browser ZIPs passed the independent verifier, including all 978 checksummed base-backup files and every restored source field. [Initial](../evidence/browser/durable-binding.json) and [current](../evidence/browser/portable-durable-binding.json) consistent read-only SQLite backups exactly match the downloaded ledger requests, events, states and accepted hashes. The current snapshot also binds the rejected WAL case and the cancellation.

The first request with a cancellation-themed title actually completed before a later click reached it. A second request was cancelled after its Python worker was claimed but before native launch, as the [exact worker receipts](../evidence/browser/post-portability-cancellation.json) show. Neither is misrepresented as active-PostgreSQL cancellation; that is covered by the separate automated native drill.

The preserved app's [ZIP verification](../evidence/browser/legacy-v2-verification.json) rehashes every actual downloaded file/chunk, and its [comparison verification](../evidence/browser/legacy-comparison-verification.json) independently reduces the two saved manifests. The legacy banner grid issue and its two original faulty screenshots remain separately archived under [evidence/ui](../evidence/ui/legacy-grid-followup.json); final gallery images show the corrected layout.

## Independent replay

`scripts/verify_recovery.py` uses only the Python standard library and imports no application helpers. It checks source membership and every original field, the authored notes/deletion, exact target LSNs, transaction visibility, promotion lineage, tool versions, cleanup receipts and artifact hashes. It also recomputes SHA256 checksums of physical base-backup files against PostgreSQL's manifest. It does not decode WAL; retained native PostgreSQL logs/status evidence replay.

Mutation tests coherently rehash outer artifact inventories after changing SQL source fields, target LSNs, cleanup claims, implementation inventory or native manifests. Rejection demonstrates that matching outer file hashes alone cannot substitute for semantic checks.

## Lifecycle and HTTP

[Lifecycle qualification](../evidence/lifecycle-portable/qualification.json) observes a real container after PostgreSQL startup, then exercises user cancellation, hard worker loss and hard owner loss. It checks exact owned container disappearance, Docker CLI termination, absence of accepted partial output and restart reconciliation. A complete capture succeeds after cancellation. These are process-lifecycle drills, not power-loss tests.

Temporary tests cover real OS workspace locking, concurrent idempotent admission, queue limits, stale cancellation revisions, SQLite rollback and connection cleanup, accepted-rename startup reconciliation, tar alias/member limits, actual loopback HTTP, absolute header deadlines, exact downloads and HEAD framing. They do not contact an external database or run native PostgreSQL.

The earlier [feasibility summary](../evidence/feasibility.json) records the initial tmpfs probe, before the current workbench implementation. Its full local probe directory is retained in the development workspace; the current native ZIPs provide the independently replayable published artifact set.

## Reproduction

```sh
python -m unittest discover -s tests -v
npm run build
python scripts/bootstrap.py --verify-only
python scripts/verify_recovery.py --artifact evidence/native-portable/before_bulk_delete-none.zip --capture evidence/native-portable/capture.zip --receipt evidence/native-portable/before_bulk_delete-none.json
python scripts/qualify_native.py --workspace .runtime/new-drill
```

The hosted workflow runs Windows/Linux temporary checks and actual Linux PostgreSQL cases. Its browser job records actual UI interactions in hosted Chromium; the script refuses local execution. The [first hosted run and retained recording](CI.md) passed both contracts and browser checks; native qualification passed before an artifact-upload permission failure. Four additional packaging tests exercise the bounded retention follow-up, including actual unprivileged Linux read denial. Local screenshots are captured separately through the root browser review and retain their own provenance.

The [Linux permission follow-up](LINUX-PERMISSIONS.md) preserves earlier Windows/browser evidence and explains the later source-bound rerun.

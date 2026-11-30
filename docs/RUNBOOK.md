# Local runbook

Use Python 3.11+ and Node 24+ from your own environment. Docker must expose a Linux amd64 engine. No PostgreSQL credentials, network endpoint or cloud configuration is accepted by this application.

```sh
python scripts/bootstrap.py
npm ci
npm run build
python scripts/seed_demo.py --workspace .runtime/demo
python -m pantry.server --workspace .runtime/demo --port 8924
```

The first bootstrap may download the pinned image. `--verify-only` checks an existing image without acquiring it. A capture initializes a private database, imports the frozen source, creates a verified backup and applies the documented local transactions. Restore jobs always use isolated copies. Normal jobs complete quickly on the recorded machine, but elapsed times are observations, not performance guarantees.

## Operate the workbench

1. Select a completed capture or restore in Study history. Its captured timeline remains separate from the selected recovery target.
2. Choose a named point and use Test restore. No introduced fault should accept exact rows and a promoted timeline. Each fault option modifies only the isolated restoration copy.
3. Use Different rows to inspect restored or deleted IDs. Inspect opens an accessible paired comparison; source fields remain distinct from authored notes.
4. Execution history records admission, ownership and terminal publication. A failure is not presented as a successful restore. Receipt JSON binds the durable ledger; Evidence ZIP includes the complete native files.
5. Cancel a queued/running job when needed. If acceptance already happened, cancellation is rejected rather than pretending to undo a committed result.

Stop with Ctrl+C and wait for owned cleanup. Never delete a workspace while its server is running. A second server on the same workspace fails its lifetime lock. A source/method update requires a restarted process and newly captured evidence; old captures remain historical and are not silently relabelled.

## Recovery and failures

On restart, a valid accepted directory whose SQLite receipt was interrupted is reconciled. A previously running job without accepted output becomes interrupted. Start a new job with a new request key; completed idempotent retries return the original ID. Partial output remains in `staging/` for inspection and is not downloadable as accepted proof.

The accepted capture ZIP contains the physical base backup and archived WAL. These are local portfolio artifacts with public data, not an operational backup policy. Keep independent copies if you want to preserve them. The laboratory uses tmpfs for working database files; the retained host package is the input to later isolated restores.

If Docker is unavailable, the API returns a structured service-unavailable response and does not admit a job. If native cleanup cannot be confirmed, inspect the retained `native-cleanup.json` and the exact container name/token in the staging receipt. Remove only the documented owned container after checking its `app.snapshot-pantry.owner` label. Do not run global prune commands.

## Reproduce validation

```sh
python -m unittest discover -s tests -v
python scripts/verify_recovery.py --artifact evidence/native-portable/capture.zip
python scripts/verify_recovery.py --artifact evidence/native-portable/before_bulk_delete-none.zip --capture evidence/native-portable/capture.zip --receipt evidence/native-portable/before_bulk_delete-none.json
python scripts/qualify_native.py --workspace .runtime/another-lifecycle-drill
```

Qualification requires a new directory and preserves all outputs. It observes actual PostgreSQL work before cancelling or killing owned processes, checks container/CLI exit and confirms no partial result was accepted. It also runs a subsequent successful capture after cancellation. Run it serially with other native work.

For a fresh seven-case evidence set:

```sh
python scripts/seed_demo.py --workspace .runtime/new-seven-cases
python scripts/retain_evidence.py --workspace .runtime/new-seven-cases --output .runtime/new-evidence
```

Run preserved tests from the legacy directory: `python -m unittest discover -s tests -v`. Its independent content-addressed file-snapshot UI is served at `/legacy/`; its files and versions are not PostgreSQL backups.

# Snapshot Pantry

A PostgreSQL recovery workbench built with React, TypeScript and Python. Capture a real physical base backup, retain archived WAL, then restore an isolated copy to a named point and compare every recovered record with its expected state.

The baseline is **11,489 real USGS catalog records from October 2026**. Local notes, a rolled-back transaction, bulk deletion and recovery faults are explicitly authored exercises. No database endpoint or cloud account is required.

![Current native backup and named recovery timeline](docs/screenshots/portable-overview.jpg)

## Recorded workflow

[Watch the actual hosted browser workflow (MP4, 21.60 seconds)](evidence/ci/46351924911/browser-workflow.mp4). Hosted Chromium creates a real PostgreSQL capture and restore, inspects a record, and checks the phone and preserved layouts. The [original WebM](evidence/ci/46351924911/browser-recording-and-native-downloads/browser-evidence/video/9489c4d318125c0b368c2a490c830b20.webm), [frame/timing verification](evidence/ci/46351924911/video-conversion.json), exact downloaded artifacts and [CI status](docs/CI.md) are retained. This is automated browser execution, separate from the local screenshots below.

## Actual browser screenshots

These are genuine local browser captures. The [capture manifest](docs/screenshots/manifest.json) records exact bytes, dimensions, source bindings and chronology; the [browser session](evidence/browser-session.json) records actual actions and downloads. Seven initial captures retain their original method before the [Linux permission follow-up](docs/LINUX-PERMISSIONS.md). Later captures use the corrected native method. The initial screenshots and their artifact receipts were not relabelled.

<details>
<summary>Capture, restore and record inspection — initial recorded workflow</summary>

Configure 250 authored working-copy deletions.

![Capture configuration](docs/screenshots/capture-configuration.jpg)

Inspect the actual captured timeline and archived WAL.

![Completed capture](docs/screenshots/capture-timeline.jpg)

Restore the 250 removed records to the pre-deletion point.

![Restored records](docs/screenshots/restored-rows.jpg)

Compare actual membership and inspect source fields.

![Paged record comparison](docs/screenshots/comparison-table.jpg)

![Paired record inspector](docs/screenshots/record-comparison.jpg)

Inspect the accepted native proof and original publisher attribution.

![Native artifact receipt](docs/screenshots/native-artifacts.jpg)

![Source and interpretation](docs/screenshots/source.jpg)

</details>

<details>
<summary>Failure, recovery, cancellation and phone layout — current method</summary>

This cancellation reached the claimed Python worker before PostgreSQL launched. Separate automated drills cancel actual active PostgreSQL work.

![Pre-native cancellation](docs/screenshots/cancelled.jpg)

Withhold a WAL segment in an isolated copy and observe native rejection.

![Fault configuration](docs/screenshots/fault-configuration.jpg)

![Missing WAL rejected](docs/screenshots/missing-wal.jpg)

![Rejected recovery proof](docs/screenshots/rejection-detail.jpg)

A subsequent actual browser restore recovers 20 records; its accepted manifest is visible in execution history.

![Successful recovery history](docs/screenshots/execution-history.jpg)

![Phone recovery layout](docs/screenshots/mobile.jpg)

![Phone record inspector](docs/screenshots/mobile-record.jpg)

</details>

<details>
<summary>Preserved file-snapshot workflow — authored sample files</summary>

The separate legacy engine verifies three files and 65,609 bytes, then compares two authored sample versions. These are file snapshots, not PostgreSQL backup artifacts.

![Legacy file verification](docs/screenshots/legacy-files.jpg)

![Legacy version comparison](docs/screenshots/legacy-comparison.jpg)

</details>

## Try the workflow

Requirements: Python 3.11+, Node 24+, and Docker with a Linux amd64 engine. Python application code uses the standard library. The pinned PostgreSQL image is acquired by the bootstrap script; it does not install a system database.

```sh
python scripts/bootstrap.py
npm ci
npm run build
python scripts/seed_demo.py --workspace .runtime/demo
python -m pantry.server --workspace .runtime/demo --port 8924
```

Open `http://127.0.0.1:8924`. The seed executes seven actual native cases; it does not copy canned results into the UI. Choose a captured history, select a named restore point, and use **Test restore**. **Inspect** opens a paired record comparison. **Receipt JSON** and **Evidence ZIP** export the accepted native proof.

Each native job uses one serial container with a **768 MiB memory limit, 1.5 CPU limit, 128 PID limit, no network and no host database ports**. Working PostgreSQL files live in bounded tmpfs; accepted backup/WAL packages and receipts persist in the chosen workspace. Stop the server with Ctrl+C to clean up owned work. Existing workspaces and evidence are retained.

## What is actually exercised

| Point or fault | Expected and verified result |
|---|---|
| Imported baseline | 11,489 original records; no local notes |
| Before bulk deletion | 11,489 records; five authored notes; the separate seven-row deletion was rolled back |
| After bulk deletion, seeded 100-row case | 11,389 records; the committed deletion is visible |
| Corrupted backup copy | `pg_verifybackup` rejects modified `PG_VERSION` before startup |
| Withheld target WAL segment | Recovery fails before its configured target; no restored rows are accepted |
| Unrecorded target name | Native recovery fails after available WAL ends; no restored rows are accepted |
| Cancellation or hard process loss | Owned container and CLI end; partial output remains unaccepted; restart reconciles durable state |

Successful restores pause at the **exact recorded LSN** on timeline 1, compare every source field and local note, then promote to timeline 2. Named targets avoid ambiguous timestamp cutoffs. This is a local recovery experiment, not a managed backup service, high-availability deployment or power-loss certification.

## Retained evidence

- [Seven native experiments and exact artifact packages](evidence/native-portable/index.json)
- [Independent source review](evidence/source-review.json) and [acceptance/ownership review](evidence/ownership-review.json)
- [Validation and reproduction commands](docs/VALIDATION.md)
- [Actual browser artifact reconciliation](evidence/browser/portable-durable-binding.json) and [hosted CI definition](docs/CI.md)
- [Architecture and recovery boundaries](docs/ARCHITECTURE.md)
- [Runbook](docs/RUNBOOK.md), [source/tool provenance](docs/SOURCES.md), and [interview guide](docs/INTERVIEW.md)

The independent verifier imports no application modules. It re-reads the publisher CSV, checks every SQL snapshot, recomputes physical base-file SHA256 checksums, and checks native restore-point, transaction, cleanup and promotion receipts. It does not implement PostgreSQL's WAL decoder; actual replay is performed by PostgreSQL.

```sh
python -m unittest discover -s tests -v
python scripts/verify_recovery.py --artifact evidence/native-portable/before_bulk_delete-none.zip --capture evidence/native-portable/capture.zip --receipt evidence/native-portable/before_bulk_delete-none.json
python scripts/qualify_native.py --workspace .runtime/new-lifecycle-drill
npm run build
```

## Job reference

The project follows the database-operation interface responsibilities in ClickHouse's [Full Stack Software Engineer – Postgres](https://jobs.ashbyhq.com/clickhouse/8d7ef0a5-5a0a-4598-b39d-c4c0ac011547/) posting: React/TypeScript, backend APIs, database backup/replication diagnostics, testing and accessibility. Its official Ashby API listed the role as remote with Canada among the locations, published October 6, 2026, and asking for 1–4 years of experience. [Exact verification metadata](docs/job-source.json) records the retrieval and source hashes. This is an independent portfolio project, with no employer affiliation or production-work claim.

## Data and preserved implementation

Source: **U.S. Geological Survey, ComCat/FDSN Event Web Service**. The [frozen CSV](sources/usgs-2026-10.csv) preserves every original field, contributor code, null-like empty value and negative magnitude/depth. The six returned event types are retained; not every record is an earthquake. [Attribution and terms](docs/SOURCES.md) explain the public-domain policy and third-party exceptions.

The original content-addressed file-snapshot engine, UI and tests remain under [legacy](legacy/README.md), served at `/legacy/` with an accessible dark theme. It is a separate file-snapshot exercise, not PostgreSQL recovery.

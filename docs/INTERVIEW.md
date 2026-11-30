# Explaining the project

## A 45–60 second introduction

“I built a PostgreSQL recovery workbench around a real public catalog of about eleven and a half thousand USGS records. The interface lets you capture a physical backup, inspect actual WAL restore points and test an isolated restore. I added clearly labelled local notes and a bulk deletion so there is something concrete to recover. A successful restore has to pause at the exact recorded LSN, match every expected field and committed transaction, and then promote. I also exercised corrupted backup files, missing WAL and process kills. The useful part is connecting the recovery machinery to a clear interface and an exportable receipt, rather than just showing that a database command returned successfully.”

## Likely follow-ups

**Why a physical backup rather than a CSV export?**
A CSV export is useful for independent record checks, but does not exercise PostgreSQL's physical recovery mechanism. The project runs `pg_basebackup`, verifies its native manifest, retains archive segments and starts real recovery against a named target. CSV snapshots are independent observations of the resulting SQL state.

**How do you know the restore stopped in the right place?**
The capture records named points and their LSNs after specific transactions. The restore must report recovery paused at that exact LSN. The baseline has no local transaction receipts; the middle point sees the note transaction but not the deletion; the last point sees both. Every source value and note is compared, not just counts. Promotion must retain the system identifier and advance the timeline from 1 to 2.

**How are failures handled?**
Admission is an idempotent SQLite transaction. A single workspace owner runs bounded workers. Native work has deadlines, a private parent-liveness pipe and container ownership labels. Cancellation and accepted-directory rename share one lock. A restart can reconcile a package accepted just before the SQLite terminal commit; partial staging output is never described as accepted evidence.

**What did independent checking add?**
The separate verifier does not import the application. It reads the original CSV, reconstructs expected membership/notes, hashes the physical base files against the native manifest and checks raw SQL/status receipts. Mutation tests change source fields, target LSNs, cleanup claims and method inventories while recomputing outer hashes; they still reject. Native PostgreSQL performs WAL replay—the verifier does not claim to be a second WAL implementation.

**What is the frontend contribution?**
React and TypeScript keep the selected study, captured history and proposed restore target distinct. A large recovery timeline exposes actual LSNs and recorded millisecond timestamps. The comparison dialog shows original and restored rows side by side, with keyboard focus restored on close. Async selection is fenced so a delayed response cannot replace a newer selection. Downloads bind what the user is inspecting to durable artifacts.

**What are the limits?**
It is a serial, local, no-network experiment using one pinned PostgreSQL version, bounded tmpfs working storage and public data. It is not production high availability, cloud backup operations, clinical/seismic analysis, or a power-loss proof. Source values can change at the publisher after the frozen download. All notes, rollback, deletion and faults are authored, not observed USGS updates.

## Relating it to the role

The [ClickHouse posting](job-source.json) asks for React/TypeScript, backend API work and database operations such as backup/replication diagnostics. This project connects those responsibilities through an actual workflow and recovery evidence. Describe it as an independent portfolio implementation; do not imply employer affiliation, production customer experience or ownership of PostgreSQL's recovery algorithm.

Useful code to discuss: [service acceptance boundary](../pantry/service.py), [native capture](../native/capture.sh), [native restore](../native/restore.sh), [independent verifier](../scripts/verify_recovery.py), and [UI](../web/main.tsx). The [validation guide](VALIDATION.md) separates automated local/native evidence, hosted browser automation and actual root browser captures as each is retained.

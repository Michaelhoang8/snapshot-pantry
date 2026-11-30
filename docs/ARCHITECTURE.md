# Architecture and guarantees

The React client submits a closed capture/restore specification to a loopback-only Python API. SQLite records its idempotency key, source hash, implementation inventory and native image identity in one `BEGIN IMMEDIATE` transaction. One workspace owner holds an OS lifetime lock. Its single worker thread admits at most three active jobs and keeps at most 40 jobs per workspace.

An owned base-Python process receives the immutable request and exact native scripts. It launches one no-network PostgreSQL container. The worker's private stdin pipe detects service-owner loss; the container's PID 1 guardian detects loss of its own pipe and bounds native execution. Controls have separate deadlines and container removal verifies an exact random ownership label. No application command accepts an external database address.

## Capture and recovery

The capture initializes a checksummed PostgreSQL 18.7 cluster with 1 MiB WAL segments, `fsync`, `synchronous_commit` and `full_page_writes` enabled. The original CSV fields are retained as JSONB strings, with an independent `local_note` column. `pg_basebackup` produces a physical plain-format backup with streamed WAL and SHA256 manifest checksums. Native `pg_verifybackup` runs before and after the authored transactions.

Three named restore points are recorded after import, after five local notes plus an explicitly rolled-back seven-row deletion, and after a committed bulk deletion. Their LSNs are strictly increasing. A WAL switch and bounded archive wait ensure the last target segment is present before packaging. The supplied `basic_archive` module is an official example archiver used for this isolated lab, not a claimed production archive service.

A restore copies the accepted backup and archive into a new isolated tmpfs cluster. It selects the recorded target name on timeline 1 and pauses recovery. The application checks exact replay LSN, record membership, every original field, notes, and committed transaction visibility before promotion. Each successful isolated promotion becomes timeline 2 of the same system identifier. A later target is not inferred from wall-clock labels.

## Acceptance and cancellation

The worker validates native output, binds the exact admitted request and inventories every artifact byte. File contents are fsynced before the service accepts them. Under the same service lock used by cancellation, the service validates the sealed package and atomically renames its output directory into `accepted/<job-id>`. SQLite then records the accepted manifest hash.

The **directory rename is the acceptance boundary**. If a process ends between rename and the SQLite terminal commit, startup validates that accepted package against the saved request and completes the receipt. Without a matching accepted package, previously running work becomes interrupted. Cancellation that wins before rename prevents acceptance. Cancellation after a verified rename reports that the result was already accepted.

This is process-crash recovery on a local filesystem. The experiment does not prove persistence through host power loss, controller-cache failure, disk loss or filesystem corruption. Directory-entry fsync semantics across Windows and Docker Desktop are not claimed. Source/accepted files are trusted local workspace data; hashes detect drift, but an attacker who can rewrite all manifests and application code is outside the threat model.

## Bounded resources and failures

The container has 768 MiB memory/swap, 1.5 CPU, 128 PIDs, a 512 MiB `/work` tmpfs, a 16 MiB `/tmp`, a read-only root, no capabilities, no network and no host ports. These are container limits, not a total host-process memory cap. Python, Docker Desktop and OS caches consume additional memory.

Native execution has a 90-second inner timeout and a 110-second parent deadline; service cleanup has its own bounded waits. A failed cleanup is reported explicitly. Eight HTTP request slots, absolute header/body deadlines, closed JSON fields, exact loopback Host/Origin validation and bounded artifact sizes limit accidental misuse. Local API access is not user authentication and the server must not be exposed to a network.

Backup extraction accepts only canonical, unique `base/` and `archive/` paths, regular files/directories, at most 4,000 members and bounded expanded bytes. Link/traversal/alias members reject before extraction. Native manifest verification is still required; tar path validation alone does not establish a valid backup.

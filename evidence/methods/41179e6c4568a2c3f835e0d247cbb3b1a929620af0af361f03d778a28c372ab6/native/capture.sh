#!/bin/bash
source /input/common.sh
test "$#" = 1
case "$1" in 20|100|250) deleted="$1";; *) exit 64;; esac
versions
phase initializing
initdb -D /work/primary --username=pantry --no-locale --encoding=UTF8 --data-checksums --wal-segsize=1 > /output/initdb.log
cat >> /work/primary/postgresql.conf <<'CONF'
listen_addresses = ''
unix_socket_directories = '/work/main-socket'
shared_buffers = '32MB'
work_mem = '4MB'
maintenance_work_mem = '32MB'
max_connections = 10
max_wal_senders = 3
max_worker_processes = 2
max_parallel_workers = 0
min_wal_size = '16MB'
max_wal_size = '64MB'
archive_mode = on
archive_library = 'basic_archive'
basic_archive.archive_directory = '/work/archive'
fsync = on
synchronous_commit = on
full_page_writes = on
CONF
pg_ctl -D /work/primary -l /output/primary.log -w -t 15 start
phase importing
psql_main <<'SQL'
CREATE TABLE events(event_id text COLLATE "C" PRIMARY KEY, source_record jsonb NOT NULL, local_note text NOT NULL DEFAULT '');
CREATE TABLE local_transactions(sequence integer PRIMARY KEY, label text UNIQUE NOT NULL, xid text NOT NULL, affected_ids jsonb NOT NULL, recorded_at timestamptz NOT NULL DEFAULT clock_timestamp());
\copy events(event_id,source_record) FROM '/input/rows.csv' WITH (FORMAT csv, HEADER true)
SQL
rows > /output/imported.csv
phase basebackup
pg_basebackup -D /work/base --format=plain --wal-method=stream --checkpoint=fast --manifest-checksums=SHA256 > /output/basebackup.log 2>&1
phase verifying_backup
pg_verifybackup /work/base > /output/verifybackup.log 2>&1
cp /work/base/backup_manifest /output/backup_manifest.json
point() {
  psql_main -At -c "WITH point AS MATERIALIZED (SELECT pg_create_restore_point('$1') AS lsn) SELECT row_to_json(t) FROM (SELECT '$1' AS name,lsn::text,pg_walfile_name(lsn) AS wal_file,clock_timestamp() AS observed_at,(SELECT count(*) FROM events) AS rows,(SELECT count(*) FROM events WHERE local_note<>'') AS notes FROM point) t" >> /output/restore-points.jsonl
}
point imported_baseline
phase authored_review
psql_main <<'SQL'
BEGIN;
WITH chosen AS (SELECT event_id FROM events ORDER BY event_id LIMIT 5), changed AS (
  UPDATE events SET local_note='Authored local review; not a USGS update' WHERE event_id IN (SELECT event_id FROM chosen) RETURNING event_id
)
INSERT INTO local_transactions(sequence,label,xid,affected_ids) SELECT 1,'local_review',pg_current_xact_id()::text,jsonb_agg(event_id ORDER BY event_id) FROM changed;
COMMIT;
BEGIN;
DELETE FROM events WHERE event_id IN (SELECT event_id FROM events ORDER BY event_id DESC LIMIT 7);
ROLLBACK;
SQL
point before_bulk_delete
rows > /output/before-delete.csv
phase authored_deletion
psql_main <<SQL
BEGIN;
WITH chosen AS (SELECT event_id FROM events ORDER BY event_id LIMIT $deleted), changed AS (
  DELETE FROM events WHERE event_id IN (SELECT event_id FROM chosen) RETURNING event_id
)
INSERT INTO local_transactions(sequence,label,xid,affected_ids) SELECT 2,'authored_bulk_delete',pg_current_xact_id()::text,jsonb_agg(event_id ORDER BY event_id) FROM changed;
COMMIT;
SQL
point after_bulk_delete
rows > /output/after-delete.csv
psql_main -c 'COPY (SELECT * FROM local_transactions ORDER BY sequence) TO STDOUT WITH CSV HEADER' > /output/transactions.csv
psql_main -At -c 'SELECT pg_walfile_name(pg_current_wal_lsn())' > /output/required-last-wal.txt
psql_main -At -c 'SELECT pg_switch_wal()' > /output/switch-wal.txt
phase archiving
required=$(cat /output/required-last-wal.txt)
for counter in $(seq 1 200); do
  if test -s "/work/archive/$required"; then break; fi
  sleep 0.05
done
test -s "/work/archive/$required"
status > /output/primary-status.json
psql_main -At -c 'SELECT row_to_json(s) FROM pg_stat_archiver s' > /output/archiver-status.json
find /work/archive -maxdepth 1 -type f -printf '%f %s\n' | sort > /output/wal-inventory.txt
pg_verifybackup /work/base > /output/verifybackup-final.log 2>&1
phase packaging
tar -czf /output/base-and-wal.tar.gz -C /work base archive
pg_ctl -D /work/primary -m fast -w -t 10 stop
phase native_complete

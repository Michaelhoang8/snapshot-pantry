#!/bin/bash
set -euo pipefail
export PGHOST=/work/main-socket PGUSER=pantry PGDATABASE=postgres
mkdir -p /work/main-socket /work/archive /work/restore-socket
cleanup_pg() {
  for directory in /work/restore /work/primary; do
    if test -f "$directory/postmaster.pid"; then pg_ctl -D "$directory" -m immediate -w -t 5 stop >/dev/null 2>&1 || true; fi
  done
}
trap cleanup_pg EXIT
trap 'exit 143' TERM INT HUP
phase() { printf '{"phase":"%s"}\n' "$1" >> /output/progress.jsonl; }
psql_main() { psql -X -v ON_ERROR_STOP=1 "$@"; }
versions() {
  postgres --version > /output/versions.txt
  pg_basebackup --version >> /output/versions.txt
  pg_verifybackup --version >> /output/versions.txt
}
status() {
  psql_main -At -c "SELECT row_to_json(t) FROM (SELECT version(),current_setting('wal_segment_size') AS wal_segment_size,current_setting('fsync') AS fsync,current_setting('synchronous_commit') AS synchronous_commit,current_setting('full_page_writes') AS full_page_writes,current_setting('archive_library') AS archive_library,system_identifier::text,timeline_id FROM pg_control_system(),pg_control_checkpoint()) t"
}
rows() {
  psql_main -c "COPY (SELECT event_id,source_record,local_note FROM events ORDER BY event_id COLLATE \"C\") TO STDOUT WITH CSV HEADER"
}

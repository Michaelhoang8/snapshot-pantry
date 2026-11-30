#!/bin/bash
source /input/common.sh
test "$#" = 3
case "$1" in imported_baseline|before_bulk_delete|after_bulk_delete) target="$1";; *) exit 64;; esac
case "$2" in none|corrupt-backup|missing-wal|unreachable-target) fault="$2";; *) exit 64;; esac
[[ "$3" =~ ^[0-9A-F]{24}$ ]] || exit 64
wal_file="$3"
versions
phase unpacking_verified_capture
tar -xzf /input/base-and-wal.tar.gz -C /work
if test "$fault" = corrupt-backup; then
  printf '\nAUTHORED_CORRUPTION\n' >> /work/base/PG_VERSION
fi
phase verifying_backup
set +e
pg_verifybackup /work/base > /output/verifybackup.log 2>&1
verified=$?
set -e
printf '%s\n' "$verified" > /output/verifybackup-exit.txt
if test "$verified" != 0; then
  printf 'backup-rejected\n' > /output/native-outcome.txt
  phase rejected_backup
  exit 0
fi
if test "$fault" = missing-wal; then
  test -f "/work/archive/$wal_file"
  mv "/work/archive/$wal_file" /work/withheld-wal
  printf '%s\n' "$wal_file" > /output/withheld-wal.txt
fi
if test "$fault" = unreachable-target; then target=not_recorded_in_this_capture; fi
cp -a /work/base /work/restore
cat >> /work/restore/postgresql.conf <<CONF
archive_mode = off
unix_socket_directories = '/work/restore-socket'
restore_command = 'cp /work/archive/%f %p'
recovery_target_name = '$target'
recovery_target_timeline = '1'
recovery_target_action = 'pause'
CONF
touch /work/restore/recovery.signal
phase replaying
set +e
pg_ctl -D /work/restore -l /output/restore.log -w -t 15 start
started=$?
set -e
printf '%s\n' "$started" > /output/start-exit.txt
if test "$started" != 0; then
  printf 'recovery-rejected\n' > /output/native-outcome.txt
  phase rejected_recovery
  exit 0
fi
export PGHOST=/work/restore-socket
paused=''
for counter in $(seq 1 200); do
  paused=$(psql_main -At -c 'SELECT pg_get_wal_replay_pause_state()')
  if test "$paused" = paused; then break; fi
  sleep 0.05
done
test "$paused" = paused
phase checking_rows
psql_main -At -c "SELECT row_to_json(t) FROM (SELECT pg_is_in_recovery() AS recovery,pg_get_wal_replay_pause_state() AS pause_state,pg_last_wal_replay_lsn()::text AS replay_lsn,(SELECT count(*) FROM events) AS rows,(SELECT count(*) FROM events WHERE local_note<>'') AS notes) t" > /output/recovery-status.json
rows > /output/restored.csv
psql_main -c 'COPY (SELECT * FROM local_transactions ORDER BY sequence) TO STDOUT WITH CSV HEADER' > /output/restored-transactions.csv
phase promoting
pg_ctl -D /work/restore -w -t 10 promote
psql_main -c CHECKPOINT >/dev/null
status > /output/promoted-status.json
pg_ctl -D /work/restore -m fast -w -t 10 stop
printf 'restored\n' > /output/native-outcome.txt
phase native_complete

#!/bin/bash
# PID 1 exits on private stdin EOF, so Docker reaps every owned PostgreSQL process.
set -euo pipefail
test "$#" -ge 1
case "$1" in capture|restore) operation="$1";; *) exit 64;; esac
shift
supervisor=$$
exec 3<&0
worker=''
watcher=''
cleanup() {
  trap - EXIT TERM INT HUP
  if test -n "$worker"; then kill -TERM "$worker" 2>/dev/null || true; fi
  if test -n "$watcher"; then kill -TERM "$watcher" 2>/dev/null || true; fi
}
trap cleanup EXIT
trap 'exit 143' TERM INT HUP
(
  cat <&3 >/dev/null
  kill -TERM "$supervisor" 2>/dev/null || true
) &
watcher=$!
ulimit -f 131072
timeout --signal=TERM --kill-after=3s 90s /bin/bash "/input/$operation.sh" "$@" < /dev/null &
worker=$!
set +e
wait "$worker"
result=$?
set -e
worker=''
exit "$result"

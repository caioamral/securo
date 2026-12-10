#!/bin/sh
# Starts everything Securo needs inside one container (ADR 0093):
#   1. the migrations, so a new release brings its schema before it serves;
#   2. the Celery worker with its beat, watched and started again if either stops;
#   3. the API, which also serves the frontend (FRONTEND_DIST_PATH).
#
# Settings (all optional):
#   PORT                  where the API listens; many hosts set it. Default 8000.
#   WEB_CONCURRENCY       API processes. Default 1: this image is for small hosts.
#   SINGLE_RUN_WORKER     "false" leaves the worker and beat out. Default true.
#   CELERY_LOG_LEVEL      Default info.
#   DB_POOL_SIZE, DB_MAX_OVERFLOW
#                         default to 3 and 2 here, not the app's 5 and 10, because
#                         the API and the worker each hold a pool and a free
#                         database allows few connections.
set -eu

cd /app

: "${DB_POOL_SIZE:=3}"
: "${DB_MAX_OVERFLOW:=2}"
export DB_POOL_SIZE DB_MAX_OVERFLOW

# The worker command line. Every process it makes carries it: the worker itself
# and the beat it embeds, which is a fork of it. `--pool solo` runs tasks in the
# worker's own process, one at a time; with the beat embedded as a fork, the
# three pieces fit in about 370 MiB where separate processes take 500 (ADR 0093).
WORKER_MATCH="celery -A app.worker worker"

# How many processes run the worker command line right now.
worker_processes() {
  n=0
  for p in /proc/[0-9]*; do
    cmd=$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null) || continue
    case "$cmd" in
      *"$WORKER_MATCH"*) n=$((n + 1)) ;;
    esac
  done
  echo "$n"
}

# Sends a signal to every process that runs the worker command line.
signal_worker_processes() {
  for p in /proc/[0-9]*; do
    cmd=$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null) || continue
    case "$cmd" in
      *"$WORKER_MATCH"*) kill "-$1" "${p#/proc/}" 2>/dev/null || true ;;
    esac
  done
}

# Stops the worker and its beat, the whole set: when the worker is killed (for
# memory, say), the beat it forked keeps running, and a new worker would bring a
# second beat beside it, every job scheduled twice.
stop_worker_processes() {
  signal_worker_processes TERM
  i=0
  while [ "$(worker_processes)" -gt 0 ] && [ "$i" -lt 10 ]; do
    sleep 1
    i=$((i + 1))
  done
  signal_worker_processes KILL
}

# Keeps the worker and its beat running: one bad task, or the kernel killing a
# process for memory, cannot leave the queue or the schedule stopped until the
# next deploy.
watch_worker() {
  while true; do
    stop_worker_processes
    celery -A app.worker worker --pool solo --beat \
      --schedule /tmp/celerybeat-schedule \
      --loglevel "${CELERY_LOG_LEVEL:-info}" &
    pid=$!
    # The beat starts once the worker is up; give both time before counting.
    sleep 30
    # Two processes: the worker and its beat. Fewer means one of them stopped.
    while kill -0 "$pid" 2>/dev/null && [ "$(worker_processes)" -ge 2 ]; do
      sleep 15
    done
    echo "securo-single: the worker or its beat stopped, starting both again in 5s" >&2
    stop_worker_processes
    wait "$pid" 2>/dev/null || true
    sleep 5
  done
}

echo "securo-single: applying migrations"
alembic upgrade head

if [ "${SINGLE_RUN_WORKER:-true}" = "true" ]; then
  echo "securo-single: starting the worker and its beat"
  watch_worker &
else
  echo "securo-single: SINGLE_RUN_WORKER is not true, no worker or beat"
fi

echo "securo-single: starting the API on port ${PORT:-8000}"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers "${WEB_CONCURRENCY:-1}"

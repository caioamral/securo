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
#   SINGLE_WORKER_EVERY_HOURS
#                         a whole number of hours: the worker runs in windows
#                         instead of all the time (ADR 0097). Every that many
#                         hours it queues the scheduled tasks that are due, runs
#                         for SINGLE_WORKER_WINDOW_MINUTES (default 15) and stops,
#                         giving its memory back. No beat in that mode. Unset:
#                         the worker and its beat run all the time.
#   SINGLE_WORKER_START_DELAY_SECONDS
#                         in windowed mode, how long after the start the first
#                         window waits (default 300), so the worker does not
#                         load while the API is still starting (ADR 0168).
#   CELERY_LOG_LEVEL      Default info.
#   DB_POOL_SIZE, DB_MAX_OVERFLOW
#                         default to 3 and 2 here, not the app's 5 and 10, because
#                         the API and the worker each hold a pool and a free
#                         database allows few connections.
#   FRONTEND_URL          the address people open. Left unset on a host that
#                         gives the service its public address (Render's
#                         RENDER_EXTERNAL_URL), that address is used.
#   AGENTS_EXTERNAL_MCP_URL, AGENTS_BUILTIN_MCP_URL
#                         with AGENTS_MCP_IN_PROCESS on, default to the public
#                         address's /mcp and to this container's own port.
set -eu

cd /app

: "${DB_POOL_SIZE:=3}"
: "${DB_MAX_OVERFLOW:=2}"
export DB_POOL_SIZE DB_MAX_OVERFLOW

# The addresses the app gives out: links, bank redirects, the MCP address shown
# in Agents > Connections. A host that names the service's public address saves
# typing it, and a FRONTEND_URL set by hand (a domain of your own) still wins.
if [ -z "${FRONTEND_URL:-}" ] && [ -n "${RENDER_EXTERNAL_URL:-}" ]; then
  FRONTEND_URL="$RENDER_EXTERNAL_URL"
  export FRONTEND_URL
fi
case "${AGENTS_MCP_IN_PROCESS:-false}" in
  [Tt]rue | 1)
    # The MCP server is the API itself (ADR 0092), on this container's port.
    : "${AGENTS_BUILTIN_MCP_URL:=http://127.0.0.1:${PORT:-8000}/mcp}"
    export AGENTS_BUILTIN_MCP_URL
    if [ -z "${AGENTS_EXTERNAL_MCP_URL:-}" ] && [ -n "${FRONTEND_URL:-}" ]; then
      AGENTS_EXTERNAL_MCP_URL="${FRONTEND_URL%/}/mcp"
      export AGENTS_EXTERNAL_MCP_URL
    fi
    ;;
esac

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
  grace="${1:-10}"
  signal_worker_processes TERM
  i=0
  while [ "$(worker_processes)" -gt 0 ] && [ "$i" -lt "$grace" ]; do
    sleep 1
    i=$((i + 1))
  done
  signal_worker_processes KILL
}

# Starts the worker with the given extra options, in the background. When the
# instance runs short of memory, the kernel stops the worker first: it starts
# again (or waits for its next window), and the API keeps answering.
start_worker() {
  sh -c 'echo 1000 > /proc/self/oom_score_adj 2>/dev/null; exec "$@"' worker \
    celery -A app.worker worker --pool solo "$@" \
    --loglevel "${CELERY_LOG_LEVEL:-info}" &
  pid=$!
}

# Keeps the worker and its beat running: one bad task, or the kernel killing a
# process for memory, cannot leave the queue or the schedule stopped until the
# next deploy.
watch_worker() {
  while true; do
    stop_worker_processes
    start_worker --beat --schedule /tmp/celerybeat-schedule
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

# Runs the worker in windows (ADR 0097): every SINGLE_WORKER_EVERY_HOURS hours,
# queues the scheduled tasks that are due, lets the worker run them for
# SINGLE_WORKER_WINDOW_MINUTES, then stops it until the next window. A task the
# API queues in between waits in Redis. A task still running at the end gets
# two minutes to finish; one cut short runs again in the next window.
windowed_worker() {
  window=$(( ${SINGLE_WORKER_WINDOW_MINUTES:-15} * 60 ))
  every=$(( SINGLE_WORKER_EVERY_HOURS * 3600 ))
  rest=$(( every - window ))
  [ "$rest" -lt 60 ] && rest=60
  # The first window waits for the API to finish starting: both loading at once
  # is the memory peak that ran a 512 MiB host out of memory (ADR 0168).
  delay="${SINGLE_WORKER_START_DELAY_SECONDS:-300}"
  case "$delay" in *[!0-9]* | "") delay=300 ;; esac
  if [ "$delay" -gt 0 ]; then
    echo "securo-single: the first worker window opens in $(( delay / 60 )) min $(( delay % 60 )) s" >&2
    sleep "$delay"
  fi
  while true; do
    stop_worker_processes
    python -m app.tasks.windowed_schedule || true
    echo "securo-single: worker window open for $(( window / 60 )) min" >&2
    start_worker
    sleep "$window"
    stop_worker_processes 120
    wait "$pid" 2>/dev/null || true
    echo "securo-single: worker window closed, next in $(( rest / 60 )) min" >&2
    sleep "$rest"
  done
}

echo "securo-single: applying migrations"
alembic upgrade head

if [ "${SINGLE_RUN_WORKER:-true}" = "true" ] && [ -n "${SINGLE_WORKER_EVERY_HOURS:-}" ]; then
  case "$SINGLE_WORKER_EVERY_HOURS" in
    *[!0-9]* | 0*)
      echo "securo-single: SINGLE_WORKER_EVERY_HOURS must be a whole number of hours" >&2
      exit 1
      ;;
  esac
  echo "securo-single: the worker runs every ${SINGLE_WORKER_EVERY_HOURS}h, no beat"
  windowed_worker &
elif [ "${SINGLE_RUN_WORKER:-true}" = "true" ]; then
  echo "securo-single: starting the worker and its beat"
  watch_worker &
else
  echo "securo-single: SINGLE_RUN_WORKER is not true, no worker or beat"
fi

echo "securo-single: starting the API on port ${PORT:-8000}"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers "${WEB_CONCURRENCY:-1}"

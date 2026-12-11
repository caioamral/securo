# 0093. An optional single-container image: API, frontend, worker and beat together

- Status: Accepted
- Date: 2026-12-10
- Extends: [0007](0007-background-work-on-celery.md), [0004](0004-optional-capabilities.md)

## Context

Securo runs as several services: the API, the frontend behind nginx, a Celery worker, Celery beat, plus Redis and Postgres (ADR 0007, `docker-compose.prod.yml`). That suits a machine of one's own. A host that gives an install one service, and limits or charges per service, cannot run it as it is, even though the pieces are small. Two of them were already built to live in one process: the API can serve the built frontend itself (`FRONTEND_DIST_PATH`, `backend/app/core/spa.py`, `backend/tests/test_aio_frontend.py`), and the built-in MCP server can run in the API (ADR 0092).

## Decision

- A second image, `deploy/single/Dockerfile`, built from the repository root. It builds the frontend and the Python environment the way `frontend/Dockerfile` and `backend/Dockerfile` do, and sets `FRONTEND_DIST_PATH` to the build it carries.
- Its command, `deploy/single/entrypoint.sh`, does three things in order: applies the migrations (`alembic upgrade head`), so a release brings its schema before it serves; starts the Celery worker with its beat embedded (`worker --pool solo --beat`) under a watch; and runs the API in the foreground (`exec uvicorn`), which also serves the frontend.
- The worker runs tasks in its own process, one at a time (`--pool solo`), and the beat is a fork of it. Measured at rest with the API: about 370 MiB, against some 495 with a separate beat and 520 with a separate beat and a prefork pool, because a forked process shares the worker's memory and a separate one loads everything again. No task sets a time limit, which is what `solo` cannot enforce.
- The watch counts the processes that carry the worker's command line, the worker and its beat, every 15 seconds. When either is gone it stops the whole set (TERM, then KILL after 10 seconds) and starts it again. Restarting only the worker would not do: a killed worker leaves its forked beat running, and a new worker would bring a second beat beside it, every job scheduled twice. The script finds processes through `/proc`, as the slim image has no `ps`.
- Defaults for a small host: one API process, and database pools of 3 and 2 (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`) instead of 5 and 10, because the API and the worker each hold one. Each can be set. `SINGLE_RUN_WORKER=false` leaves the worker and beat out, for a host that runs them as their own service.
- Redis and Postgres stay outside: the image holds neither.
- The Compose files, the two existing images and the release workflow are unchanged. This image is built by whoever hosts it, from the repository; it is not published.

## Consequences

- One instance only. Beat is inside it, so two instances would schedule every job twice, and two starting at once would race on the migrations. Scaling out means going back to separate services.
- The API, the worker and the schedule share the instance's memory and CPU, and a long task slows the web traffic. Tasks wait their turn: a long bank sync delays the next task, not the API. A worker or beat that crashes is restarted after a pause without taking the API down; an API that exits ends the container, and the host restarts it.
- Nothing changes for installs that use the Compose files.
- Extended by [0095](0095-free-hosting-on-render-and-supabase.md): a Render Blueprint deploys the image for free with Supabase for the data, and the entrypoint takes the public address from the host.
- Extended by [0097](0097-worker-in-windows.md): the worker can run in windows every few hours instead of all the time, and is the first process the kernel takes when memory runs out.

## Enforced by

`backend/tests/test_single_container_files.py`: the entrypoint is valid shell and migrates before it starts the worker and the API, which it execs; the worker embeds its beat with the solo pool and is started in one place; the watch restarts when either process is gone and stops the whole set first; every path the Dockerfile copies exists; the image sets `FRONTEND_DIST_PATH` where it puts the build; the small-host pool defaults stay under the app's. `backend/tests/test_aio_frontend.py` keeps the frontend serving contract the image relies on.

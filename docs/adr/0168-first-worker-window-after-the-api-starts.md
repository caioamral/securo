# 0168. The first worker window waits for the API to start

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0097](0097-worker-in-windows.md)

## Context

On Render's free plan the single container has 512 MiB (ADR 0095). With the worker in windows (ADR 0097) the API alone settles at 280 to 340 MiB and an open window adds about 190 to 200 MiB. At every start the entrypoint opened the first window while the API was still loading, so the migrations' end, the API's imports and the worker's imports landed in the same minutes. On 2026-12-14 the memory of the instances that started after a deploy went to 514 to 532 MiB within two minutes, against a limit of 536 MiB, and two of them were killed for memory 3 to 4 minutes after the deploy went live, with the site answering 502 until the instance came back. The windows every 6 hours that open with no deploy are a different case and this decision does not change them.

## Decision

- In windowed mode the first window waits `SINGLE_WORKER_START_DELAY_SECONDS` after the start before it queues the due tasks and starts the worker. Default 300 seconds; 0 restores the earlier behaviour; a value that is not a whole number falls back to 300.
- Later windows keep their schedule (`SINGLE_WORKER_EVERY_HOURS`).
- Tasks the API queues meanwhile wait in Redis, as they do between windows, and scheduled tasks run a few minutes later after a deploy.
- Without `SINGLE_WORKER_EVERY_HOURS` nothing changes.

## Consequences

- After a deploy the worker's memory is added to an API that has already settled, not to one still loading, which removes the peak seen in both deploy-time kills.
- The first sync after a deploy happens about five minutes later. Syncing from the screen is not affected.
- The window that opens by itself every N hours still adds the worker to a running API (about 470 to 540 MiB in the observed instances), so a host that is killed in those windows needs a bigger plan or a smaller worker, not this setting.

## Enforced by

`backend/tests/test_single_container_files.py` (`test_the_first_worker_window_waits_for_the_api_to_start`).

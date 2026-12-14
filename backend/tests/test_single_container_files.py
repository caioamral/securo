"""The single-container image (ADR 0093) is files, so the tests read the files.

A real build needs Docker and the network, so CI does not run one. What these
pin down are the mistakes that would make the image fail only on a host: a path
the Dockerfile copies that moved, a migration that no longer runs first, a
worker that outlives nothing, a frontend build that lands where the API is not
looking.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "deploy" / "single" / "Dockerfile"
ENTRYPOINT = ROOT / "deploy" / "single" / "entrypoint.sh"


def _copied_sources() -> list[str]:
    """Every local path the Dockerfile copies or bind-mounts, relative to the repo root."""
    sources: list[str] = []
    for line in DOCKERFILE.read_text().splitlines():
        line = line.strip()
        if line.startswith("#"):
            continue
        if line.startswith("COPY ") and "--from=" not in line:
            parts = [p for p in line.split()[1:] if not p.startswith("--")]
            sources.extend(parts[:-1])
        sources.extend(re.findall(r"(?<![\w-])source=([^,\s]+)", line))
    return sources


def test_the_entrypoint_is_valid_shell():
    result = subprocess.run(["sh", "-n", str(ENTRYPOINT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_the_entrypoint_migrates_before_the_worker_and_the_api():
    code = _code(ENTRYPOINT)
    migrate = code.index("alembic upgrade head")
    assert migrate < code.index("watch_worker &") < code.index("exec uvicorn app.main:app")


def test_the_api_is_the_foreground_process():
    """exec makes uvicorn the container's main process: the host's stop signal
    reaches it, and when it exits the container exits and gets restarted."""
    assert "exec uvicorn app.main:app" in ENTRYPOINT.read_text()


def _code(path: Path) -> str:
    """The script without its comments."""
    return "\n".join(ln for ln in path.read_text().splitlines() if not ln.lstrip().startswith("#"))


def test_the_worker_embeds_its_beat_with_the_solo_pool():
    """Beat as a fork of a one-process worker: about 370 MiB for the three pieces,
    where a separate beat or a prefork pool takes some 500 (ADR 0093)."""
    code = _code(ENTRYPOINT)
    assert "celery -A app.worker worker --pool solo" in code
    # Started in one place only: a second start would be a second beat.
    starts = [ln for ln in code.splitlines() if ln.strip().startswith("celery ")]
    assert len(starts) == 1
    assert "celery -A app.worker beat" not in code
    # Only the always-on watch embeds the beat; the windowed worker has none.
    assert code.count("start_worker --beat") == 1
    windowed = code[code.index("windowed_worker() {"):code.index("echo \"securo-single: applying migrations")]
    assert "--beat" not in windowed


def test_the_watch_counts_the_worker_and_its_beat_and_stops_the_whole_set():
    """A killed worker leaves its forked beat running; restarting only the worker
    would put a second beat beside it. The watch restarts when either is gone,
    and stops every process of the set before starting again."""
    code = _code(ENTRYPOINT)
    assert '[ "$(worker_processes)" -ge 2 ]' in code
    loop = code[code.index("watch_worker() {"):]
    assert loop.index("stop_worker_processes") < loop.index("start_worker")
    assert "signal_worker_processes KILL" in code
    # A host that runs the worker apart can leave it out.
    assert "SINGLE_RUN_WORKER" in code


def test_the_dockerfile_copies_only_paths_that_exist():
    sources = _copied_sources()
    assert sources, "no COPY or mount sources found: the parser is out of date"
    missing = [s for s in sources if not (ROOT / s).exists()]
    assert not missing, f"the Dockerfile copies paths that do not exist: {missing}"


def test_the_frontend_build_lands_where_the_api_looks():
    text = DOCKERFILE.read_text()
    match = re.search(r"FRONTEND_DIST_PATH=(\S+)", text)
    assert match, "the image must set FRONTEND_DIST_PATH"
    assert f"/app/dist {match.group(1)}" in text


def test_the_image_starts_the_entrypoint():
    text = DOCKERFILE.read_text()
    assert "deploy/single/entrypoint.sh" in text
    assert 'CMD ["securo-single"]' in text


def test_the_small_host_pool_defaults_stay_under_the_apps():
    """The API and the worker each hold a pool; the image must not ask for more than the app does."""
    text = ENTRYPOINT.read_text()
    pool_match = re.search(r":\s*\"\$\{DB_POOL_SIZE:=(\d+)\}\"", text)
    overflow_match = re.search(r":\s*\"\$\{DB_MAX_OVERFLOW:=(\d+)\}\"", text)
    assert pool_match and overflow_match
    pool = int(pool_match.group(1))
    overflow = int(overflow_match.group(1))
    defaults = Settings.model_fields
    assert pool < defaults["db_pool_size"].default
    assert overflow < defaults["db_max_overflow"].default


def _run_entrypoint(tmp_path: Path, env: dict[str, str]) -> dict[str, str]:
    """Runs the entrypoint up to the API with stand-ins for alembic and uvicorn.

    The stand-in uvicorn prints the environment it was started with, which is
    what the API would read its settings from.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "alembic").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "uvicorn").write_text("#!/bin/sh\nenv\n")
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)
    script = tmp_path / "entrypoint.sh"
    script.write_text(ENTRYPOINT.read_text().replace("cd /app", f"cd {tmp_path}"))
    result = subprocess.run(
        ["sh", str(script)],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "SINGLE_RUN_WORKER": "false", **env},
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def test_the_public_address_comes_from_the_host_when_not_set(tmp_path):
    env = _run_entrypoint(
        tmp_path,
        {
            "RENDER_EXTERNAL_URL": "https://securo-x.onrender.com",
            "AGENTS_MCP_IN_PROCESS": "true",
            "PORT": "10000",
        },
    )
    assert env["FRONTEND_URL"] == "https://securo-x.onrender.com"
    assert env["AGENTS_EXTERNAL_MCP_URL"] == "https://securo-x.onrender.com/mcp"
    assert env["AGENTS_BUILTIN_MCP_URL"] == "http://127.0.0.1:10000/mcp"


def test_addresses_set_by_hand_win(tmp_path):
    env = _run_entrypoint(
        tmp_path,
        {
            "RENDER_EXTERNAL_URL": "https://securo-x.onrender.com",
            "FRONTEND_URL": "https://financas.example.com/",
            "AGENTS_MCP_IN_PROCESS": "True",
            "AGENTS_BUILTIN_MCP_URL": "http://elsewhere:8765/mcp",
        },
    )
    assert env["FRONTEND_URL"] == "https://financas.example.com/"
    assert env["AGENTS_EXTERNAL_MCP_URL"] == "https://financas.example.com/mcp"
    assert env["AGENTS_BUILTIN_MCP_URL"] == "http://elsewhere:8765/mcp"


def test_no_mcp_addresses_without_the_mcp_in_the_api(tmp_path):
    env = _run_entrypoint(tmp_path, {"RENDER_EXTERNAL_URL": "https://securo-x.onrender.com"})
    assert env["FRONTEND_URL"] == "https://securo-x.onrender.com"
    assert "AGENTS_EXTERNAL_MCP_URL" not in env
    assert "AGENTS_BUILTIN_MCP_URL" not in env


def test_nothing_is_derived_off_render(tmp_path):
    env = _run_entrypoint(tmp_path, {})
    assert "FRONTEND_URL" not in env


def test_the_worker_is_the_first_to_go_when_memory_runs_out():
    """On a 512 MB host the kernel must stop the worker, which starts again, before
    the API, whose death takes the whole instance down (ADR 0097)."""
    code = _code(ENTRYPOINT)
    start = code[code.index("start_worker() {"):code.index("watch_worker() {")]
    assert "echo 1000 > /proc/self/oom_score_adj" in start
    assert 'exec "$@"' in start


def test_the_windowed_worker_queues_what_is_due_then_runs_and_stops():
    """Every SINGLE_WORKER_EVERY_HOURS hours: queue the due tasks, run the worker
    for the window, stop it with time to finish a task (ADR 0097)."""
    code = _code(ENTRYPOINT)
    loop = code[code.index("windowed_worker() {"):code.index("echo \"securo-single: applying migrations")]
    assert (
        loop.index("stop_worker_processes")
        < loop.index("python -m app.tasks.windowed_schedule")
        < loop.index("start_worker")
        < loop.index("stop_worker_processes 120")
    )
    assert code.index("windowed_worker &") < code.index("exec uvicorn app.main:app")


@pytest.mark.parametrize("value", ["abc", "0", "06", "1.5"])
def test_a_window_that_is_not_a_whole_number_of_hours_stops_the_start(tmp_path, value):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("alembic", "uvicorn"):
        (bin_dir / name).write_text("#!/bin/sh\nexit 0\n")
        (bin_dir / name).chmod(0o755)
    script = tmp_path / "entrypoint.sh"
    script.write_text(ENTRYPOINT.read_text().replace("cd /app", f"cd {tmp_path}"))
    result = subprocess.run(
        ["sh", str(script)],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "SINGLE_RUN_WORKER": "true",
             "SINGLE_WORKER_EVERY_HOURS": value},
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 1
    assert "whole number of hours" in result.stderr


def test_the_first_worker_window_waits_for_the_api_to_start():
    """The worker and the API loading together is the memory peak that ran a
    512 MiB host out of memory after a deploy (ADR 0168): the first window waits
    SINGLE_WORKER_START_DELAY_SECONDS (300 by default), later ones do not."""
    code = _code(ENTRYPOINT)
    loop = code[code.index("windowed_worker() {"):code.index("echo \"securo-single: applying migrations")]
    assert "SINGLE_WORKER_START_DELAY_SECONDS:-300" in loop
    assert loop.index('sleep "$delay"') < loop.index("while true; do")
    assert loop.index('sleep "$delay"') < loop.index("start_worker")

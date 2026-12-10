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
    assert "celery -A app.worker worker --pool solo --beat" in code
    # Started in one place only: a second start would be a second beat.
    starts = [ln for ln in code.splitlines() if ln.strip().startswith("celery ")]
    assert len(starts) == 1
    assert "celery -A app.worker beat" not in code


def test_the_watch_counts_the_worker_and_its_beat_and_stops_the_whole_set():
    """A killed worker leaves its forked beat running; restarting only the worker
    would put a second beat beside it. The watch restarts when either is gone,
    and stops every process of the set before starting again."""
    code = _code(ENTRYPOINT)
    assert '[ "$(worker_processes)" -ge 2 ]' in code
    loop = code[code.index("watch_worker() {"):]
    assert loop.index("stop_worker_processes") < loop.index("celery -A app.worker worker")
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
    pool = int(re.search(r":\s*\"\$\{DB_POOL_SIZE:=(\d+)\}\"", text).group(1))
    overflow = int(re.search(r":\s*\"\$\{DB_MAX_OVERFLOW:=(\d+)\}\"", text).group(1))
    defaults = Settings.model_fields
    assert pool < defaults["db_pool_size"].default
    assert overflow < defaults["db_max_overflow"].default

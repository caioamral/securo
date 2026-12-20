"""The Render Blueprint (ADR 0095) is a file Render reads, so the tests read it.

Render only reports a wrong path or a missing value when a deploy fails; these
catch the mistakes that would: a Dockerfile that moved, a health check on a
route that does not exist, a Redis the web service cannot find, a secret
written into the repository, a setting the app does not know.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.agents.config import AgentSettings
from app.core.config import Settings

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
BLUEPRINT = ROOT / "render.yaml"
GUIDE = ROOT / "docs" / "deploy-render-supabase.md"

SECRETS = {
    "DATABASE_URL",
    "SECRET_KEY",
    "STORAGE_S3_ACCESS_KEY",
    "STORAGE_S3_SECRET_KEY",
    "STORAGE_S3_ENDPOINT_URL",
    "STORAGE_S3_REGION",
}


def _services() -> dict[str, dict]:
    return {s["name"]: s for s in yaml.safe_load(BLUEPRINT.read_text())["services"]}


def _web() -> dict:
    return next(s for s in _services().values() if s["type"] == "web")


def _env() -> dict[str, dict]:
    return {e["key"]: e for e in _web()["envVars"]}


def test_one_free_web_service_and_one_free_redis():
    kinds = sorted(s["type"] for s in _services().values())
    assert kinds == ["keyvalue", "web"]
    assert all(s["plan"] == "free" for s in _services().values())
    # Beat runs inside the image: never more than one instance (ADR 0093).
    assert "numInstances" not in _web() and "scaling" not in _web()


def test_the_web_service_builds_the_single_container_image():
    web = _web()
    assert web["runtime"] == "docker"
    assert (ROOT / web["dockerfilePath"]).resolve() == ROOT / "deploy" / "single" / "Dockerfile"
    assert (ROOT / web["dockerContext"]).resolve() == ROOT


def test_the_health_check_is_the_api_route():
    from app.main import app

    path = _web()["healthCheckPath"]
    assert path == "/api/health"
    assert any(getattr(r, "path", None) == path for r in app.routes)


def test_redis_comes_from_the_blueprints_own_key_value():
    source = _env()["REDIS_URL"]["fromService"]
    target = _services()[source["name"]]
    assert target["type"] == source["type"] == "keyvalue"
    assert source["property"] == "connectionString"
    assert target["ipAllowList"] == []
    assert target["region"] == _web()["region"]


def test_no_secret_is_written_in_the_file():
    env = _env()
    for key in SECRETS:
        entry = env[key]
        assert "value" not in entry, key
        assert entry.get("sync") is False or entry.get("generateValue") is True, key


def test_every_variable_is_a_setting_the_app_reads():
    known = {name.upper() for name in Settings.model_fields}
    known |= {f"AGENTS_{name.upper()}" for name in AgentSettings.model_fields}
    assert set(_env()) <= known


def test_the_fixed_values_are_valid_settings():
    fixed = {k.lower(): e["value"] for k, e in _env().items() if "value" in e and not k.startswith("AGENTS_")}
    # The bucket's name and the S3 keys are asked for at deploy time (sync: false).
    asked = {"storage_s3_bucket": "securo", "storage_s3_endpoint_url": "https://x.storage.supabase.co/storage/v1/s3"}
    values: dict[str, Any] = {**asked, **fixed}
    settings = Settings(_env_file=None, database_url="postgresql+asyncpg://u:p@h/db", **values)
    assert settings.storage_provider == "s3"
    assert settings.registration_enabled is False
    assert settings.trusted_proxy_hops == 1


def test_the_guide_asks_for_every_value_the_blueprint_prompts_for():
    guide = GUIDE.read_text()
    for key, entry in _env().items():
        if entry.get("sync") is False:
            assert f"`{key}`" in guide, key


def test_a_merge_does_not_deploy():
    """Changes are tried locally first and published by hand (the guide's update flow)."""
    assert _web()["autoDeployTrigger"] == "off"
    assert "Manual Deploy" in GUIDE.read_text()

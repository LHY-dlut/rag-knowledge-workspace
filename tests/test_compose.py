"""Render the public Compose files with temporary inputs. No running engine required."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def render(tmp_path_factory):
    work = tmp_path_factory.mktemp("compose")
    docker = shutil.which("docker")
    if (
        not docker
        or subprocess.run(
            [docker, "compose", "version"], cwd=work, capture_output=True, timeout=30
        ).returncode
    ):
        pytest.skip("Docker Compose CLI not installed")
    for name in ("compose.yml", "compose.dev.yml", "compose.acceptance.yml"):
        shutil.copyfile(ROOT / name, work / name)
    (work / "test.env").write_text(
        "MYSQL_PASSWORD=test\nMYSQL_ROOT_PASSWORD=test\n"
        "POSTGRES_PASSWORD=test\nJWT_SECRET=compose-config-test\n"
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("COMPOSE_", "RAG_", "LANGFUSE_", "DASHSCOPE_", "MYSQL_"))
        and k.upper() not in {"POSTGRES_PASSWORD", "JWT_SECRET", "MODEL_PROVIDER"}
    }

    def run(overlay, **options):
        cmd = [
            docker,
            "compose",
            "-p",
            f"inkseek-{overlay}",
            "--env-file",
            "test.env",
            "-f",
            "compose.yml",
        ]
        if overlay != "base":
            cmd.extend(["-f", f"compose.{overlay}.yml"])
        proc = subprocess.run(
            [*cmd, "config", "--format", "json"],
            cwd=work,
            env={**env, **options},
            check=True,
            capture_output=True,
            timeout=30,
        )
        return json.loads(proc.stdout)

    return run


def ports(stack):
    actual = {}
    for name, service in stack["services"].items():
        for item in service.get("ports", []):
            assert item["host_ip"] == "127.0.0.1"
            assert name not in actual, f"duplicate port binding for {name}"
            actual[name] = (int(item["published"]), item["target"])
    return actual


def test_isolated_ports_and_named_volumes(render):
    base, dev, test = (render(overlay) for overlay in ("base", "dev", "acceptance"))
    assert ports(base) == {"frontend": (8080, 80)}
    assert ports(dev) == {
        "frontend": (8080, 80),
        "api": (8000, 8000),
        "mysql": (3307, 3306),
        "postgres": (5433, 5432),
    }
    assert ports(test) == {
        "frontend": (18126, 80),
        "api": (18125, 8000),
        "mysql": (13337, 3306),
        "postgres": (15463, 5432),
    }
    for key in ("mysql_data", "postgres_data", "uploads"):
        assert dev["volumes"][key]["name"] != test["volumes"][key]["name"]
    for stack in (base, dev, test):
        worker = stack["services"]["worker"]
        assert worker["environment"]["WORKER_HEALTH_FILE"] == "/tmp/inkseek-worker-health.json"
        assert (
            worker["environment"]["BUSINESS_DB_URL"]
            == stack["services"]["api"]["environment"]["BUSINESS_DB_URL"]
        )
        assert any(v["target"] == "/app/data" for v in worker["volumes"])
        assert all(v["target"] != "/tmp" for v in worker["volumes"])


@pytest.mark.parametrize(
    "overlay,prefix,http_key",
    [("dev", "RAG_DEV", "RAG_HTTP_PORT"), ("acceptance", "RAG_TEST", "RAG_TEST_HTTP_PORT")],
)
def test_port_overrides_leave_container_ports_unchanged(render, overlay, prefix, http_key):
    settings = {
        http_key: "22100",
        f"{prefix}_API_PORT": "22101",
        f"{prefix}_MYSQL_PORT": "22102",
        f"{prefix}_POSTGRES_PORT": "22103",
    }
    stack = render(overlay, **settings)
    assert ports(stack) == {
        "frontend": (22100, 80),
        "api": (22101, 8000),
        "mysql": (22102, 3306),
        "postgres": (22103, 5432),
    }

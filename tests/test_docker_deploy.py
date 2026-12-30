"""Deploy failure handling with a shell-function Docker stub; no containers or network."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml


DEPLOY_STUB = """
docker() {
    printf '%s\\n' "$*" >> "$DEPLOY_TEST_LOG"
    if [ "$*" = "$DEPLOY_TEST_FAILURE" ]; then return 42; fi
    case "$*" in
        "compose up"*pcbparts-mcp) echo "image layers"; echo "image warnings" >&2 ;;
        inspect*revision*) echo "$DEPLOY_TEST_RUNNING" ;;
        inspect*RestartCount*)
            if [ "$DEPLOY_TEST_RESTARTS" = "yes" ]; then grep -c RestartCount "$DEPLOY_TEST_LOG"; else echo 0; fi ;;
    esac
    return 0
}
sleep() { :; }
"""
CHECK = "exec pcbparts-mcp python /app/scripts/check_server.py"
posix_only = pytest.mark.skipif(os.name == "nt" or not shutil.which("sh"), reason="requires a POSIX shell")


def _deploy(tmp_path, failed="", running="new", restarts="no"):
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/docker-build.yml").read_text(encoding="utf-8"))
    step = next(step for step in workflow["jobs"]["build-and-push"]["steps"]
                if str(step.get("uses", "")).startswith("appleboy/ssh-action"))
    assert step["env"]["DEPLOY_REVISION"] == "${{ github.sha }}" and step["with"]["envs"] == "DEPLOY_REVISION"
    # Run only the service update and cleanup; every Docker command resolves to the stub.
    script = step["with"]["script"]
    script = script[script.index("export COMPOSE_PROFILES=dashboard"):]
    log = tmp_path / "docker.log"
    result = subprocess.run(["sh", "-c", DEPLOY_STUB + script], capture_output=True, text=True,
                            encoding="utf-8", timeout=30, cwd=tmp_path,
                            env={**os.environ, "DEPLOY_TEST_LOG": str(log), "DEPLOY_TEST_FAILURE": failed,
                                 "DEPLOY_TEST_RUNNING": running, "DEPLOY_TEST_RESTARTS": restarts,
                                 "DEPLOY_REVISION": "new"})
    return result, log.read_text(encoding="utf-8").splitlines()


@posix_only
@pytest.mark.parametrize("failed", ["", "compose pull pcbparts-dashboard", "compose up -d pcbparts-dashboard"],
                         ids=["success", "dashboard-pull", "dashboard-start"])
def test_deploy_keeps_the_dashboard_best_effort(tmp_path, failed):
    result, calls = _deploy(tmp_path, failed)
    assert result.returncode == 0, result.stderr
    assert "Deployed successfully!" in result.stdout
    assert calls.index("image prune -f") < calls.index("builder prune -af --max-used-space 10GB") < calls.index(CHECK)


@posix_only
def test_deploy_keeps_the_start_output_on_the_server(tmp_path):
    result, _ = _deploy(tmp_path)
    assert "image" not in result.stdout + result.stderr
    assert "image layers" in (tmp_path / "start.log").read_text(encoding="utf-8")


@posix_only
def test_deploy_requires_the_server_to_start(tmp_path):
    result, calls = _deploy(tmp_path, "compose up -d --remove-orphans pcbparts-mcp")
    assert result.returncode != 0 and "Deployed successfully!" not in result.stdout
    assert "MCP server failed to start; deployment failed." in result.stdout
    assert calls == ["compose pull pcbparts-mcp", "compose up -d --remove-orphans pcbparts-mcp"]


@posix_only
@pytest.mark.parametrize("case, message", [
    ({"failed": CHECK}, "doesn't answer"),
    ({"running": "old"}, "The server runs revision old, not new"),
    ({"restarts": "yes"}, "restarted after it answered"),
], ids=["no-answer", "old-image", "restarts"])
def test_deploy_fails_unless_the_new_server_answers_and_stays_up(tmp_path, case, message):
    result, calls = _deploy(tmp_path, **case)
    assert result.returncode != 0 and "Deployed successfully!" not in result.stdout
    assert message in result.stdout
    assert "image prune -f" in calls

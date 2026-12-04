"""Container and workflow hardening, the half that runs offline (#298, #302).

Dockerfiles drop privileges, cAdvisor is not privileged, alloy has no
Docker socket (it goes through the filtering proxy), every action is pinned
to a commit sha, every workflow declares permissions, workflow inputs never
reach a ``run:`` block by interpolation, Dependabot covers the actions.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit


def _root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    raise RuntimeError("repo root not found")


ROOT = _root()


def test_service_images_drop_to_a_non_root_user() -> None:
    for name in ("api.Dockerfile", "execution.Dockerfile"):
        text = (ROOT / "infrastructure" / "docker" / name).read_text(encoding="utf-8")
        user = [ln for ln in text.splitlines() if ln.startswith("USER ")]
        assert user == ["USER fxvol"], name
        assert text.index("USER fxvol") < text.index("CMD ["), f"{name}: USER must precede CMD"
        assert text.index("uv sync") < text.index("USER fxvol"), f"{name}: install as root, then drop"


def test_obs_profile_runs_without_privilege_or_a_writable_socket() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    svc = compose["services"]
    assert not svc["cadvisor"].get("privileged"), "cadvisor must not be privileged"
    assert all(v.endswith(":ro") for v in svc["cadvisor"]["volumes"]), svc["cadvisor"]["volumes"]
    assert not any("docker.sock" in v for v in svc["alloy"]["volumes"]), "alloy reads through the proxy"
    proxy = svc["docker-socket-proxy"]
    assert proxy["environment"]["CONTAINERS"] == "1" and proxy["environment"]["POST"] == "0"
    # GET-only grants: containers (list, inspect, logs) and networks (Alloy discovery).
    granted = {k for k, v in proxy["environment"].items() if v == "1"}
    assert granted == {"CONTAINERS", "NETWORKS"}, granted
    assert proxy["volumes"] == ["/var/run/docker.sock:/var/run/docker.sock:ro"]
    assert proxy["profiles"] == ["obs"] and proxy["networks"] == ["fxvol-internal"]
    assert "ports" not in proxy
    alloy_cfg = (ROOT / "obs" / "alloy.alloy").read_text(encoding="utf-8")
    # discovery and the log source both go through the proxy
    assert alloy_cfg.count('"tcp://docker-socket-proxy:2375"') == 2
    assert "unix:///var/run/docker.sock" not in alloy_cfg
    assert svc["grafana"]["ports"] == ["127.0.0.1:3000:3000"], "Grafana stays loopback-only"


def test_deploy_refuses_dev_redis_password_and_grafana_without_a_password() -> None:
    deploy = (ROOT / "infrastructure" / "ec2" / "remote-deploy.sh").read_text(encoding="utf-8")
    assert 'if [ -z "${REDIS_PASSWORD}" ]; then' in deploy
    assert "GRAFANA_ADMIN_PASSWORD" in deploy and "GF_AUTH_ANONYMOUS_ENABLED=false" in deploy


_USES = re.compile(r"^\s*uses:\s*(\S+)@(\S+)(\s+#\s*\S+)?\s*$", re.M)


def test_every_action_is_pinned_to_a_commit_sha() -> None:
    unpinned: list[str] = []
    for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        for m in _USES.finditer(wf.read_text(encoding="utf-8")):
            action, ref, comment = m.group(1), m.group(2), m.group(3)
            if action.startswith("./"):
                continue
            if not re.fullmatch(r"[0-9a-f]{40}", ref) or not comment:
                unpinned.append(f"{wf.name}: {action}@{ref}")
    assert unpinned == [], unpinned


def test_every_workflow_declares_permissions_and_inputs_stay_out_of_run_blocks() -> None:
    for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        text = wf.read_text(encoding="utf-8")
        doc = yaml.safe_load(text)
        assert "permissions" in doc, f"{wf.name}: top-level permissions block missing"
        for job in doc["jobs"].values():
            for step in job.get("steps", []):
                run = step.get("run")
                if not run:
                    continue
                assert "${{ inputs." not in run and "${{ github.event." not in run, (
                    f"{wf.name}: pass workflow inputs through env, not into the script"
                )


def test_dependabot_covers_github_actions() -> None:
    cfg = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    ecosystems = {u["package-ecosystem"] for u in cfg["updates"]}
    assert "github-actions" in ecosystems


def test_deploy_role_reads_command_results_in_one_region_only() -> None:
    import json

    policy = json.loads((ROOT / "infrastructure" / "aws" / "deploy-perms.json").read_text(encoding="utf-8"))
    by_sid = {s["Sid"]: s for s in policy["Statement"]}
    assert by_sid["ReadCommandResult"]["Condition"]["StringEquals"]["aws:RequestedRegion"] == "eu-west-1"
    assert by_sid["SendDeployCommand"]["Resource"] != "*"


def test_prometheus_environment_label_follows_the_stack_env() -> None:
    """#346 (audit 08#12): prod series were labelled environment=dev."""
    prom = (ROOT / "obs" / "prometheus.yml").read_text(encoding="utf-8")
    assert "environment: ${FXVOL_ENVIRONMENT}" in prom and "environment: dev" not in prom
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    # Prometheus 3 expands env vars in external labels by default (#415);
    # the v2 feature flag is gone, and the label resolved to `dev` locally.
    assert "prom/prometheus:v3." in compose and "expand-external-labels'" not in compose
    assert "FXVOL_ENVIRONMENT: ${ENV:-dev}" in compose


def test_every_ssm_name_the_deploy_reads_is_in_the_inventory() -> None:
    """#346 (audit 08#11): one inventory, matching what remote-deploy.sh reads."""
    import re

    deploy = (ROOT / "infrastructure" / "ec2" / "remote-deploy.sh").read_text(encoding="utf-8")
    read = set(re.findall(r"ssm /fxvol/prod/([A-Z_]+)", deploy))
    inventory = (ROOT / "docs" / "operations" / "secrets.md").read_text(encoding="utf-8")
    missing = sorted(name for name in read if f"`{name}`" not in inventory and f"`{name}`," not in inventory)
    assert "AUTH_SALT" in read
    assert missing == [], missing


def test_the_log_shipper_selects_containers_by_a_name_every_service_carries() -> None:
    """Alloy used to select on the compose project name, which is the checkout
    folder: `fxvol` on the host. Nothing was shipped from prod and the Logs
    tab listed no container (2026-12-03)."""
    alloy_cfg = (ROOT / "obs" / "alloy.alloy").read_text(encoding="utf-8")
    assert "com.docker.compose.project=" not in alloy_cfg
    assert re.search(r'name\s*=\s*"name"\s*values\s*=\s*\["fxvol-"\]', alloy_cfg)
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    unnamed = sorted(
        name for name, svc in compose["services"].items()
        if not str(svc.get("container_name", "")).startswith("fxvol-")
    )
    assert unnamed == []


# docs/operations/deployment.md, "Memory budget" (audit 08, OPS-06).
HOST_MEMORY_MB = 3800
HOST_SWAP_MB = 2048
MEM_LIMIT_TOTAL_MB = 7324


def _limit_mb(value: object) -> int:
    m = re.fullmatch(r"(\d+)([mg])", str(value).lower())
    assert m, value
    return int(m.group(1)) * (1024 if m.group(2) == "g" else 1)


def test_memory_limits_are_complete_and_their_sum_is_the_documented_one() -> None:
    """A limit bounds one container; nothing bounded their sum, and nothing
    noticed when a new service raised it."""
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert sorted(n for n, s in services.items() if "mem_limit" not in s) == []
    must_run = sum(
        _limit_mb(s["mem_limit"]) for s in services.values()
        if not set(s.get("profiles", [])) & {"obs", "metrics"}
    )
    total = sum(_limit_mb(s["mem_limit"]) for s in services.values())
    assert must_run <= HOST_MEMORY_MB + HOST_SWAP_MB, "the stack the desk needs no longer fits in memory plus swap"
    assert total == MEM_LIMIT_TOTAL_MB, "update docs/operations/deployment.md (Memory budget) with the new total"
    doc = (ROOT / "docs" / "operations" / "deployment.md").read_text(encoding="utf-8")
    assert f"{MEM_LIMIT_TOTAL_MB} MB" in doc and f"{must_run} MB" in doc


def test_the_boot_unit_leaves_the_env_file_to_compose_and_the_deploy_installs_it() -> None:
    """One parser for /opt/fxvol/.env (audit 08, OPS-19): systemd does not read
    it, compose finds it in WorkingDirectory; the deploy keeps the host's unit
    equal to the repo's."""
    unit = (ROOT / "infrastructure" / "ec2" / "fxvol-compose.service").read_text(encoding="utf-8")
    directives = [line for line in unit.splitlines() if line and not line.startswith("#")]
    assert not any(line.startswith("EnvironmentFile") for line in directives)
    assert "WorkingDirectory=/opt/fxvol" in directives
    setup = (ROOT / "infrastructure" / "ec2" / "setup.sh").read_text(encoding="utf-8")
    assert not any(line.startswith("EnvironmentFile") for line in setup.splitlines())
    deploy = (ROOT / "infrastructure" / "ec2" / "remote-deploy.sh").read_text(encoding="utf-8")
    assert "infrastructure/ec2/fxvol-compose.service" in deploy and "systemctl daemon-reload" in deploy


def test_the_deploy_restarts_nginx_when_its_config_file_changed() -> None:
    """A bind-mounted file replaced by tar is a new inode the running
    container does not see: a reload re-read the old text (2026-12-04). The
    deploy compares the container's view with the file and restarts."""
    deploy = (ROOT / "infrastructure" / "ec2" / "remote-deploy.sh").read_text(encoding="utf-8")
    block = deploy.split("nginx_stale=0", 1)[1].split("\nfi\n", 1)[0]
    assert "cmp -s" in block and "/etc/nginx/conf.d/default.conf" in block
    assert "docker compose run --rm --no-deps -T nginx nginx -t" in block
    assert block.index("nginx nginx -t") < block.index("docker compose restart nginx")

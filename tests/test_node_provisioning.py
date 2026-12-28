"""DLQ-115 checks the shipped setup files without installing anything or contacting a node."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SETUPS = sorted(
    path for folder in ("deploy", "scripts")
    for path in (ROOT / folder).rglob("setup-node*.ps1")
)


def test_one_installer_serves_every_node():
    """DLQ-45: eight scripts, one for each node and installer, differed only in the models they pulled."""
    assert [path.relative_to(ROOT).as_posix() for path in SETUPS] == ["deploy/setup-node.ps1"]


def test_the_installer_takes_its_models_from_the_operator():
    source = SETUPS[0].read_text(encoding="utf-8")
    assert "[Parameter(Mandatory = $true)][ValidateNotNullOrEmpty()][string[]]$Models" in source
    assert re.findall(r"^\s*ollama pull (.*)$", source, re.M) == ["$model"]


def run_check(tmp_path, nodes, answering):
    """Run the real script with a stand-in for curl, so nothing leaves this machine."""
    curl = tmp_path / "curl"
    cases = "".join(f'  *"{url}"*) echo \'{{"models":[{{"name":"model:latest"}}]}}\' ;;\n' for url in answering)
    curl.write_text(f'#!/bin/bash\ncase "$*" in\n{cases}  *) exit 7 ;;\nesac\n', encoding="utf-8")
    curl.chmod(0o755)
    env = {"PATH": os.pathsep.join([str(tmp_path), os.path.dirname(sys.executable), "/usr/bin", "/bin"])}
    if nodes is not None:
        env["DAVE_NODES"] = nodes
    return subprocess.run(["/bin/bash", str(ROOT / "deploy" / "check-cluster.sh")],
                          env=env, capture_output=True, text=True, timeout=30)


@pytest.mark.skipif(os.name == "nt", reason="the check is a bash script")
def test_the_cluster_check_reads_its_nodes_from_the_inventory(tmp_path):
    first, second = "http://node-one.example:11434", "http://node-two.example:11434"
    nodes = json.dumps([{"id": "one", "name": "One", "url": first}, {"id": "two", "name": "Two", "url": second + "/"}])
    router = "http://127.0.0.1:8000/health"
    done = run_check(tmp_path, nodes, [first, second, router])
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("ONLINE") == 3 and "model:latest" in done.stdout
    down = run_check(tmp_path, nodes, [first, router])
    assert down.returncode == 1 and "1 of 2 nodes answered" in down.stdout
    assert [line.split()[:2] for line in down.stdout.splitlines()[:2]] == [["one", "ONLINE"], ["two", "OFFLINE"]]
    assert "example" not in done.stdout + done.stderr + down.stdout + down.stderr


@pytest.mark.skipif(os.name == "nt", reason="the check is a bash script")
@pytest.mark.parametrize("nodes", [None, "", "[]", "not json"])
def test_the_cluster_check_says_when_no_node_is_named(tmp_path, nodes):
    refused = run_check(tmp_path, nodes, [])
    assert refused.returncode == 2 and "DAVE_NODES" in refused.stderr


@pytest.mark.parametrize("path", SETUPS, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_setup_keeps_ollama_local_before_install_and_pull(path):
    source = path.read_text(encoding="utf-8")
    assert not re.search(
        r"0\.0\.0\.0|\[::\]|NetFirewall|netsh|Get-NetIPAddress|<THIS_IP>|Stop-Process", source, re.I
    )
    lines = [line.strip() for line in source.splitlines() if not line.lstrip().startswith("#")]
    binding = [
        '$env:OLLAMA_HOST = "127.0.0.1:11434"',
        '[System.Environment]::SetEnvironmentVariable("OLLAMA_HOST", $env:OLLAMA_HOST, "User")',
    ]
    assert [line for line in lines if re.search("OLLAMA_HOST", line, re.I)] == binding
    for install in ("Invoke-WebRequest", "winget install"):
        assert source.index(binding[0]) < source.index(binding[1]) < source.index(install)
    # A previous server can keep its old listener even after the environment changes.
    before_pull = source[:source.index("ollama pull")]
    assert '$ErrorActionPreference = "Stop"' in before_pull
    assert "Get-NetTCPConnection -State Listen" in before_pull
    assert "$_.LocalPort -eq 11434" in before_pull
    assert '$listeners[0].LocalAddress -ne "127.0.0.1"' in before_pull
    assert "throw " in before_pull[before_pull.index("$listeners.Count -ne 1"):]
    assert "deploy/README.md" in source


def test_powershell_can_parse_setup_files_without_running_them():
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if not shell:
        pytest.skip("PowerShell parser unavailable")
    check = """
    $ErrorActionPreference = 'Stop'
    foreach ($path in ([Console]::In.ReadToEnd() | ConvertFrom-Json)) {
        $tokens = $null
        $errors = $null
        [void][System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$tokens, [ref]$errors)
        if ($errors) { throw "$path $errors" }
    }
    """
    subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", check],
        input=json.dumps([str(path) for path in SETUPS]), text=True, check=True, timeout=30,
    )


def test_router_inventory_matches_authenticated_local_forwards():
    guide = (ROOT / "deploy" / "README.md").read_text(encoding="utf-8")
    commands = re.findall(r"^ssh .*", guide, re.M)
    forwards = {}
    for command in commands:
        args = shlex.split(command)
        assert {"-NT", "StrictHostKeyChecking=yes", "ExitOnForwardFailure=yes",
                "PreferredAuthentications=publickey", "IdentitiesOnly=yes", "-i"} <= set(args)
        local, port, remote, target = args[args.index("-L") + 1].split(":")
        assert local == remote == "127.0.0.1"
        assert target == "11434" and port != target and 0 < int(port) <= 65535
        name = args[-1].split("@")[1].split(".")[0]
        forwards[name] = f"http://{local}:{port}"
    assert len(commands) == len(set(forwards.values())) == len(forwards) >= 2
    inventory, = re.findall(r"^export DAVE_NODES='(.+)'$", guide, re.M)
    nodes = json.loads(inventory)
    assert len(nodes) == len(forwards) and all(node["name"] for node in nodes)
    assert {node["id"]: node["url"] for node in nodes} == forwards

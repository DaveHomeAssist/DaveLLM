"""DLQ-115 checks the shipped setup files without installing anything or contacting a node."""
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
NODES = {"gp66", "katana-1", "katana-2", "duncan"}
SETUPS = sorted(
    path for folder in ("deploy", "scripts")
    for path in (ROOT / folder).rglob("setup-node*.ps1")
)


def test_both_sets_of_standalone_installers_are_covered():
    expected = {f"deploy/setup-node-{name}.ps1" for name in NODES}
    expected.update(f"scripts/setup-node-{name.replace('-', '')}.ps1" for name in NODES)
    assert {path.relative_to(ROOT).as_posix() for path in SETUPS} == expected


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
    install = "Invoke-WebRequest" if path.parent.name == "deploy" else "winget install"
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
        forwards[f"node-{name}"] = f"http://{local}:{port}"
    assert len(commands) == len(set(forwards.values())) == len(NODES)
    assert set(forwards) == {f"node-{name}" for name in NODES}
    inventory, = re.findall(r"^export DAVE_NODES='(.+)'$", guide, re.M)
    nodes = json.loads(inventory)
    assert len(nodes) == len(NODES) and all(node["name"] for node in nodes)
    assert {node["id"]: node["url"] for node in nodes} == forwards

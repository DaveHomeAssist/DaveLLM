import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LAUNCHER = REPO / "scripts" / "macos" / "launch-davellm.sh"
INSTALLER = REPO / "scripts" / "macos" / "install-launcher.sh"
WHISPER_INSTALLER = REPO / "scripts" / "macos" / "install-whisper-runtime.sh"


def run_context_settings(
    tmp_path: Path, contents: str | None, *, trusted: bool = True,
    overrides: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    jq = shutil.which("jq")
    if jq is None:
        pytest.skip("launcher validation requires jq")
    if contents is not None:
        (tmp_path / "model-context.json").write_text(contents)
    launcher = LAUNCHER.read_text()
    section = launcher.split("# Model context settings:", 1)[1].split(
        "# End model context settings.", 1
    )[0]
    section = section.split("\n", 1)[1]
    # Run the actual launcher section with portable stand-ins for zsh print and
    # the existing, separately pinned macOS ownership check. No app is started.
    script = r'''
set -euo pipefail
print() {
    if [[ "$1" == "-u2" ]]; then
        shift 2
        printf '%s\n' "$*" >&2
    else
        shift 2
        printf '%s\n' "$*"
    fi
}
private_settings_file() { [[ "$PRIVATE_SETTINGS_OK" == "1" ]]; }
tool_env=()
''' + section + '\nprintf "%s\\n" "${tool_env[@]-}"\n'
    env = {"PATH": os.environ.get("PATH", os.defpath)}
    env.update(DATA_DIR=str(tmp_path), JQ_BIN=jq, PRIVATE_SETTINGS_OK=str(int(trusted)))
    env.update(overrides or {})
    return subprocess.run(
        ["bash", "-c", script], env=env, capture_output=True, text=True,
        check=True, timeout=5,
    )


def test_model_context_settings_preserve_other_model_defaults(tmp_path: Path) -> None:
    result = run_context_settings(tmp_path, json.dumps({
        "max_context": 32768, "default_context": 16384,
        "models": {"qwen3.5:4b": 32768},
    }))
    values = dict(line.split("=", 1) for line in result.stdout.splitlines())
    assert values["DAVE_CHAT_NUM_CTX"] == "32768"
    assert values["DAVE_MODEL_CONTEXT_DEFAULT"] == "16384"
    assert json.loads(values["DAVE_MODEL_CONTEXT_WINDOWS"]) == {"qwen3.5:4b": 32768}
    assert not result.stderr


def test_model_context_environment_overrides_win_individually(tmp_path: Path) -> None:
    overrides = {"DAVE_CHAT_NUM_CTX": "65536", "DAVE_MODEL_CONTEXT_WINDOWS": '{"custom":8192}'}
    result = run_context_settings(tmp_path, json.dumps({
        "max_context": 32768, "default_context": 16384, "models": {},
    }), overrides=overrides)
    values = dict(line.split("=", 1) for line in result.stdout.splitlines())
    assert values == {**overrides, "DAVE_MODEL_CONTEXT_DEFAULT": "16384"}


@pytest.mark.parametrize("contents", [
    "not json", "[]", "{}", '{"secret":"must-not-be-logged"}',
    json.dumps({"max_context": 32768, "default_context": 16384, "models": {}, "extra": 1}),
    json.dumps({"max_context": 4096, "default_context": 4096, "models": {}}),
    json.dumps({"max_context": 32768.5, "default_context": 16384, "models": {}}),
    json.dumps({"max_context": 1048576, "default_context": 16384, "models": {}}),
    json.dumps({"max_context": 32768, "default_context": 65536, "models": {}}),
    json.dumps({"max_context": 32768, "default_context": 16384, "models": []}),
    json.dumps({"max_context": 32768, "default_context": 16384, "models": {"": 8192}}),
    json.dumps({"max_context": 32768, "default_context": 16384, "models": {"m": 65536}}),
    json.dumps({"max_context": 32768, "default_context": 16384, "models": {"m": True}}),
    " " * 16385,
])
def test_invalid_model_context_settings_are_ignored(tmp_path: Path, contents: str) -> None:
    result = run_context_settings(tmp_path, contents)
    assert not result.stdout.strip()
    assert result.stderr == (
        "DaveLLM launcher: ignoring model-context.json "
        "(needs private, valid context limits, under 16 KiB)\n"
    )


def test_missing_and_untrusted_model_context_settings_do_not_apply(tmp_path: Path) -> None:
    assert not run_context_settings(tmp_path, None).stdout.strip()
    settings = json.dumps({"max_context": 32768, "default_context": 16384, "models": {}})
    result = run_context_settings(tmp_path, settings, trusted=False)
    assert not result.stdout.strip()
    assert "ignoring model-context.json" in result.stderr


def test_macos_launcher_uses_keychain_and_live_tailscale_inventory():
    launcher = LAUNCHER.read_text()

    for required in (
        "security",
        "find-generic-password",
        "com.davellm.api-key",
        "tailscale",
        "status --json",
        "resolve_node_ip dominic",
        "resolve_node_ip walter",
        'DAVE_API_KEY="$api_key"',
        'DAVE_NODES="$nodes_json"',
        'DAVE_DATA_DIR="$DATA_DIR"',
        'DAVE_ENABLE_TOOLS="${DAVE_ENABLE_TOOLS:-true}"',
        'DAVE_BACKEND_MANAGED=true',
        '"${REPO_ROOT}/venv/bin/python" -m uvicorn',
    ):
        assert required in launcher

    assert not re.search(r"http://(?!127\.0\.0\.1:11434\b)(?:\d{1,3}\.){3}\d{1,3}:11434", launcher)
    assert "localStorage" not in launcher
    assert "sessionStorage" not in launcher


def run_launcher(
    tmp_path: Path, *arguments: str, peers: tuple[str, ...] = ("dominic", "walter"),
    ollama: bool = True, tailscale: bool = True, key: bool = True,
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Run the whole launcher in zsh, with stand-ins for every program that reaches outside.

    Returns the result and the list of stand-ins that ran, which shows whether anything was started.
    """
    zsh, jq = shutil.which("zsh"), shutil.which("jq")
    if zsh is None or jq is None:
        pytest.skip("running the launcher needs zsh and jq")
    repo, tools, calls = tmp_path / "repo", tmp_path / "tools", tmp_path / "calls"
    for folder in (repo / "scripts/macos", repo / "node_modules/electron", repo / "venv/bin", tools):
        folder.mkdir(parents=True)
    (repo / "package.json").write_text("{}")
    calls.write_text("")
    status = {"Peer": {name: {
        "HostName": name.title(), "Online": True, "TailscaleIPs": ["fd00::1", f"192.0.2.{number}"],
    } for number, name in enumerate(peers, 1)}}
    (tmp_path / "status.json").write_text(json.dumps(status))
    stand_ins = {
        "uname": "echo Darwin",
        "security": "echo the-secret-key" if key else "exit 44",
        "tailscale": f"cat '{tmp_path}/status.json'" if tailscale else "exit 1",
        "curl": "exit 0" if ollama else "exit 28",
        **dict.fromkeys(("npm", "launchctl", "lsof", "scutil", "sleep"), "exit 1"),
    }
    for path, body in [*((tools / name, body) for name, body in stand_ins.items()),
                       (repo / "venv/bin/python", "exit 0")]:
        path.write_text(f"#!/bin/sh\necho {path.name} >> '{calls}'\n{body}\n")
        path.chmod(0o755)
    (tools / "jq").symlink_to(jq)
    launcher = LAUNCHER.read_text()
    path_line = next(line for line in launcher.splitlines() if line.startswith("export PATH="))
    launcher = launcher.replace(path_line, f"export PATH='{tools}:/usr/bin:/bin'")
    launcher = re.sub(r"/(?:usr/)?s?bin/(uname|curl|launchctl|lsof|scutil|sleep)\b", rf"{tools}/\1", launcher)
    script = repo / "scripts/macos/launch-davellm.sh"
    script.write_text(launcher)
    result = subprocess.run(
        [zsh, "-f", str(script), *arguments], capture_output=True, text=True, timeout=20,
        env={"HOME": str(tmp_path / "home"), "USER": "tester"},
    )
    return result, calls.read_text()


def nothing_started(tmp_path: Path, calls: str) -> bool:
    started = {"npm", "launchctl", "python"} & set(calls.split())
    return not started and not (tmp_path / "home").exists()


def test_check_passes_without_starting_anything(tmp_path: Path) -> None:
    result, calls = run_launcher(tmp_path, "--check")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "DaveLLM launcher: dominic is on the tailnet and its Ollama answers",
        "DaveLLM launcher: walter is on the tailnet and its Ollama answers",
        "DaveLLM launcher: check passed; the backend has what it needs to start. Nothing was started",
    ]
    assert not result.stderr
    assert nothing_started(tmp_path, calls)


@pytest.mark.parametrize("peers", [(), ("dominic",), ("walter",), ("duncan",)])
def test_check_names_every_missing_required_peer(tmp_path: Path, peers: tuple[str, ...]) -> None:
    result, calls = run_launcher(tmp_path, "--check", peers=peers)
    assert result.returncode == 1
    for name in ("dominic", "walter"):
        assert (f"Tailscale peer not found: {name}\n" in result.stderr) == (name not in peers)
    assert result.stderr.endswith("check failed; do not restart the backend yet\n")
    assert "check passed" not in result.stdout
    assert nothing_started(tmp_path, calls)


def test_check_reports_a_silent_ollama_which_does_not_stop_a_start(tmp_path: Path) -> None:
    result, calls = run_launcher(tmp_path, "--check", ollama=False)
    assert result.returncode == 0
    assert result.stderr.splitlines() == [
        f"DaveLLM launcher: {name} is on the tailnet, but its Ollama does not answer. "
        "The backend starts anyway, and chats on that node fail" for name in ("dominic", "walter")
    ]
    assert nothing_started(tmp_path, calls)


@pytest.mark.parametrize(("missing", "reason"), [
    ({"tailscale": False}, "Tailscale status is unavailable"),
    ({"key": False}, "Keychain item com.davellm.api-key was not found"),
])
def test_check_stops_at_what_would_stop_a_start(
    tmp_path: Path, missing: dict[str, bool], reason: str,
) -> None:
    result, calls = run_launcher(tmp_path, "--check", **missing)
    assert result.returncode == 1
    assert reason in result.stderr
    assert nothing_started(tmp_path, calls)


def test_check_shows_neither_the_key_nor_an_address(tmp_path: Path) -> None:
    result, _ = run_launcher(tmp_path, "--check", ollama=False)
    assert not re.search(r"the-secret-key|\d+\.\d+\.\d+\.\d+|fd00", result.stdout + result.stderr)


def test_an_unknown_option_starts_nothing(tmp_path: Path) -> None:
    # A misspelled --check must not open the app or start the backend.
    result, calls = run_launcher(tmp_path, "--chek")
    assert result.returncode == 1
    assert "unknown option: --chek" in result.stderr
    assert not calls


def test_a_backend_start_still_ends_while_a_required_peer_is_missing(tmp_path: Path) -> None:
    result, calls = run_launcher(tmp_path, "--backend-only", peers=("dominic",))
    assert result.returncode == 1
    assert result.stderr == "DaveLLM launcher: Tailscale peer not found: walter\n"
    assert nothing_started(tmp_path, calls)


def test_a_backend_start_runs_the_router_when_the_check_passes(tmp_path: Path) -> None:
    result, calls = run_launcher(tmp_path, "--backend-only")
    assert result.returncode == 0, result.stderr
    assert calls.split()[-1] == "python"


def sign_desktop_app(
    tmp_path: Path, *, works: bool = True, signed: bool = False, running: bool = False,
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run the launcher's signing step in zsh on a made up app, with stand-ins for codesign and pgrep."""
    zsh = shutil.which("zsh")
    if zsh is None:
        pytest.skip("running the launcher needs zsh")
    dist = tmp_path / "node_modules/electron/dist"
    app = dist / "Electron.app"
    app.mkdir(parents=True)
    (app / "signature").write_text("valid" if signed else "download")
    tools = tmp_path / "tools"
    tools.mkdir()
    sign = 'printf valid > "$app/signature"' if works else "exit 1"
    (tools / "codesign").write_text(
        '#!/bin/sh\nfor app; do :; done\ncase "$1" in\n'
        '--verify) grep -q valid "$app/signature" ;;\n'
        f"*) {sign} ;;\nesac\n"
    )
    (tools / "pgrep").write_text(f"#!/bin/sh\nexit {0 if running else 1}\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    section = LAUNCHER.read_text().split("# Sign the desktop app:", 1)[1].split("# End sign the desktop app.", 1)[0]
    section = re.sub(r"/usr/bin/(codesign|pgrep)\b", rf"{tools}/\1", "#" + section)
    script = f"set -euo pipefail\nREPO_ROOT='{tmp_path}'\n{section}\nprint -- started\n"
    result = subprocess.run([zsh, "-f", "-c", script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert result.stdout.endswith("started\n"), "signing never keeps the app from starting"
    return result, dist


def test_launcher_signs_the_desktop_app_and_keeps_the_download(tmp_path: Path) -> None:
    result, dist = sign_desktop_app(tmp_path)
    assert "signed the desktop app" in result.stdout
    assert (dist / "Electron.app/signature").read_text() == "valid"
    assert (dist / "Electron.original.app/signature").read_text() == "download"
    assert not (dist / "Electron.signing.app").exists()


@pytest.mark.parametrize("state", [{"signed": True}, {"running": True}])
def test_launcher_leaves_a_signed_or_running_app_alone(tmp_path: Path, state: dict[str, bool]) -> None:
    result, dist = sign_desktop_app(tmp_path, **state)
    assert result.stdout == "started\n"
    assert [path.name for path in dist.iterdir()] == ["Electron.app"]


def test_a_failed_signature_leaves_the_download_in_place(tmp_path: Path) -> None:
    result, dist = sign_desktop_app(tmp_path, works=False)
    assert "could not sign the desktop app" in result.stderr
    assert [path.name for path in dist.iterdir()] == ["Electron.app"]
    assert (dist / "Electron.app/signature").read_text() == "download"


def test_the_signature_is_local_and_changes_nothing_else_on_the_mac() -> None:
    launcher = LAUNCHER.read_text()
    assert launcher.count("--sign -") == 1
    for word in ("spctl", "xattr", "add-trusted-cert", "tccutil", "--entitlements"):
        assert word not in launcher
    # Both happen after the backend is healthy and before the app starts.
    assert launcher.index("$healthy ||") < launcher.index('sign_desktop_app "${REPO_ROOT}') < launcher.index('"$NPM_BIN" start')


@pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS and the downloaded Electron")
def test_the_real_electron_download_gets_a_valid_signature(tmp_path: Path) -> None:
    download = REPO / "node_modules/electron/dist/Electron.app"
    if not download.is_dir():
        pytest.skip("Electron is not downloaded")
    dist = tmp_path / "node_modules/electron/dist"
    dist.mkdir(parents=True)
    subprocess.run(["cp", "-Rp", str(download), str(dist)], check=True)
    check = ["codesign", "--verify", "--deep", "--strict", str(dist / "Electron.app")]
    assert subprocess.run(check, capture_output=True).returncode != 0, "Electron is signed now: is this step still needed?"
    section = LAUNCHER.read_text().split("# Sign the desktop app:", 1)[1].split("# End sign the desktop app.", 1)[0]
    result = subprocess.run(
        ["zsh", "-f", "-c", f"set -euo pipefail\nREPO_ROOT='{tmp_path}'\n#{section}"],
        capture_output=True, text=True, timeout=120,
    )
    assert "signed the desktop app" in result.stdout, result.stderr
    subprocess.run(check, check=True)
    shown = subprocess.run(["codesign", "-dv", str(dist / "Electron.app")], capture_output=True, text=True).stderr
    assert "Identifier=com.github.Electron" in shown
    version = subprocess.run(
        [str(dist / "Electron.app/Contents/MacOS/Electron"), "--version"], capture_output=True, text=True, timeout=60,
    )
    assert version.returncode == 0, version.stderr


def test_macos_launcher_adds_only_a_healthy_optional_duncan_node():
    launcher = LAUNCHER.read_text()

    for required in (
        "resolve_optional_node_ip duncan",
        'select(.Online == true)',
        'ollama_is_healthy "$duncan_url"',
        '"${node_url}/api/tags"',
        '{id: "duncan", name: "Duncan", url: $duncan_url,',
        'profile: {compute: "gpu", model_prompt_token_limits: {"gpt-oss:120b": 2500}}}',
        'if $duncan_node == null then [] else [$duncan_node] end',
        "optional node unavailable: duncan",
        "optional node offline or not found: duncan",
    ):
        assert required in launcher

    assert "resolve_node_ip duncan" not in launcher


@pytest.mark.parametrize(("hostname", "tunnel", "local_healthy", "duncan_ip", "expected"), [
    ("Mickey", False, True, "192.0.2.3", ["dominic", "walter", "duncan", "mickey"]),
    ("Mickey", False, False, "192.0.2.3", ["dominic", "walter", "duncan"]),
    ("Mickey", False, True, "", ["dominic", "walter", "mickey"]),
    ("MacBook-Air", True, True, "192.0.2.3", ["dominic", "walter", "duncan", "mickey"]),
    ("MacBook-Air", True, False, "192.0.2.3", ["dominic", "walter", "duncan"]),
    ("MacBook-Air", False, True, "192.0.2.3", ["dominic", "walter", "duncan"]),
])
def test_macos_launcher_adds_mickey_only_on_healthy_local_or_tunneled_ollama(
    tmp_path: Path, hostname: str, tunnel: bool, local_healthy: bool, duncan_ip: str,
    expected: list[str],
):
    jq = shutil.which("jq")
    if jq is None:
        pytest.skip("launcher validation requires jq")
    probe_log = tmp_path / "loopback-probe"
    section = LAUNCHER.read_text().split('dominic_ip="$(resolve_node_ip dominic)"', 1)[1]
    section = 'dominic_ip="$(resolve_node_ip dominic)"' + section.split("# Optional web search:", 1)[0]
    section = section.replace("/usr/sbin/scutil", "mock_scutil").replace("/usr/bin/curl", "mock_curl")
    script = r'''set -euo pipefail
print() { shift 2; printf '%s\n' "$*" >&2; }
resolve_node_ip() {
    case "$1" in
        dominic) printf '%s\n' 192.0.2.1 ;;
        walter) printf '%s\n' 192.0.2.2 ;;
    esac
}
resolve_optional_node_ip() { printf '%s\n' "$DUNCAN_IP"; }
ollama_is_healthy() { return 0; }
mickey_tunnel_ready() { [[ "$TUNNEL" == 1 ]]; }
mock_scutil() { printf '%s\n' "$TEST_HOSTNAME"; }
mock_curl() {
    printf '%s\n' "$@" > "$PROBE_LOG"
    [[ "$LOCAL_HEALTHY" == 1 ]]
}
''' + section + '\nprintf "%s\n" "$nodes_json"\n'
    result = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, check=True, timeout=5,
        env={**os.environ, "JQ_BIN": jq, "DUNCAN_IP": duncan_ip, "TEST_HOSTNAME": hostname, "TUNNEL": str(int(tunnel)),
             "LOCAL_HEALTHY": str(int(local_healthy)), "PROBE_LOG": str(probe_log)},
    )
    nodes = json.loads(result.stdout)
    assert [node["id"] for node in nodes] == expected
    url = "http://127.0.0.1:21434" if tunnel else "http://127.0.0.1:11434"
    if "mickey" in expected:
        # DLQ-38: the local node says it answers on a GPU, so Auto node ranks it with the GPU nodes.
        assert nodes[-1] == {
            "id": "mickey", "name": "Mickey", "url": url, "profile": {"compute": "gpu"},
        }
    # Dominic is the only CPU node; every other node the launcher lists says gpu.
    assert {node["id"]: node["profile"]["compute"] for node in nodes} == {
        node_id: ("cpu" if node_id == "dominic" else "gpu") for node_id in expected
    }
    if hostname == "Mickey" or tunnel:
        assert probe_log.read_text().splitlines() == [
            "--noproxy", "*", "--fail", "--silent", "--max-time", "4",
            f"{url}/api/tags",
        ]
    else:
        assert not probe_log.exists()
    assert ("optional node unavailable: mickey" in result.stderr) == (not local_healthy)


def test_macos_launcher_enables_tools_but_not_shell_or_roots():
    launcher = LAUNCHER.read_text()

    # Tools are on for the desktop app (overridable); the shell tool and file roots stay opt-in.
    assert 'DAVE_ENABLE_TOOLS="${DAVE_ENABLE_TOOLS:-true}"' in launcher
    assert 'DAVE_ENABLE_EXTENDED_TOOLS="${DAVE_ENABLE_EXTENDED_TOOLS:-true}"' in launcher
    assert "DAVE_ENABLE_SHELL_TOOL" not in launcher
    # Roots come only from the environment or an operator-created file, never a default.
    assert 'tool_env+=("DAVE_TOOL_ROOTS=${tool_roots}")' in launcher
    assert not re.search(r'DAVE_TOOL_ROOTS=["\']?\[', launcher)


def test_macos_launcher_reads_tool_settings_only_from_private_files():
    launcher = LAUNCHER.read_text()

    for required in (
        'tool_roots_file="${DATA_DIR}/tool-roots.json"',
        'toolpack_file="${DATA_DIR}/toolpack.json"',
        '[[ -f "$file" && ! -L "$file" ]] || return 1',
        '[[ "$owner" == "$(/usr/bin/id -u)" ]] && (( (8#$mode & 8#022) == 0 ))',
        'if [[ -z "${DAVE_TOOL_ROOTS:-}" && -e "$tool_roots_file" ]]; then',
        'if [[ -z "${DAVE_TOOLPACK_CONFIG:-}" && -e "$toolpack_file" ]]; then',
        '(.enabled_tools | type) == "array" and (.enabled_tools | length) > 0',
        '<= 65536',
        '"${REPO_ROOT}/venv/bin/python" -m uvicorn',
    ):
        assert required in launcher

    # Settings files carry no secrets, and the launcher reads no token for them.
    assert "TOKEN" not in launcher
    assert not re.search(r"ignoring [^\n]*\$tool_roots|ignoring [^\n]*\$toolpack_config", launcher)


def test_macos_launcher_adds_web_search_only_when_searxng_is_healthy():
    launcher = LAUNCHER.read_text()

    for required in (
        'search_candidate="${DAVE_SEARCH_URL:-http://${dominic_ip}:${DAVE_SEARCH_PORT:-8890}}"',
        '"${search_candidate}/healthz"',
        'search_url="$search_candidate"',
        "optional web search unavailable",
        'DAVE_SEARCH_URL="$search_url"',
    ):
        assert required in launcher
    # The log line never carries the search address.
    assert not re.search(r"unavailable[^\n]*search_(?:url|candidate)", launcher)


def test_macos_installer_generates_a_key_and_one_click_app_without_printing_it():
    installer = INSTALLER.read_text()

    for required in (
        "openssl rand -hex 32",
        "security add-generic-password",
        "osacompile",
        "com.davellm.launcher",
        "codesign --force --deep --sign -",
        "DaveLLM Launcher.app",
        "Launcher Backups",
        "Library/Logs/DaveLLM",
        "Preserved existing Keychain item",
        "com.davellm.backend",
        "RunAtLoad",
        "KeepAlive",
        "backend.error.log",
    ):
        assert required in installer

    assert 'print -- "$generated_key"' not in installer
    assert not re.search(r"http://(?:\d{1,3}\.){3}\d{1,3}:11434", installer)


def test_macos_installer_hands_off_without_waiting_for_the_app():
    installer = INSTALLER.read_text()
    assert '/usr/bin/nohup /bin/zsh ' in installer
    assert ' < /dev/null >> ' in installer
    assert ' 2>&1 &"' in installer


def test_macos_launcher_manages_backend_with_launchd_and_refuses_unknown_listener():
    launcher = LAUNCHER.read_text()
    for required in (
        'SERVICE_LABEL="${DAVE_BACKEND_SERVICE_LABEL:-com.davellm.backend}"',
        '[[ "${1:-}" == "--backend-only" ]]',
        'launchctl bootstrap',
        'launchctl kickstart',
        "refusing to start a duplicate",
        "refusing to replace or duplicate its listener",
        "http://127.0.0.1:8000/health",
        "DAVE_BACKEND_MANAGED=true",
    ):
        assert required in launcher
    assert "launchctl kill" not in launcher
    assert "kill -9" not in launcher


def test_macos_stop_command_unloads_only_the_named_backend_service():
    stop_script = (REPO / "scripts" / "macos" / "stop-backend.sh").read_text()
    assert "com.davellm.backend" in stop_script
    assert 'launchctl bootout "$SERVICE_TARGET"' in stop_script
    assert "kill" not in stop_script


@pytest.mark.skipif(sys.platform != "darwin", reason="requires macOS AppleScript")
def test_installed_applescript_command_returns_while_child_is_alive(tmp_path: Path):
    # Exercise the exact generated AppleScript command, not a lookalike shell.
    # Quoted paths and redirected descriptors are required for an actual handoff.
    runner = tmp_path / "Dave's test runner.sh"
    log = tmp_path / "Dave's launcher.log"
    runner.write_text('#!/bin/zsh\nprint -r -- $$\nexec /bin/sleep 5\n')
    command = next(
        line.strip()[4:-3] for line in INSTALLER.read_text().splitlines()
        if line.strip().startswith("-e 'do shell script ")
    )
    started = time.monotonic()
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", f'set runnerPath to "{runner}"',
             "-e", f'set logPath to "{log}"', "-e", command],
            capture_output=True, text=True, timeout=3, check=True,
        )
        assert time.monotonic() - started < 3
        assert not result.stdout.strip()
        deadline = time.monotonic() + 1
        while (not log.exists() or not log.read_text().strip()) and time.monotonic() < deadline:
            time.sleep(0.02)
        child_pid = int(log.read_text().strip())
        os.kill(child_pid, 0)
    finally:
        if log.exists() and log.read_text().strip():
            try:
                os.kill(int(log.read_text().strip()), signal.SIGTERM)
            except ProcessLookupError:
                pass


def test_macos_whisper_installer_keeps_the_verified_model_out_of_source():
    installer = WHISPER_INSTALLER.read_text()

    for required in (
        "brew",
        "install whisper-cpp",
        "ggml-tiny.en.bin",
        "c78c86eb1a8faa21b369bcd33207cc90d64ae9df",
        "Library/Application Support/DaveLLM",
        "shasum -a 1",
    ):
        assert required in installer

    assert "MODEL_PATH=\"${DAVE_WHISPER_MODEL:-${MODEL_DIR}/ggml-tiny.en.bin}\"" in installer

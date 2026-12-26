"""Cancellable shell process proof uses only a disposable pytest root."""

import asyncio
import ctypes
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from daveharness import CancellationToken, ExecutionContext
import davellm_files
import davellm_shell
from davellm_shell import ShellProcessRunner, prepare_shell_command


def test_shell_command_needs_explicit_root_and_contains_file_operands(tmp_path):
    with pytest.raises(PermissionError, match="DAVE_TOOL_ROOTS"):
        prepare_shell_command("pwd", [])
    with pytest.raises(PermissionError, match="outside"):
        prepare_shell_command("head ../other/sample", [tmp_path])
    with pytest.raises(ValueError, match="whitelisted"):
        prepare_shell_command("sh -c true", [tmp_path])
    target = tmp_path / "sample.txt"
    target.write_text("safe")
    argv, cwd = prepare_shell_command("head -n 1 sample.txt", [tmp_path])
    assert argv[0] == sys.executable and "-I" in argv
    assert json.loads(argv[-1]) == [str(target), target.stat().st_dev, target.stat().st_ino]
    assert cwd == tmp_path
    assert run_prepared(argv, cwd).stdout == b"safe"


def run_prepared(argv, cwd):
    # The legacy handler passes exactly this pair to subprocess.run.
    return subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=5)


@pytest.mark.parametrize("command", ["head box/note", "tail box/note", "wc -c box/note", "ls -l box", "ls"])
def test_prepared_reader_refuses_a_changed_directory(tmp_path, command):
    root = tmp_path / "root"
    box = root / "box"
    box.mkdir(parents=True)
    (box / "note").write_text("first\n")
    argv, cwd = prepare_shell_command(command, [root])
    changed = root if command == "ls" else box
    changed.rename(tmp_path / "saved")
    changed.mkdir()
    (changed / "note").write_text("replacement\n")
    result = run_prepared(argv, cwd)
    assert result.returncode != 0
    assert not result.stdout and b"replacement" not in result.stderr
    assert str(tmp_path).encode() not in result.stderr


@pytest.mark.parametrize("command,expected", [
    ("head -n 1 'a file'", b"one two\n"), ("head -c 3 'a file'", b"one"),
    ("tail -n 1 'a file'", b"three"), ("tail -c 2 'a file'", b"ee"),
    ("tail -n 0 'a file'", b""), ("head -c 0 'a file'", b""),
    ("ls", b"a file\n"), ("ls -a", b".\n..\n.hidden\na file\n"),
])
def test_reader_options_and_implicit_directory(tmp_path, command, expected):
    (tmp_path / "a file").write_bytes(b"one two\nthree")
    (tmp_path / ".hidden").touch()
    result = run_prepared(*prepare_shell_command(command, [tmp_path]))
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, b"")


def test_readers_bound_output_and_keep_counts_and_multiple_inputs(tmp_path):
    first = tmp_path / "one"
    second = tmp_path / "two"
    first.write_bytes(b"x" * 100_000 + b" word\nlast\n")
    second.write_bytes(b"two\n")

    def output(command):
        result = run_prepared(*prepare_shell_command(command, [tmp_path]))
        assert result.returncode == 0, result.stderr
        assert len(result.stdout) <= davellm_shell.SHELL_OUTPUT_LIMIT
        return result.stdout.decode()

    assert output("head one") == "x" * davellm_shell.SHELL_OUTPUT_LIMIT
    assert output("tail -n 1 one") == "last\n"
    assert output("tail -n 1 one two") == f"==> {first} <==\nlast\n\n==> {second} <==\ntwo\n"
    assert output("wc one").split() == ["2", "3", "100011", str(first)]
    assert output("wc -l -w -c one two").split() == [
        "2", "3", "100011", str(first), "1", "1", "4", str(second), "3", "4", "100015", "total",
    ]
    assert output("ls -lh one").strip().endswith(str(first))
    assert output("ls one two").splitlines() == [str(first), str(second)]


def test_prepared_output_fits_at_a_utf8_boundary(tmp_path):
    limit = davellm_shell.SHELL_OUTPUT_LIMIT
    (tmp_path / "sample").write_text("x" * (limit - 1) + "✓", encoding="utf-8")
    result = run_prepared(*prepare_shell_command("head sample", [tmp_path]))
    assert result.returncode == 0 and len(result.stdout) <= limit
    assert result.stdout.decode("utf-8").startswith("x" * (limit - 1))


@pytest.mark.parametrize("command,expected", [("head box/note", b"first"), ("ls box", b"note\n")])
def test_reader_fallback_rechecks_file_and_folder(tmp_path, monkeypatch, command, expected):
    monkeypatch.setattr(davellm_files, "DESCRIPTOR_WALK", False)
    folder = tmp_path / "box"
    folder.mkdir()
    (folder / "note").write_text("first")
    argv, _ = prepare_shell_command(command, [tmp_path])
    name, options, operand = argv[-3:]
    assert davellm_shell._reader_output(name, json.loads(options), [operand]) == expected
    folder.rename(tmp_path / "saved")
    folder.symlink_to(tmp_path / "saved", target_is_directory=True)
    with pytest.raises(OSError):
        davellm_shell._reader_output(name, json.loads(options), [operand])


def test_readers_keep_special_and_protected_inputs_out(tmp_path):
    (tmp_path / ".env").write_text("fixture")
    (tmp_path / "alias").symlink_to(".env")
    (tmp_path / "copy").hardlink_to(tmp_path / ".env")
    names = [".env", "alias", "copy"]
    if hasattr(os, "mkfifo"):
        os.mkfifo(tmp_path / "pipe")
        names.append("pipe")
    for name in names:
        with pytest.raises(PermissionError):
            prepare_shell_command(f"head {name}", [tmp_path])


@pytest.mark.asyncio
async def test_legacy_and_lifecycle_read_the_same_file_in_a_second_root(tmp_path, router_factory):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    note = second / "note"
    note.write_bytes(b"first\nlast\n")
    router, _, _ = router_factory(tools=True, shell=True, tool_roots=[str(first), str(second)])
    context = ExecutionContext(
        run_id="reader", call_id="tail", run_deadline=None, model_deadline=None, tool_deadline=None,
        output_budget_bytes=2000, cancellation=CancellationToken(),
    )
    params = {"command": f"tail -n 1 '{note}'"}
    legacy = router.tool_shell_exec(params)
    lifecycle = await router.tool_shell_exec(params, context)
    assert legacy.status == lifecycle["status"] == "success"
    assert legacy.result == lifecycle["result"] == "last\n"


@pytest.mark.asyncio
async def test_lifecycle_reader_uses_prepared_operand_even_if_parent_changes(tmp_path, monkeypatch):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "sample").write_text("initial")
    other = tmp_path / "other"
    other.mkdir()
    (other / "sample").write_text("replacement")
    context = ExecutionContext(
        run_id="reader", call_id="head", run_deadline=None, model_deadline=None, tool_deadline=None,
        output_budget_bytes=2000, cancellation=CancellationToken(),
    )
    runner = ShellProcessRunner([tmp_path])
    run = runner._run

    async def change_then_run(argv, cwd, context):
        folder.rename(tmp_path / "moved")
        folder.symlink_to(other, target_is_directory=True)
        return await run(argv, cwd, context)

    monkeypatch.setattr(runner, "_run", change_then_run)
    answer = await runner.execute({"command": "head folder/sample"}, context)
    assert answer["status"] == "error"
    assert "replacement" not in str(answer) and str(tmp_path) not in str(answer)


@pytest.mark.asyncio
async def test_process_group_stop_prevents_post_cancel_file_effect(tmp_path):
    runner = ShellProcessRunner([tmp_path])
    target = tmp_path / "late.txt"
    context = ExecutionContext(
        run_id="run_shell", call_id="call_shell", run_deadline=None,
        model_deadline=None, tool_deadline=None, output_budget_bytes=2000,
        cancellation=CancellationToken(),
    )
    child = "import pathlib,time; time.sleep(.5); pathlib.Path(%r).write_text('late')" % str(target)
    script = "import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', %r]); time.sleep(1)" % child
    task = asyncio.create_task(runner._run([sys.executable, "-c", script], Path(tmp_path), context))
    await asyncio.sleep(0.05)
    assert await runner.stop(context) is True
    await task
    await asyncio.sleep(0.55)
    assert not target.exists()


def fake_proc(root, members, mount_options):
    """Write /proc stat files for {pid: (pgid, thread states, leader first)}."""
    if mount_options is not None:
        own = root / str(os.getpid())
        own.mkdir()
        (own / "mounts").write_text(f"proc /proc proc {mount_options} 0 0\n")
        (root / "self").symlink_to(own.name)
    for pid, (pgid, states) in members.items():
        for offset, state in enumerate(states):
            task = root / str(pid) / "task" / str(pid + offset)
            task.mkdir(parents=True)
            (task / "stat").write_text(f"{pid + offset} (sh (x)) {state} 1 {pgid} {pgid} 0 -1\n")
        (root / str(pid) / "stat").write_text(f"{pid} (sh (x)) {states[0]} 1 {pgid} {pgid} 0 -1\n")
    return root


@pytest.mark.parametrize(("members", "mount_options", "expected"), [
    ({9101: (9100, "Z"), 9200: (9200, "R")}, "rw,nosuid", True),
    ({9101: (9100, "Z"), 9102: (9100, "S")}, "rw,nosuid", False),
    ({9101: (9100, "ZD")}, "rw,nosuid", False),
    ({9101: (9100, "Z")}, "rw,hidepid=invisible", False),
    ({9101: (9100, "Z")}, None, False),
    ({9200: (9200, "R")}, "rw,nosuid", False),
], ids=["zombie-only", "live-member", "live-thread", "hidepid", "no-proc", "no-member"])
def test_only_zombie_group_counts_as_exited(tmp_path, monkeypatch, members, mount_options, expected):
    monkeypatch.setattr(davellm_shell, "_PROC", fake_proc(tmp_path, members, mount_options))
    assert davellm_shell._only_zombies_remain(9100) is expected


@pytest.mark.skipif(sys.platform != "linux", reason="child subreaper and /proc are Linux-only")
@pytest.mark.asyncio
async def test_stop_acknowledges_group_held_only_by_unreaped_zombie(tmp_path):
    # Stand in for a container PID 1 that reaps slowly: as child subreaper, this
    # process adopts the killed orphan and leaves it a zombie until reaped below.
    libc = ctypes.CDLL(None, use_errno=True)
    subreaper = 36  # PR_SET_CHILD_SUBREAPER
    if libc.prctl(subreaper, ctypes.c_ulong(1), ctypes.c_ulong(0), ctypes.c_ulong(0), ctypes.c_ulong(0)):
        pytest.skip(f"child subreaper unavailable: errno {ctypes.get_errno()}")
    runner = ShellProcessRunner([tmp_path])
    target = tmp_path / "late.txt"
    pid_file = tmp_path / "orphan.pid"
    context = ExecutionContext(
        run_id="run_zombie", call_id="call_zombie", run_deadline=None,
        model_deadline=None, tool_deadline=None, output_budget_bytes=2000,
        cancellation=CancellationToken(),
    )
    child = "import pathlib,time; time.sleep(.5); pathlib.Path(%r).write_text('late')" % str(target)
    script = (
        "import pathlib,subprocess,sys,time; p = subprocess.Popen([sys.executable, '-c', %r]); "
        "pathlib.Path(%r).write_text(str(p.pid)); time.sleep(1)"
    ) % (child, str(pid_file))
    orphan = None
    try:
        task = asyncio.create_task(runner._run([sys.executable, "-c", script], tmp_path, context))
        for _ in range(500):
            if pid_file.exists() and pid_file.read_text().isdecimal():
                break
            await asyncio.sleep(0.01)
        orphan = int(pid_file.read_text())
        pgid = os.getpgid(orphan)
        assert await runner.stop(context) is True
        await task
        os.killpg(pgid, 0)  # signal 0 alone still sees the group
        _, status = os.waitpid(orphan, 0)
        orphan = None
        assert os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL
        with pytest.raises(ProcessLookupError):
            os.killpg(pgid, 0)
        await asyncio.sleep(0.55)
        assert not target.exists()
    finally:
        libc.prctl(subreaper, ctypes.c_ulong(0), ctypes.c_ulong(0), ctypes.c_ulong(0), ctypes.c_ulong(0))
        if orphan is not None:
            try:
                os.kill(orphan, signal.SIGKILL)
                os.waitpid(orphan, 0)
            except (ProcessLookupError, ChildProcessError):
                pass


@pytest.mark.asyncio
async def test_stop_during_spawn_waits_for_process_and_prevents_late_effect(tmp_path, monkeypatch):
    runner = ShellProcessRunner([tmp_path])
    context = ExecutionContext(
        run_id="spawn_run", call_id="spawn_call", run_deadline=None,
        model_deadline=None, tool_deadline=None, output_budget_bytes=2000,
        cancellation=CancellationToken(),
    )
    started = asyncio.Event()
    release = asyncio.Event()
    real_spawn = asyncio.create_subprocess_exec

    async def held_spawn(*args, **kwargs):
        started.set()
        await release.wait()
        return await real_spawn(*args, **kwargs)

    monkeypatch.setattr(davellm_shell.asyncio, "create_subprocess_exec", held_spawn)
    target = tmp_path / "late-spawn.txt"
    script = "import pathlib,time; time.sleep(.2); pathlib.Path(%r).write_text('late')" % str(target)
    run = asyncio.create_task(runner._run([sys.executable, "-c", script], tmp_path, context))
    await started.wait()
    stopped = asyncio.create_task(runner.stop(context))
    await asyncio.sleep(0)
    release.set()
    assert await stopped is True
    assert (await run)["error"] == "Command cancelled"
    await asyncio.sleep(0.25)
    assert not target.exists()


@pytest.mark.asyncio
async def test_cancelled_invocation_owns_process_spawn(tmp_path, monkeypatch):
    runner = ShellProcessRunner([tmp_path])
    context = ExecutionContext(
        run_id="cancel_run", call_id="cancel_call", run_deadline=None,
        model_deadline=None, tool_deadline=None, output_budget_bytes=2000,
        cancellation=CancellationToken(),
    )
    started = asyncio.Event()
    release = asyncio.Event()
    real_spawn = asyncio.create_subprocess_exec

    async def held_spawn(*args, **kwargs):
        started.set()
        await release.wait()
        return await real_spawn(*args, **kwargs)

    monkeypatch.setattr(davellm_shell.asyncio, "create_subprocess_exec", held_spawn)
    target = tmp_path / "late-cancel.txt"
    script = "import pathlib,time; time.sleep(.2); pathlib.Path(%r).write_text('late')" % str(target)
    run = asyncio.create_task(runner._run([sys.executable, "-c", script], tmp_path, context))
    await started.wait()
    run.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await run
    await asyncio.sleep(0.25)
    assert not target.exists()

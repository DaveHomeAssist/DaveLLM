#!/usr/bin/env python3
"""One SSH job, fixed config/tool argv, bounded JSON stdin and output; no service."""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from davellm_files import open_admitted_file, read_descriptor
from davellm_toolpack import admitted_arguments, bounded_result
from davellm_toolpack_runner import JobRunner


def read_private_config(path: Path) -> bytes:
    """Read the operator's configuration from the one file that was checked.

    The path is opened once, following no link, and the owner, the mode and the link count are read from
    that open file, so a file put in its place afterwards is never the one that is used.
    """
    descriptor = open_admitted_file(path)
    try:
        info = os.fstat(descriptor)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022 or info.st_nlink != 1:
            raise ValueError("The configuration must be a private file of this user")
        return read_descriptor(descriptor, 65536)
    finally:
        os.close(descriptor)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--tool", required=True)
    args = parser.parse_args()
    # POSIX runners kill the entire isolated helper group, including grandchildren.
    # Windows support requires an operator job-object wrapper; fail closed here.
    if os.name != "posix":
        print(json.dumps({"tool": args.tool, "host": socket.gethostname(), "outcome": "failed", "reason": "POSIX watchdog required"}))
        return 1
    try:
        os.setsid()
    except PermissionError:
        if os.getpgrp() != os.getpid():
            return 1  # Never kill a process group that this helper does not own.
    def expired(_signal, _frame):
        os.killpg(os.getpgrp(), signal.SIGKILL)
    signal.signal(signal.SIGALRM, expired)
    signal.signal(signal.SIGXCPU, expired)
    signal.alarm(30)
    runner = None
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (18, 20))
        resource.setrlimit(resource.RLIMIT_FSIZE, (8 * 1024 * 1024, 8 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_AS, (2 * 1024 ** 3, 2 * 1024 ** 3))
        payload = sys.stdin.buffer.read(65537)
        if len(payload) > 65536:
            raise ValueError
        envelope = json.loads(payload)
        admitted_arguments(args.tool, envelope["arguments"])
        config = json.loads(read_private_config(Path(args.config)))
        runner = JobRunner(config, envelope["user"])
        result = runner.execute(args.tool, envelope["arguments"])
        result.update(tool=args.tool, host=socket.gethostname())
        print(bounded_result(result))
        return 0
    except Exception:
        print(json.dumps({"tool": args.tool, "host": socket.gethostname(), "outcome": "unknown" if runner and runner.effect_started else "failed", "reason": "Configured job refused or failed; inspect any dispatched effect"}))
        return 1
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    raise SystemExit(main())

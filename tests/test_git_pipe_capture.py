import os
import subprocess
import sys
import time

import pytest

import davellm_git as git


@pytest.mark.skipif(os.name != "nt", reason="Windows anonymous pipes")
@pytest.mark.parametrize("mode", ["both", "overflow", "timeout"])
def test_windows_pipe_capture(mode):
    script = {
        "both": "import os; os.write(2,b'e'*200000); os.write(1,b'ok')",
        "overflow": "import os; os.write(1,b'a'*200000)",
        "timeout": "import time; time.sleep(15)",
    }[mode]
    with subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        if mode == "timeout":
            with pytest.raises(git.FileToolError, match=git.GIT_TIMED_OUT):
                git._windows_capture(child, time.monotonic() + 0.2, 100)
        else:
            result = git._windows_capture(child, time.monotonic() + 5, 100)
            if mode == "both":
                assert result.stdout == b"ok" and not result.truncated
                assert result.stderr == b"e" * git.GIT_STDERR_BYTES
            else:
                assert result.truncated and result.stdout == b"a" * 100
        assert child.poll() is not None


def test_git_version_through_real_pipes(tmp_path):
    result = git.run_git(("--version",), cwd=tmp_path, deadline=time.monotonic() + 5)
    assert result.returncode == 0 and result.stdout.startswith(b"git version ")

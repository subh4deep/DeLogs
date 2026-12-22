"""Fixed trusted entrypoint executed inside the isolated Python sandbox container."""

import os
import subprocess
import sys

MAX_TEST_BYTES = 131_072
TEST_FILE = "/workspace/test_regression.py"


def main() -> int:
    data = sys.stdin.buffer.read(MAX_TEST_BYTES + 1)
    if not data:
        sys.stderr.write("No test code received on stdin.\n")
        return 2
    if len(data) > MAX_TEST_BYTES:
        sys.stderr.write("Test code exceeds maximum allowed payload size.\n")
        return 2

    with open(TEST_FILE, "wb") as handle:
        handle.write(data)

    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",
        "HOME": "/tmp",
    }
    proc = subprocess.run(
        [
            "pytest",
            "--no-header",
            "-q",
            "-p",
            "no:cacheprovider",
            TEST_FILE,
        ],
        cwd="/workspace",
        env=env,
        check=False,
    )
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())

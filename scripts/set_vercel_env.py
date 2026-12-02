"""Set a single Vercel environment variable, reporting the real error.

Bypasses the shell quoting issues around `vercel env add` on Windows.

Usage:
    python scripts/set_vercel_env.py KEY VALUE [environment]
    python scripts/set_vercel_env.py --list
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def binary() -> str:
    for name in ("vercel", "vercel.cmd", "vc"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("Vercel CLI not found")


def run(args: list[str], input_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        cwd=PROJECT_ROOT,
        input=input_text,
        capture_output=True,
        text=True,
        timeout=180,
    )


def main(argv: list[str]) -> int:
    cli = binary()

    if argv[1:2] == ["--list"]:
        result = run([cli, "env", "ls", "--environment", "production"])
        print(result.stdout or result.stderr)
        return result.returncode

    if len(argv) < 3:
        print(__doc__)
        return 1

    key = argv[1]
    value = argv[2]
    environment = argv[3] if len(argv) > 3 else "production"

    # Remove any existing value so add cannot conflict.
    removed = run([cli, "env", "rm", key, environment, "--yes"])
    print(f"remove {key}: exit {removed.returncode}")

    added = run(
        [cli, "env", "add", key, "--environment", environment, "--yes"],
        input_text=value + "\n",
    )
    print(f"add {key}: exit {added.returncode}")
    if added.stdout.strip():
        print("stdout:", added.stdout.strip()[:600])
    if added.stderr.strip():
        print("stderr:", added.stderr.strip()[:600])
    return added.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

#!/usr/bin/env python3

import json
import os
import pwd
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
STATE = Path.home() / ".local/state/keep-checkouts-fresh"
GIT_TIMEOUT_S = 300


def say(text):
    print(f"== {datetime.now():%F %T} {text}", flush=True)


def git(repo, *args):
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, "", "timed out")


def head(repo):
    return git(repo, "rev-parse", "HEAD").stdout.strip()


def checkouts():
    if sys.platform.startswith("linux"):
        orca = "orca-ide"
    else:
        orca = (
            shutil.which("orca") or "/Applications/Orca.app/Contents/Resources/bin/orca"
        )
    try:
        listing = subprocess.run(
            [orca, "repo", "list", "--json"], capture_output=True, text=True, timeout=30
        ).stdout
        orcas = [repo["path"] for repo in json.loads(listing)["result"]["repos"]]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        orcas = []
    return list(dict.fromkeys(Path(path).resolve() for path in [REPO, *orcas]))


def pull(repo):
    before = head(repo)
    done = git(
        repo,
        "-c",
        "advice.diverging=false",
        "pull",
        "--ff-only",
        "--no-rebase",
        "--quiet",
    )
    if done.returncode:
        return f"not pulled: {' '.join(done.stderr.split())[:200]}"
    after = head(repo)
    return f"{before[:7]}..{after[:7]}" if after != before else ""


def install():
    log = STATE / "install.log"
    say("dotfiles: running install.py")
    with log.open("w") as out:
        code = subprocess.run(
            [
                pwd.getpwuid(os.getuid()).pw_shell,
                "-lic",
                'exec python3 "$0"',
                str(REPO / "install.py"),
            ],
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        ).returncode
    if code:
        say(
            f"dotfiles: install.py failed (exit {code}), output in {log}; rerun it by hand"
        )
    else:
        say("dotfiles: install.py done")


def main():
    STATE.mkdir(parents=True, exist_ok=True)
    said_path = STATE / "said.json"
    try:
        said = json.loads(said_path.read_text())
    except (OSError, ValueError):
        said = {}
    installed = STATE / "installed"
    if not installed.exists():
        installed.write_text(head(REPO))
    for repo in checkouts():
        line = pull(repo)
        if line and line != said.get(str(repo)):
            say(f"{repo.name}: {line}")
        said[str(repo)] = line
    said_path.write_text(
        json.dumps({k: v for k, v in said.items() if v}, indent=2) + "\n"
    )
    at = head(REPO)
    if at and at != installed.read_text():
        installed.write_text(at)
        install()


if __name__ == "__main__":
    main()

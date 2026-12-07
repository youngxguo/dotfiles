#!/usr/bin/env python3
"""Fast-forward this machine's main checkouts, and run install.py when this one moved."""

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
    """This repository's checkout, then the main checkout of every repository
    Orca has on this machine, each once."""
    # On Linux the CLI is orca-ide: a bare orca there is the GNOME screen reader.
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
        orcas = []  # Orca is not installed or not running; the next tick asks again
    return list(dict.fromkeys(Path(path).resolve() for path in [REPO, *orcas]))


def pull(repo):
    """Fast-forward one checkout. Returns what there is to say about it: the
    move, why git refused, or nothing when it was already current."""
    before = head(repo)
    # With pull.rebase set, git refuses a fast-forward over any uncommitted edit.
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
    # launchd and systemd start jobs without the login shell's PATH (nvm's node).
    # launchd kills a job's process group when install.py reloads the job; a
    # new session survives it.
    with log.open("w") as out:
        code = subprocess.run(
            [
                pwd.getpwuid(os.getuid()).pw_shell,
                "-lic",
                'exec "$0"',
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

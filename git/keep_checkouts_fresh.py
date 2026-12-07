#!/usr/bin/env python3
"""Fast-forward this machine's main checkouts, so a change merged on the remote
takes effect here without a hand pull.

install.py links this to ~/.local/bin/keep-checkouts-fresh and runs it every ten
minutes on every machine. The checkouts are this repository's and the main
checkout of every repository Orca has registered here, so the list is one the
person already keeps. A checkout moves only by a fast-forward of the branch it
is on: where git refuses one (local commits, an edit the incoming change
touches, a branch with no upstream) the checkout is left exactly as it is, and
the log says so once.

When this repository's checkout has moved, install.py runs, because a new
skill, setting or job reaches the machine only through it.
"""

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
# A fetch the network never answers must not hold every later tick.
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
    # --no-rebase so a repository's own pull.rebase cannot turn this into more
    # than a fast-forward; git refuses the whole pull, touching nothing, otherwise.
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
    # Through the person's login shell, so install.py finds the tools a hand run
    # finds (a job's PATH has neither nvm's node nor the shell's own additions).
    # In its own session, so it outlives this job when it reloads the job.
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
    # The commit install.py last ran for, on disk so that a tick stopped
    # between its pull and its install leaves the install to the next tick.
    # The first tick starts from where install.py has just set this job up.
    installed = STATE / "installed"
    if not installed.exists():
        installed.write_text(head(REPO))
    for repo in checkouts():
        line = pull(repo)
        # One line when a checkout's state changes, not one every tick it stays stuck.
        if line and line != said.get(str(repo)):
            say(f"{repo.name}: {line}")
        said[str(repo)] = line
    said_path.write_text(
        json.dumps({k: v for k, v in said.items() if v}, indent=2) + "\n"
    )
    at = head(REPO)
    if at and at != installed.read_text():
        # Written before the run: a failed install is logged, not retried.
        installed.write_text(at)
        install()


if __name__ == "__main__":
    main()

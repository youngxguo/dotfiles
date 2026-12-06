#!/usr/bin/env python3
"""Fast-forward this machine's main checkouts, so a change merged on the remote
takes effect here without a hand pull.

install.py links this to ~/.local/bin/keep-checkouts-fresh and runs it every ten
minutes on every machine. The checkouts are this repository's and the main
checkout of every repository Orca has registered here, so the list is one the
person already keeps. A checkout moves only by a fast-forward of its default
branch: one on another branch, with local commits, or with edits the incoming
change touches is left exactly as it is, and the log says so once.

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
            stdin=subprocess.DEVNULL,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            timeout=GIT_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, "", "timed out")


def head(repo):
    return git(repo, "rev-parse", "HEAD").stdout.strip()


def orca_checkouts():
    """The main checkout of every repository Orca has on this machine."""
    # On Linux the CLI is orca-ide: a bare orca there is the GNOME screen reader.
    if sys.platform.startswith("linux"):
        orca = "orca-ide"
    else:
        orca = (
            shutil.which("orca") or "/Applications/Orca.app/Contents/Resources/bin/orca"
        )
    try:
        listing = subprocess.run(
            [orca, "repo", "list", "--json"],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=30,
        ).stdout
        paths = [Path(repo["path"]) for repo in json.loads(listing)["result"]["repos"]]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return []  # Orca is not installed or not running; the next tick asks again
    # A repository on another host, or a folder that is not a clone, has no .git here.
    return [path for path in paths if (path / ".git").exists()]


def checkouts():
    """This repository first, then Orca's, each once."""
    return list(dict.fromkeys(p.resolve() for p in [REPO, *orca_checkouts()]))


def freshen(repo):
    """Fast-forward one checkout. Returns what there is to say about it: the
    move, why it was left alone, or nothing when it was already current."""
    fetch = git(repo, "fetch", "--quiet", "origin")
    if fetch.returncode:
        return f"cannot fetch: {' '.join(fetch.stderr.split())[:200]}"
    default = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if default.returncode:
        git(repo, "remote", "set-head", "origin", "--auto")
        default = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    default = default.stdout.strip()
    branch = git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip()
    if not default or f"origin/{branch}" != default:
        wanted = default.removeprefix("origin/") or "the default branch"
        return f"left alone: on {branch or 'a detached HEAD'}, not {wanted}"
    before = head(repo)
    # git refuses the whole merge, touching nothing, when it is not a
    # fast-forward or a local edit is in the way.
    merge = git(repo, "merge", "--ff-only", "--quiet", default)
    if merge.returncode:
        return f"left alone: {' '.join(merge.stderr.split())[:200]}"
    after = head(repo)
    return f"{before[:7]}..{after[:7]}" if after != before else ""


def install_when_moved(stamp):
    """Run install.py once for each commit this repository's checkout reaches."""
    at = head(REPO)
    if not at or at == stamp.read_text().strip():
        return
    # Stamped before the run: a failed install is logged for a hand run, never
    # retried every ten minutes.
    stamp.write_text(f"{at}\n")
    log = STATE / "install.log"
    say(f"dotfiles: running install.py for {at[:7]}")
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
            stdin=subprocess.DEVNULL,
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
    stamp = STATE / "installed"
    if not stamp.exists():
        # The first tick: install.py has just set this job up, from the commit
        # the checkout is at before anything here moves it.
        stamp.write_text(f"{head(REPO)}\n")
    said_path = STATE / "said.json"
    try:
        said = json.loads(said_path.read_text())
    except (OSError, ValueError):
        said = {}
    for repo in checkouts():
        line = freshen(repo)
        # One line when a checkout's state changes, not one every tick it stays stuck.
        if line and line != said.get(str(repo)):
            say(f"{repo.name}: {line}")
        said[str(repo)] = line
        if repo == REPO.resolve() and line.startswith("cannot fetch"):
            break  # offline: one line for the outage, not one per checkout
    said_path.write_text(
        json.dumps({k: v for k, v in said.items() if v}, indent=2) + "\n"
    )
    install_when_moved(stamp)


if __name__ == "__main__":
    main()

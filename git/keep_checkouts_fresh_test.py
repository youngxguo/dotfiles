import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import keep_checkouts_fresh as fresh  # noqa: E402

GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}


def git(repo, *args):
    done = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


class Remote:
    """A remote with one commit on main, a clone to push more from, and any
    number of checkouts that stand in for a machine's main checkout."""

    def __init__(self, root, name="origin"):
        self.root = root
        self.bare = root / f"{name}.git"
        self.author = root / f"{name}-author"
        subprocess.run(
            ["git", "init", "--quiet", "--bare", "-b", "main", str(self.bare)],
            check=True,
        )
        subprocess.run(
            ["git", "clone", "--quiet", str(self.bare), str(self.author)],
            check=True,
            capture_output=True,
        )
        git(self.author, "checkout", "--quiet", "-b", "main")
        self.push("rules.md", "one\n")

    def push(self, name, text):
        (self.author / name).write_text(text)
        git(self.author, "add", name)
        git(self.author, "commit", "--quiet", "-m", f"change {name}")
        git(self.author, "push", "--quiet", "origin", "main")
        return git(self.author, "rev-parse", "HEAD")

    def checkout(self, name):
        path = self.root / name
        subprocess.run(
            ["git", "clone", "--quiet", str(self.bare), str(path)], check=True
        )
        return path


class GitTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, GIT_ENV)
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory(prefix="dotfiles-fresh-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.remote = Remote(self.root)


class FreshenTest(GitTest):
    def test_a_checkout_behind_its_remote_is_fast_forwarded(self):
        checkout = self.remote.checkout("main-checkout")
        before = git(checkout, "rev-parse", "HEAD")
        merged = self.remote.push("rules.md", "two\n")

        self.assertEqual(fresh.freshen(checkout), f"{before[:7]}..{merged[:7]}")
        self.assertEqual((checkout / "rules.md").read_text(), "two\n")
        self.assertEqual(fresh.freshen(checkout), "")

    def test_an_edit_the_change_does_not_touch_rides_along(self):
        checkout = self.remote.checkout("main-checkout")
        (checkout / "notes.md").write_text("mine\n")
        merged = self.remote.push("rules.md", "two\n")

        self.assertIn(merged[:7], fresh.freshen(checkout))
        self.assertEqual((checkout / "notes.md").read_text(), "mine\n")

    def test_an_edit_the_change_touches_leaves_the_checkout_alone(self):
        checkout = self.remote.checkout("main-checkout")
        before = git(checkout, "rev-parse", "HEAD")
        (checkout / "rules.md").write_text("mine\n")
        self.remote.push("rules.md", "two\n")

        said = fresh.freshen(checkout)
        self.assertTrue(said.startswith("left alone: "), said)
        self.assertIn("rules.md", said)
        self.assertEqual(git(checkout, "rev-parse", "HEAD"), before)
        self.assertEqual((checkout / "rules.md").read_text(), "mine\n")

    def test_a_local_commit_the_remote_lacks_leaves_the_checkout_alone(self):
        checkout = self.remote.checkout("main-checkout")
        (checkout / "notes.md").write_text("mine\n")
        git(checkout, "add", "notes.md")
        git(checkout, "commit", "--quiet", "-m", "local")
        local = git(checkout, "rev-parse", "HEAD")
        self.assertEqual(fresh.freshen(checkout), "")  # ahead only: nothing to pull

        self.remote.push("rules.md", "two\n")
        self.assertTrue(fresh.freshen(checkout).startswith("left alone: "))
        self.assertEqual(git(checkout, "rev-parse", "HEAD"), local)

    def test_another_branch_leaves_the_checkout_alone(self):
        checkout = self.remote.checkout("main-checkout")
        git(checkout, "checkout", "--quiet", "-b", "me/thing")
        before = git(checkout, "rev-parse", "HEAD")
        self.remote.push("rules.md", "two\n")

        self.assertEqual(fresh.freshen(checkout), "left alone: on me/thing, not main")
        self.assertEqual(git(checkout, "rev-parse", "HEAD"), before)
        self.assertEqual(git(checkout, "rev-parse", "main"), before)

    def test_a_remote_that_does_not_answer_is_said_not_raised(self):
        checkout = self.remote.checkout("main-checkout")
        git(checkout, "remote", "set-url", "origin", str(self.root / "gone.git"))
        self.assertTrue(fresh.freshen(checkout).startswith("cannot fetch: "))

    def test_a_clone_with_no_recorded_default_branch_asks_the_remote(self):
        checkout = self.remote.checkout("main-checkout")
        git(checkout, "remote", "set-head", "origin", "--delete")
        merged = self.remote.push("rules.md", "two\n")
        self.assertIn(merged[:7], fresh.freshen(checkout))


class TickTest(GitTest):
    def tick(self, dotfiles, others):
        out = io.StringIO()
        with (
            mock.patch.object(fresh, "REPO", dotfiles),
            mock.patch.object(fresh, "STATE", self.root / "state"),
            mock.patch.object(fresh, "orca_checkouts", return_value=others),
            mock.patch.object(fresh, "install_when_moved"),
            contextlib.redirect_stdout(out),
        ):
            fresh.main()
        return [line.split(" ", 3)[3] for line in out.getvalue().splitlines()]

    def test_every_checkout_moves_and_a_quiet_tick_says_nothing(self):
        dotfiles = self.remote.checkout("dotfiles")
        work = Remote(self.root, "work")
        other = work.checkout("product")
        a = self.remote.push("rules.md", "two\n")
        b = work.push("rules.md", "two\n")

        said = self.tick(dotfiles, [other, dotfiles])
        self.assertEqual(len(said), 2, said)
        self.assertTrue(said[0].startswith("dotfiles: ") and a[:7] in said[0], said)
        self.assertTrue(said[1].startswith("product: ") and b[:7] in said[1], said)
        self.assertEqual(self.tick(dotfiles, [other]), [])

    def test_a_stuck_checkout_is_said_once_until_it_changes(self):
        dotfiles = self.remote.checkout("dotfiles")
        work = Remote(self.root, "work")
        other = work.checkout("product")
        git(other, "checkout", "--quiet", "-b", "me/thing")

        stuck = ["product: left alone: on me/thing, not main"]
        self.assertEqual(self.tick(dotfiles, [other]), stuck)
        self.assertEqual(self.tick(dotfiles, [other]), [])
        git(other, "checkout", "--quiet", "main")
        self.assertEqual(self.tick(dotfiles, [other]), [])
        git(other, "checkout", "--quiet", "me/thing")
        self.assertEqual(self.tick(dotfiles, [other]), stuck)

    def test_offline_says_one_line_and_leaves_the_rest_for_the_next_tick(self):
        dotfiles = self.remote.checkout("dotfiles")
        work = Remote(self.root, "work")
        other = work.checkout("product")
        work.push("rules.md", "two\n")
        url = git(dotfiles, "remote", "get-url", "origin")
        git(dotfiles, "remote", "set-url", "origin", str(self.root / "gone.git"))

        said = self.tick(dotfiles, [other])
        self.assertEqual(len(said), 1, said)
        self.assertTrue(said[0].startswith("dotfiles: cannot fetch: "), said)
        self.assertEqual(self.tick(dotfiles, [other]), [])

        git(dotfiles, "remote", "set-url", "origin", url)
        said = self.tick(dotfiles, [other])
        self.assertEqual(len(said), 1, said)
        self.assertTrue(said[0].startswith("product: "), said)


class InstallTest(GitTest):
    def tick(self, dotfiles, code=0):
        out = io.StringIO()
        shell = mock.Mock(return_value=mock.Mock(returncode=code))
        real = subprocess.run

        def run(cmd, **kwargs):
            return real(cmd, **kwargs) if cmd[0] == "git" else shell(cmd, **kwargs)

        with (
            mock.patch.object(fresh, "REPO", dotfiles),
            mock.patch.object(fresh, "STATE", self.root / "state"),
            mock.patch.object(fresh, "orca_checkouts", return_value=[]),
            mock.patch.object(fresh.subprocess, "run", run),
            contextlib.redirect_stdout(out),
        ):
            fresh.main()
        return shell, [line.split(" ", 3)[3] for line in out.getvalue().splitlines()]

    def test_the_first_tick_records_where_the_checkout_is_and_installs_nothing(self):
        dotfiles = self.remote.checkout("dotfiles")
        shell, said = self.tick(dotfiles)
        shell.assert_not_called()
        self.assertEqual(said, [])

    def test_a_first_tick_that_pulls_installs_what_it_pulled(self):
        dotfiles = self.remote.checkout("dotfiles")
        self.remote.push("rules.md", "two\n")
        shell, _ = self.tick(dotfiles)
        shell.assert_called_once()

    def test_a_moved_checkout_runs_the_installer_once(self):
        dotfiles = self.remote.checkout("dotfiles")
        self.tick(dotfiles)
        merged = self.remote.push("rules.md", "two\n")

        shell, said = self.tick(dotfiles)
        (cmd,), kwargs = shell.call_args
        self.assertEqual(cmd[1:], ["-lic", 'exec "$0"', str(dotfiles / "install.py")])
        self.assertTrue(os.access(cmd[0], os.X_OK), cmd[0])
        # Its own session: it outlives this job when it reloads the job.
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(
            said[1:],
            [
                f"dotfiles: running install.py for {merged[:7]}",
                "dotfiles: install.py done",
            ],
        )

        shell, said = self.tick(dotfiles)
        shell.assert_not_called()
        self.assertEqual(said, [])

    def test_a_failed_install_is_said_and_not_retried(self):
        dotfiles = self.remote.checkout("dotfiles")
        self.tick(dotfiles)
        self.remote.push("rules.md", "two\n")

        _, said = self.tick(dotfiles, code=3)
        self.assertIn("install.py failed (exit 3)", said[-1])
        self.assertIn(str(self.root / "state/install.log"), said[-1])
        shell, said = self.tick(dotfiles)
        shell.assert_not_called()
        self.assertEqual(said, [])

    def test_a_commit_made_by_hand_runs_the_installer_too(self):
        dotfiles = self.remote.checkout("dotfiles")
        self.tick(dotfiles)
        (dotfiles / "notes.md").write_text("mine\n")
        git(dotfiles, "add", "notes.md")
        git(dotfiles, "commit", "--quiet", "-m", "local")

        shell, _ = self.tick(dotfiles)
        shell.assert_called_once()


class OrcaCheckoutsTest(unittest.TestCase):
    def test_keeps_the_clones_on_this_machine(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-fresh-test-") as tmp:
            here = Path(tmp) / "here"
            (here / ".git").mkdir(parents=True)
            folder = Path(tmp) / "folder"
            folder.mkdir()
            repos = [{"path": str(here)}, {"path": str(folder)}, {"path": "/srv/far"}]
            listing = json.dumps({"ok": True, "result": {"repos": repos}})
            done = mock.Mock(return_value=mock.Mock(stdout=listing))
            with mock.patch.object(fresh.subprocess, "run", done):
                self.assertEqual(fresh.orca_checkouts(), [here])
            self.assertEqual(done.call_args.args[0][1:], ["repo", "list", "--json"])

    def test_no_orca_means_no_extra_checkouts(self):
        for answer in (
            mock.Mock(side_effect=FileNotFoundError),
            mock.Mock(side_effect=subprocess.TimeoutExpired("orca", 30)),
            mock.Mock(return_value=mock.Mock(stdout="")),
            mock.Mock(return_value=mock.Mock(stdout='{"ok": false, "error": "x"}')),
        ):
            with mock.patch.object(fresh.subprocess, "run", answer):
                self.assertEqual(fresh.orca_checkouts(), [])


if __name__ == "__main__":
    unittest.main()

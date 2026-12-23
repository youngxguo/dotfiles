import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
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


class PullTest(GitTest):
    def test_a_checkout_behind_its_remote_is_fast_forwarded(self):
        checkout = self.remote.checkout("main-checkout")
        before = git(checkout, "rev-parse", "HEAD")
        merged = self.remote.push("rules.md", "two\n")

        self.assertEqual(fresh.pull(checkout), f"{before[:7]}..{merged[:7]}")
        self.assertEqual((checkout / "rules.md").read_text(), "two\n")
        self.assertEqual(fresh.pull(checkout), "")

    def test_an_edit_the_change_does_not_touch_rides_along(self):
        checkout = self.remote.checkout("main-checkout")
        git(checkout, "config", "pull.rebase", "true")
        (checkout / "notes.md").write_text("mine\n")
        merged = self.remote.push("rules.md", "two\n")

        self.assertIn(merged[:7], fresh.pull(checkout))
        self.assertEqual((checkout / "notes.md").read_text(), "mine\n")

    def test_an_edit_the_change_touches_leaves_the_checkout_alone(self):
        checkout = self.remote.checkout("main-checkout")
        before = git(checkout, "rev-parse", "HEAD")
        (checkout / "rules.md").write_text("mine\n")
        self.remote.push("rules.md", "two\n")

        said = fresh.pull(checkout)
        self.assertTrue(said.startswith("not pulled: "), said)
        self.assertIn("rules.md", said)
        self.assertEqual(git(checkout, "rev-parse", "HEAD"), before)
        self.assertEqual((checkout / "rules.md").read_text(), "mine\n")

    def test_a_local_commit_the_remote_lacks_leaves_the_checkout_alone(self):
        checkout = self.remote.checkout("main-checkout")
        git(checkout, "config", "pull.rebase", "true")
        (checkout / "notes.md").write_text("mine\n")
        git(checkout, "add", "notes.md")
        git(checkout, "commit", "--quiet", "-m", "local")
        local = git(checkout, "rev-parse", "HEAD")
        self.assertEqual(fresh.pull(checkout), "")

        self.remote.push("rules.md", "two\n")
        self.assertEqual(
            fresh.pull(checkout),
            "not pulled: fatal: Not possible to fast-forward, aborting.",
        )
        self.assertEqual(git(checkout, "rev-parse", "HEAD"), local)

    def test_a_branch_with_no_upstream_leaves_the_checkout_alone(self):
        checkout = self.remote.checkout("main-checkout")
        git(checkout, "checkout", "--quiet", "-b", "me/thing")
        before = git(checkout, "rev-parse", "HEAD")
        self.remote.push("rules.md", "two\n")

        said = fresh.pull(checkout)
        self.assertTrue(said.startswith("not pulled: There is no tracking"), said)
        self.assertEqual(git(checkout, "rev-parse", "HEAD"), before)
        self.assertEqual(git(checkout, "rev-parse", "main"), before)

    def test_a_remote_that_does_not_answer_is_said_not_raised(self):
        checkout = self.remote.checkout("main-checkout")
        git(checkout, "remote", "set-url", "origin", str(self.root / "gone.git"))
        self.assertTrue(fresh.pull(checkout).startswith("not pulled: "))


class TickTest(GitTest):
    def setUp(self):
        super().setUp()
        update = mock.patch.object(fresh, "update_claude")
        update.start()
        self.addCleanup(update.stop)

    def tick(self, dotfiles, others=(), code=0):
        out = io.StringIO()
        shell = mock.Mock(return_value=mock.Mock(returncode=code))
        listing = json.dumps({"result": {"repos": [{"path": str(p)} for p in others]}})
        orca = mock.Mock(return_value=mock.Mock(stdout=listing))
        real = subprocess.run

        def run(cmd, **kwargs):
            if cmd[0] == "git":
                return real(cmd, **kwargs)
            return orca(cmd, **kwargs) if cmd[1:2] == ["repo"] else shell(cmd, **kwargs)

        with (
            mock.patch.object(fresh, "REPO", dotfiles),
            mock.patch.object(fresh, "STATE", self.root / "state"),
            mock.patch.object(fresh.subprocess, "run", run),
            contextlib.redirect_stdout(out),
        ):
            fresh.main()
        self.assertEqual(orca.call_args.args[0][1:], ["repo", "list", "--json"])
        return shell, [line.split(" ", 3)[3] for line in out.getvalue().splitlines()]

    def test_every_checkout_moves_and_a_quiet_tick_says_nothing(self):
        dotfiles = self.remote.checkout("dotfiles")
        work = Remote(self.root, "work")
        other = work.checkout("product")
        a = self.remote.push("rules.md", "two\n")
        b = work.push("rules.md", "two\n")

        _, said = self.tick(dotfiles, [other, dotfiles])
        self.assertEqual(len(said), 4, said)
        self.assertTrue(said[0].startswith("dotfiles: ") and a[:7] in said[0], said)
        self.assertTrue(said[1].startswith("product: ") and b[:7] in said[1], said)
        self.assertEqual(self.tick(dotfiles, [other])[1], [])

    def test_a_stuck_checkout_is_said_once_until_it_changes(self):
        dotfiles = self.remote.checkout("dotfiles")
        other = Remote(self.root, "work").checkout("product")
        git(other, "checkout", "--quiet", "--detach")

        stuck = self.tick(dotfiles, [other])[1]
        self.assertEqual(len(stuck), 1, stuck)
        self.assertTrue(stuck[0].startswith("product: not pulled: "), stuck)
        self.assertEqual(self.tick(dotfiles, [other])[1], [])
        git(other, "checkout", "--quiet", "main")
        self.assertEqual(self.tick(dotfiles, [other])[1], [])
        git(other, "checkout", "--quiet", "--detach")
        self.assertEqual(self.tick(dotfiles, [other])[1], stuck)

    def test_without_orca_this_repository_is_still_pulled(self):
        dotfiles = self.remote.checkout("dotfiles")
        merged = self.remote.push("rules.md", "two\n")
        out = io.StringIO()
        with (
            mock.patch.object(fresh, "REPO", dotfiles),
            mock.patch.object(fresh, "STATE", self.root / "state"),
            mock.patch.object(fresh.shutil, "which", return_value="/no/such/orca"),
            mock.patch.object(fresh.sys, "platform", "darwin"),
            mock.patch.object(fresh, "install"),
            contextlib.redirect_stdout(out),
        ):
            fresh.main()
        self.assertIn(merged[:7], out.getvalue())

    def test_a_tick_that_moves_nothing_installs_nothing(self):
        dotfiles = self.remote.checkout("dotfiles")
        shell, said = self.tick(dotfiles)
        shell.assert_not_called()
        self.assertEqual(said, [])

    def test_a_moved_checkout_runs_the_installer_once(self):
        dotfiles = self.remote.checkout("dotfiles")
        self.remote.push("rules.md", "two\n")

        shell, said = self.tick(dotfiles)
        (cmd,), kwargs = shell.call_args
        self.assertEqual(
            cmd[1:], ["-lic", 'exec python3 "$0"', str(dotfiles / "install.py")]
        )
        self.assertTrue(os.access(cmd[0], os.X_OK), cmd[0])
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(
            said[1:], ["dotfiles: running install.py", "dotfiles: install.py done"]
        )

        shell, said = self.tick(dotfiles)
        shell.assert_not_called()
        self.assertEqual(said, [])

    def test_a_tick_stopped_after_its_pull_leaves_the_install_to_the_next(self):
        dotfiles = self.remote.checkout("dotfiles")
        other = Remote(self.root, "work").checkout("product")
        self.tick(dotfiles, [other])
        self.remote.push("rules.md", "two\n")
        pull = fresh.pull

        def stopped_at_the_next_checkout(repo):
            if repo != dotfiles:
                raise KeyboardInterrupt
            return pull(repo)

        with (
            mock.patch.object(fresh, "pull", stopped_at_the_next_checkout),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.tick(dotfiles, [other])

        shell, said = self.tick(dotfiles, [other])
        shell.assert_called_once()
        self.assertEqual(said[-1], "dotfiles: install.py done")

    def test_the_installer_runs_without_being_executable(self):
        dotfiles = self.remote.checkout("dotfiles")
        ran = self.root / "ran"
        script = dotfiles / "install.py"
        script.write_text(f"import sys\nopen({str(ran)!r}, 'w').write(sys.argv[0])\n")
        self.assertFalse(os.access(script, os.X_OK))
        state = self.root / "state"
        state.mkdir()
        out = io.StringIO()
        with (
            mock.patch.object(fresh, "REPO", dotfiles),
            mock.patch.object(fresh, "STATE", state),
            mock.patch.object(
                fresh.pwd, "getpwuid", return_value=mock.Mock(pw_shell="/bin/sh")
            ),
            contextlib.redirect_stdout(out),
        ):
            fresh.install()

        self.assertIn("install.py done", out.getvalue())
        self.assertEqual(ran.read_text(), str(script))

    def test_a_failed_install_is_said_and_not_retried(self):
        dotfiles = self.remote.checkout("dotfiles")
        self.remote.push("rules.md", "two\n")

        _, said = self.tick(dotfiles, code=3)
        self.assertIn("install.py failed (exit 3)", said[-1])
        self.assertIn(str(self.root / "state/install.log"), said[-1])
        shell, said = self.tick(dotfiles)
        shell.assert_not_called()
        self.assertEqual(said, [])


class ClaudeUpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dotfiles-fresh-test-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.logins = [self.home / ".claude", self.home / ".claude-two"]
        self.version, self.update_code, self.calls = "1", 0, []

    def check(self, day):
        def run(cmd, **kwargs):
            self.calls.append((cmd[1], kwargs["env"].get("CLAUDE_CONFIG_DIR")))
            code = self.update_code if cmd[1] == "update" else 0
            return mock.Mock(returncode=code, stdout=self.version, stderr="offline")

        out, self.calls = io.StringIO(), []
        with (
            mock.patch.object(fresh, "STATE", self.home),
            mock.patch.object(fresh.Path, "home", return_value=self.home),
            mock.patch.object(fresh, "claude_config_dirs", return_value=self.logins),
            mock.patch.object(fresh.shutil, "which", return_value="claude"),
            mock.patch.object(fresh, "datetime") as clock,
            mock.patch.object(fresh.subprocess, "run", run),
            mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "/some/login"}),
            contextlib.redirect_stdout(out),
        ):
            clock.now.return_value = datetime(2026, 12, day)
            fresh.update_claude()
        return out.getvalue()

    def test_updates_once_a_day_and_starts_each_login_on_a_new_version(self):
        starts = [("-p", None), ("-p", str(self.logins[1]))]
        checks = [("update", None), ("--version", None)]
        self.assertIn("claude: now 1", self.check(1))
        self.assertEqual(self.calls, checks + starts)
        self.check(1)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.check(2), "")
        self.assertEqual(self.calls, checks)
        self.version = "2"
        self.assertIn("claude: now 2", self.check(3))
        self.assertEqual(self.calls, checks + starts)

    def test_a_failed_update_is_said_and_waits_for_the_next_day(self):
        self.check(1)
        self.update_code = 1
        self.assertIn("claude: not updated: offline", self.check(2))
        self.check(2)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()

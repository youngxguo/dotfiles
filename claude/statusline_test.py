import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).with_name("statusline-command.sh")


def setUpModule():
    patcher = mock.patch.dict(os.environ)
    patcher.start()
    os.environ.pop("CLAUDE_CONFIG_DIR", None)
    unittest.addModuleCleanup(patcher.stop)


class StatuslineTest(unittest.TestCase):
    def statusline(self, root, config_dir, **payload):
        result = subprocess.run(
            ["sh", str(SCRIPT)],
            input=json.dumps(
                {
                    "model": {"display_name": "Fable 5.1"},
                    "transcript_path": str(config_dir / "projects/test.jsonl"),
                    "workspace": {"current_dir": str(root)},
                    **payload,
                }
            ),
            text=True,
            check=True,
            capture_output=True,
            env={
                **os.environ,
                "HOME": str(root / "home"),
                "XDG_CONFIG_HOME": str(root / "xdg"),
            },
        )
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_every_login_gets_a_label_and_a_color(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for name, label, color in (
                (".claude", "c1", 34),
                (".claude7", "c7", 95),
                (".claude8", "c8", 34),
                (".claude1000", "c1000", 35),
            ):
                with self.subTest(login=name):
                    self.assertTrue(
                        self.statusline(root, root / name).startswith(
                            f"\033[01;{color}m{label}\033[00m"
                        )
                    )
            self.assertIn("m.claude-é\033", self.statusline(root, root / ".claude-é"))

    def test_label_is_the_cseat_seat_name(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config_dir = root / ".claude-work"
            config_dir.mkdir()
            cseat_config = root / "xdg/cseat/config.toml"
            cseat_config.parent.mkdir(parents=True)
            cseat_config.write_text(
                f'[seats.yc1]\ndir = "{config_dir}"\n', encoding="utf-8"
            )
            self.assertIn("myc1\033", self.statusline(root, config_dir))

    def test_shows_account_email_model_branch_and_context(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(
                ["git", "-C", str(root), "checkout", "-q", "-b", "feature"], check=True
            )
            subprocess.run(
                [
                    *("git", "-C", str(root)),
                    *("-c", "user.name=test", "-c", "user.email=test@example.com"),
                    *("commit", "-q", "--allow-empty", "-m", "initial"),
                ],
                check=True,
            )
            config_dir = root / ".claude8"
            config_dir.mkdir()
            (config_dir / ".claude.json").write_text(
                json.dumps({"oauthAccount": {"emailAddress": "young@example.com"}}),
                encoding="utf-8",
            )
            line = self.statusline(
                root, config_dir, context_window={"used_percentage": 42}
            )
            for part in ("young@example.com", "Fable 5.1", " feature", "ctx:42%"):
                self.assertIn(part, line)


if __name__ == "__main__":
    unittest.main()

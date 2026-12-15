import json
import os
import plistlib
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

import install


def setUpModule():
    patcher = mock.patch.dict(os.environ)
    patcher.start()
    os.environ.pop("CLAUDE_CONFIG_DIR", None)
    unittest.addModuleCleanup(patcher.stop)


class RepoHooksInstallTest(unittest.TestCase):
    def test_installs_hooks_in_repo_not_callers_directory(self):
        with (
            mock.patch.object(install, "VERIFY_MODE", False),
            mock.patch.object(install, "install_package") as package,
            mock.patch.object(install, "command_exists", return_value=True),
            mock.patch.object(install.subprocess, "run") as run,
        ):
            install.install_repo_hooks()
        package.assert_called_once_with("pre-commit")
        run.assert_called_once_with(
            ["pre-commit", "install"], cwd=install.REPO_ROOT, check=True
        )


class ConfigOwnershipTest(unittest.TestCase):
    def test_retired_links_prune_only_unchanged_repo_links(self):
        with (
            tempfile.TemporaryDirectory() as tmpdir,
            mock.patch.object(install, "managed_links") as managed,
        ):
            root = Path(tmpdir)
            home = root / "home"
            source = root / "repo-config"
            source.touch()
            retired, replaced, active = (
                home / name for name in ("old", "local", "new")
            )
            managed.return_value = [
                ("config", source, target) for target in (retired, replaced, active)
            ]

            with mock.patch.object(install, "HOME", home):
                install.apply_links(install.links_for("config"))
                install.reconcile_repo_links()
                replaced.unlink()
                replaced.write_text("local")
                removed_source = root / "removed-config"
                source.rename(removed_source)
                managed.return_value = [("config", removed_source, active)]
                install.apply_links(install.links_for("config"))
                install.reconcile_repo_links()
                install.reconcile_repo_links()

            self.assertFalse(retired.is_symlink())
            self.assertEqual(replaced.read_text(), "local")
            self.assertEqual(active.resolve(), removed_source.resolve())

    def test_retired_settings_keep_local_changes_and_unmanaged_hook_events(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            target = home / ".claude/settings.json"
            target.parent.mkdir()
            target.write_text('{"theme":"local","hooks":{"SessionStart":[]}}')
            original = {
                "model": "example",
                "statusLine": {"type": "command"},
                "hooks": {"Stop": []},
            }
            keys = ("model", "statusLine")

            with mock.patch.object(install, "HOME", home):
                install.merge_claude_settings_into(original, target, keys)
                settings = json.loads(target.read_text())
                settings["model"] = "locally changed"
                target.write_text(json.dumps(settings))
                install.merge_claude_settings_into({}, target, keys)
                after = target.read_bytes()
                install.merge_claude_settings_into({}, target, keys)

            self.assertEqual(target.read_bytes(), after)
            self.assertEqual(
                json.loads(after),
                {
                    "theme": "local",
                    "model": "locally changed",
                    "hooks": {"SessionStart": []},
                },
            )

    def test_orca_settings_apply_once_and_retire_only_unchanged_values(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            home = root / "home"
            repo = root / "repo"
            source = repo / "orca/settings.json"
            desired = {
                "defaultTuiAgent": "claude",
                "nativeChatQueueFollowUps": False,
                "refreshLocalBaseRefOnWorktreeCreate": True,
            }
            install.write_json_object(source, desired)
            live = {
                "defaultTuiAgent": "codex",
                "nativeChatQueueFollowUps": True,
                "refreshLocalBaseRefOnWorktreeCreate": False,
                "agentCmdOverrides": {"claude": "local-claude"},
            }
            runtime = object()

            def update_runtime(_runtime, _method, updates):
                live.update(updates)
                return live

            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "REPO_ROOT", repo),
                mock.patch.object(install, "orca_data_dir", return_value=home / "orca"),
                mock.patch.object(
                    install, "read_or_start_orca_settings", return_value=(runtime, live)
                ),
                mock.patch.object(
                    install, "orca_settings_request", side_effect=update_runtime
                ) as request,
            ):
                install.merge_orca_settings()
                install.merge_orca_settings()
                request.assert_called_once_with(runtime, "settings.update", desired)

                live["defaultTuiAgent"] = "pi"
                source.unlink()
                install.merge_orca_settings()
                install.merge_orca_settings()

            self.assertEqual(
                request.call_args_list,
                [
                    mock.call(runtime, "settings.update", desired),
                    mock.call(
                        runtime,
                        "settings.update",
                        {
                            "nativeChatQueueFollowUps": True,
                            "refreshLocalBaseRefOnWorktreeCreate": False,
                        },
                    ),
                ],
            )
            self.assertEqual(live["defaultTuiAgent"], "pi")
            self.assertEqual(live["agentCmdOverrides"], {"claude": "local-claude"})

    def test_orca_settings_in_the_repo_are_all_applied(self):
        desired = json.loads((install.REPO_ROOT / "orca/settings.json").read_text())
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            live = dict(install.ORCA_SETTING_DEFAULTS)

            def update_runtime(_runtime, _method, updates):
                live.update(updates)
                return live

            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "orca_data_dir", return_value=home / "orca"),
                mock.patch.object(
                    install, "read_or_start_orca_settings", return_value=(None, live)
                ),
                mock.patch.object(
                    install, "orca_settings_request", side_effect=update_runtime
                ),
            ):
                install.merge_orca_settings()

            self.assertEqual(live, install.ORCA_SETTING_DEFAULTS | desired)

    def test_orca_settings_refuse_a_switch_that_is_not_a_boolean(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            install.write_json_object(
                root / "repo/orca/settings.json",
                {"refreshLocalBaseRefOnWorktreeCreate": "true"},
            )
            with (
                mock.patch.object(install, "HOME", root / "home"),
                mock.patch.object(install, "REPO_ROOT", root / "repo"),
                mock.patch.object(install, "read_or_start_orca_settings") as read,
            ):
                install.merge_orca_settings()

            read.assert_not_called()


class PiConfigInstallTest(unittest.TestCase):
    def test_install_pi_merges_settings_and_keeps_runtime_state(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-pi-test-") as tmpdir:
            root = Path(tmpdir)
            home = root / "home"
            repo = root / "repo"
            source = repo / "pi/settings.json"
            source.parent.mkdir(parents=True)
            source.write_text('{"theme": "dark"}\n', encoding="utf-8")
            target = home / ".pi/agent/settings.json"
            target.parent.mkdir(parents=True)
            target.write_text(
                '{"theme": "stale", "lastChangelogVersion": "0.87.1"}\n',
                encoding="utf-8",
            )

            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "REPO_ROOT", repo),
                mock.patch.object(install, "install_pi_cli"),
                mock.patch.object(install, "install_pi_herdr_integration"),
                mock.patch.object(install, "pi_installed", return_value=True),
            ):
                install.install_pi()
                settings = json.loads(target.read_text(encoding="utf-8"))
                self.assertEqual(settings["theme"], "dark")
                self.assertEqual(settings["lastChangelogVersion"], "0.87.1")

                target.unlink()
                target.symlink_to(source)
                install.install_pi()
                self.assertFalse(target.is_symlink())
                self.assertEqual(json.loads(target.read_text()), {"theme": "dark"})
                self.assertEqual(json.loads(source.read_text()), {"theme": "dark"})

    def test_latest_claude_synced_bundle_gets_a_stable_pi_path(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-pi-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            synced = home / ".claude/skills/synced"
            older = synced / "older/docs"
            newer = synced / "newer/docs"
            older.mkdir(parents=True)
            newer.mkdir(parents=True)
            (older / "SKILL.md").write_text("old", encoding="utf-8")
            (newer / "SKILL.md").write_text("new", encoding="utf-8")
            os.utime(older.parent, (1, 1))
            os.utime(newer.parent, (2, 2))

            with mock.patch.object(install, "HOME", home):
                install.link_pi_claude_synced_skills()

            target = home / ".pi/agent/claude-synced-skills"
            self.assertTrue(target.is_symlink())
            self.assertEqual(target.resolve(), newer.parent.resolve())


class PiCliInstallTest(unittest.TestCase):
    @staticmethod
    def pi_patches(home, repo, prefix, npm_installed):
        return (
            mock.patch.object(install, "HOME", home),
            mock.patch.object(install, "REPO_ROOT", repo),
            mock.patch.object(install, "npm_global_prefix", return_value=prefix),
            mock.patch.object(install, "node_version", return_value=(22, 19, 0)),
            mock.patch.object(
                install,
                "command_exists",
                side_effect=lambda cmd: npm_installed and cmd == "npm",
            ),
        )

    def test_install_pi_installs_the_cli_once(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-pi-cli-test-") as tmpdir:
            root = Path(tmpdir)
            home = root / "home"
            repo = root / "repo"
            prefix = root / "prefix"
            (prefix / "bin").mkdir(parents=True)
            source = repo / "pi/settings.json"
            source.parent.mkdir(parents=True)
            source.write_text('{"theme": "dark"}\n', encoding="utf-8")

            with ExitStack() as stack:
                for patch in self.pi_patches(home, repo, prefix, npm_installed=False):
                    stack.enter_context(patch)
                package_mock = stack.enter_context(
                    mock.patch.object(install, "install_package")
                )
                run_mock = stack.enter_context(mock.patch.object(install, "run"))
                install.install_pi()

            self.assertIn(mock.call("node"), package_mock.mock_calls)
            run_mock.assert_not_called()

            with ExitStack() as stack:
                for patch in self.pi_patches(home, repo, prefix, npm_installed=True):
                    stack.enter_context(patch)
                run_mock = stack.enter_context(mock.patch.object(install, "run"))
                install.install_pi()

            self.assertEqual(
                [call.args[0] for call in run_mock.mock_calls],
                [["npm", "install", "-g", "--ignore-scripts", install.PI_NPM_PACKAGE]],
            )
            self.assertEqual(
                json.loads((home / ".pi/agent/settings.json").read_text()),
                {"theme": "dark"},
            )

            (prefix / "bin/pi").touch()
            with ExitStack() as stack:
                for patch in self.pi_patches(home, repo, prefix, npm_installed=True):
                    stack.enter_context(patch)
                run_mock = stack.enter_context(mock.patch.object(install, "run"))
                install.install_pi()
            run_mock.assert_not_called()

    def test_install_pi_cli_skips_an_old_node(self):
        with (
            mock.patch.object(install, "command_exists", return_value=True),
            mock.patch.object(install, "node_version", return_value=(20, 19, 0)),
            mock.patch.object(install, "run") as run_mock,
        ):
            install.install_pi_cli()
        run_mock.assert_not_called()

    def test_install_pi_herdr_integration_when_missing_or_outdated(self):
        with (
            mock.patch.object(install, "herdr_command", return_value="herdr"),
            mock.patch.object(
                install.subprocess,
                "check_output",
                return_value="pi: not installed (~/.pi/agent/extensions/herdr-agent-state.ts)\n",
            ),
            mock.patch.object(install, "run") as run_mock,
        ):
            install.install_pi_herdr_integration()

        run_mock.assert_called_once_with(["herdr", "integration", "install", "pi"])

    def test_install_pi_skips_current_herdr_integration(self):
        with (
            mock.patch.object(install, "herdr_command", return_value="herdr"),
            mock.patch.object(
                install.subprocess,
                "check_output",
                return_value="pi: current (v8) (~/.pi/agent/extensions/herdr-agent-state.ts)\n",
            ),
            mock.patch.object(install, "run") as run_mock,
        ):
            install.install_pi_herdr_integration()

        run_mock.assert_not_called()


class HerdrInstallTest(unittest.TestCase):
    def test_install_herdr_downloads_once_then_links_config(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-herdr-test-") as tmpdir:
            root = Path(tmpdir)
            home = root / "home"
            repo = root / "repo"
            source = repo / "herdr/config.toml"
            source.parent.mkdir(parents=True)
            source.write_text("onboarding = false\n", encoding="utf-8")
            auto_title_source = repo / "herdr/auto-title.env"
            auto_title_source.write_text(
                "HERDR_AUTO_TITLE_POSITION=false\n", encoding="utf-8"
            )

            target = home / ".config/herdr/config.toml"

            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "REPO_ROOT", repo),
                mock.patch.object(install, "command_exists", return_value=False),
                mock.patch.object(install, "run") as run_mock,
            ):
                install.install_herdr()
                self.assertEqual(len(run_mock.mock_calls), 1)
                self.assertIn(
                    install.HERDR_INSTALL_URL, run_mock.mock_calls[0].args[0][-1]
                )
                self.assertEqual(target.resolve(), source.resolve())
                auto_title_target = install.herdr_auto_title_config_path()
                self.assertTrue(auto_title_target.is_relative_to(home))
                if sys.platform == "darwin":
                    self.assertEqual(
                        auto_title_target,
                        home
                        / "Library/Application Support/herdr-auto-title/config.env",
                    )
                else:
                    self.assertEqual(
                        auto_title_target, home / ".config/herdr-auto-title/config.env"
                    )
                self.assertEqual(
                    auto_title_target.resolve(), auto_title_source.resolve()
                )

                binary = home / ".local/bin/herdr"
                binary.parent.mkdir(parents=True, exist_ok=True)
                binary.touch()

                run_mock.reset_mock()
                install.install_herdr()
                run_mock.assert_not_called()
                self.assertTrue(target.is_symlink())


class HerdrPluginInstallTest(unittest.TestCase):
    def test_install_herdr_plugins_installs_missing_then_skips_installed(self):
        repo, plugin_id = install.HERDR_PLUGINS[0]

        with (
            mock.patch.object(install, "herdr_command", return_value="herdr"),
            mock.patch.object(
                install.subprocess, "check_output", return_value="No plugins installed."
            ),
            mock.patch.object(install, "run") as run_mock,
        ):
            install.install_herdr_plugins()

        commit = install.lazy_lock_commit(repo.rsplit("/", 1)[-1])
        self.assertIsNotNone(commit, "herdr-splits is missing from lazy-lock.json")
        commands = [call.args[0] for call in run_mock.mock_calls]
        self.assertIn(
            ["herdr", "plugin", "install", repo, "--ref", commit, "-y"], commands
        )
        for other_repo, _ in install.HERDR_PLUGINS[1:]:
            self.assertIn(["herdr", "plugin", "install", other_repo, "-y"], commands)
        for relative_path, _ in install.HERDR_LOCAL_PLUGINS:
            plugin_dir = install.REPO_ROOT / relative_path
            self.assertTrue((plugin_dir / "herdr-plugin.toml").is_file())
            self.assertIn(["herdr", "plugin", "link", str(plugin_dir)], commands)

        installed = "".join(
            f"- {installed_id} enabled\n"
            for _, installed_id in (
                *install.HERDR_PLUGINS,
                *install.HERDR_LOCAL_PLUGINS,
            )
        )
        with (
            mock.patch.object(install, "herdr_command", return_value="herdr"),
            mock.patch.object(
                install.subprocess,
                "check_output",
                side_effect=[installed, "status: running\n"],
            ),
            mock.patch.object(install, "run") as run_mock,
        ):
            install.install_herdr_plugins()

        commands = [call.args[0] for call in run_mock.mock_calls]
        self.assertEqual(commands, [["herdr", "server", "reload-config"]])

    def test_install_herdr_plugins_skips_without_herdr(self):
        with (
            mock.patch.object(install, "herdr_command", return_value=None),
            mock.patch.object(install, "run") as run_mock,
        ):
            install.install_herdr_plugins()
        run_mock.assert_not_called()


class ClaudeInstallTest(unittest.TestCase):
    SKILL = "---\nname: herdr\ndescription: control herdr\n---\n\n# Herdr\n"

    @staticmethod
    def make_repo(root):
        repo = root / "repo"
        (repo / "claude/hooks").mkdir(parents=True)
        (repo / "agents").mkdir()
        (repo / "agents/global-rules.md").write_text("# rules\n", encoding="utf-8")
        (repo / "claude/statusline-command.sh").write_text("", encoding="utf-8")
        (repo / "claude/settings.json").write_text(
            json.dumps(
                {
                    "permissions": {"defaultMode": "plan"},
                    "statusLine": {"type": "command"},
                    "hooks": {
                        "StopFailure": [
                            {"matcher": "rate_limit", "hooks": [{"type": "command"}]}
                        ]
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )
        return repo

    def test_install_claude_covers_every_config_dir(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-claude-test-") as tmpdir:
            root = Path(tmpdir)
            home = root / "home"
            repo = self.make_repo(root)
            for name in (".claude2", ".claude99", ".claude-test"):
                (home / name).mkdir(parents=True)
            (home / ".claude-test/.claude.json").write_text("{}")

            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "REPO_ROOT", repo),
                mock.patch.object(install, "herdr_command", return_value="herdr"),
                mock.patch.object(install, "install_claude_herdr_integrations"),
                mock.patch.object(
                    install.subprocess, "check_output", return_value=self.SKILL
                ) as skill_mock,
            ):
                install.install_claude()

                config_dirs = install.claude_config_dirs()
                self.assertEqual(
                    [d.name for d in config_dirs],
                    [
                        ".claude",
                        ".claude-test",
                        ".claude2",
                        ".claude99",
                    ],
                )
                for config_dir in config_dirs:
                    self.assertEqual(
                        (config_dir / "rules/dotfiles-agents.md").resolve(),
                        (repo / "agents/global-rules.md").resolve(),
                    )
                    skill = config_dir / "skills/herdr/SKILL.md"
                    self.assertFalse(skill.is_symlink())
                    self.assertEqual(skill.read_text(encoding="utf-8"), self.SKILL)
                skill_mock.assert_called_once()
                self.assertEqual(skill_mock.call_args.args[0], ["herdr", "--skill"])
                primary = json.loads(
                    (home / ".claude/settings.json").read_text(encoding="utf-8")
                )
                secondary = json.loads(
                    (home / ".claude2/settings.json").read_text(encoding="utf-8")
                )
                self.assertIn("permissions", primary)
                self.assertEqual(
                    secondary.get("permissions"), primary.get("permissions")
                )
                self.assertEqual(secondary.get("statusLine"), primary.get("statusLine"))
                for config_dir in config_dirs:
                    global_config = json.loads(
                        install.claude_global_config_path(config_dir).read_text(
                            encoding="utf-8"
                        )
                    )
                    self.assertIs(global_config.get("lspRecommendationDisabled"), True)
                template = json.loads(
                    (repo / "claude/settings.json").read_text(encoding="utf-8")
                )
                self.assertEqual(primary.get("hooks"), template["hooks"])
                self.assertEqual(secondary.get("hooks"), template["hooks"])

                skill_path = home / ".claude/skills/herdr/SKILL.md"
                before = skill_path.stat().st_mtime_ns
                install.install_claude()
                self.assertEqual(skill_path.stat().st_mtime_ns, before)

                skill_mock.return_value = self.SKILL + "\n## New section\n"
                install.install_claude()
                self.assertTrue(
                    skill_path.read_text(encoding="utf-8").endswith("## New section\n")
                )

    def test_config_discovery_has_no_account_limit(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.dict(os.environ, {}, clear=True),
            ):
                self.assertEqual(install.claude_config_dirs(), [home / ".claude"])
                for name in (".claude99", ".claude1000", ".claude-backup"):
                    (home / name).mkdir()
                (home / ".claude101").touch()
                self.assertEqual(
                    set(install.claude_config_dirs()),
                    {home / ".claude", home / ".claude99", home / ".claude1000"},
                )
                custom = home / "custom login"
                with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(custom)}):
                    self.assertIn(custom, install.claude_config_dirs())

    def test_merge_claude_settings_supports_cseat_shared_logins(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-claude-test-") as tmpdir:
            root = Path(tmpdir)
            home = root / "home"
            repo = root / "repo"
            (repo / "claude").mkdir(parents=True)
            conditional_hook = [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": 'test -n "$CSEAT_SEAT" || rebump',
                        }
                    ]
                }
            ]
            (repo / "claude/settings.json").write_text(
                json.dumps(
                    {
                        "permissions": {},
                        "hooks": {"Stop": [], "StopFailure": conditional_hook},
                    }
                ),
                encoding="utf-8",
            )
            primary = home / ".claude/settings.json"
            primary.parent.mkdir(parents=True)
            primary.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "SessionStart": [{"hooks": []}],
                            "StopFailure": [{"matcher": "rate_limit"}],
                        }
                    }
                ),
                encoding="utf-8",
            )
            secondary = home / ".claude2/settings.json"
            secondary.parent.mkdir(parents=True)
            secondary.symlink_to(primary)

            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "REPO_ROOT", repo),
            ):
                install.merge_claude_settings()

            settings = json.loads(primary.read_text(encoding="utf-8"))
            self.assertIn("SessionStart", settings["hooks"])
            self.assertIn("Stop", settings["hooks"])
            self.assertEqual(settings["hooks"]["StopFailure"], conditional_hook)
            self.assertTrue(secondary.is_symlink())

    def test_merge_claude_global_config_preserves_account_state(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-claude-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            state_path = home / ".claude3/.claude.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps({"oauthAccount": {"emailAddress": "young@example.com"}}),
                encoding="utf-8",
            )

            with mock.patch.object(install, "HOME", home):
                install.merge_claude_global_config()

            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(
                state.get("oauthAccount"), {"emailAddress": "young@example.com"}
            )
            self.assertIs(state.get("lspRecommendationDisabled"), True)
            self.assertIs(
                json.loads((home / ".claude.json").read_text(encoding="utf-8")).get(
                    "lspRecommendationDisabled"
                ),
                True,
            )

    def test_install_claude_herdr_integrations_cover_every_config_dir(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-claude-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            config_dirs = [home / name for name in (".claude", ".claude2", ".claude99")]
            for config_dir in config_dirs:
                config_dir.mkdir(parents=True)
            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "herdr_command", return_value="herdr"),
                mock.patch.object(
                    install.subprocess,
                    "check_output",
                    return_value="claude: not installed (~/.claude/hooks/herdr-agent-state.sh)\n",
                ) as status_mock,
                mock.patch.object(install, "run") as run_mock,
            ):
                install.install_claude_herdr_integrations()

            self.assertEqual(len(run_mock.mock_calls), len(config_dirs))
            self.assertEqual(status_mock.call_count, len(config_dirs))
            for status_call, run_call, config_dir in zip(
                status_mock.mock_calls, run_mock.mock_calls, config_dirs, strict=True
            ):
                self.assertEqual(
                    status_call.kwargs["env"]["CLAUDE_CONFIG_DIR"], str(config_dir)
                )
                self.assertEqual(
                    run_call.args[0], ["herdr", "integration", "install", "claude"]
                )
                self.assertEqual(
                    run_call.kwargs["env"]["CLAUDE_CONFIG_DIR"], str(config_dir)
                )

    def test_install_claude_herdr_integrations_once_per_shared_settings(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-claude-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            shared = home / ".claude/settings.json"
            shared.parent.mkdir(parents=True)
            hook = f"bash '{home}/.claude/hooks/herdr-agent-state.sh' session"
            registered = {
                "hooks": {
                    "SessionStart": [{"hooks": [{"type": "command", "command": hook}]}]
                }
            }
            shared.write_text(json.dumps(registered), encoding="utf-8")
            (home / ".claude/hooks").mkdir()
            (home / ".claude/hooks/herdr-agent-state.sh").touch()
            seat = home / ".claude-seat"
            seat.mkdir()
            (seat / ".claude.json").write_text("{}", encoding="utf-8")
            (seat / "settings.json").symlink_to(shared)
            (seat / "hooks").symlink_to(home / ".claude/hooks")
            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "herdr_command", return_value="herdr"),
                mock.patch.object(
                    install.subprocess,
                    "check_output",
                    return_value="claude: current (v11) (hooks/herdr-agent-state.sh)\n",
                ) as status_mock,
            ):
                install.install_claude_herdr_integrations()

            self.assertEqual(status_mock.call_count, 1)
            self.assertEqual(json.loads(shared.read_text(encoding="utf-8")), registered)

    def test_remove_cross_account_claude_herdr_hooks(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-claude-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            config_dir = home / ".claude2"
            config_dir.mkdir(parents=True)
            settings_path = config_dir / "settings.json"
            own_hook = f"bash '{config_dir}/hooks/herdr-agent-state.sh' session"
            settings_path.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "SessionStart": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": f"bash '{home}/.claude/hooks/herdr-agent-state.sh' session",
                                        },
                                        {"type": "command", "command": own_hook},
                                        {"type": "command", "command": "echo keep-me"},
                                    ]
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )

            install.remove_cross_account_claude_herdr_hooks(config_dir)

            settings = json.loads(settings_path.read_text(encoding="utf-8"))
            commands = [
                hook["command"]
                for group in settings["hooks"]["SessionStart"]
                for hook in group["hooks"]
            ]
            self.assertEqual(commands, [own_hook, "echo keep-me"])

    def test_install_claude_herdr_integrations_skip_current_accounts(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-claude-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            (home / ".claude99").mkdir(parents=True)
            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "herdr_command", return_value="herdr"),
                mock.patch.object(
                    install.subprocess,
                    "check_output",
                    return_value="claude: current (v9) (~/.claude/hooks/herdr-agent-state.sh)\n",
                ) as status_mock,
                mock.patch.object(install, "run") as run_mock,
            ):
                install.install_claude_herdr_integrations()

            self.assertEqual(status_mock.call_count, 2)
            run_mock.assert_not_called()

    def test_install_claude_herdr_skill_skips_without_herdr(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-claude-test-") as tmpdir:
            root = Path(tmpdir)
            home = root / "home"
            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "herdr_command", return_value=None),
                mock.patch.object(install.subprocess, "check_output") as skill_mock,
            ):
                install.install_claude_herdr_skill()
            skill_mock.assert_not_called()
            self.assertFalse((home / ".claude/skills").exists())

    def test_install_claude_herdr_skill_rejects_non_skill_output(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-claude-test-") as tmpdir:
            root = Path(tmpdir)
            home = root / "home"
            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "herdr_command", return_value="herdr"),
                mock.patch.object(
                    install.subprocess, "check_output", return_value="usage: herdr\n"
                ),
            ):
                install.install_claude_herdr_skill()
            self.assertFalse((home / ".claude/skills").exists())


class CseatSettingsTemplateTest(unittest.TestCase):
    def point(self, home, text=None):
        config = home / ".config/cseat/config.toml"
        if text is not None:
            config.parent.mkdir(parents=True)
            config.write_text(text, encoding="utf-8")
        with (
            mock.patch.object(install, "HOME", home),
            mock.patch.object(install, "REPO_ROOT", home / "dotfiles"),
            mock.patch.dict(os.environ),
        ):
            os.environ.pop("CSEAT_CONFIG", None)
            os.environ.pop("XDG_CONFIG_HOME", None)
            install.point_cseat_at_claude_settings()
        return config.read_text(encoding="utf-8")

    def test_leaves_a_machine_without_cseat_config_alone(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            with self.assertRaises(FileNotFoundError):
                self.point(home)
            self.assertFalse((home / ".config").exists())

    def test_puts_the_key_before_the_first_table(self):
        seats = '[seats.yc1]\ndir = "~/.claude-yc1"\nsettings_template = "x"\n'
        with tempfile.TemporaryDirectory() as tmpdir:
            text = self.point(Path(tmpdir), seats)
        self.assertEqual(
            text,
            f'settings_template = "~/dotfiles/claude/settings.json"\n\n{seats}',
        )

    def test_replaces_an_old_value_and_is_idempotent(self):
        old = 'settings_template = "~/old.json"\n\n[models]\npr = "opus"\n'
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            first = self.point(home, old)
            second = self.point(home)
        expected = old.replace("~/old.json", "~/dotfiles/claude/settings.json")
        self.assertEqual(first, expected)
        self.assertEqual(second, expected)


class SkillLinksTest(unittest.TestCase):
    def test_repo_skills_are_linked_for_the_agents_that_read_them(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-claude-test-") as tmpdir:
            root = Path(tmpdir)
            home = root / "home"
            repo = ClaudeInstallTest.make_repo(root)
            skill = repo / "claude/skills/rebump"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(
                "---\nname: rebump\n---\n", encoding="utf-8"
            )
            (skill / "rebump.py").write_text("", encoding="utf-8")
            (repo / "claude/skills/notes").mkdir()
            shared = repo / "skills/tidy"
            shared.mkdir(parents=True)
            (shared / "SKILL.md").write_text("---\nname: tidy\n---\n", encoding="utf-8")
            for name in (".claude2", ".claude99"):
                (home / name).mkdir(parents=True)

            with (
                mock.patch.object(install, "HOME", home),
                mock.patch.object(install, "REPO_ROOT", repo),
            ):
                install.apply_links(install.links_for("claude"))
                install.apply_links(install.links_for("skills"))

            for config_dir in (".claude", ".claude2", ".claude99"):
                link = home / config_dir / "skills/rebump"
                self.assertTrue(link.is_symlink())
                self.assertEqual(link.resolve(), skill.resolve())
                self.assertTrue((link / "rebump.py").is_file())
                self.assertFalse((home / config_dir / "skills/notes").exists())
                self.assertEqual(
                    (home / config_dir / "skills/tidy").resolve(), shared.resolve()
                )
            self.assertEqual((home / ".agents/skills/tidy").resolve(), shared.resolve())
            self.assertFalse((home / ".agents/skills/rebump").exists())


class JobInstallTest(unittest.TestCase):
    def install_jobs(self, home, platform, **patches):
        with (
            mock.patch.object(install, "HOME", home),
            mock.patch.object(install, "VERIFY_MODE", False),
            mock.patch.object(install.sys, "platform", platform),
            mock.patch.object(install, "brew_prefix", return_value="/opt/brew"),
            mock.patch.object(install, "run") as run_mock,
            ExitStack() as stack,
        ):
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(install, name, value))
            install.install_jobs()
        return [call.args[0] for call in run_mock.mock_calls]

    def test_every_job_links_an_executable_script(self):
        self.assertEqual(list(install.JOBS), ["keep-checkouts-fresh"])
        with tempfile.TemporaryDirectory(prefix="dotfiles-job-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            self.install_jobs(home, "sunos")
            for job, (source, state) in install.JOBS.items():
                script = home / ".local/bin" / job
                self.assertEqual(script.resolve(), install.REPO_ROOT / source)
                self.assertTrue(os.access(script, os.X_OK))
                self.assertTrue((home / ".local/state" / state).is_dir())

    def test_macos_loads_each_launchd_agent_once(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-job-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            agents = home / "Library/LaunchAgents"
            launchctl_print = mock.Mock(
                return_value=mock.Mock(returncode=113, stdout="")
            )
            with mock.patch.object(install.subprocess, "run", launchctl_print):
                commands = self.install_jobs(home, "darwin")

            for job, (_, state) in install.JOBS.items():
                plist = plistlib.loads((agents / f"com.young.{job}.plist").read_bytes())
                self.assertEqual(plist["Label"], f"com.young.{job}")
                self.assertEqual(plist["ProgramArguments"][0], sys.executable)
                self.assertEqual(
                    plist["ProgramArguments"][-1], str(home / ".local/bin" / job)
                )
                self.assertEqual(
                    plist["StartCalendarInterval"], {"Hour": 9, "Minute": 0}
                )
                self.assertEqual(plist["StartInterval"], 600)
                self.assertTrue(plist["RunAtLoad"])
                self.assertTrue(
                    plist["EnvironmentVariables"]["PATH"].startswith(
                        f"{home}/.local/bin:/opt/brew/bin:"
                    )
                )
                self.assertEqual(
                    plist["StandardOutPath"],
                    str(home / ".local/state" / state / "launchd.log"),
                )
            self.assertEqual(
                commands,
                [
                    [
                        "launchctl",
                        "bootstrap",
                        f"gui/{os.getuid()}",
                        str(agents / f"com.young.{job}.plist"),
                    ]
                    for job in install.JOBS
                ],
            )

            loaded = mock.Mock(return_value=mock.Mock(returncode=0, stdout=""))
            with mock.patch.object(install.subprocess, "run", loaded):
                self.assertEqual(self.install_jobs(home, "darwin"), [])

    def test_macos_leaves_a_disabled_agent_off_and_unloads_it(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-job-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            domain = f"gui/{os.getuid()}"
            fresh = "com.young.keep-checkouts-fresh"
            disabled = f'\tdisabled services = {{\n\t\t"{fresh}" => disabled\n\t}}\n'
            launchctl = mock.Mock(return_value=mock.Mock(returncode=0, stdout=disabled))
            with mock.patch.object(install.subprocess, "run", launchctl):
                commands = self.install_jobs(home, "darwin")

            self.assertEqual(commands, [])
            self.assertEqual(
                [call.args[0] for call in launchctl.mock_calls],
                [
                    ["launchctl", "print", f"{domain}/{fresh}"],
                    ["launchctl", "print-disabled", domain],
                    ["launchctl", "bootout", f"{domain}/{fresh}"],
                ],
            )

    def test_linux_leaves_a_masked_timer_off(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-job-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            units = home / ".config/systemd/user"
            units.mkdir(parents=True)
            (units / "keep-checkouts-fresh.timer").symlink_to(os.devnull)
            commands = self.install_jobs(
                home, "linux", command_exists=mock.Mock(return_value=True)
            )
            self.assertFalse((units / "keep-checkouts-fresh.service").exists())
            self.assertEqual(commands, [])

    def test_a_job_no_longer_declared_is_stopped_and_its_schedule_removed(self):
        for platform, schedule, stop in (
            (
                "darwin",
                "Library/LaunchAgents/com.young.old-job.plist",
                ["launchctl", "bootout", f"gui/{os.getuid()}/com.young.old-job"],
            ),
            (
                "linux",
                ".config/systemd/user/old-job.timer",
                ["systemctl", "--user", "disable", "--now", "old-job.timer"],
            ),
        ):
            with (
                self.subTest(platform=platform),
                tempfile.TemporaryDirectory(prefix="dotfiles-job-test-") as tmpdir,
            ):
                home = Path(tmpdir).resolve() / "home"
                script = home.parent / "old-job"
                script.touch()
                link = home / ".local/bin/old-job"
                link.parent.mkdir(parents=True)
                link.symlink_to(script)
                (home / schedule).parent.mkdir(parents=True)
                (home / schedule).touch()
                (home / ".local/state/dotfiles").mkdir(parents=True)
                (home / ".local/state/dotfiles/links.json").write_text(
                    json.dumps({str(link): str(script)})
                )
                stopped = mock.Mock()
                with (
                    mock.patch.object(install, "HOME", home),
                    mock.patch.object(install.sys, "platform", platform),
                    mock.patch.object(install, "managed_links", return_value=[]),
                    mock.patch.object(install, "command_exists", return_value=True),
                    mock.patch.object(install.subprocess, "run", stopped),
                ):
                    install.reconcile_repo_links()

                self.assertFalse(link.is_symlink())
                self.assertFalse((home / schedule).exists())
                stopped.assert_called_once_with(stop, stderr=install.subprocess.DEVNULL)

    def test_linux_enables_a_persistent_systemd_timer_per_job(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-job-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            units = home / ".config/systemd/user"
            commands = self.install_jobs(
                home, "linux", command_exists=mock.Mock(return_value=True)
            )

            enables = []
            for job in install.JOBS:
                service = (units / f"{job}.service").read_text()
                timer = (units / f"{job}.timer").read_text()
                self.assertIn(f"ExecStart={home}/.local/bin/{job}\n", service)
                self.assertIn(f'Environment="PATH={home}/.local/bin:', service)
                self.assertIn("OnCalendar=*:0/10\n", timer)
                self.assertIn("Persistent=true\n", timer)
                enables.append(
                    ["systemctl", "--user", "enable", "--now", f"{job}.timer"]
                )
            reload = ["systemctl", "--user", "daemon-reload"]
            self.assertEqual(
                commands, [step for enable in enables for step in (reload, enable)]
            )

            commands = self.install_jobs(
                home, "linux", command_exists=mock.Mock(return_value=True)
            )
            self.assertEqual(commands, enables)

    def test_linux_without_systemd_writes_units_and_skips(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-job-test-") as tmpdir:
            home = Path(tmpdir) / "home"
            commands = self.install_jobs(
                home, "linux", command_exists=mock.Mock(return_value=False)
            )
            self.assertEqual(commands, [])
            for job in install.JOBS:
                self.assertTrue((home / f".config/systemd/user/{job}.timer").is_file())


class NeovimPluginCommandTest(unittest.TestCase):
    def test_install_pins_to_the_lockfile_and_update_rewrites_it(self):
        pinned = " ".join(" ".join(c) for c in install.neovim_plugin_commands())
        updated = " ".join(
            " ".join(c) for c in install.neovim_plugin_commands(update=True)
        )
        self.assertIn("install({wait = true, lockfile = true})", pinned)
        self.assertIn("restore(", pinned)
        self.assertNotIn("sync(", pinned)
        self.assertIn("sync(", updated)
        self.assertNotIn("restore(", updated)

    def test_parsers_run_as_a_script_after_the_user_config(self):
        command = install.neovim_parser_command()
        config, script = command[command.index("-u") + 1], command[-1]
        self.assertEqual(command[-2], "-l")
        self.assertLess(command.index("-u"), command.index("-l"))
        for path in (config, script):
            self.assertTrue((install.REPO_ROOT / "neovim" / Path(path).name).is_file())

    def test_parsers_are_skipped_without_the_tree_sitter_cli(self):
        with (
            mock.patch.object(install, "VERIFY_MODE", False),
            mock.patch.object(install, "install_package"),
            mock.patch.object(install, "install_homebrew_only_package"),
            mock.patch.object(install, "ensure_typescript_fallback"),
            mock.patch.object(install, "ensure_fd_compat_shim"),
            mock.patch.object(install, "apply_links"),
            mock.patch.object(
                install, "command_exists", side_effect=lambda cmd: cmd == "nvim"
            ),
            mock.patch.object(install, "run") as run_mock,
        ):
            install.install_neovim()

        commands = [call.args[0] for call in run_mock.call_args_list]
        self.assertEqual(commands, install.neovim_plugin_commands())

    def test_install_applies_the_repo_lock_and_only_an_update_changes_it(self):
        for update, left in ((False, "pulled"), (True, "this machine")):
            with tempfile.TemporaryDirectory(prefix="dotfiles-nvim-test-") as tmpdir:
                repo = Path(tmpdir) / "repo"
                lock = repo / "neovim/lazy-lock.json"
                lock.parent.mkdir(parents=True)
                lock.write_text("pulled", encoding="utf-8")
                read = []

                def lazy(command):
                    read.append(lock.read_text(encoding="utf-8"))
                    lock.write_text("this machine", encoding="utf-8")

                with (
                    mock.patch.object(install, "REPO_ROOT", repo),
                    mock.patch.object(install, "VERIFY_MODE", False),
                    mock.patch.object(install, "UPDATE_PLUGINS", update),
                    mock.patch.object(install, "install_package"),
                    mock.patch.object(install, "install_homebrew_only_package"),
                    mock.patch.object(install, "ensure_typescript_fallback"),
                    mock.patch.object(install, "ensure_fd_compat_shim"),
                    mock.patch.object(install, "apply_links"),
                    mock.patch.object(
                        install, "command_exists", side_effect=lambda cmd: cmd == "nvim"
                    ),
                    mock.patch.object(install, "run", side_effect=lazy),
                ):
                    install.install_neovim()

                self.assertEqual(read, ["pulled"] * len(read))
                self.assertEqual(lock.read_text(encoding="utf-8"), left)

    def test_verify_mode_does_not_run_neovim(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-nvim-test-") as tmpdir:
            root = Path(tmpdir)
            repo = root / "repo"
            config = repo / "neovim"
            config.mkdir(parents=True)
            (config / "init.lua").write_text("", encoding="utf-8")

            with (
                mock.patch.object(install, "HOME", root / "home"),
                mock.patch.object(install, "REPO_ROOT", repo),
                mock.patch.object(install, "VERIFY_MODE", True),
                mock.patch.object(install, "run") as run_mock,
            ):
                install.install_neovim()

            run_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3

import argparse
import fcntl
import hashlib
import json
import os
import platform
import plistlib
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parent
HOME = Path.home()
LINUX_APT_UPDATED = False
VERIFY_MODE = False
UPDATE_PLUGINS = False
BTOP_VERSION = "v1.4.7"
GH_EXTENSIONS = ("dlvhdr/gh-dash",)
HERDR_INSTALL_URL = "https://herdr.dev/install.sh"
TERMINAL_BROWSER_INSTALL_URL = "https://terminal-browser.sh/install"
HERDR_PLUGINS = (
    ("lmilojevicc/herdr-splits.nvim", "herdr-splits"),
    ("kryptamine/herdr-auto-title", "herdr.auto-title"),
)
HERDR_LOCAL_PLUGINS = (
    ("herdr/plugins/agent-index", "young.agent-index"),
    ("herdr/plugins/worktree-cleanup", "young.worktree-cleanup"),
)
# The scheduled jobs: the command in ~/.local/bin (also the launchd label and
# the systemd unit) -> its script here, its directory under ~/.local/state, and
# what it does. Each is a launchd agent on macOS and a systemd user timer on
# Linux, ticking every ten minutes; the script decides whether a tick has work.
JOBS = {
    "setup-audit-kickoff": (
        "claude/skills/setup-audit/setup-audit-kickoff",
        "setup-audit",
        "Kick off the daily setup audit",
    ),
    "keep-checkouts-fresh": (
        "git/keep_checkouts_fresh.py",
        "keep-checkouts-fresh",
        "Fast-forward the main checkouts",
    ),
}
PI_NPM_PACKAGE = "@earendil-works/pi-coding-agent"
# Third-party Claude skills, installed with the skills CLI (vercel-labs/skills)
# into ~/.claude and linked into every other account. `npx skills update -g`
# updates them in place.
SKILLS_CLI = "skills@1.7.6"
CLAUDE_EXTERNAL_SKILLS = {
    "mattpocock/skills": ("grilling", "grill-me", "wait-what", "writing-for-agents"),
    # pstack, from the tree cursor/plugins generates for Claude Code.
    "https://github.com/cursor/plugins/tree/main/harness/pstack/claude-code": (
        "statechart",
    ),
}
# pi's package.json engines field.
PI_MIN_NODE_VERSION = (22, 19, 0)
BTOP_LINUX_RELEASES = {
    "aarch64": (
        "btop-aarch64-unknown-linux-musl.tar.gz",
        "6270de0ef4c84cf0eea61cb148b3ad9ae91a11e9c3309867ffc6b3751024c252",
    ),
    "arm64": (
        "btop-aarch64-unknown-linux-musl.tar.gz",
        "6270de0ef4c84cf0eea61cb148b3ad9ae91a11e9c3309867ffc6b3751024c252",
    ),
    "x86_64": (
        "btop-x86_64-unknown-linux-musl.tar.gz",
        "5099054dd6a101bd12eb6ff3702a9a6a3f57aaa27923a0da478ae5b517faf335",
    ),
}

LINUX_PACKAGE_OVERRIDES = {
    "fd": {
        "apt": "fd-find",
        "dnf": "fd-find",
        "pacman": "fd",
        "zypper": "fd",
    },
    "node": {
        "apt": "nodejs",
        "dnf": "nodejs",
        "pacman": "nodejs",
        "zypper": "nodejs",
    },
    "go": {
        "apt": "golang-go",
        "dnf": "golang",
        "pacman": "go",
        "zypper": "go",
    },
    "imagemagick": {
        "dnf": "ImageMagick",
        "zypper": "ImageMagick",
    },
}

PACKAGE_BINARIES = {
    "neovim": ("nvim",),
    "ripgrep": ("rg",),
    "fd": ("fd", "fdfind"),
    "prettier": ("prettier",),
    "tree-sitter-cli": ("tree-sitter",),
    "typescript-language-server": ("typescript-language-server",),
    "basedpyright": ("basedpyright-langserver",),
    "gh": ("gh",),
    "imagemagick": ("magick", "convert"),
    "chafa": ("chafa",),
    "viu": ("viu",),
    "mercurial": ("hg",),
    "zsh": ("zsh",),
    "direnv": ("direnv",),
    "fzf": ("fzf",),
    "starship": ("starship",),
    "btop": ("btop",),
}


def run(cmd, env=None):
    print(f"+ {' '.join(cmd)}")
    subprocess.run(cmd, check=True, env=env)


def command_exists(cmd):
    return shutil.which(cmd) is not None


def linux_package_manager():
    if not sys.platform.startswith("linux"):
        return None
    for manager, binary in (
        ("apt", "apt-get"),
        ("dnf", "dnf"),
        ("pacman", "pacman"),
        ("zypper", "zypper"),
    ):
        if command_exists(binary):
            return manager
    return None


def with_privilege(cmd):
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return cmd
    if command_exists("sudo"):
        return ["sudo", *cmd]
    return None


def linux_package_name(pkg, manager):
    return LINUX_PACKAGE_OVERRIDES.get(pkg, {}).get(manager, pkg)


def pkg_installed(pkg):
    binaries = PACKAGE_BINARIES.get(pkg, (pkg,))
    return any(command_exists(binary) for binary in binaries)


def ensure_fd_compat_shim():
    if command_exists("fd"):
        return
    fdfind = shutil.which("fdfind")
    if not fdfind:
        return

    local_bin = HOME / ".local/bin"
    local_bin.mkdir(parents=True, exist_ok=True)
    shim = local_bin / "fd"

    if shim.exists():
        return

    shim.write_text(
        f'#!/usr/bin/env sh\nexec {shlex.quote(fdfind)} "$@"\n', encoding="utf-8"
    )
    shim.chmod(0o755)
    print(f"created fd compatibility shim at {shim} (ensure {local_bin} is in PATH)")


def linux_install(pkg):
    global LINUX_APT_UPDATED

    manager = linux_package_manager()
    if not manager:
        print(
            f"skipping {pkg}: no supported linux package manager found (apt/dnf/pacman/zypper)"
        )
        return False

    if pkg_installed(pkg):
        print(f"{pkg} already installed")
        if pkg == "fd":
            ensure_fd_compat_shim()
        return True

    target_pkg = linux_package_name(pkg, manager)

    if manager == "apt":
        if not LINUX_APT_UPDATED:
            update_cmd = with_privilege(["apt-get", "update"])
            if not update_cmd:
                print("skipping apt install: sudo is required (or run as root)")
                return False
            run(update_cmd)
            LINUX_APT_UPDATED = True
        install_cmd = with_privilege(["apt-get", "install", "-y", target_pkg])
    elif manager == "dnf":
        install_cmd = with_privilege(["dnf", "install", "-y", target_pkg])
    elif manager == "pacman":
        install_cmd = with_privilege(["pacman", "-S", "--noconfirm", target_pkg])
    else:
        install_cmd = with_privilege(
            ["zypper", "--non-interactive", "install", target_pkg]
        )

    if not install_cmd:
        print(f"skipping {pkg}: sudo is required (or run as root)")
        return False

    run(install_cmd)

    if pkg == "fd":
        ensure_fd_compat_shim()

    return pkg_installed(pkg)


def brew_prefix():
    if not command_exists("brew"):
        return None
    return subprocess.check_output(["brew", "--prefix"], text=True).strip()


def install_package(pkg):
    if VERIFY_MODE:
        print(f"verify mode: skipping package install for {pkg}")
        return False
    if not command_exists("brew"):
        if sys.platform.startswith("linux"):
            return linux_install(pkg)
        print(f"skipping {pkg}: homebrew is not available")
        return False
    result = subprocess.run(
        ["brew", "list", pkg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    if result.returncode == 0:
        print(f"{pkg} already installed")
        return True
    else:
        run(["brew", "install", pkg])
        return True


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_tar_safely(tar, destination):
    destination = Path(destination).resolve()
    for member in tar.getmembers():
        target = (destination / member.name).resolve()
        if target != destination and destination not in target.parents:
            raise RuntimeError(f"refusing to extract unsafe tar member: {member.name}")
        if member.isdir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if not member.isfile():
            raise RuntimeError(
                f"refusing to extract non-file tar member: {member.name}"
            )

        source = tar.extractfile(member)
        if source is None:
            raise RuntimeError(f"unable to read tar member: {member.name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        with source, target.open("wb") as output:
            shutil.copyfileobj(source, output)
        target.chmod(member.mode & 0o777)


def install_btop_linux_release():
    machine = platform.machine().lower()
    asset = BTOP_LINUX_RELEASES.get(machine)
    if not asset:
        print(f"skipping btop: unsupported linux architecture {machine}")
        return False

    filename, expected_sha256 = asset
    url = f"https://github.com/aristocratos/btop/releases/download/{BTOP_VERSION}/{filename}"
    print(f"installing btop {BTOP_VERSION} from upstream release")

    with tempfile.TemporaryDirectory(prefix="btop-install-") as tmpdir:
        tmpdir_path = Path(tmpdir)
        archive = tmpdir_path / filename
        run(["curl", "-fsSL", "-o", str(archive), url])

        actual_sha256 = sha256_file(archive)
        if actual_sha256 != expected_sha256:
            raise RuntimeError(
                f"checksum mismatch for {filename}: expected {expected_sha256}, got {actual_sha256}"
            )

        with tarfile.open(archive, "r:gz") as tar:
            extract_tar_safely(tar, tmpdir_path)

        source = tmpdir_path / "btop"
        local_bin = HOME / ".local/bin"
        local_share = HOME / ".local/share/btop"
        local_bin.mkdir(parents=True, exist_ok=True)
        local_share.mkdir(parents=True, exist_ok=True)

        shutil.copy2(source / "bin/btop", local_bin / "btop")
        (local_bin / "btop").chmod(0o755)
        shutil.copy2(source / "README.md", local_share / "README.md")
        shutil.copytree(source / "themes", local_share / "themes", dirs_exist_ok=True)

    return pkg_installed("btop")


def install_btop():
    print("installing btop")
    if VERIFY_MODE:
        print("verify mode: skipping btop package/bootstrap")
    elif pkg_installed("btop"):
        print("btop already installed")
    elif command_exists("brew"):
        install_package("btop")
    elif sys.platform.startswith("linux"):
        install_btop_linux_release()
    else:
        print("skipping btop: no supported installer available")

    print("applying btop config")
    apply_links(links_for("btop"))


def install_homebrew_only_package(pkg):
    if pkg_installed(pkg):
        print(f"{pkg} already installed")
        return True
    if VERIFY_MODE:
        print(f"verify mode: skipping optional homebrew package install for {pkg}")
        return False
    if not command_exists("brew"):
        print(f"skipping optional {pkg}: homebrew is not available")
        return False
    return install_package(pkg)


def clone_if_missing(repo_url, target_dir):
    target = Path(target_dir).expanduser()
    if VERIFY_MODE:
        print(f"verify mode: skipping clone for {repo_url} -> {target}")
        return
    git_dir = target / ".git"
    if git_dir.is_dir():
        print(f"repo already present at {target}")
        return
    if target.exists():
        print(
            f"cannot clone {repo_url} because {target} already exists and is not a git repo"
        )
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    run(["git", "clone", repo_url, str(target)])


def link_file(source_path, target_path):
    source = Path(source_path).resolve()
    target = Path(target_path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)

    # Also true when a symlinked parent makes the target the source itself
    # (account skills dirs that point at ~/.claude/skills).
    if target.resolve() == source:
        print(f"link already configured: {target}")
        return
    if target.is_symlink():
        target.unlink()
    elif target.exists():
        backup = target.with_name(
            f"{target.name}.bak.{datetime.now().strftime('%Y%m%d%H%M%S')}"
        )
        target.rename(backup)
        print(f"backed up existing file to {backup}")

    target.symlink_to(source)


def herdr_auto_title_config_path():
    """herdr-auto-title resolves its config dir with Go's os.UserConfigDir:
    Application Support on macOS, ~/.config elsewhere. It is not the plugin
    config dir `herdr plugin list` prints."""
    if sys.platform == "darwin":
        base = HOME / "Library/Application Support"
    else:
        base = HOME / ".config"
    return base / "herdr-auto-title/config.env"


def repo_skills(tree):
    return sorted(path.parent for path in (REPO_ROOT / tree).glob("*/SKILL.md"))


def managed_links():
    links = [
        ("zsh", REPO_ROOT / "zsh/zshrc", HOME / ".zshrc"),
        ("zsh", REPO_ROOT / "starship/starship.toml", HOME / ".config/starship.toml"),
        ("ghostty", REPO_ROOT / "ghostty/config", HOME / ".config/ghostty/config"),
        ("herdr", REPO_ROOT / "herdr/config.toml", HOME / ".config/herdr/config.toml"),
        ("herdr", REPO_ROOT / "herdr/auto-title.env", herdr_auto_title_config_path()),
    ]

    shader_dir = REPO_ROOT / "ghostty/shaders"
    if shader_dir.is_dir():
        for shader_file in sorted(shader_dir.glob("*.glsl")):
            links.append(
                (
                    "ghostty",
                    shader_file,
                    HOME / ".config/ghostty/shaders" / shader_file.name,
                )
            )
    theme_dir = REPO_ROOT / "ghostty/themes"
    if theme_dir.is_dir():
        for theme_file in sorted(theme_dir.iterdir()):
            if theme_file.is_file():
                links.append(
                    (
                        "ghostty",
                        theme_file,
                        HOME / ".config/ghostty/themes" / theme_file.name,
                    )
                )

    links.append(
        ("btop", REPO_ROOT / "btop/btop.conf", HOME / ".config/btop/btop.conf")
    )
    links.append(
        ("gh", REPO_ROOT / "github/gh-dash.yml", HOME / ".config/gh-dash/config.yml")
    )

    # skills/ holds the skills any agent can run, claude/skills the ones that
    # drive Claude itself. Codex and Pi read ~/.agents/skills; Claude reads
    # only its own config dirs, so those get both trees.
    shared_skills = repo_skills("skills")
    for skill in shared_skills:
        links.append(("skills", skill, HOME / ".agents/skills" / skill.name))
    claude_skills = shared_skills + repo_skills("claude/skills")
    for config_dir in claude_config_dirs():
        links.append(
            (
                "claude",
                REPO_ROOT / "agents/global-rules.md",
                config_dir / "rules/dotfiles-agents.md",
            )
        )
        for skill in claude_skills:
            links.append(("claude", skill, config_dir / "skills" / skill.name))
    links.append(
        (
            "claude",
            REPO_ROOT / "claude/statusline-command.sh",
            HOME / ".claude/statusline-command.sh",
        )
    )
    for script in sorted((REPO_ROOT / "claude/hooks").glob("*.sh")):
        links.append(("claude", script, HOME / ".claude/hooks" / script.name))
    links.append(
        ("codex", REPO_ROOT / "agents/global-rules.md", HOME / ".codex/AGENTS.md")
    )
    for job, (source, _, _) in JOBS.items():
        links.append(("jobs", REPO_ROOT / source, HOME / ".local/bin" / job))

    pi_extensions_dir = REPO_ROOT / "pi/extensions"
    if pi_extensions_dir.is_dir():
        for extension in sorted(pi_extensions_dir.iterdir()):
            is_extension_file = extension.is_file() and extension.suffix == ".ts"
            is_extension_dir = extension.is_dir() and (extension / "index.ts").is_file()
            if is_extension_file or is_extension_dir:
                links.append(
                    ("pi", extension, HOME / ".pi/agent/extensions" / extension.name)
                )

    pets_dir = REPO_ROOT / "codex/pets"
    if pets_dir.is_dir():
        for pet_dir in sorted(pets_dir.iterdir()):
            if (pet_dir / "pet.json").is_file() and (
                pet_dir / "spritesheet.webp"
            ).is_file():
                links.append(
                    ("codex-pets", pet_dir, HOME / ".codex/pets" / pet_dir.name)
                )

    links.append(("neovim", REPO_ROOT / "neovim", HOME / ".config/nvim"))

    return links


def links_for(category):
    return [
        (source, target) for cat, source, target in managed_links() if cat == category
    ]


def apply_links(links):
    applied = 0
    for source, target in links:
        if not Path(source).exists():
            raise FileNotFoundError(f"missing repo source: {source}")
        link_file(source, target)
        applied += 1
    return applied


def install_state_dir():
    return HOME / ".local/state/dotfiles"


def reconcile_repo_links():
    state_path = install_state_dir() / "links.json"
    previous = load_json_object(state_path, "dotfiles link state")
    if previous is None:
        return

    home = HOME.resolve()
    desired = set()
    current = {}
    for _, source, path in managed_links():
        target = path.parent.resolve() / path.name
        if not target.is_relative_to(home):
            continue
        source = str(source.resolve())
        desired.add(str(target))
        if target.is_symlink() and os.readlink(target) == source:
            current[str(target)] = source

    for path in sorted(previous.keys() - desired):
        target = Path(path)
        if (
            target.is_relative_to(home)
            and target.parent.resolve() / target.name == target
            and target.is_symlink()
            and os.readlink(target) == previous[path]
        ):
            target.unlink()
            print(f"removed retired dotfiles link: {target}")

    write_json_object(state_path, current)


def install_homebrew():
    print("installing homebrew")
    if VERIFY_MODE:
        print("verify mode: skipping homebrew bootstrap")
        return False
    if command_exists("brew"):
        print("homebrew already installed")
        return True
    if (
        sys.platform.startswith("linux")
        and os.environ.get("INSTALL_HOMEBREW", "0") != "1"
    ):
        print(
            "skipping homebrew bootstrap on linux (set INSTALL_HOMEBREW=1 to force install)"
        )
        return False
    env = os.environ.copy()
    env["NONINTERACTIVE"] = "1"
    try:
        run(
            [
                "/bin/bash",
                "-c",
                "curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh | /bin/bash",
            ],
            env=env,
        )
    except subprocess.CalledProcessError:
        print(
            "warning: unable to install homebrew; continuing without brew-managed packages"
        )
        return False
    return command_exists("brew")


def install_github_cli():
    print("installing github cli")
    apply_links(links_for("gh"))
    if VERIFY_MODE:
        print("verify mode: skipping github cli package/extension bootstrap")
        return
    if not install_homebrew_only_package("gh"):
        print("skipping github cli extensions: gh is not installed")
        return

    try:
        extension_output = subprocess.check_output(
            ["gh", "extension", "list"], text=True, stderr=subprocess.DEVNULL
        )
    except subprocess.CalledProcessError:
        print(
            "skipping github cli extensions: gh is not authenticated "
            "(run `gh auth login`, then re-run install.py)"
        )
        return

    installed_extensions = {
        columns[1]
        for line in extension_output.splitlines()
        if len(columns := line.split("\t")) >= 2
    }
    for extension in GH_EXTENSIONS:
        if extension in installed_extensions:
            print(f"github cli extension {extension} already installed")
        else:
            try:
                run(["gh", "extension", "install", extension])
            except subprocess.CalledProcessError:
                print(
                    f"warning: unable to install gh extension {extension}; continuing"
                )


def install_zsh_stack():
    print("installing zsh")
    if VERIFY_MODE:
        print("verify mode: skipping zsh package/plugin bootstrap")
    else:
        install_package("zsh")
        if not command_exists("zsh"):
            print("skipping zsh setup: zsh is not installed")
            return

        print("installing oh my zsh")
        oh_my_zsh_dir = HOME / ".oh-my-zsh"
        if oh_my_zsh_dir.is_dir():
            print("oh my zsh already installed")
        else:
            env = os.environ.copy()
            env["RUNZSH"] = "no"
            env["CHSH"] = "no"
            env["KEEP_ZSHRC"] = "yes"
            run(
                [
                    "sh",
                    "-c",
                    "curl -fsSL https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/tools/install.sh | sh",
                ],
                env=env,
            )

        print("installing zsh plugins")
        install_package("direnv")
        install_package("starship")
        install_package("fd")
        zsh_custom = os.environ.get("ZSH_CUSTOM", str(HOME / ".oh-my-zsh/custom"))
        clone_if_missing(
            "https://github.com/zsh-users/zsh-autosuggestions",
            Path(zsh_custom) / "plugins/zsh-autosuggestions",
        )
        clone_if_missing(
            "https://github.com/zsh-users/zsh-syntax-highlighting",
            Path(zsh_custom) / "plugins/zsh-syntax-highlighting",
        )

        if install_package("fzf"):
            prefix = brew_prefix()
            if prefix:
                fzf_install = Path(prefix) / "opt/fzf/install"
                if fzf_install.exists():
                    run([str(fzf_install), "--all", "--no-update-rc"])
                else:
                    print(f"skipping fzf installer (not found at {fzf_install})")

    print("applying zsh config")
    apply_links(links_for("zsh"))


def install_ghostty():
    print("applying ghostty config")
    apply_links(links_for("ghostty"))


def herdr_command():
    if command_exists("herdr"):
        return "herdr"
    installer_binary = HOME / ".local/bin/herdr"
    return str(installer_binary) if installer_binary.is_file() else None


def herdr_installed():
    return herdr_command() is not None


def lazy_lock_commit(plugin_name):
    # herdr-splits ships both halves from one repo: the herdr-side actions and
    # the neovim-side plugin have to speak the same protocol, so pin herdr's copy
    # to whatever lazy already pinned instead of drifting onto the default branch.
    lockfile = REPO_ROOT / "neovim/lazy-lock.json"
    try:
        pins = json.loads(lockfile.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    entry = pins.get(plugin_name)
    return entry.get("commit") if isinstance(entry, dict) else None


def install_herdr_plugins():
    herdr = herdr_command()
    if herdr is None:
        print("skipping herdr plugins: herdr is not installed")
        return

    try:
        plugin_output = subprocess.check_output(
            [herdr, "plugin", "list"], text=True, stderr=subprocess.DEVNULL
        )
    except (subprocess.CalledProcessError, OSError):
        print("skipping herdr plugins: unable to list installed plugins")
        return

    for repo, plugin_id in HERDR_PLUGINS:
        if plugin_id in plugin_output:
            print(f"herdr plugin {plugin_id} already installed")
            continue
        commit = lazy_lock_commit(repo.rsplit("/", 1)[-1])
        pin = ["--ref", commit] if commit else []
        try:
            run([herdr, "plugin", "install", repo, *pin, "-y"])
        except subprocess.CalledProcessError:
            print(f"warning: unable to install herdr plugin {repo}; continuing")

    for relative_path, plugin_id in HERDR_LOCAL_PLUGINS:
        if plugin_id in plugin_output:
            print(f"herdr plugin {plugin_id} already linked")
            continue
        try:
            run([herdr, "plugin", "link", str(REPO_ROOT / relative_path)])
        except subprocess.CalledProcessError:
            print(f"warning: unable to link herdr plugin {relative_path}; continuing")

    try:
        status = subprocess.check_output(
            [herdr, "status", "server"], text=True, stderr=subprocess.DEVNULL
        )
    except (subprocess.CalledProcessError, OSError):
        return
    if "status: running" not in status:
        return
    try:
        run([herdr, "server", "reload-config"])
    except subprocess.CalledProcessError:
        print(
            "warning: unable to reload herdr config; restart herdr to pick up plugins"
        )


def install_herdr():
    print("installing herdr")
    if VERIFY_MODE:
        print("verify mode: skipping herdr bootstrap")
    elif herdr_installed():
        print("herdr already installed")
    else:
        try:
            run(["sh", "-c", f"curl -fsSL {HERDR_INSTALL_URL} | sh"])
        except subprocess.CalledProcessError:
            print("warning: unable to install herdr; continuing")

    print("applying herdr config")
    apply_links(links_for("herdr"))

    if not VERIFY_MODE:
        # herdr compiles auto-title from source when it installs it, so go has
        # to be there first.
        install_package("go")
        print("installing herdr plugins")
        install_herdr_plugins()


def install_terminal_browser():
    print("installing terminal-browser")
    if VERIFY_MODE:
        print("verify mode: skipping terminal-browser bootstrap")
    elif (
        command_exists("terminal-browser")
        or (HOME / ".local/bin/terminal-browser").is_file()
    ):
        print("terminal-browser already installed")
    elif command_exists("brew"):
        install_package("terminal-browser")
    else:
        try:
            run(["bash", "-c", f"curl -fsSL {TERMINAL_BROWSER_INSTALL_URL} | bash"])
        except subprocess.CalledProcessError:
            print("warning: unable to install terminal-browser; continuing")


CLAUDE_SETTINGS_KEYS = (
    "permissions",
    "statusLine",
    "model",
    "modelSettings",
    "skipDangerousModePermissionPrompt",
    "skipAutoPermissionPrompt",
)
CLAUDE_GLOBAL_CONFIG = {
    "lspRecommendationDisabled": True,
    # Fullscreen TUI auto-opens the /diff panel on terminals >= 144 columns
    # unless this is explicitly false.
    "diffSidebarOpen": False,
}


def claude_config_dirs():
    """claude resolves user-level rules, skills and settings.json relative
    to CLAUDE_CONFIG_DIR, so global config has to land in each dir."""
    # Numbered logins need no registry. Named ~/.claude* logins follow cseat's
    # discovery convention (a .claude.json inside the directory). Do not create
    # phantom accounts on a new machine or mistake backup files for accounts.
    default = HOME / ".claude"
    discovered = {
        path
        for path in HOME.glob(".claude*")
        if path.is_dir()
        and (
            path.name.removeprefix(".claude").isascii()
            and path.name.removeprefix(".claude").isdigit()
            or (path / ".claude.json").is_file()
        )
    }
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    if configured:
        discovered.add(Path(configured).expanduser().absolute())
    return [default] + sorted(discovered - {default}, key=lambda path: str(path))


def claude_global_config_path(config_dir):
    """The default account keeps its global state beside ~/.claude, while
    CLAUDE_CONFIG_DIR accounts keep it inside their config directory."""
    if config_dir == HOME / ".claude":
        return HOME / ".claude.json"
    return config_dir / ".claude.json"


def load_json_object(path, label):
    """Return the JSON object in `path`, {} when it is missing, or None (after
    explaining why) when it cannot be merged into."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"skipping {label}: {path} is not valid JSON ({exc})")
        return None
    if not isinstance(data, dict):
        print(f"skipping {label}: {path} is not a JSON object")
        return None
    return data


def write_json_object(path, data):
    content = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    if not path.is_symlink() and path.is_file():
        if path.read_bytes() == content:
            return
        mode = path.stat().st_mode & 0o777
    else:
        mode = 0o600
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    pending = Path(name)
    try:
        with os.fdopen(fd, "wb") as tmp:
            os.fchmod(tmp.fileno(), mode)
            tmp.write(content)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def config_digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def reconcile_json_settings(target, values, *, children=None):
    settings = load_json_object(target, "dotfiles settings")
    if settings is None:
        return
    target_path = target.parent.resolve() / target.name
    state_path = (
        install_state_dir() / "json" / f"{config_digest(str(target_path))}.json"
    )
    previous = load_json_object(state_path, "dotfiles settings state")

    sections = {"": values, **(children or {})}
    current = {}
    changed = target.is_symlink()
    for name, desired in sections.items():
        old = (previous or {}).get(name, {})
        live = settings if not name else settings.get(name, {})
        if not isinstance(live, dict):
            print(f"skipping {target} {name}: expected a JSON object")
            current[name] = old
            continue
        if isinstance(old, dict):
            for key in old.keys() - desired.keys():
                if key in live and config_digest(live[key]) == old[key]:
                    del live[key]
                    changed = True
        for key, value in desired.items():
            if key not in live or config_digest(live[key]) != config_digest(value):
                live[key] = value
                changed = True
        if name and live:
            settings[name] = live
        current[name] = {key: config_digest(value) for key, value in desired.items()}

    if changed:
        write_json_object(target, settings)
        print(f"reconciled dotfiles settings in {target}")
    if previous is not None:
        write_json_object(state_path, current)


def merge_claude_global_config():
    """Apply durable UI preferences without replacing Claude's account state."""
    for config_dir in claude_config_dirs():
        target = claude_global_config_path(config_dir)
        if target.is_symlink():
            raise RuntimeError(f"refusing to overwrite symlink: {target}")
        reconcile_json_settings(target, CLAUDE_GLOBAL_CONFIG)


def install_claude_herdr_skill():
    herdr = herdr_command()
    if herdr is None:
        print("skipping claude herdr skill: herdr is not installed")
        return
    try:
        skill = subprocess.check_output(
            [herdr, "--skill"], text=True, stderr=subprocess.DEVNULL
        )
    except (subprocess.CalledProcessError, OSError):
        print("skipping claude herdr skill: `herdr --skill` failed")
        return
    if not skill.lstrip().startswith("---"):
        print("skipping claude herdr skill: `herdr --skill` did not return a skill")
        return

    for config_dir in claude_config_dirs():
        target = config_dir / "skills/herdr/SKILL.md"
        if target.is_symlink():
            raise RuntimeError(f"refusing to overwrite symlink: {target}")
        if target.is_file() and target.read_text(encoding="utf-8") == skill:
            print(f"claude herdr skill already current: {target}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(skill, encoding="utf-8")
        print(f"wrote claude herdr skill to {target}")


def merge_claude_settings():
    template = load_json_object(REPO_ROOT / "claude/settings.json", "claude settings")
    if template is None:
        return

    merged_targets = set()
    for config_dir in claude_config_dirs():
        target = config_dir / "settings.json"
        resolved = target.resolve()
        if resolved in merged_targets:
            print(f"claude settings already shared through {target}")
            continue
        merge_claude_settings_into(template, target, CLAUDE_SETTINGS_KEYS)
        merged_targets.add(resolved)


def merge_claude_settings_into(template, target, keys):
    if target.is_symlink():
        raise RuntimeError(f"refusing to overwrite symlink: {target}")
    hooks = template.get("hooks", {})
    if not isinstance(hooks, dict):
        print("skipping Claude settings merge: repo hooks must be a JSON object")
        return
    reconcile_json_settings(
        target,
        {key: template[key] for key in keys if key in template},
        children={"hooks": hooks},
    )


def cseat_config_path():
    explicit = os.environ.get("CSEAT_CONFIG")
    if explicit:
        return Path(explicit).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or HOME / ".config"
    return Path(base) / "cseat/config.toml"


def point_cseat_at_claude_settings():
    """Claude Code rewrites a seat's settings.json at runtime (/model, the
    auto-mode prompt), so the merged keys drift until the next install. cseat
    passes its settings_template to every launch as --settings, which outranks
    the seat's file and which claude never writes, so the repo's file wins."""
    target = cseat_config_path()
    if not target.is_file():
        print("skipping cseat settings template: cseat has no config here")
        return
    source = REPO_ROOT / "claude/settings.json"
    value = (
        f"~/{source.relative_to(HOME)}" if source.is_relative_to(HOME) else str(source)
    )
    line = f"settings_template = {json.dumps(value)}"
    text = target.read_text(encoding="utf-8")
    # Top-level keys must precede the first [table]; one under a table is
    # another key's setting.
    match = re.search(r"^\s*\[", text, re.MULTILINE)
    split = match.start() if match else len(text)
    preamble, tables = text[:split], text[split:]
    existing = re.compile(r"^settings_template\s*=.*$", re.MULTILINE)
    if existing.search(preamble):
        updated = existing.sub(lambda _: line, preamble, count=1) + tables
    else:
        updated = f"{line}\n\n{text}"
    if updated == text:
        print(f"cseat already launches with {value}")
        return
    target.write_text(updated, encoding="utf-8")
    print(f"pointed cseat's settings_template at {value} in {target}")


def install_claude():
    print("applying claude config")
    # AGENTS.md is a project convention; global Claude instructions must live
    # under rules/ to load in every project (including older worktrees).
    apply_links(links_for("claude"))
    merge_claude_settings()
    point_cseat_at_claude_settings()
    merge_claude_global_config()
    install_claude_herdr_skill()
    # statechart gets TLC, Java and Lean from mise on its first run.
    install_homebrew_only_package("mise")
    if not VERIFY_MODE:
        install_claude_external_skills()
        install_claude_herdr_integrations()


def install_claude_external_skills():
    skills_dir = HOME / ".claude/skills"
    for source, names in CLAUDE_EXTERNAL_SKILLS.items():
        missing = [name for name in names if not (skills_dir / name).is_dir()]
        if missing:
            if not ensure_npm():
                print(f"skipping {source} skills: npm is not available")
                continue
            # Unset CLAUDE_CONFIG_DIR so the CLI writes to ~/.claude, not to
            # whichever account runs this.
            env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
            env["DO_NOT_TRACK"] = "1"
            skill_args = [arg for name in missing for arg in ("-s", name)]
            cmd = ["npx", "-y", SKILLS_CLI, "add", source, "-g", "-a", "claude-code"]
            try:
                run([*cmd, *skill_args, "-y"], env=env)
            except subprocess.CalledProcessError:
                print(f"warning: unable to install {source} skills; continuing")
                continue
        for config_dir in claude_config_dirs():
            if config_dir == HOME / ".claude":
                continue
            for name in names:
                if (skills_dir / name).is_dir():
                    link_file(skills_dir / name, config_dir / "skills" / name)


def write_if_changed(path, content):
    """Write `content` (bytes) to `path` and report whether it changed."""
    if path.is_file() and path.read_bytes() == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return True


def job_path():
    """launchd and systemd start jobs with none of the shell setup."""
    entries = [str(HOME / ".local/bin")]
    prefix = brew_prefix()
    if prefix:
        entries += [f"{prefix}/bin", f"{prefix}/sbin"]
    entries += ["/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    return ":".join(dict.fromkeys(entries))


def launchd_plist(job):
    _, state, _ = JOBS[job]
    log = str(HOME / ".local/state" / state / "launchd.log")
    return {
        "Label": f"com.young.{job}",
        # macOS grants ~/Documents, where the repo lives, per binary and denies
        # it to a launchd-run shell, so the job starts through python, which
        # holds that grant (Settings > Privacy > Files and Folders).
        "ProgramArguments": [
            sys.executable,
            "-c",
            "import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:]).returncode)",
            str(HOME / ".local/bin" / job),
        ],
        # The ten-minute ticks stop while the Mac sleeps; the 09:00 slot is the
        # one launchd runs at the first wake when the Mac sleeps through it.
        "StartCalendarInterval": {"Hour": 9, "Minute": 0},
        "StartInterval": 600,
        "RunAtLoad": True,
        "EnvironmentVariables": {"PATH": job_path()},
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }


def launchd_job_disabled(domain, label):
    listing = subprocess.run(
        ["launchctl", "print-disabled", domain],
        capture_output=True,
        text=True,
    ).stdout
    return bool(re.search(rf'"{re.escape(label)}" => (disabled|true)', listing))


def install_launchd_job(job):
    label = f"com.young.{job}"
    plist = HOME / f"Library/LaunchAgents/{label}.plist"
    changed = write_if_changed(plist, plistlib.dumps(launchd_plist(job)))
    if VERIFY_MODE:
        print("verify mode: skipping launchctl")
        return
    domain = f"gui/{os.getuid()}"
    service = f"{domain}/{label}"
    loaded = (
        subprocess.run(
            ["launchctl", "print", service],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )
    # A machine turns a job off with `launchctl disable`, which launchd keeps
    # for that machine alone: the audit runs on one of the person's machines.
    if launchd_job_disabled(domain, label):
        if loaded:
            subprocess.run(["launchctl", "bootout", service], stderr=subprocess.DEVNULL)
        print(f"launchd job {label} is disabled here; leaving it off")
        return
    if loaded and not changed:
        print(f"launchd job {label} already loaded")
        return
    if loaded:
        subprocess.run(["launchctl", "bootout", service], stderr=subprocess.DEVNULL)
    try:
        run(["launchctl", "bootstrap", domain, str(plist)])
    except subprocess.CalledProcessError:
        print(f"warning: launchctl would not load {plist}; it loads at the next login")


def systemd_units(job):
    _, _, description = JOBS[job]
    service = f"""[Unit]
Description={description}

[Service]
Type=oneshot
Environment="PATH={job_path()}"
ExecStart={HOME / ".local/bin" / job}
"""
    # Persistent runs a tick missed while the machine was off or asleep at the
    # next start.
    timer = f"""[Unit]
Description={description}, every ten minutes

[Timer]
OnCalendar=*:0/10
Persistent=true

[Install]
WantedBy=timers.target
"""
    return {f"{job}.service": service, f"{job}.timer": timer}


def install_systemd_job(job):
    unit_dir = HOME / ".config/systemd/user"
    # A timer linked to /dev/null is systemd's mask: the machine's own off switch.
    timer = unit_dir / f"{job}.timer"
    if timer.is_symlink() and os.path.realpath(timer) == os.devnull:
        print(f"systemd timer {timer.name} is masked here; leaving it off")
        return
    changed = False
    for name, content in systemd_units(job).items():
        changed |= write_if_changed(unit_dir / name, content.encode())
    if VERIFY_MODE:
        print("verify mode: skipping systemctl")
        return
    if not command_exists("systemctl"):
        print(
            f"skipping {job} schedule: systemctl is not available (run {job} by hand)"
        )
        return
    try:
        if changed:
            run(["systemctl", "--user", "daemon-reload"])
        run(["systemctl", "--user", "enable", "--now", f"{job}.timer"])
    except subprocess.CalledProcessError:
        print(f"skipping {job} schedule: no systemd user session (run {job} by hand)")


def install_jobs():
    print("installing scheduled jobs")
    apply_links(links_for("jobs"))
    for job, (_, state, _) in JOBS.items():
        (HOME / ".local/state" / state).mkdir(parents=True, exist_ok=True)
        if sys.platform == "darwin":
            install_launchd_job(job)
        elif sys.platform.startswith("linux"):
            install_systemd_job(job)
        else:
            print(f"skipping {job} schedule: no scheduler for {sys.platform}")


def node_version():
    if not command_exists("node"):
        return None
    try:
        raw = subprocess.check_output(["node", "--version"], text=True).strip()
    except (subprocess.CalledProcessError, OSError):
        return None
    parts = raw.lstrip("v").split("-", 1)[0].split(".")[:3]
    try:
        return tuple(int(part) for part in parts)
    except ValueError:
        return None


def npm_global_prefix():
    try:
        prefix = subprocess.check_output(["npm", "prefix", "-g"], text=True).strip()
    except (subprocess.CalledProcessError, OSError):
        return None
    return Path(prefix) if prefix else None


def pi_installed():
    if command_exists("pi"):
        return True
    prefix = npm_global_prefix()
    return prefix is not None and (prefix / "bin/pi").exists()


def ensure_npm():
    if not command_exists("npm"):
        install_package("node")
        # debian and friends ship npm separately from the nodejs package.
        if not command_exists("npm") and sys.platform.startswith("linux"):
            install_package("npm")
    return command_exists("npm")


def install_pi_cli():
    if not ensure_npm():
        print("skipping pi: npm is not available")
        return

    version = node_version()
    wanted = ".".join(str(part) for part in PI_MIN_NODE_VERSION)
    if version is None or version < PI_MIN_NODE_VERSION:
        found = ".".join(str(part) for part in version) if version else "none"
        print(f"skipping pi: node {wanted}+ is required (found {found})")
        return

    # --ignore-scripts is upstream's documented quick start: pi needs no
    # dependency lifecycle scripts.
    cmd = ["npm", "install", "-g", "--ignore-scripts", PI_NPM_PACKAGE]
    prefix = npm_global_prefix()
    if prefix is not None and not os.access(prefix, os.W_OK):
        privileged = with_privilege(cmd)
        if not privileged:
            print("skipping pi: sudo is required to write to npm's global prefix")
            return
        cmd = privileged

    try:
        run(cmd)
    except subprocess.CalledProcessError:
        print("warning: unable to install pi; continuing")


def install_herdr_integration(target, env=None):
    herdr = herdr_command()
    if herdr is None:
        print(f"skipping {target} herdr integration: herdr is not installed")
        return

    check_kwargs = {"env": env} if env is not None else {}
    try:
        status = subprocess.check_output(
            [herdr, "integration", "status"],
            text=True,
            stderr=subprocess.DEVNULL,
            **check_kwargs,
        )
    except (subprocess.CalledProcessError, OSError):
        status = ""
    if any(line.startswith(f"{target}: current ") for line in status.splitlines()):
        print(f"{target} herdr integration already current")
        return

    try:
        command = [herdr, "integration", "install", target]
        if env is None:
            run(command)
        else:
            run(command, env=env)
    except subprocess.CalledProcessError:
        print(f"warning: unable to install {target} herdr integration; continuing")


def remove_cross_account_claude_herdr_hooks(config_dir):
    """Keep only the Herdr SessionStart hook installed for this Claude account."""
    settings_path = config_dir / "settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return
    hooks = settings.get("hooks")
    groups = hooks.get("SessionStart") if isinstance(hooks, dict) else None
    if not isinstance(groups, list):
        return

    hook_names = ("herdr-agent-state.sh", "herdr-agent-state.ps1")
    expected_hook_paths = tuple(str(config_dir / "hooks" / name) for name in hook_names)
    changed = False
    kept_groups = []
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            kept_groups.append(group)
            continue
        kept_commands = []
        for hook in group["hooks"]:
            command = hook.get("command", "") if isinstance(hook, dict) else ""
            is_herdr_hook = isinstance(command, str) and any(
                name in command for name in hook_names
            )
            is_expected_hook = isinstance(command, str) and any(
                path in command for path in expected_hook_paths
            )
            if is_herdr_hook and not is_expected_hook:
                changed = True
                continue
            kept_commands.append(hook)
        if kept_commands:
            if len(kept_commands) != len(group["hooks"]):
                group["hooks"] = kept_commands
            kept_groups.append(group)
        elif group["hooks"]:
            changed = True

    if not changed:
        return
    hooks["SessionStart"] = kept_groups
    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    print(f"removed cross-account claude herdr hooks from {settings_path}")


def install_claude_herdr_integrations():
    # Herdr registers its hook in settings.json under the login's own path.
    # Logins that share one settings.json (cseat links each seat's to
    # ~/.claude) keep the first login's registration: installing or cleaning
    # up for a second one would strip it from all of them.
    registered = set()
    for config_dir in claude_config_dirs():
        settings_path = (config_dir / "settings.json").resolve()
        if settings_path in registered:
            print(f"claude herdr integration already shared through {config_dir}")
            continue
        registered.add(settings_path)
        env = os.environ.copy()
        env["CLAUDE_CONFIG_DIR"] = str(config_dir)
        install_herdr_integration("claude", env=env)
        hooks_dir = config_dir / "hooks"
        if any(
            (hooks_dir / name).is_file()
            for name in ("herdr-agent-state.sh", "herdr-agent-state.ps1")
        ):
            remove_cross_account_claude_herdr_hooks(config_dir)


def install_pi_herdr_integration():
    install_herdr_integration("pi")


def merge_pi_settings():
    """Pi rewrites settings.json with runtime state such as the last seen
    changelog version, so the repo's keys are merged into the live file
    instead of linking it into the repo."""
    source = REPO_ROOT / "pi/settings.json"
    target = HOME / ".pi/agent/settings.json"
    template = load_json_object(source, "pi settings")
    if template is None:
        return
    if target.is_symlink() and target.resolve() != source.resolve():
        raise RuntimeError(f"refusing to overwrite symlink: {target}")
    reconcile_json_settings(target, template)


def merge_orca_keybindings():
    source = REPO_ROOT / "orca/keybindings.json"
    target = HOME / ".orca/keybindings.json"
    template = load_json_object(source, "Orca keybindings")
    if template is None:
        return
    if target.is_symlink():
        raise RuntimeError(f"refusing to overwrite symlink: {target}")
    bindings = template.get("keybindings", {})
    if not isinstance(bindings, dict):
        print("skipping Orca keybindings merge: repo keybindings must be a JSON object")
        return

    # Orca also accepts flat files and ignores root bindings once a section exists.
    live = load_json_object(target, "Orca keybindings")
    if live is None:
        return
    if live and "keybindings" not in live:
        reconcile_json_settings(target, bindings, children={"keybindings": {}})
    else:
        reconcile_json_settings(target, {}, children={"keybindings": bindings})


ORCA_SETTING_DEFAULTS = {
    "defaultTuiAgent": None,
    "nativeChatQueueFollowUps": True,
    # On: creating a worktree also fast-forwards the local base branch, in the
    # checkout that has it open too, unless tracked files there have changes.
    "refreshLocalBaseRefOnWorktreeCreate": False,
}


def orca_data_dir():
    if configured := os.environ.get("ORCA_USER_DATA_PATH"):
        return Path(configured).expanduser()
    if sys.platform == "darwin":
        return HOME / "Library/Application Support/orca"
    return Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "orca"


def orca_runtime_endpoint(data_dir):
    metadata_path = data_dir / "orca-runtime.json"
    metadata_stat = metadata_path.lstat()
    uid = os.getuid()
    if (
        not stat.S_ISREG(metadata_stat.st_mode)
        or metadata_stat.st_uid != uid
        or metadata_stat.st_mode & 0o077
    ):
        raise RuntimeError("Orca runtime metadata is not private to this user")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    endpoint = next(
        (item["endpoint"] for item in metadata["transports"] if item["kind"] == "unix"),
        None,
    )
    if not endpoint or not Path(endpoint).is_absolute():
        raise RuntimeError("Orca did not publish a local Unix socket")
    endpoint = Path(endpoint)
    directory = endpoint.parent.lstat()
    listener = endpoint.lstat()
    if (
        not stat.S_ISDIR(directory.st_mode)
        or directory.st_uid != uid
        or directory.st_mode & 0o022
        or not stat.S_ISSOCK(listener.st_mode)
        or listener.st_uid != uid
    ):
        raise RuntimeError(
            "Orca runtime socket is not owned by this user in a trusted directory"
        )
    return endpoint, metadata["authToken"]


def orca_settings_request(runtime, method, params=None):
    # Use Orca's local JSONL RPC so the running app owns the profile write.
    endpoint, token = runtime
    request = {
        "id": str(uuid4()),
        "authToken": token,
        "method": method,
        "params": params,
    }
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(10)
        connection.connect(str(endpoint))
        connection.sendall((json.dumps(request) + "\n").encode("utf-8"))
        with connection.makefile("rb") as response:
            reply = json.loads(response.readline(2 * 1024 * 1024))
    if (
        not isinstance(reply, dict)
        or not reply.get("ok")
        or reply.get("id") != request["id"]
    ):
        raise RuntimeError(f"Orca did not accept {method}")
    settings = reply["result"]["settings"]
    if not isinstance(settings, dict):
        raise RuntimeError("Orca returned invalid settings")
    return settings


def read_or_start_orca_settings(data_dir):
    def read_settings():
        runtime = orca_runtime_endpoint(data_dir)
        return runtime, orca_settings_request(runtime, "settings.get")

    try:
        return read_settings()
    except (FileNotFoundError, ConnectionRefusedError):
        command = shutil.which("orca")
        if command is None and sys.platform == "darwin":
            bundled_cli = Path("/Applications/Orca.app/Contents/Resources/bin/orca")
            if bundled_cli.is_file():
                command = str(bundled_cli)
        if command is None:
            return None
        subprocess.run(
            [command, "open", "--environment", "local"],
            check=True,
            timeout=45,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return read_settings()


def orca_profile_id(data_dir):
    index_path = data_dir / "orca-profile-index.json"
    try:
        return json.loads(index_path.read_text(encoding="utf-8"))["activeProfileId"]
    except FileNotFoundError:
        return "local-default"


def merge_orca_settings():
    if VERIFY_MODE:
        return
    desired = load_json_object(REPO_ROOT / "orca/settings.json", "Orca settings")
    if desired is None:
        return
    if (
        desired.keys() - ORCA_SETTING_DEFAULTS.keys()
        or not isinstance(desired.get("defaultTuiAgent"), (str, type(None)))
        or any(
            not isinstance(desired.get(key, default), bool)
            for key, default in ORCA_SETTING_DEFAULTS.items()
            if isinstance(default, bool)
        )
    ):
        print(
            "skipping Orca settings: repo settings contain unsupported keys or values"
        )
        return

    data_dir = orca_data_dir()
    try:
        profile = orca_profile_id(data_dir)
        identity = config_digest([str(data_dir.resolve()), profile])
        state_path = install_state_dir() / "orca" / f"{identity}.json"
        previous = load_json_object(state_path, "Orca settings ownership")
        if previous is None or not (desired or previous):
            return
        current = read_or_start_orca_settings(data_dir)
        if current is None:
            print(
                "skipping Orca settings: Orca is not installed or its CLI is not on PATH"
            )
            return
        if orca_profile_id(data_dir) != profile:
            raise RuntimeError("the active Orca profile changed during install")
        runtime, live = current
        if ORCA_SETTING_DEFAULTS.keys() - live.keys():
            raise RuntimeError(
                "the installed Orca version does not expose these settings"
            )
        updates = {key: value for key, value in desired.items() if live[key] != value}
        for key in ORCA_SETTING_DEFAULTS.keys() - desired.keys():
            if previous.get(key) == config_digest(live[key]):
                default = ORCA_SETTING_DEFAULTS[key]
                if live[key] != default:
                    updates[key] = default
        if updates:
            applied = orca_settings_request(runtime, "settings.update", updates)
            if any(applied.get(key) != value for key, value in updates.items()):
                raise RuntimeError("Orca did not apply all requested settings")
            print("reconciled dotfiles settings in Orca")
        write_json_object(
            state_path, {key: config_digest(value) for key, value in desired.items()}
        )
    except RuntimeError as exc:
        print(f"warning: unable to apply Orca settings ({exc}); continuing")
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        print(
            f"warning: unable to apply Orca settings ({type(exc).__name__}); continuing"
        )


def link_pi_claude_synced_skills():
    """Expose one current Claude synced bundle to Pi without recursive collisions."""
    synced = HOME / ".claude/skills/synced"
    bundles = []
    if synced.is_dir():
        bundles = [
            path
            for path in synced.iterdir()
            if path.is_dir() and any(path.glob("*/SKILL.md"))
        ]
    if not bundles:
        print("skipping Pi Claude synced skills: no bundle is installed")
        return
    newest = max(bundles, key=lambda path: path.stat().st_mtime)
    link_file(newest, HOME / ".pi/agent/claude-synced-skills")


def install_pi():
    print("installing pi")
    if VERIFY_MODE:
        print("verify mode: skipping pi bootstrap")
    elif pi_installed():
        print("pi already installed")
    else:
        install_pi_cli()

    print("applying pi config")
    merge_pi_settings()
    apply_links(links_for("pi"))
    link_pi_claude_synced_skills()
    if not VERIFY_MODE:
        install_pi_herdr_integration()


def ensure_codex_local_config():
    target = HOME / ".codex/config.toml"
    template = REPO_ROOT / "codex/config.example.toml"

    if target.is_symlink() or target.exists():
        print(f"leaving existing codex config unmanaged: {target}")
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(template, target)
    print(f"created local codex config from {template}: {target}")


def install_codex():
    print("applying codex global instructions")
    apply_links(links_for("codex"))

    ensure_codex_local_config()

    pet_links = links_for("codex-pets")
    if pet_links:
        print("applying codex pets")
        apply_links(pet_links)


def neovim_lua_command(lua):
    return ["nvim", "--headless", f"+lua {lua}", "+qa"]


def neovim_plugin_commands(update=False):
    """lazy.sync() is clean + install + update and rewrites lazy-lock.json.
    lazy.install() clones missing plugins at their locked commits; lazy.restore()
    resets only already-installed ones to the lock, so both are needed."""
    if update:
        print("updating neovim plugins (this rewrites lazy-lock.json)")
        plugins = [neovim_lua_command("require('lazy').sync({wait = true})")]
    else:
        print("installing neovim plugins at their locked commits")
        plugins = [
            neovim_lua_command(
                "require('lazy').install({wait = true, lockfile = true})"
            ),
            neovim_lua_command("require('lazy').restore({wait = true})"),
        ]
    return plugins


def neovim_parser_command():
    """Parsers are not covered by lazy-lock.json: nvim-treesitter pins a
    revision per parser. `-l` skips the user config unless -u names it."""
    config = HOME / ".config/nvim"
    return ["nvim", "-u", str(config / "init.lua"), "-l", str(config / "parsers.lua")]


def ensure_typescript_fallback():
    """typescript-language-server exits during `initialize` without a real
    typescript install, taking the LSP client down with it."""
    target = HOME / ".local/share/nvim/ts-fallback"
    if (target / "node_modules/typescript/lib/tsserver.js").exists():
        print("neovim typescript fallback already installed")
        return
    if VERIFY_MODE:
        print("verify mode: skipping neovim typescript fallback")
        return
    if not command_exists("npm"):
        print("skipping neovim typescript fallback: npm is not available")
        return
    target.mkdir(parents=True, exist_ok=True)
    run(
        [
            "npm",
            "install",
            "--prefix",
            str(target),
            "--no-audit",
            "--no-fund",
            "typescript@5",
        ]
    )


def install_neovim():
    if VERIFY_MODE:
        print("verify mode: skipping neovim package/bootstrap")
        apply_links(links_for("neovim"))
        print("verify mode: skipping neovim plugin bootstrap")
        return
    install_package("neovim")
    install_package("ripgrep")
    install_package("fd")
    install_homebrew_only_package("prettier")
    install_homebrew_only_package("ruff")
    install_homebrew_only_package("tree-sitter-cli")
    install_homebrew_only_package("typescript-language-server")
    ensure_typescript_fallback()
    install_homebrew_only_package("basedpyright")
    install_package("imagemagick")
    install_homebrew_only_package("chafa")
    install_homebrew_only_package("viu")
    install_homebrew_only_package("mercurial")
    ensure_fd_compat_shim()
    if not command_exists("nvim"):
        print("skipping neovim config: nvim is not installed")
        return
    apply_links(links_for("neovim"))
    lock = REPO_ROOT / "neovim/lazy-lock.json"
    pinned = lock.read_bytes()
    for command in neovim_plugin_commands(update=UPDATE_PLUGINS):
        run(command)
        # lazy ends every operation by rewriting the lock from what this machine
        # has checked out. Unless this is an update the repo's lock goes back,
        # so lazy.restore reads the commits a pull brought in.
        if not UPDATE_PLUGINS:
            lock.write_bytes(pinned)
    if command_exists("tree-sitter"):
        run(neovim_parser_command())
    else:
        print("skipping neovim parsers: tree-sitter is not available")


def install_repo_hooks():
    if VERIFY_MODE:
        print("verify mode: skipping repository hooks")
        return
    install_package("pre-commit")
    if not command_exists("pre-commit"):
        print("skipping repository hooks: pre-commit is not installed")
        return
    subprocess.run(["pre-commit", "install"], cwd=REPO_ROOT, check=True)


def run_install_flow():
    install_homebrew()
    install_github_cli()
    install_zsh_stack()
    install_ghostty()
    install_herdr()
    install_btop()
    install_terminal_browser()
    install_claude()
    apply_links(links_for("skills"))
    install_jobs()
    install_codex()
    install_pi()
    merge_orca_keybindings()
    merge_orca_settings()
    install_neovim()
    install_repo_hooks()
    reconcile_repo_links()
    print("Done")


def snapshot_tree(root):
    snapshot = {}
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirpath_path = Path(dirpath)

        kept_dirs = []
        for dirname in sorted(dirnames):
            path = dirpath_path / dirname
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                snapshot[rel] = ("symlink", os.readlink(path))
            else:
                snapshot[rel] = ("dir",)
                kept_dirs.append(dirname)
        dirnames[:] = kept_dirs

        for filename in sorted(filenames):
            path = dirpath_path / filename
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                snapshot[rel] = ("symlink", os.readlink(path))
            elif path.is_file():
                snapshot[rel] = ("file", path.read_bytes())
    return snapshot


def verify_idempotent():
    global HOME, VERIFY_MODE, LINUX_APT_UPDATED

    print("verifying install.py idempotency (safe mode)")
    original_home = HOME
    original_verify = VERIFY_MODE
    original_apt_updated = LINUX_APT_UPDATED
    # claude_config_dirs() adds CLAUDE_CONFIG_DIR, which points outside the
    # temporary HOME when this runs from a Claude session.
    original_claude_config_dir = os.environ.pop("CLAUDE_CONFIG_DIR", None)

    with tempfile.TemporaryDirectory(prefix="dotfiles-idempotent-") as tmpdir:
        HOME = Path(tmpdir) / "home"
        HOME.mkdir(parents=True, exist_ok=True)
        VERIFY_MODE = True
        LINUX_APT_UPDATED = False

        print(f"using temporary HOME: {HOME}")
        run_install_flow()
        first_snapshot = snapshot_tree(HOME)
        run_install_flow()
        second_snapshot = snapshot_tree(HOME)

        backup_files = sorted(HOME.rglob("*.bak.*"))
        if backup_files:
            print(
                "idempotency check failed: backup files were created during verify mode",
                file=sys.stderr,
            )
            for path in backup_files:
                print(f"- {path}", file=sys.stderr)
            sys.exit(1)

        if first_snapshot != second_snapshot:
            print(
                "idempotency check failed: filesystem state changed between run #1 and run #2",
                file=sys.stderr,
            )
            first_keys = set(first_snapshot)
            second_keys = set(second_snapshot)
            for rel in sorted(first_keys - second_keys):
                print(f"- missing after second run: {rel}", file=sys.stderr)
            for rel in sorted(second_keys - first_keys):
                print(f"- added after second run: {rel}", file=sys.stderr)
            for rel in sorted(first_keys & second_keys):
                if first_snapshot[rel] != second_snapshot[rel]:
                    print(f"- changed on second run: {rel}", file=sys.stderr)
            sys.exit(1)

        print("idempotency verification passed")

    HOME = original_home
    VERIFY_MODE = original_verify
    LINUX_APT_UPDATED = original_apt_updated
    if original_claude_config_dir is not None:
        os.environ["CLAUDE_CONFIG_DIR"] = original_claude_config_dir


def parse_args():
    parser = argparse.ArgumentParser(description="Bootstrap dotfiles on macOS/Linux.")
    parser.add_argument(
        "--verify-idempotent",
        action="store_true",
        help="Run a safe two-pass install verification in a temporary HOME.",
    )
    parser.add_argument(
        "--update-plugins",
        action="store_true",
        help=(
            "Update neovim plugins to the newest allowed commits and rewrite "
            "lazy-lock.json. Without this, plugins are pinned to the lockfile."
        ),
    )
    return parser.parse_args()


def main():
    global UPDATE_PLUGINS

    args = parse_args()
    if args.verify_idempotent:
        verify_idempotent()
        return
    UPDATE_PLUGINS = args.update_plugins
    lock = install_state_dir() / "install.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as install_lock:
        fcntl.flock(install_lock.fileno(), fcntl.LOCK_EX)
        run_install_flow()


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        print(
            f"command failed with exit code {exc.returncode}: {exc.cmd}",
            file=sys.stderr,
        )
        sys.exit(exc.returncode)

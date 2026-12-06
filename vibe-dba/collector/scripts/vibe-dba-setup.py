#!/usr/bin/env python3
"""Make the Vibe DBA collector available to MariaDB Shell and its MCP server.

Three steps, each skipped when it is already done:

1. Copy the shell plugin from this checkout (or Claude Code plugin) into the
   shell's plugin directory, so the shell and this copy run the same version.
2. Add `vibe_dba` to the extension groups the MCP server serves, keeping the
   groups already there.
3. Allow the MCP server to write collections to each DIRECTORY given.

Nothing here talks to a database. The MCP server that serves the tools is
whichever one runs `mariadb-shell -- mcp start-server` for this user, such as
the `mariadb` server of MariaDB's ai-plugins for Claude Code. It reads the
changed settings when it starts, so restart it afterwards.

    python3 vibe-dba-setup.py --check         report, change nothing
    python3 vibe-dba-setup.py ~/vibe-dba      set up, allow ~/vibe-dba
"""

import argparse
import filecmp
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(os.path.dirname(HERE), "shell-plugin", "vibe_dba")
GROUP = "vibe_dba"


def read_constant(path, name):
    try:
        with open(os.path.join(path, "common.py"), encoding="utf-8") as f:
            match = re.search(rf'^{name} = "([^"]+)"', f.read(), re.MULTILINE)
    except OSError:
        return None
    return match.group(1) if match else None


def version_tuple(text):
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


def shell_version(binary):
    try:
        out = subprocess.run([binary, "--version"], capture_output=True,
                             text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"Ver (\d+\.\d+\.\d+)", out)
    return match.group(1) if match else None


def find_shell(explicit, minimum):
    """The binary the ai-plugins launcher would pick: MARIADB_SHELL_BIN, then
    PATH, then MARIADB_SHELL_BINDIR (default ~/.local/bin)."""
    candidates = []
    if explicit:
        candidates.append(explicit)
    if os.environ.get("MARIADB_SHELL_BIN"):
        candidates.append(os.environ["MARIADB_SHELL_BIN"])
    on_path = shutil.which("mariadb-shell")
    if on_path:
        candidates.append(on_path)
    bindir = os.environ.get("MARIADB_SHELL_BINDIR",
                            os.path.expanduser("~/.local/bin"))
    candidates.append(os.path.join(bindir, "mariadb-shell"))

    seen = []
    for binary in candidates:
        if binary in [b for b, _ in seen] or not os.access(binary, os.X_OK):
            continue
        version = shell_version(binary)
        seen.append((binary, version))
        if version and version_tuple(version) >= version_tuple(minimum):
            return binary, version, seen
    return None, None, seen


def config_home():
    """Where the shell keeps plugins and MCP settings for this user."""
    if os.environ.get("MARIADB_SHELL_USER_CONFIG_HOME"):
        return os.environ["MARIADB_SHELL_USER_CONFIG_HOME"]
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA", ""), "MariaDB",
                            "mariadb-shell")
    return os.path.expanduser("~/.mariadb-shell")


def plugin_files(path):
    return sorted(n for n in os.listdir(path) if n.endswith(".py"))


def installed_state(target):
    """(state, detail): missing, broken-link, same, link, or different."""
    if os.path.islink(target) and not os.path.exists(target):
        return "broken-link", os.readlink(target)
    if not os.path.isdir(target):
        return "missing", None
    if os.path.realpath(target) == os.path.realpath(SOURCE):
        return "same", "linked to this copy"
    names = plugin_files(SOURCE)
    match, mismatch, errors = filecmp.cmpfiles(SOURCE, target, names,
                                               shallow=False)
    if not mismatch and not errors and plugin_files(target) == names:
        return "same", None
    version = read_constant(target, "VERSION") or read_constant(
        target, "COLLECTOR_VERSION") or "unknown version"
    if os.path.islink(target):
        return "link", f"{os.readlink(target)} ({version})"
    return "different", version


def install_plugin(target):
    """Copy the plugin's .py files into place, replacing what is there."""
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".vibe_dba-", dir=parent)
    os.chmod(staging, 0o755)
    for name in plugin_files(SOURCE):
        shutil.copy2(os.path.join(SOURCE, name), staging)
    if os.path.islink(target) or os.path.isfile(target):
        os.remove(target)
    elif os.path.isdir(target):
        shutil.rmtree(target)
    os.rename(staging, target)


def mcp_settings(shell):
    result = subprocess.run([shell, "--", "mcp", "setup", "--show", "--json"],
                            capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        sys.exit(f"`mariadb-shell -- mcp setup --show --json` failed:\n"
                 f"{result.stderr or result.stdout}")
    # The JSON is the last thing printed; anything before it is a notice.
    text = result.stdout
    return json.loads(text[text.index("{"):])


def main():
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        epilog="Environment: MARIADB_SHELL_BIN, MARIADB_SHELL_BINDIR and "
               "MARIADB_SHELL_USER_CONFIG_HOME are honoured as the shell and "
               "the ai-plugins launcher honour them.")
    parser.add_argument("directories", nargs="*", metavar="DIRECTORY",
                        help="directory the MCP tools may write collections "
                             "under; created if missing")
    parser.add_argument("--check", action="store_true",
                        help="report what is set up, and change nothing")
    parser.add_argument("--shell", help="the mariadb-shell binary to use")
    parser.add_argument("--replace-link", action="store_true",
                        help="replace a plugin that is a symlink to another "
                             "checkout; by default such a link is kept")
    args = parser.parse_args()

    minimum = read_constant(SOURCE, "SHELL_VERSION_MIN")
    version = read_constant(SOURCE, "VERSION")
    print(f"Vibe DBA collector {version}, needs MariaDB Shell {minimum}+")

    shell, shell_ver, seen = find_shell(args.shell, minimum)
    if not shell:
        found = ", ".join(f"{b} ({v or 'unknown version'})" for b, v in seen)
        print(f"\nNo MariaDB Shell {minimum} or later found"
              + (f"; found {found}." if found else "."))
        print("Install it per user into ~/.local, no root needed:\n"
              "  curl -fsSL https://github.com/mariadb-corporation/"
              "mariadb-shell/raw/main/install.sh | bash\n"
              "The `mariadb` MCP server of MariaDB's ai-plugins also installs "
              "it the first time it starts.")
        return 1
    print(f"MariaDB Shell {shell_ver}: {shell}")

    changed = False
    target = os.path.join(config_home(), "plugins", "vibe_dba")
    state, detail = installed_state(target)
    if state == "same":
        print(f"Shell plugin: {target} is this version"
              + (f" ({detail})" if detail else ""))
    elif state == "link" and not args.replace_link:
        print(f"Shell plugin: {target} links to {detail}; kept, as a "
              "developer's checkout (--replace-link replaces it)")
    else:
        what = {"missing": "not installed",
                "broken-link": f"a broken link to {detail}",
                "link": f"a link to {detail}",
                "different": f"version {detail}"}[state]
        if args.check:
            print(f"Shell plugin: {target} is {what}; setup would install "
                  f"{version}")
        else:
            install_plugin(target)
            changed = True
            print(f"Shell plugin: installed {version} into {target} "
                  f"(was {what})")

    settings = mcp_settings(shell)
    groups = list(settings.get("extension_groups", {})
                  .get("served_by_default", []))
    available = settings.get("extension_groups", {}).get("available", {})
    allowed = settings.get("allowed_paths", [])
    if settings.get("multi_tenant"):
        print("\nWarning: this MCP server is multi-tenant, and a multi-tenant "
              "server serves no extension groups. The tools are reached only "
              "through a single-user server.")

    setup = []
    if GROUP in groups:
        print(f"MCP group: {GROUP} is served")
    else:
        merged = groups + [GROUP]
        setup.append(f"--extensionGroups={','.join(merged)}")
        print(f"MCP group: {GROUP} is not served"
              + ("; setup would add it" if args.check else ""))
    plugin_in_place = state in ("same", "link") or not args.check
    if GROUP not in available and plugin_in_place:
        print(f"Warning: the shell offers no `{GROUP}` extension group, so "
              "the plugin did not load. `mariadb-shell -- vibeDba version` "
              "shows why.")

    for directory in args.directories:
        path = os.path.abspath(os.path.expanduser(directory))
        if not args.check:
            os.makedirs(path, exist_ok=True)
        inside = any(path == p or path.startswith(p.rstrip(os.sep) + os.sep)
                     for p in allowed)
        if inside:
            print(f"Allowed path: {path} is allowed")
        else:
            setup.append(f"--addPaths={path}")
            print(f"Allowed path: {path} is not allowed"
                  + ("; setup would add it" if args.check else ""))
    if not args.directories:
        print("Allowed paths: " + (", ".join(allowed) if allowed else
              "none; the MCP server asks before writing anywhere"))

    if setup and not args.check:
        command = [shell, "--", "mcp", "setup", "--nonInteractive=true"] + setup
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=120)
        if result.returncode != 0:
            sys.exit(f"`mariadb-shell -- mcp setup` failed:\n"
                     f"{result.stderr or result.stdout}")
        changed = True
        settings = mcp_settings(shell)
        if GROUP not in settings["extension_groups"]["served_by_default"]:
            sys.exit(f"`mcp setup` ran, but {GROUP} is still not served.")
        print("MCP settings: updated " + " ".join(setup))

    if args.check:
        ready = state in ("same", "link") and GROUP in groups
        print("\nReady." if ready else
              "\nNot ready: run this script without --check to set it up.")
        return 0 if ready else 2
    if changed:
        print("\nDone. A running MCP server keeps its tools until it restarts: "
              "in Claude Code run /mcp and reconnect the `mariadb` server, or "
              "start a new session.")
    else:
        print("\nNothing to change.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

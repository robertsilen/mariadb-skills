#!/usr/bin/env python3
"""Package the Vibe DBA shell plugin for MariaDB Shell's plugin manager.

Writes two files:

* dist/vibe_dba-<version>.zip: the plugin, with init.py at the top level,
  which is how `plugins.install()` extracts it into ~/.mariadb-shell/plugins/vibe_dba.
* mariadb-shell-plugins-manifest.json: the repository manifest that
  `plugins.repositories.add()` reads, pointing at the zip.

The version comes from VERSION in shell-plugin/vibe_dba/common.py, and must match
the Claude Code plugin's .claude-plugin/plugin.json. Upload the zip
to --base-url (by default a GitHub release named vibe-dba-v<version>) before
publishing the manifest, or testers get a manifest whose download fails.

    python3 scripts/build-plugin-package.py
    python3 scripts/build-plugin-package.py --base-url http://127.0.0.1:8000
"""

import argparse
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
COLLECTOR = os.path.dirname(HERE)
PLUGIN_DIR = os.path.join(COLLECTOR, "shell-plugin", "vibe_dba")
DEFAULT_REPO = "robertsilen/mariadb-skills"


def read_constant(name):
    with open(os.path.join(PLUGIN_DIR, "common.py"), encoding="utf-8") as f:
        match = re.search(rf'^{name} = "([^"]+)"', f.read(), re.MULTILINE)
    if not match:
        sys.exit(f"{name} not found in shell-plugin/vibe_dba/common.py")
    return match.group(1)


def build_zip(path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(os.listdir(PLUGIN_DIR)):
            if name.endswith(".py"):
                zf.write(os.path.join(PLUGIN_DIR, name), arcname=name)


def manifest(version, shell_min, zip_url, manifest_url):
    return {
        "fileType": "MariaDB Shell Plugins Manifest",
        "version": "0.0.1",
        "repository": {
            "name": "Vibe DBA",
            "description": "Vibe DBA health-check collector for MariaDB Server, "
                           "a MariaDB Foundation prototype.",
            "url": manifest_url,
        },
        "plugins": [{
            "name": "vibeDba",
            "caption": "Vibe DBA collector",
            "moduleName": "vibe_dba",
            "description": "Collects configuration, schema and time-series "
                           "counters from a MariaDB server for the Vibe DBA "
                           "skill. Read-only towards the database. Also "
                           "offered to AI agents as the MCP tool group "
                           "vibe_dba.",
            "latestVersion": version,
            "versions": [{
                "version": version,
                "developmentStage": "preview",
                "shellVersionMin": shell_min,
                "urls": {"community": zip_url},
            }],
        }],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base-url", help="URL the zip is downloaded from, "
                        "without the file name. Default: the GitHub release "
                        f"vibe-dba-v<version> of {DEFAULT_REPO}")
    parser.add_argument("--manifest-url", help="URL the manifest is published "
                        "at, recorded in it. Default: its raw GitHub URL on "
                        "the vibe-dba-shell-plugin branch")
    parser.add_argument("--manifest-out", default=os.path.join(
        COLLECTOR, "mariadb-shell-plugins-manifest.json"))
    parser.add_argument("--dist", default=os.path.join(COLLECTOR, "dist"))
    args = parser.parse_args()

    version = read_constant("VERSION")
    shell_min = read_constant("SHELL_VERSION_MIN")
    claude_manifest = os.path.join(os.path.dirname(COLLECTOR),
                                   ".claude-plugin", "plugin.json")
    with open(claude_manifest, encoding="utf-8") as f:
        claude_version = json.load(f).get("version")
    if claude_version != version:
        sys.exit(f"VERSION is {version} but .claude-plugin/plugin.json says "
                 f"{claude_version}: release both with the same version.")
    base_url = (args.base_url or
                f"https://github.com/{DEFAULT_REPO}/releases/download/vibe-dba-v{version}")
    manifest_url = (args.manifest_url or
                    f"https://raw.githubusercontent.com/{DEFAULT_REPO}/"
                    "vibe-dba-shell-plugin/vibe-dba/collector/"
                    "mariadb-shell-plugins-manifest.json")

    os.makedirs(args.dist, exist_ok=True)
    zip_name = f"vibe_dba-{version}.zip"
    zip_path = os.path.join(args.dist, zip_name)
    build_zip(zip_path)

    data = manifest(version, shell_min, f"{base_url.rstrip('/')}/{zip_name}",
                    manifest_url)
    with open(args.manifest_out, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    print(f"Wrote {zip_path}\nWrote {args.manifest_out}")


if __name__ == "__main__":
    main()

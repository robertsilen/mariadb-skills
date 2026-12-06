# MariaDB Collector

The collector is a [MariaDB Shell](https://github.com/mariadb-corporation/mariadb-shell)
plugin, `shell-plugin/vibe_dba/`. It runs on the Python the shell bundles, connects
through the shell's own session, and needs nothing else on the server — no client
tools, no toolchain.

## Install

The plugin needs MariaDB Shell 26.12.0 or later; an older shell refuses to load it and
says which version it needs. Install the shell, then the plugin from its repository:

```sh
curl -fsSL https://github.com/mariadb-corporation/mariadb-shell/raw/main/install.sh | bash
mariadb-shell --py -e "plugins.repositories.add('https://raw.githubusercontent.com/robertsilen/mariadb-skills/vibe-dba-shell-plugin/vibe-dba/collector/mariadb-shell-plugins-manifest.json')"
mariadb-shell --py -e "plugins.install('vibeDba')"
```

The installer writes to `~/.local` and needs no root. Adding the repository shows what
it contains and asks you to type `yes`. `plugins.update('vibeDba')` fetches a newer
version later, and `plugins.uninstall('vibeDba')` removes it.

From a checkout of this repository, link the plugin instead, so edits take effect at
the next shell start:

```sh
mkdir -p ~/.mariadb-shell/plugins
ln -s "$(pwd)/shell-plugin/vibe_dba" ~/.mariadb-shell/plugins/vibe_dba
```

## Usage

The plugin registers a global `vibeDba` object with two collection functions. The
connection is the shell's own, so credentials, sockets, TLS and the credential store
work as usual. The first argument is the directory to write under:

```sh
mariadb-shell collector@localhost -- vibeDba collect-environment /tmp/collect
mariadb-shell collector@localhost -- vibeDba collect-metrics /tmp/collect --duration=10m
```

From the shell's Python mode the same calls are
`vibeDba.collect_environment('/tmp/collect')` and
`vibeDba.collect_metrics('/tmp/collect', duration='10m')`. `\? vibeDba` lists every
option, and `vibeDba.version()` gives the plugin version. Each call returns the path it
wrote, whether operating-system data was collected, and whether any collector failed.

| Argument or option | Default | |
|---|---|---|
| output directory | current directory | Each run writes `<host>_environment_<date>/` or `<name>_metrics_<timestamp>/` under it |
| `duration` | `5m` | Metrics only. `10m`, `1h30m`, `90s`, plain minutes, or `ctrlc` |
| `hostInfo` | `true` | Collect OS data. Skipped automatically when the server is not on this host |
| `replication` | `false` | Metrics only. Also sample `SHOW SLAVE STATUS` every second |
| `name` | server hostname | Metrics only. Name used in the output directory |
| `package` | `true` | Write a `.tgz` beside the directory |
| `cleanup` | `false` | Remove the directory, keeping only the `.tgz` |
| `verbose` | `false` | Print each collector as it runs |

`duration='ctrlc'` only works from Python mode: the command-line integration (`--`)
does not pass Ctrl-C to plugins, and an agent cannot send one, so give it a fixed
duration.

## Agents: the MCP tools

Both collection functions are also tools of the
[MariaDB MCP Server](https://github.com/mariadb-corporation/mariadb-shell), in the
extension group `vibe_dba`: `vibe_dba.collect_environment` and
`vibe_dba.collect_metrics`. Installing the plugin does not serve them. The setup
script installs the plugin from this checkout if needed, turns the group on, and allows
the directory the agent may write collections to:

```sh
python3 scripts/vibe-dba-setup.py --check          # report only
python3 scripts/vibe-dba-setup.py /tmp/collect
```

By hand, the second step is `mariadb-shell -- mcp setup --extensionGroups=vibe_dba
--addPaths=/tmp/collect`, but `--extensionGroups` replaces the list of served groups,
so name any that `mcp setup --show` already lists. The script keeps them.

A running MCP server keeps its tools until it restarts. The agent then opens a
connection with `db.connect` and passes its `connection_id`, an `output_dir` and the
options above as `options`. Each call starts a background task and returns its id at
once; the agent follows it with `task.get`, which shows progress, and gets the same
result as the shell call when it ends. Cancelling a metrics task with `task.cancel`
stops sampling and keeps the shorter window. A directory outside the allowed paths is
refused, after the server asks the user whether to trust it.

The group is not called `dba`: the MCP server reserves that name for its own tools.
A multi-tenant MCP server serves no extension groups, so agents reach these tools only
through a server for a single user.

## Publishing a version

`scripts/build-plugin-package.py` reads `VERSION` from `shell-plugin/vibe_dba/common.py`
and writes the plugin zip to `dist/` and the repository manifest beside this file:

```sh
python3 scripts/build-plugin-package.py
gh release create vibe-dba-v1.1.0 dist/vibe_dba-1.1.0.zip --repo robertsilen/mariadb-skills \
  --prerelease --target vibe-dba-shell-plugin --title "Vibe DBA collector 1.1.0"
```

Upload the zip before pushing the manifest that points at it. Bump `VERSION` for every
release, so `plugins.update()` sees it. `--base-url` and `--manifest-url` move both to
another host, for example when the prototype gets a repository of its own.

OS data is read from the host the shell runs on, so it only describes the database
server when the two are the same machine. The plugin decides from the connection (a
socket or `localhost`) and by comparing `@@hostname` with this host; when the server is
remote it skips OS data and says so. A `collector` file in each output records the
plugin and shell versions and whether OS data was collected.

## What it collects

`collectEnvironment` runs once: hardware identity, OS files and commands, cron,
configuration files and the error log tail, version, variables, status, engines and
plugins, replication status, every object definition (`SHOW CREATE`), sizes, the
analysis queries, vector index definitions, duplicate indexes and grants.

`collectMetrics` samples over the window: `SHOW GLOBAL STATUS` and
`information_schema.INNODB_METRICS` every second, `SHOW ENGINE INNODB STATUS` and
`SHOW FULL PROCESSLIST` every minute, plus `vmstat`, `mpstat`, `iostat -mx` and
`/proc/diskstats` on Linux. Every SQL sample is preceded by a `#TS` timestamp line.

Query results are written in the `mariadb` client's output formats (`-B`, `-N -B`,
`\G`), one file per query, so the raw files are readable without this tool. Percona
Toolkit is not required: the `pt-summary`, `pt-mysql-summary`,
`pt-duplicate-key-checker` and `pt-show-grants` roles are covered by the
`native-*` collectors.

## Reports

Create a self-contained HTML report from a collection directory or package:

```sh
python3 scripts/mariadb-report.py /tmp/collect -o report.html
python3 scripts/mariadb-report.py /tmp/collect/host_metrics_2026-06-26_10-00-00.tgz -o report.html
```

If no path is provided, the script asks for one. Given a parent directory, it finds
both collections underneath it.

## Adding Collectors

For a one-off collector, add a `(name, enabled, function)` entry to `collectors()` in
`shell-plugin/vibe_dba/environment.py`; entries run in order and a failure is logged to
`collector-errors.log` without stopping the run. For a sampled stream, add an entry to
`SQL_STREAMS` in `shell-plugin/vibe_dba/metrics.py`. Render query results with
`ctx.query_text()`, which matches the `mariadb` client's formats.

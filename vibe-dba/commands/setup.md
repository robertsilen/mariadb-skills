---
description: Install the Vibe DBA collector into MariaDB Shell and serve it as MCP tools
argument-hint: "[directory for collections]"
allowed-tools: Bash(python3 ${CLAUDE_PLUGIN_ROOT}/collector/scripts/vibe-dba-setup.py:*)
---

Set up the Vibe DBA collector so that the `mariadb` MCP server offers its two tools,
`vibe_dba.collect_environment` and `vibe_dba.collect_metrics`.

Run the setup script with the user's arguments, and show its output:

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/collector/scripts/vibe-dba-setup.py $ARGUMENTS
```

It copies the shell plugin from this Claude Code plugin into MariaDB Shell's plugin
directory, adds `vibe_dba` to the extension groups the MCP server serves (keeping the
groups already there), and allows each directory given as an argument. It changes
nothing that is already set up and never connects to a database.

Then, depending on what it printed:

- **No MariaDB Shell 26.12.0 or later found:** give the user the install command it
  printed. The `mariadb` MCP server of MariaDB's ai-plugins installs the shell the
  first time it starts, so installing that plugin also solves it.
- **"Done."** Tell the user to run `/mcp` and reconnect the `mariadb` server, or start
  a new session: a running MCP server keeps its tools until it restarts.
- **No directory was given:** say that the MCP server will ask before writing
  collections anywhere, and that `/vibe-dba:setup <directory>` allows one up front.

If this session has no tools from a `mariadb` MCP server (names such as
`mcp__plugin_dev_mariadb__db_connect`), the tools have nowhere to appear. Tell the user
to install MariaDB's ai-plugins, which this plugin uses rather than starting its own
server:

```text
/plugin marketplace add mariadb/ai-plugins
/plugin install dev@mariadb
```

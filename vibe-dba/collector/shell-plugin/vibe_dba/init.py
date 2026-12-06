# Vibe DBA collector as a MariaDB Shell plugin.
#
# Install it from the plugin repository (see collector/README.md), or link this
# directory into the shell's plugin path:
#   ln -s <skill-dir>/collector/shell-plugin/vibe_dba ~/.mariadb-shell/plugins/vibe_dba
#
# Both collection functions are also tools of the MariaDB MCP Server, in the
# extension group vibe_dba. Installing the plugin does not serve them; turn the
# group on with:
#   mariadb-shell -- mcp setup --extensionGroups=vibe_dba

import datetime
import os

from mysqlsh.plugin_manager import plugin, plugin_function
from mysqlsh import globals, Error

from vibe_dba import common, environment, metrics

# The MCP tool group. Not "dba": the MCP server reserves that for its own tools.
MCP_GROUP = "vibe_dba"


@plugin(shell_version_min=common.SHELL_VERSION_MIN)
class vibeDba:
    """Vibe DBA health-check data collection.

    Collects the data the Vibe DBA skill turns into a health-check report. Both
    collection functions are read-only towards the database: SELECT and SHOW
    statements against the connected server, plus reads of operating-system
    files and tools when the server runs on the same host as the shell.

    * collectEnvironment: a one-off snapshot of configuration, schema, accounts
      and hardware.
    * collectMetrics: counters sampled every second over a time window.

    Generate the report from the output with collector/scripts/mariadb-report.py
    in the Vibe DBA skill.
    """


@plugin_function("vibeDba.version", cli=True)
def version():
    """Returns the version of the Vibe DBA plugin.

    Returns:
        The version string.
    """
    return common.VERSION


def _prepare(output_dir, kind, name, options, session, task):
    if task is not None and not output_dir:
        raise Error("Give output_dir: the directory to write the collection "
                    "under.")
    session, owned = common.open_collection_session(globals.shell, session)
    try:
        host_info = common.resolve_host_info(globals.shell, session,
                                             options.get("hostInfo", True))
        ctx = common.Context(session, None, host_info,
                             options.get("verbose", False))
        name = name or common.server_hostname(ctx)
        stamp = common.datestamp() if kind == "environment" else common.timestamp()
        ctx.output_dir = os.path.abspath(
            os.path.join(output_dir or ".", f"{name}_{kind}_{stamp}"))
        os.makedirs(ctx.output_dir, exist_ok=True)
    except BaseException:
        if owned:
            session.close()
        raise
    ctx.owns_session = owned
    return ctx


def _finish(ctx, options):
    errors = os.path.exists(ctx.path("collector-errors.log"))
    if errors:
        print("Some collectors failed; see collector-errors.log in the output.")
    written = common.finalize(ctx.output_dir, options.get("package", True),
                              options.get("cleanup", False))
    return {
        "output": written,
        "hostInfo": ctx.host_info,
        "collectorErrors": errors,
    }


@plugin_function("vibeDba.collectEnvironment", cli=True,
                 mcp={"group": MCP_GROUP, "readOnly": True, "task": True,
                      "paths": ["output_dir"]})
def collect_environment(output_dir=None, session=None, task=None, **options):
    """Collect a one-off snapshot of the server and its host.

    Writes <output_dir>/<hostname>_environment_<date>/ and, by default, packages
    it as a .tgz beside it. Only reads from the database.

    Args:
        output_dir (str): Directory to write the collection under. Default: the
            current directory.
        session (object): The session to collect over. Default: a private copy
            of the global session.
        task (object): The background task this runs as when an agent calls it
            as an MCP tool. Leave it out.
        **options (dict): Optional arguments.

    Keyword Args:
        hostInfo (bool): Collect operating-system data (hardware, configuration
            files, error log). Only possible when the server runs on this host;
            skipped otherwise. Default true.
        package (bool): Write a .tgz of the collection. Default true.
        cleanup (bool): Remove the collection directory afterwards, keeping
            only the .tgz. Default false.
        verbose (bool): Print each collector as it runs. Default false.

    Returns:
        The path written (the .tgz when packaged), whether operating-system
        data was collected, and whether any collector failed.
    """
    ctx = _prepare(output_dir, "environment", None, options, session, task)
    print(f"Collecting environment into {ctx.output_dir}")
    progress = None
    if task is not None:
        def progress(done, total):
            task.check_cancelled()
            task.progress(done, total)
    try:
        common.write_provenance(ctx, globals.shell, "collectEnvironment")
        ctx.write("collection_start", common.timestamp() + "\n")
        common.run_collectors(ctx, environment.collectors(ctx), progress)
        ctx.write("collection_stop", common.timestamp() + "\n")
    finally:
        if ctx.owns_session:
            ctx.session.close()
    return _finish(ctx, options)


@plugin_function("vibeDba.collectMetrics", cli=True,
                 mcp={"group": MCP_GROUP, "readOnly": True, "task": True,
                      "paths": ["output_dir"]})
def collect_metrics(output_dir=None, session=None, task=None, **options):
    """Sample server and host counters over a time window.

    Writes <output_dir>/<name>_metrics_<timestamp>/ and, by default, packages
    it as a .tgz beside it. Global status and InnoDB metrics are sampled every
    second, InnoDB status and the process list every minute. Only reads from
    the database.

    The window must contain the behaviour being investigated: if the problem
    happens at 17:00, collect across 17:00. Under 5 minutes is too short to
    characterise a workload.

    Args:
        output_dir (str): Directory to write the collection under. Default: the
            current directory.
        session (object): The session to collect over. Default: a private copy
            of the global session.
        task (object): The background task this runs as when an agent calls it
            as an MCP tool. Cancelling the task stops sampling and keeps the
            shorter window. Leave it out.
        **options (dict): Optional arguments.

    Keyword Args:
        duration (str): How long to collect: 10m, 1h30m, 90s, a plain number of
            minutes, or ctrlc to run until interrupted. ctrlc works only from
            the shell's Python mode: neither the command-line integration (--)
            nor an agent can send Ctrl-C. Default 5m.
        name (str): Name used in the output directory. Default: the server's
            hostname.
        hostInfo (bool): Also sample vmstat, mpstat, iostat and /proc/diskstats.
            Only possible when the server runs on this host; skipped otherwise.
            Default true.
        replication (bool): Also sample SHOW SLAVE STATUS every second.
            Default false.
        package (bool): Write a .tgz of the collection. Default true.
        cleanup (bool): Remove the collection directory afterwards, keeping
            only the .tgz. Default false.
        verbose (bool): Print each collector as it runs. Default false.

    Returns:
        The path written (the .tgz when packaged), whether operating-system
        data was collected, whether any collector failed, and whether the
        window was cut short.
    """
    duration = options.get("duration", "5m")
    try:
        seconds = metrics.parse_duration(duration)
    except ValueError as error:
        raise Error(str(error))
    if seconds is None and task is not None:
        raise Error("An agent cannot stop a collection with Ctrl-C: give a "
                    "fixed duration, such as 10m.")
    ctx = _prepare(output_dir, "metrics", options.get("name"), options,
                   session, task)
    window = "until Ctrl-C" if seconds is None else f"for {duration}"
    print(f"Writing metrics to {ctx.output_dir} {window}")
    try:
        common.write_provenance(ctx, globals.shell, "collectMetrics")
        ctx.write("collection_start", _now() + "\n")
        interrupted = metrics.collect(ctx, seconds,
                                      options.get("replication", False), task)
        ctx.write("collection_stop", _now() + "\n")
    finally:
        if ctx.owns_session:
            ctx.session.close()
    if interrupted and seconds is not None:
        print("Interrupted before the window ended; the shorter window is kept.")
    result = _finish(ctx, options)
    result["interrupted"] = interrupted
    return result


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

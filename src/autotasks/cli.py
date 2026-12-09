"""Command line interface for autotasks."""

import logging
from pathlib import Path
from typing import Annotated, Literal

from cyclopts import App, Parameter
from cyclopts.argument import ArgumentCollection
from cyclopts.config import Toml
from cyclopts.types import ExistingFile
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table
from rich.text import Text

from autotasks import dev, engine, task
from autotasks.context import GLOBALS

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

# Panel title for the meta-level options shared by every command; the
# command-specific parameters keep cyclopts' default "Parameters" panel.
_GLOBAL_GROUP = "Global options"

# Command parameters default to values from a TOML config file; explicit CLI
# flags take precedence:
#
#   [autotasks]            global options (config, verbose, loglevel,
#                          dry_run, workspace, force)
#   [autotasks.<command>]  per-command parameters
#
# `--config PATH` redirects the file the configuration is loaded from —
# global options included — so it is resolved dynamically before loading.


class _CliRedirectedToml(Toml):
    """TOML config source that follows a CLI-provided ``--config`` path.

    Cyclopts binds CLI tokens before consulting config sources, so by the
    time this source runs, the launcher's ``config`` argument already carries
    any CLI-provided path. Redirecting here makes the whole configuration —
    global options and per-command parameters alike — load from that file.
    """

    def __call__(
        self,
        app: App,
        commands: tuple[str, ...],
        arguments: ArgumentCollection,
    ) -> None:
        if not commands:  # only the meta level owns the global --config option
            for argument in arguments:
                if argument.field_info.name == "config" and argument.has_tokens:
                    self.path = argument.tokens[-1].value
                    break
        super().__call__(app, commands, arguments)


_CONFIG = _CliRedirectedToml(path="autotasks.toml", root_keys=["autotasks"])

app = App(config=_CONFIG)


@app.command(name="list")
def list_tasks() -> None:
    """List available tasks and their parameters."""
    console = Console()
    tasks = engine.available_tasks()
    if not tasks:
        console.print("No tasks are registered.", style="yellow")
        return

    table = Table(show_header=True, header_style="bold")
    table.add_column("Task", style="cyan", no_wrap=True)
    table.add_column("Description")
    table.add_column("Parameters")
    for name, cls in sorted(tasks.items()):
        parameters = Text()
        for index, (key, field) in enumerate(cls.Parameters.model_fields.items()):
            if index:
                parameters.append("\n")
            parameters.append(key, style="bold")
            if field.is_required():
                parameters.append(" (required)", style="yellow")
            else:
                parameters.append(" = ")
                parameters.append(
                    repr(field.get_default(call_default_factory=True)), style="dim"
                )
        table.add_row(name, Text(cls.description), parameters)
    console.print(table)


@app.command
async def run(
    name: str,
    overrides: Annotated[
        list[str] | None,
        Parameter(
            "--set",
            help="Override a task parameter: --set key=value (repeatable).",
        ),
    ] = None,
    target: Annotated[
        str | None,
        Parameter(
            ("--target", "-t"),
            help="Inline target value (materialized into a workspace file).",
        ),
    ] = None,
    target_file: Annotated[
        ExistingFile | None,
        Parameter(
            ("--target-file", "-T"),
            help="Path to an existing target file.",
        ),
    ] = None,
) -> None:
    """Run a self-contained task by name."""
    try:
        if target and target_file is not None:
            msg = "--target and --target-file are mutually exclusive"
            raise task.TaskError(msg)
        parsed = engine.parse_overrides(overrides or [])
        if target:
            parsed["target"] = target
        if target_file is not None:
            parsed["target_file"] = target_file
        await engine.run_task(
            name,
            parsed,
            dry_run=GLOBALS.dry_run,
            force=GLOBALS.force,
            workspace=GLOBALS.workspace,
            config_path=GLOBALS.config_path,
        )
    except task.UnknownTaskError as error:
        app.error_console.print(f"✗ {error}")
        raise SystemExit(2) from error
    except (task.TaskError, OSError) as error:
        app.error_console.print(f"✗ {error}")
        raise SystemExit(1) from error


app.command(dev.dev_dummy)
app.command(dev.dev_async)

_LOG_LEVELS = logging.getLevelNamesMapping()


@app.meta.default
def launcher(
    *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
    config: Annotated[
        Path,
        Parameter(group=_GLOBAL_GROUP, help="Path to the configuration file."),
    ] = Path("autotasks.toml"),
    verbose: Annotated[
        int,
        Parameter(
            ("--verbose", "-v"),
            group=_GLOBAL_GROUP,
            count=True,
            help="Increase output verbosity (-v, -vv, ...).",
        ),
    ] = 0,
    loglevel: Annotated[
        LogLevel,
        Parameter(group=_GLOBAL_GROUP, help="Logging level for task output."),
    ] = "INFO",
    dry_run: Annotated[
        bool,
        Parameter(
            group=_GLOBAL_GROUP,
            help="Report what would be done without executing anything.",
        ),
    ] = False,
    workspace: Annotated[
        Path,
        Parameter(
            group=_GLOBAL_GROUP,
            help="Working directory for task artifacts; created if missing.",
        ),
    ] = Path(".autotasks"),
    force: Annotated[
        bool,
        Parameter(
            group=_GLOBAL_GROUP,
            help="Re-execute commands even if their artifacts already exist.",
        ),
    ] = False,
) -> None:
    """Run self-contained tasks."""
    _CONFIG.path = config  # follows a file-sourced `config` key (one hop)
    GLOBALS.config_path = config
    logging.basicConfig(
        level=_LOG_LEVELS[loglevel],
        format="%(message)s",
        datefmt="[%X]",
        handlers=[RichHandler(rich_tracebacks=True)],
    )
    try:
        workspace.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        app.error_console.print(f"Error: cannot create workspace {workspace}: {error}")
        raise SystemExit(2) from error

    GLOBALS.dry_run = dry_run
    GLOBALS.force = force
    GLOBALS.workspace = workspace
    logging.getLogger(__name__).debug(
        "global options: config=%s verbose=%d loglevel=%s dry_run=%s workspace=%s",
        config, verbose, loglevel,
        dry_run, workspace
    )  # fmt: skip
    app(tokens)


def main() -> None:
    """CLI entry point; routes through the meta app so global options parse."""
    app.meta()

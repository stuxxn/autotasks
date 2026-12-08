"""Command line interface for autotasks."""

import logging
from pathlib import Path
from typing import Annotated, Literal

from cyclopts import App, Parameter
from cyclopts.argument import ArgumentCollection
from cyclopts.config import Toml
from rich.logging import RichHandler

from autotasks import dev

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

# Command parameters default to values from a TOML config file; explicit CLI
# flags take precedence:
#
#   [autotasks]            global options (config, verbose, loglevel, dry_run)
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


@app.command
def run(name: str) -> None:
    """Run a self-contained task by name."""
    print(f"[run] task {name!r}: not implemented yet")


app.command(dev.dev_dummy)
app.command(dev.dev_async)

_LOG_LEVELS = logging.getLevelNamesMapping()


@app.meta.default
def launcher(
    *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
    config: Annotated[
        Path,
        Parameter(help="Path to the configuration file."),
    ] = Path("autotasks.toml"),
    verbose: Annotated[
        int,
        Parameter(
            ("--verbose", "-v"),
            count=True,
            help="Increase output verbosity (-v, -vv, ...).",
        ),
    ] = 0,
    loglevel: Annotated[
        LogLevel,
        Parameter(help="Logging level for task output."),
    ] = "INFO",
    dry_run: Annotated[
        bool,
        Parameter(help="Report what would be done without executing anything."),
    ] = False,
    workspace: Annotated[
        Path,
        Parameter(help="Working directory for task artifacts; created if missing."),
    ] = Path(".autotasks"),
) -> None:
    """Run self-contained tasks."""
    _CONFIG.path = config  # follows a file-sourced `config` key (one hop)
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

    logging.getLogger(__name__).debug(
        "global options: config=%s verbose=%d loglevel=%s dry_run=%s workspace=%s",
        config, verbose, loglevel,
        dry_run, workspace
    )  # fmt: skip
    app(tokens)


def main() -> None:
    """CLI entry point; routes through the meta app so global options parse."""
    app.meta()

"""Command line interface for autotasks."""

import logging
from pathlib import Path
from typing import Annotated, Literal

from cyclopts import App, Parameter
from cyclopts.argument import ArgumentCollection
from cyclopts.config import Toml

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
) -> None:
    """Run self-contained tasks."""
    _CONFIG.path = config  # follows a file-sourced `config` key (one hop)
    logging.basicConfig(level=_LOG_LEVELS[loglevel])
    logging.getLogger(__name__).debug(
        "global options: config=%s verbose=%d loglevel=%s dry_run=%s",
        config,
        verbose,
        loglevel,
        dry_run,
    )
    app(tokens)


@app.command
def dev_dummy(target: str) -> None:
    print(f"Hello target - {target}")


def main() -> None:
    """CLI entry point; routes through the meta app so global options parse."""
    app.meta()

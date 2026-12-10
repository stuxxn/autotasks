"""Execution backends for task commands.

A task renders its command templates into either an ``argv`` (executed as
single command, no shell involved) or a shell command line (interpreted by a
shell, enabling operators like ``&&``, pipes, and redirection). The executer
decides how and where those commands run: ``LocalExecuter`` spawns local
subprocesses; remote backends (e.g. SSH) can wrap the same commands for
another destination.
"""

import asyncio
import logging
import shlex
from abc import ABC, abstractmethod
from typing import Final

_LOGGER = logging.getLogger(__name__)

# Prefix for streamed command output lines, setting tool output apart from
# autotasks' own log lines.
_OUTPUT_PREFIX: Final[str] = "  |  "


class ExecuterBase(ABC):
    """Execute commands and return their exit codes."""

    @abstractmethod
    async def run(self, argv: list[str]) -> int:
        """Execute ``argv`` (non-empty), streaming its output; return the exit code."""

    @abstractmethod
    async def run_shell(self, command: str) -> int:
        """Execute ``command`` in a shell, streaming output; return the exit code."""


class LocalExecuter(ExecuterBase):
    """Execute commands as local subprocesses via asyncio.

    ``run`` executes an argv directly (``create_subprocess_exec``), while
    ``run_shell`` hands a command line to a shell (``create_subprocess_shell``).
    Output (stdout and stderr, merged in stream order) is streamed line by
    line, prefixed with ``_OUTPUT_PREFIX`` to set it apart from autotasks'
    own log output. With ``dry_run`` enabled, commands are only logged,
    never executed.
    """

    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run

    async def run(self, argv: list[str]) -> int:
        if not argv:
            raise ValueError("argv must not be empty")
        displayed = shlex.join(argv)
        if self.dry_run:
            _LOGGER.info("[dry-run] %s", displayed)
            return 0

        _LOGGER.debug("executing: %s", displayed)
        process = await asyncio.create_subprocess_exec(
            argv[0],
            *argv[1:],
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        return await self._stream_and_wait(process)

    async def run_shell(self, command: str) -> int:
        if not command.strip():
            raise ValueError("command must not be empty")
        if self.dry_run:
            _LOGGER.info("[dry-run] %s", command)
            return 0

        _LOGGER.debug("executing: %s", command)
        process = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        return await self._stream_and_wait(process)

    async def _stream_and_wait(self, process: asyncio.subprocess.Process) -> int:
        """Stream the merged output, wait, and return the exit code."""
        assert process.stdout is not None  # guaranteed by stdout=PIPE
        async for line in process.stdout:
            print(f"{_OUTPUT_PREFIX}{line.decode(errors='replace')}", end="")
        code = await process.wait()
        _LOGGER.debug("exit code: %d", code)
        return code

"""Execution backends for task commands.

A task renders its command templates into ``argv``; the executer decides how
and where those arguments run. ``LocalExecuter`` spawns subprocesses on this
machine; remote backends (e.g. SSH) can wrap the same argv for another
destination.
"""

import asyncio
import logging
import shlex
from abc import ABC, abstractmethod

_LOGGER = logging.getLogger(__name__)


class ExecuterBase(ABC):
    """Execute a command vector and return its exit code."""

    @abstractmethod
    async def run(self, argv: list[str]) -> int:
        """Execute ``argv`` (non-empty), streaming its output; return the exit code."""


class LocalExecuter(ExecuterBase):
    """Execute argv as local subprocesses via asyncio.

    With ``dry_run`` enabled, commands are only logged, never executed.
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
        assert process.stdout is not None  # guaranteed by stdout=PIPE
        async for line in process.stdout:
            print(line.decode(), end="")
        code = await process.wait()
        _LOGGER.debug("exit code: %d", code)
        return code

"""Task base class and registry.

Tasks are self-contained units that run in three phases: setup, run, and
postprocess. A task declares its parameters as an inner pydantic
``Parameters`` model, renders its commands through Jinja2 templates (see
`autotasks.core.tmpl`), and executes them via an injected executer.
"""

import difflib
import logging
import shlex
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, ClassVar, Generic

from pydantic import BaseModel
from typing_extensions import TypeVar

from autotasks.core.tmpl import render_string
from autotasks.executer import ExecuterBase

_LOGGER = logging.getLogger(__name__)

ParametersT = TypeVar("ParametersT", bound=BaseModel, default=BaseModel)
"""Task parameter model; defaults to the empty base model."""


class TaskError(RuntimeError):
    """A task failed."""


class UnknownTaskError(TaskError):
    """The requested task name is not registered."""

    def __init__(self, name: str, known: Iterable[str]) -> None:
        candidates = sorted(known)
        matches = difflib.get_close_matches(name, candidates, n=1)
        if matches:
            hint = f" Did you mean {matches[0]!r}?"
        elif candidates:
            hint = f" Available tasks: {', '.join(candidates)}."
        else:
            hint = " No tasks are registered."
        super().__init__(f"Unknown task {name!r}.{hint}")


class TaskBase(ABC, Generic[ParametersT]):
    """Base class for self-contained tasks running in three phases.

    Task parameters are declared as an inner pydantic ``Parameters`` model
    (tasks without parameters inherit the empty base model); the engine
    merges config values and user overrides (``--set``) into the model,
    which validates them and coerces strings to the declared field types.
    """

    name: ClassVar[str]
    description: ClassVar[str] = ""

    class Parameters(BaseModel):
        """Base parameter model; tasks without parameters inherit it as-is."""

    executer: ExecuterBase
    workspace: Path
    dry_run: bool
    force: bool
    variables: Mapping[str, Any]
    parameters: ParametersT
    task_raw: Path
    task_result: Path

    async def prepare(self) -> None:  # noqa: B027 - intentional no-op hook
        """Prepare task inputs; runs before the ``setup`` phase."""

    async def setup(self) -> None:  # noqa: B027 - intentional no-op hook
        """Set up the task's execution; runs between ``prepare`` and ``run``."""

    @abstractmethod
    async def run(self) -> None:
        """Execute the task's main work."""

    async def postprocess(self) -> None:  # noqa: B027 - intentional no-op hook
        """Collect results and clean up; the default implementation does nothing."""

    def __init__(
        self,
        *,
        executer: ExecuterBase,
        workspace: Path,
        parameters: ParametersT,
        dry_run: bool = False,
        force: bool = False,
        variables: Mapping[str, Any] | None = None,
    ) -> None:
        self.executer = executer
        self.workspace = workspace
        self.dry_run = dry_run
        self.force = force
        self.parameters = parameters
        self._variables = dict(variables or {})
        self._exports: dict[str, Any] = {}
        default_raw = self.workspace / "raw" / self.name
        default_result = self.workspace / "results" / self.name
        self.task_raw = Path(self._variables.pop("task_raw", default_raw))
        self.task_result = Path(self._variables.pop("task_result", default_result))
        if not self.dry_run:
            self.task_raw.mkdir(parents=True, exist_ok=True)
            self.task_result.mkdir(parents=True, exist_ok=True)

    def _context(self) -> dict[str, Any]:
        """Assemble the render context; later layers override earlier ones."""
        context = {**self.parameters.model_dump(), **self._variables}
        context.setdefault("workspace", str(self.workspace))
        context.setdefault("workspace_name", self.workspace.name)
        context.setdefault("task_name", self.name)
        context.setdefault("task_raw", str(self.task_raw))
        context.setdefault("task_result", str(self.task_result))
        context.update(self._exports)
        return context

    def export(self, key: str, value: Any) -> None:
        """Make ``value`` available to later templates as ``{{ key }}``."""
        self._exports[key] = value

    async def exec(
        self,
        template: str,
        *,
        artifact: str | Path | None = None,
        check: bool = True,
    ) -> int:
        """Render ``template`` and execute it via the injected executer.

        The render context is assembled in layers: the task's ``Parameters``
        model, config variables, framework defaults (``workspace``,
        ``workspace_name``, ``task_name``, ``task_raw``, ``task_result``), and
        values exported by earlier phases via :meth:`export`.

        Args:
            template: Jinja2 template producing the command line.
            artifact: Path of the artifact this command produces, resolved
                relative to ``workspace`` when relative. If it already exists
                and ``force`` is not set, the command is skipped.
            check: Raise ``TaskError`` on a non-zero exit code.

        Raises:
            TaskError: On a non-zero exit code, unless ``check=False``.
        """
        if artifact is not None:
            path = Path(artifact)
            if not path.is_absolute():
                path = self.workspace / path
            if path.exists() and not self.force:
                _LOGGER.info("artifact exists, skipping: %s", path)
                return 0

        context = self._context()
        argv = shlex.split(render_string(template, context))
        if not argv:
            raise TaskError("empty command after template rendering")
        code = await self.executer.run(argv)
        _LOGGER.debug(f"Exit code: {code}")
        if check and code != 0:
            raise TaskError(f"command {shlex.join(argv)!r} exited with code {code}")
        return code


_REGISTRY: dict[str, type[TaskBase[Any]]] = {}


def register[TaskT: TaskBase[Any]](cls: type[TaskT]) -> type[TaskT]:
    """Class decorator: add the task to the registry under its ``name``."""
    if cls.name in _REGISTRY:
        msg = f"task {cls.name!r} is already registered"
        raise TaskError(msg)
    _REGISTRY[cls.name] = cls
    return cls


def get_task(name: str) -> type[TaskBase[Any]]:
    """Return the registered task class for ``name``."""
    try:
        return _REGISTRY[name]
    except KeyError:
        raise UnknownTaskError(name, _REGISTRY) from None


def all_tasks() -> dict[str, type[TaskBase[Any]]]:
    """Return a snapshot of the registered tasks, keyed by name."""
    return dict(_REGISTRY)

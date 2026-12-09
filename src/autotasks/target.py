"""Support for tasks that operate on a single target.

Targets can be given inline (``target``) or as an existing file
(``target_file``). During setup, inline targets are materialized into
``{{ tmp }}/<target_filename>`` and ``target_file`` is pointed at that file,
so command templates can simply reference ``{{ target_file }}``.
"""

import logging
from pathlib import Path
from typing import Any, ClassVar, Self

from pydantic import BaseModel, model_validator
from typing_extensions import TypeVar

from autotasks.task import TaskBase, TaskError

_LOGGER = logging.getLogger(__name__)


class TargetParameters(BaseModel):
    """Parameters for tasks that consume a target, given inline or as a file.

    Exactly one of ``target`` / ``target_file`` must be provided; the
    ``model_validator`` rejects any other combination at construction time.
    """

    target: str = ""
    target_file: Path | None = None
    target_filename: str = "target.txt"

    @model_validator(mode="after")
    def _exactly_one_target(self) -> Self:
        if bool(self.target) == (self.target_file is not None):
            msg = "exactly one of 'target' or 'target_file' is required"
            raise ValueError(msg)
        return self


TargetParametersT = TypeVar(
    "TargetParametersT", bound=TargetParameters, default=TargetParameters
)


class TargetTask(TaskBase[TargetParametersT]):
    """Base for tasks that consume a target.

    Parameter models must subclass :class:`TargetParameters`; the engine
    validates and materializes the target via ``prepare()``, before the
    ``setup`` phase — so ``{{ target_file }}`` is already usable there.

    By default (``support_multi_target = False``) the task handles exactly
    one target: the engine runs the task once per non-blank line of the
    given target. Tasks that consume a multi-line target file as a whole
    declare ``support_multi_target = True`` and run once.
    """

    support_multi_target: ClassVar[bool] = False

    class Parameters(TargetParameters):
        """Default target parameters; tasks add their own fields on top."""

    def target_runs(self) -> list[str] | None:
        """Return the targets to run the task for, or ``None`` to run once.

        With ``support_multi_target`` set, the target (inline string or file)
        is consumed as-is and ``None`` is returned. Otherwise the target is
        split into non-blank lines, one run per line.
        """
        if self.support_multi_target:
            return None
        if self.parameters.target:
            value = self.parameters.target
        else:
            assert self.parameters.target_file is not None  # model-validated
            value = self.parameters.target_file.read_text()
        return [line.strip() for line in value.splitlines() if line.strip()]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if not issubclass(cls.Parameters, TargetParameters):
            msg = f"{cls.__name__}.Parameters must subclass TargetParameters"
            raise TaskError(msg)

    async def prepare(self) -> None:
        if self.parameters.target_file is None:
            # Inline target: materialize it into the workspace's tmp folder.
            path = self.tmp / self.parameters.target_filename
            if self.dry_run:
                _LOGGER.info("[dry-run] would write target to %s", path)
            else:
                path.write_text(self.parameters.target)
                _LOGGER.debug("target written to %s", path)
            self.parameters.target_file = path
            return

        if not self.parameters.target_file.exists():
            raise TaskError(
                f"target file {str(self.parameters.target_file)!r} does not exist"
            )

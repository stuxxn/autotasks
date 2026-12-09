"""Task orchestration: resolve a task by name and run its phases."""

import logging
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError

from autotasks import task
from autotasks.executer import LocalExecuter

_LOGGER = logging.getLogger(__name__)

# Config keys that must not be set from the config file: `workspace` is
# resolved by the CLI, `task_name` is the registry identity.
_RESERVED_VARIABLES: Final[tuple[str, ...]] = ("workspace", "task_name")


def parse_overrides(pairs: Sequence[str]) -> dict[str, Any]:
    """Parse ``key=value`` strings (from ``--set``) into a mapping."""
    overrides: dict[str, str] = {}
    for pair in pairs:
        key, separator, value = pair.partition("=")
        if not separator or not key:
            raise task.TaskError(f"invalid override {pair!r}; expected key=value")
        overrides[key] = value
    return overrides


def _load_variables(config_path: Path, task_name: str) -> dict[str, Any]:
    """Load template variables from ``[variables]`` and ``[tasks.<name>]``."""
    if not config_path.exists():
        return {}
    with config_path.open("rb") as file:
        data = tomllib.load(file)
    variables = dict(data.get("variables", {}))
    variables.update(data.get("tasks", {}).get(task_name, {}))
    for reserved in _RESERVED_VARIABLES:
        if reserved in variables:
            msg = f"config variable {reserved!r} is reserved"
            raise task.TaskError(msg)
    return variables


def _invalid_parameters(name: str, error: ValidationError) -> task.TaskError:
    """Build a one-line ``TaskError`` from a pydantic ``ValidationError``."""
    problems = "; ".join(
        f"{'.'.join(str(location) for location in item['loc']) or '<parameters>'}: "
        f"{item['msg']}"
        for item in error.errors()
    )
    return task.TaskError(f"invalid parameters for task {name!r}: {problems}")


async def run_task(
    name: str,
    overrides: Mapping[str, Any],
    *,
    dry_run: bool,
    force: bool,
    workspace: Path,
    config_path: Path,
) -> None:
    """Resolve ``name`` and run its phases, aborting on the first failure."""
    load_tasks()
    cls = task.get_task(name)
    fields = cls.Parameters.model_fields
    variables = _load_variables(config_path, name)
    param_values = {key: value for key, value in variables.items() if key in fields}
    free_variables = {
        key: value for key, value in variables.items() if key not in fields
    }

    unknown = sorted(set(overrides) - set(fields))
    if unknown:
        raise task.TaskError(
            f"unknown parameter(s) for task {name!r}: {', '.join(unknown)}"
        )

    values = {**param_values, **overrides}
    try:
        # The model applies field defaults, coerces string values to the
        # declared types, and reports missing required fields.
        parameters = cls.Parameters(**values)
    except ValidationError as error:
        raise _invalid_parameters(name, error) from error

    instance = cls(
        executer=LocalExecuter(dry_run=dry_run),
        dry_run=dry_run,
        force=force,
        workspace=workspace,
        variables=free_variables,
        parameters=parameters,
    )

    try:
        await instance.prepare()
    except (task.TaskError, OSError) as error:
        msg = f"preparing task {name!r} failed: {error}"
        raise task.TaskError(msg) from error

    for phase in ("setup", "run", "postprocess"):
        _LOGGER.info("[%s] ▶ %s", name, phase)
        try:
            await getattr(instance, phase)()
        except (task.TaskError, OSError) as error:
            msg = f"phase {phase!r} failed: {error}"
            raise task.TaskError(msg) from error
        _LOGGER.info("[%s] ✓ %s", name, phase)


def load_tasks() -> None:
    """Import the ``tasks`` package so its modules register themselves."""
    from autotasks import tasks  # noqa: F401  (local import avoids isort merging)


def available_tasks() -> dict[str, type[task.TaskBase]]:
    """Load the built-in tasks and return the registry contents."""
    load_tasks()
    return task.all_tasks()

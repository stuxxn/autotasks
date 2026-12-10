"""Task orchestration: resolve a task by name and run its phases."""

import asyncio
import json
import logging
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError
from rich.console import Console

from autotasks import loader, task
from autotasks.executer import LocalExecuter
from autotasks.target import TargetTask

_LOGGER = logging.getLogger(__name__)

# Failures of individual runs during multi-target fan-out are reported
# here — in red, like the CLI's own errors — without aborting the rest.
_ERROR_CONSOLE = Console(stderr=True, style="red")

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


def _decode_override(value: str) -> Any:
    """Decode a ``--set`` value as JSON, or keep it as the raw string.

    Values that are not valid JSON (plain words, paths) pass through
    unchanged so pydantic can coerce or reject them with a proper error.
    """
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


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


async def prepare_task(
    name: str,
    overrides: Mapping[str, Any],
    *,
    dry_run: bool,
    force: bool,
    workspace: Path,
    config_path: Path,
    tasks_dir: Path | None = None,
) -> task.TaskBase[Any]:
    """Resolve ``name``, merge parameters, construct, and prepare the task.

    The ``Parameters`` model applies field defaults, validates the values
    (``--set`` strings for non-``str`` parameters are decoded as JSON), and
    reports missing required fields. ``prepare()``
    validates and materializes inputs (e.g. the target file) — with
    ``dry_run=True`` nothing is written.
    """
    load_tasks(tasks_dir)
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

    # `--set` values arrive as strings; decode them as JSON unless the
    # parameter is a plain string, so lists, numbers, booleans and null can
    # be passed on the command line. Config-file values are already typed,
    # and non-string overrides (fan-out targets) pass through untouched.
    coerced = {
        key: _decode_override(value)
        if isinstance(value, str) and fields[key].annotation is not str
        else value
        for key, value in overrides.items()
    }

    values = {**param_values, **coerced}
    try:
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
    return instance


async def _run_phase(instance: task.TaskBase, name: str, phase: str) -> None:
    """Run a single phase, logging start and success."""
    _LOGGER.debug("[%s] ▶ %s", name, phase)
    try:
        await getattr(instance, phase)()
    except (task.TaskError, OSError) as error:
        msg = f"phase {phase!r} failed: {error}"
        raise task.TaskError(msg) from error
    _LOGGER.debug("[%s] ✓ %s", name, phase)


async def _run_phases(instance: task.TaskBase, name: str) -> None:
    """Run the task's per-run phases in order, aborting on the first failure."""
    for phase in ("setup", "run", "postprocess"):
        await _run_phase(instance, name, phase)


async def _run_target(
    name: str,
    index: int,
    total: int,
    target: str,
    overrides: Mapping[str, Any],
    *,
    dry_run: bool,
    force: bool,
    workspace: Path,
    config_path: Path,
    target_filename: str | None = None,
    tasks_dir: Path | None = None,
) -> bool:
    """Run a single fan-out target; return ``True`` if it failed.

    The red failure report does not raise, so the caller can continue with
    the remaining targets. ``target_filename``, if given, overrides the
    materialized target file's name (used for per-run files in parallel
    mode).
    """
    _LOGGER.info("[%s] ▶ run %d/%d (target: %r)", name, index + 1, total, target)
    run_overrides = {**overrides, "target": target}
    if target_filename is not None:
        run_overrides["target_filename"] = target_filename
    try:
        run_instance = await prepare_task(
            name,
            run_overrides,
            dry_run=dry_run,
            force=force,
            workspace=workspace,
            config_path=config_path,
            tasks_dir=tasks_dir,
        )
        await _run_phases(run_instance, name)
    except task.TaskError as error:
        _ERROR_CONSOLE.print(
            f"✗ [{name}] run {index + 1}/{total} (target: {target!r}) failed: {error}",
            markup=False,
            highlight=False,
        )
        return True
    return False


async def run_task(
    name: str,
    overrides: Mapping[str, Any],
    *,
    dry_run: bool,
    force: bool,
    workspace: Path,
    config_path: Path,
    parallel: int = 1,
    tasks_dir: Path | None = None,
) -> None:
    """Resolve ``name`` and run its phases, aborting on the first failure.

    Target-taking tasks with ``support_multi_target = False`` run once per
    non-blank line of the given target; each run gets a freshly prepared
    instance with ``target`` set to that line. With ``parallel > 1`` up to
    ``parallel`` of those runs execute concurrently (each with its own
    materialized target file); failing runs are reported and skipped, and
    the overall run fails at the end if any run failed.
    """
    if parallel < 1:
        raise task.TaskError(f"--parallel must be at least 1, got {parallel}")
    instance = await prepare_task(
        name,
        overrides,
        dry_run=dry_run,
        force=force,
        workspace=workspace,
        config_path=config_path,
        tasks_dir=tasks_dir,
    )

    runs = instance.target_runs() if isinstance(instance, TargetTask) else None
    if runs is None:
        await _run_phases(instance, name)
        await _run_phase(instance, name, "finalize")
        return
    if not runs:
        _LOGGER.warning("no targets given; task %r will not run", name)
        return

    # Per run the line wins as `target`; a possibly config-supplied
    # `target_file` is cleared to keep the model's exactly-one rule valid.
    base = {**overrides, "target_file": None}
    total = len(runs)

    if parallel > 1:
        # Concurrent runs must not share the materialized target file, so
        # each one gets <stem>-<n><suffix> (target-1.txt, target-2.txt, ...).
        target_path = Path(instance.parameters.target_filename)
        failed = 0
        semaphore = asyncio.Semaphore(parallel)

        async def run_one(index: int, target: str) -> None:
            nonlocal failed
            async with semaphore:
                unique = str(target_path.with_stem(f"{target_path.stem}-{index + 1}"))
                if await _run_target(
                    name,
                    index,
                    total,
                    target,
                    base,
                    dry_run=dry_run,
                    force=force,
                    workspace=workspace,
                    config_path=config_path,
                    target_filename=unique,
                    tasks_dir=tasks_dir,
                ):
                    failed += 1

        async with asyncio.TaskGroup() as task_group:
            for index, target in enumerate(runs):
                task_group.create_task(run_one(index, target))
    else:
        failed = 0
        for index, target in enumerate(runs):
            failed += await _run_target(
                name,
                index,
                total,
                target,
                base,
                dry_run=dry_run,
                force=force,
                workspace=workspace,
                config_path=config_path,
                tasks_dir=tasks_dir,
            )

    # Finalize runs once after all runs, on the base instance (base context:
    # no per-run values or exports). It also runs when some runs failed, so
    # it can aggregate whatever results exist; if it fails on top of failed
    # runs, the runs summary stays the primary error.
    finalize_failed = False
    try:
        await _run_phase(instance, name, "finalize")
    except task.TaskError:
        if not failed:
            raise
        finalize_failed = True

    if failed:
        msg = f"{failed}/{total} run(s) failed for task {name!r}"
        if finalize_failed:
            msg += "; finalize also failed (see the log above)"
        raise task.TaskError(msg)


def load_tasks(tasks_dir: Path | None = None) -> None:
    """Import built-in and external task modules so they register themselves."""
    from autotasks import tasks  # noqa: F401  (local import avoids isort merging)

    if tasks_dir is not None:
        loader.load_external(tasks_dir)


def available_tasks(tasks_dir: Path | None = None) -> dict[str, type[task.TaskBase]]:
    """Load tasks and return the registry contents."""
    load_tasks(tasks_dir)
    return task.all_tasks()

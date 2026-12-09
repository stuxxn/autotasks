"""Loading of external task modules from a directory.

The engine ships with built-in demo tasks only; real tasks live in their own
repositories and are loaded from a directory (``[autotasks] tasks_dir`` or
``--tasks-dir``). Two layouts are supported inside the tasks root:

- top-level ``*.py`` files are imported directly (tasks without helpers),
- each subdirectory contributes its ``task.py``; helpers (shell scripts,
  Python modules, data) live next to it and stick together with the task.

All modules are imported under the synthetic ``autotasks_ext`` package tree:
task modules can import Python siblings package-style (``from . import
summarize``) without ``__init__.py`` files and without cross-task name
collisions, and file helpers are reachable via the ``{{ task_dir }}`` context
variable (the directory the task module was imported from).
"""

import logging
import sys
from collections.abc import Sequence
from importlib import import_module
from importlib.abc import MetaPathFinder
from importlib.machinery import ModuleSpec, PathFinder
from importlib.util import spec_from_loader
from pathlib import Path
from types import ModuleType
from typing import Protocol, cast

from autotasks import task

_LOGGER = logging.getLogger(__name__)

_EXT_PREFIX = "autotasks_ext"
_ROOTS: list[Path] = []


class _NamedLoader(Protocol):
    """A loader that records the module name it was created for."""

    name: str


class _ExternalFinder(MetaPathFinder):
    """Resolve ``autotasks_ext.*`` module names against the tasks roots."""

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None = None,
        target: ModuleType | None = None,
        /,
    ) -> ModuleSpec | None:
        if fullname == _EXT_PREFIX:
            spec = spec_from_loader(fullname, loader=None, is_package=True)
            assert spec is not None
            spec.submodule_search_locations = [str(root) for root in _ROOTS]
            _LOGGER.debug("created root package %s (roots: %s)", fullname, _ROOTS)
            return spec
        prefix = f"{_EXT_PREFIX}."
        if not fullname.startswith(prefix):
            return None
        # Within an already-imported external package the parent's search
        # locations win; otherwise resolve against the registered roots.
        search = path if path is not None else [str(root) for root in _ROOTS]
        _LOGGER.debug("resolving %r (search: %s)", fullname, search)
        spec = PathFinder.find_spec(fullname[len(prefix) :], search, target=target)
        if spec is not None:
            # PathFinder names both the spec and its loader after the tail
            # module only; the import machinery registers and validates
            # against the full dotted name, so rename both.
            spec.name = fullname
            if spec.loader is not None and hasattr(spec.loader, "name"):
                cast(_NamedLoader, spec.loader).name = fullname
            where = spec.origin or spec.submodule_search_locations
            _LOGGER.debug("resolved %r -> %s", fullname, where)
        else:
            _LOGGER.debug("no match for %r in %s", fullname, search)
        return spec


def _install_finder() -> None:
    """Add the external finder to ``sys.meta_path`` exactly once."""
    if not any(isinstance(finder, _ExternalFinder) for finder in sys.meta_path):
        sys.meta_path.insert(0, _ExternalFinder())


def _import(path: Path, module_name: str) -> None:
    """Import ``module_name``, reporting failures against ``path``."""
    if module_name in sys.modules:
        _LOGGER.debug("%s: already imported, skipping", module_name)
        return
    _LOGGER.debug("importing %s from %s", module_name, path)
    registered = set(task.all_tasks())
    try:
        import_module(module_name)
    except Exception as error:
        msg = f"loading task module {path} failed: {error}"
        raise task.TaskError(msg) from error
    added = sorted(set(task.all_tasks()) - registered)
    if added:
        _LOGGER.debug("imported %s: registered task(s) %s", path, ", ".join(added))
    else:
        _LOGGER.debug("imported %s: no tasks registered", path)


def load_external(root: Path) -> None:
    """Import the task modules found in ``root`` (see module docstring).

    Top-level ``*.py`` files are imported directly; a subdirectory counts as
    one task and contributes its ``task.py``. ``_``-prefixed and dot-prefixed
    names are skipped. Imports are cached, so repeated calls only re-walk the
    directory.
    """
    root = root.resolve()
    if not root.is_dir():
        raise task.TaskError(f"tasks directory {str(root)!r} does not exist")
    _install_finder()
    if root not in _ROOTS:
        _ROOTS.append(root)
        _LOGGER.debug("external tasks root %d registered: %s", len(_ROOTS), root)

    for child in sorted(root.iterdir()):
        if child.name.startswith(("_", ".")):
            _LOGGER.debug("skipping %s: underscore/dot-prefixed", child)
            continue
        if child.is_file() and child.suffix == ".py":
            _import(child, f"{_EXT_PREFIX}.{child.stem}")
        elif child.is_dir():
            task_module = child / "task.py"
            if task_module.is_file():
                _import(task_module, f"{_EXT_PREFIX}.{child.name}.task")
            else:
                _LOGGER.debug("skipping %s: no task.py", child)

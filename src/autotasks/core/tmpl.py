"""Jinja2 rendering helpers for task input.

Task definitions render user input (command strings, config snippets, ...)
through Jinja2 templates. Templates are local, trusted input, so values are
not HTML-escaped, and undefined variables are treated as errors instead of
silently rendering as empty strings.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined


def _filename(value: str | Path) -> str:
    """``filename`` filter: the final path component (``pathlib`` ``.name``)."""
    return Path(value).name


def _environment(loader: FileSystemLoader | None = None) -> Environment:
    """Return the environment used for all task template rendering."""
    environment = Environment(
        loader=loader,
        undefined=StrictUndefined,
        autoescape=False,
    )
    environment.filters["filename"] = _filename
    return environment


def render_string(template: str, context: Mapping[str, Any] | None = None) -> str:
    """Render a template from its source string.

    Args:
        template: Jinja2 template source.
        context: Variables made available to the template.

    Returns:
        The rendered text.

    Raises:
        jinja2.TemplateError: On syntax errors or undefined variables.
    """
    return _environment().from_string(template).render(**dict(context or {}))


def render_file(template: str | Path, context: Mapping[str, Any] | None = None) -> str:
    """Render a template file.

    Includes and imports inside the template resolve relative to the
    template's own directory.

    Args:
        template: Path to the template file.
        context: Variables made available to the template.

    Returns:
        The rendered text.

    Raises:
        jinja2.TemplateError: On missing files, syntax errors, or undefined
            variables.
    """
    path = Path(template)
    env = _environment(FileSystemLoader(path.parent))
    return env.get_template(path.name).render(**dict(context or {}))

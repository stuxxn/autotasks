"""State the meta launcher shares with command implementations."""

from dataclasses import dataclass
from pathlib import Path


@dataclass
class Globals:
    """Global option values, refreshed by the meta launcher on every run."""

    dry_run: bool = False
    force: bool = False
    workspace: Path = Path(".autotasks")
    config_path: Path = Path("autotasks.toml")


GLOBALS = Globals()

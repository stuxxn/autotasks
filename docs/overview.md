# autotasks — overview and current state

`autotasks` runs self-contained tasks in three per-run phases — `setup`,
`run`, `postprocess` — plus a `finalize` phase that runs once per invocation
after all runs. Tasks are Python modules that execute external tools (such as
`betterleaks`), and user input is rendered through Jinja2 templates. See
`architecture.md` for the original specification; this document describes what
is implemented today.

## Tooling

| Concern | Choice |
|---|---|
| Project / dependency management | `uv` (lockfile: `uv.lock`) |
| CLI framework | `cyclopts` (meta app for global options, TOML config sources) |
| Output / logging | `rich` (`RichHandler` for logging; table for `list`) |
| Templating | `jinja2` (`StrictUndefined`, no autoescape) |
| Parameters / validation | `pydantic` (inner `Parameters` model per task) |
| Code quality | `ruff` (format + lint) and `mypy` (strict) — run both via `./check.sh` |
| Python | `requires-python >= 3.12`, developed on CPython 3.14 |
| Build backend | `hatchling`, src layout (`src/autotasks/`) |

## Project layout

```
src/autotasks/
├── cli.py         # App + meta launcher (global options); commands: list, run
├── context.py     # Globals: workspace / config_path / tasks_dir, set by the launcher
├── engine.py      # config-variable loading, parameter merging, phase orchestration
├── task.py        # TaskBase (inner pydantic Parameters model), registry,
│                   #   TaskError / UnknownTaskError
├── executer.py    # ExecuterBase + LocalExecuter (async subprocess, streamed output)
├── target.py      # TargetTask + TargetParameters: target / target_file handling
├── loader.py      # external tasks: import a --tasks-dir directory tree
├── core/tmpl.py   # Jinja2 helpers: render_string, render_file
├── dev.py         # development commands: dev-dummy, dev-async
└── tasks/         # built-in tasks; importing a module registers it
    ├── __init__.py
    └── demo.py    # pipeline showcase task
```

## Command line

Entry point: `autotasks` (routes through the meta app so global options parse
before or after the subcommand).

Global options (also settable in `[autotasks]`, CLI wins):

| Option | Meaning |
|---|---|
| `--config PATH` | Configuration file; redirects **all** config loading (globals, command parameters, task variables) |
| `--verbose` / `-v` | Counting flag (`-v`, `-vv`, …) |
| `--loglevel` | `DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL` (case-insensitive on the CLI) |
| `--workspace PATH` | Working directory, default `.autotasks`; created if missing |

Commands:

- `autotasks list` — rich table of registered tasks with their parameters.
- `autotasks run NAME` — run a task; `--set key=value` (repeatable) overrides
  parameters — non-string parameters take JSON (`--set 'rules=["a.toml"]'`),
  `--target` / `-t` and `--target-file` / `-T` feed target-taking
  tasks, `--dry-run` only logs commands and `--force` re-executes commands
  whose artifacts already exist (both also settable in `[autotasks.run]`).
  `--parallel N` runs up to N fan-out target runs concurrently (default 1 =
  sequential; also settable via `[autotasks.run] parallel`).
- `autotasks context NAME` — dump the task's template context with its
  values — merged and coerced parameters, config variables, framework
  defaults — without running it or writing files. Accepts the same `--set` /
  `--target` / `--target-file` flags as `run` (an inline `--target` is shown
  as the `target_file` it would materialize to); phase exports made with
  `self.export` are not included.
- `autotasks init` — create a starter `autotasks.toml` in `--path` (default
  `.`), writing the required `--workspace-name NAME` into `[variables]` so
  `{{ workspace_name }}` resolves in every task. Refuses to overwrite an
  existing configuration file unless `--force` is given.
- `autotasks dev-dummy`, `autotasks dev-async` — development helpers.

## Configuration file (`autotasks.toml`)

| Table | Purpose |
|---|---|
| `[autotasks]` | Values for the global options |
| `[autotasks.<command>]` | Per-command parameters (e.g. `[autotasks.dev-dummy] target = …`) |
| `[variables]` | Template variables for all tasks |
| `[tasks.<name>]` | Per-task values: declared parameters or free-form variables |

Precedence: `Parameters` field default < config (`[tasks.<name>]` over
`[variables]`) < CLI (`--set`, `--target`, …) < values exported by earlier
phases. The reserved keys `workspace` and `task_name` cannot be set from the
config; `task_raw` / `task_result` / `tmp` may be overridden (directories are
created at the overridden location).

## Writing tasks

```python
from pydantic import BaseModel

from autotasks.task import TaskBase, register


@register
class Scan(TaskBase["Scan.Parameters"]):
    name = "scan"
    description = "Scan a target."

    class Parameters(BaseModel):
        threads: int = 4  # --set threads=8 coerces to int

    async def run(self) -> None:
        await self.exec("tool --threads {{ threads }}")
```

- **Lifecycle**: the engine calls `prepare()` (input validation and
  materialization, e.g. the target file), then the phases `setup` → `run` →
  `postprocess`. The first failure aborts the task; remaining phases are
  skipped.
- **`exec(template, *, artifact=None, check=True)`** renders the template and
  executes the resulting argv via the injected executer — no shell is
  involved, so shell syntax has no meaning and quoting is automatic.
  **`exec_shell(...)`** takes the same arguments, but executes the rendered
  template as a shell command line: `&&`, `|`, `>`, globs are interpreted,
  and arguments containing whitespace or metacharacters must be quoted in
  the template (e.g. `cat "{{ target_file }}"`).
  `artifact` is itself a template (rendered like the command) naming the file
  this command produces; a relative path resolves against the workspace when
  the path as written does not exist. Execution is skipped when the artifact
  already exists, unless `--force` is set. Non-zero exit codes
  raise `TaskError` unless `check=False`. A failing template render raises
  `TaskError` as well; an undefined variable additionally lists the context
  variables that are available.
- **Template context layers** (later wins): task parameters (the
  `Parameters` model) < config variables < framework defaults (`workspace`,
  `workspace_name`, `task_name`, `task_raw` = `{{ workspace }}/raw/{{ task_name }}`,
  `task_result` = `{{ workspace }}/results/{{ task_name }}`,
  `tmp` = `{{ workspace }}/tmp`) < phase exports.
- **Filters**: custom Jinja2 filters are available in every template.
  `filename` returns the final path component (`pathlib` `.name`), e.g.
  `{{ target | filename }}` of `/etc/hosts` renders `hosts` — handy for
  naming per-target artifacts.
- **`self.export(name, value)`** makes a value from one phase available to
  later templates. String values are rendered eagerly in the current
  context, so a path can be defined once (`self.export("report",
  "{{ task_raw }}/out.json")`) and used in command templates and as the
  `exec(..., artifact="{{ report }}")` argument alike.
- **`finalize()`** — optional fourth phase, runs once per invocation. In a
  multi-target fan-out it executes a single time after all runs (and their
  postprocesses) complete, on the base instance: per-run values
  (`{{ target }}`, per-run exports) are not visible — use the framework
  directories (`{{ task_raw }}`, `{{ task_result }}`, `{{ tmp }}`), e.g. to
  rebuild a summary from all reports in `task_raw`. Finalize also runs when
  some runs failed (aggregating the results that exist); its own failure
  fails the task. A plain non-fan-out run executes it as the fourth phase on
  the same instance, exports included.
- **Parameters** are fields of an inner pydantic `Parameters` model; tasks
  without parameters don't declare one. Values are validated by pydantic
  before the task runs: config-file values arrive typed (TOML), while
  `--set` strings for non-`str` parameters are decoded as JSON
  (`--set 'rules=["a.toml"]'`, `--set threads=8`, `--set flag=true`); a value
  that is not valid JSON stays a raw string (`str` parameters always do), and
  missing required or invalid values fail with a clear error. Subscripting
  the base class (`TaskBase["Scan.Parameters"]`) is optional — it only gives
  typed access to `self.parameters.<field>` under strict type checking.
- **`TargetTask`** (base class) adds `target` / `target_file` (exactly one
  required) and `target_filename` through the `TargetParameters` model, whose
  `model_validator` rejects any other combination; it materializes inline
  targets into `{{ tmp }}/<target_filename>` during `prepare`, so
  `{{ target_file }}` is available from `setup` onwards. Tasks opt in by
  declaring `class Parameters(TargetParameters)`. The CLI flags `--target` /
  `--target-file` (mutually exclusive, existence validated by cyclopts'
  `ExistingFile`) feed it.
  By default (`support_multi_target = False`) a target-taking task runs
  **once per target**: the engine splits the target — inline string or file —
  into non-blank lines and runs the prepared task again for each line, with
  `target` set to that line and `target_file` re-materialized to a file
  holding just it. Tasks that consume a multi-line target file as a whole
  declare `support_multi_target = True` and run once, passing the target
  through as-is. Runs are sequential; `task_raw` / `task_result` are shared
  between runs (later runs overwrite earlier artifacts), and an empty target
  runs nothing (logged as a warning). With `run --parallel N`, up to N runs
  execute concurrently — each with its own materialized target file
  (`tmp/target-1.txt`, `tmp/target-2.txt`, …) so `{{ target_file }}` stays
  race-free; output interleaves and the shared-artifact caveat applies even
  more.
- **Executers**: tasks receive an `ExecuterBase` instance; `LocalExecuter`
  runs commands via `asyncio` subprocesses with live output streaming and
  honors `--dry-run`. `run(argv)` maps to `create_subprocess_exec` (no
  shell), `run_shell(command)` to `create_subprocess_shell`. Output (stdout
  and stderr merged, in stream order) is streamed line by line, prefixed
  with `  |  ` (`_OUTPUT_PREFIX` in `executer.py`) to set it apart from
  autotasks' own log output. Remote backends (e.g. SSH) plug into the same
  interface.

## External tasks (a second repo)

The engine ships only built-in demo tasks; real tasks live in their own
repositories and are loaded from a directory, configured via the global
`--tasks-dir` flag or `[autotasks] tasks_dir = "…"` in the config. Two
layouts coexist inside the tasks root:

- top-level `*.py` files are imported directly (tasks without helpers),
- each subdirectory is one task and contributes its `task.py`; helpers
  (shell scripts, Python modules, data) stick together with it:

  ```
  task-repo/
  ├── hello.py                  ← top-level task
  └── betterleaks/
      ├── task.py               ← imported; holds the @register classes
      ├── summarize.py          ← Python helper
      └── prettify-results.sh   ← shell helper
  ```

- Reach helpers: shell/data helpers via the **`{{ task_dir }}`** context
  variable (the directory the task module was imported from; built-ins get
  their package directory), Python siblings via package-style imports —
  `from . import summarize` or `from autotasks_ext.betterleaks import
  summarize` — which work without `__init__.py` files and cannot collide
  between task directories (each resolves under its own `autotasks_ext.*`
  namespace). A working in-repo example lives in `tests/tasks-repo/`
  (`--tasks-dir tests/tasks-repo`); try `run hello` and `run betterleaks`.
- `_`-prefixed and dot-prefixed names are skipped; subdirectories without a
  `task.py` are logged and ignored. Imports are cached, so re-loading is
  cheap; task names must be globally unique — a duplicate is a load error.
- Loading means executing Python from that directory (same trust as the
  config file); import failures (syntax errors, exceptions at import time,
  duplicate names) are reported as red one-line errors naming the file.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | Task failure, unknown/invalid parameters, unusable workspace |
| 2 | Unknown task name, CLI argument errors |

## Known gaps / planned

- No automated test suite yet; behavior is verified manually via the CLI.
- Tool stdout is streamed to the console but not captured into `task_raw`
  automatically (`exec(..., capture=…)` is a candidate).
- `SSHExecuter` for remote execution (the executer interface is ready).
- Tasks currently register through the `tasks` package import; dynamic
  discovery of third-party task packages is not implemented.

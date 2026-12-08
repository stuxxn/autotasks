
management - `uv`
CLI library - `cyclopts`
dev / code quality - `ruff`, `mypy`
render user input via `jinja2`

# Description
The tool should run self contained tasks in three phases:

* setup
* run
* postprocess

These modules are writtin in python and execute other tools like `betterleaks`.

## What is a task
I has a name, has a setup step, runs various tools and postprocess the output of the tools.

The results should be stored in a workspace folder under `raw` and `results`
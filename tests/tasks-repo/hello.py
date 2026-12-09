"""External top-level task: no helpers, imported directly."""

from autotasks import task


@task.register
class Hello(task.TaskBase["Hello.Parameters"]):
    """Minimal external task without helpers."""

    name = "hello"
    description = "external top-level task (no helpers)"

    async def run(self) -> None:
        await self.exec("echo hello from outside")

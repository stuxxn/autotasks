"""Demo task: renders parameters and runs them through the local executer."""

from autotasks.target import TargetParameters, TargetTask
from autotasks.task import register


@register
class Demo(TargetTask["Demo.Parameters"]):
    """Exercise the full pipeline, including target materialization."""

    name = "demo"
    description = "Echo a message, use the target, and create a stamp artifact."
    support_multi_target = True

    class Parameters(TargetParameters):
        """Demo parameters: a message and a repeat count."""

        message: str = "hello from the demo task"
        cnt: int = 1
        fail_postprocess: bool = False

    async def setup(self) -> None:
        # The target is materialized before setup; no super() call needed.
        self.export("target_copy", str(self.task_raw / "target.txt"))
        await self.exec("echo [{{ workspace_name }}] {{ var }}")
        await self.exec("echo setup sees target file: {{ target_file }}")

    async def run(self) -> None:

        for i in range(self.parameters.cnt):
            self.export("i", i)
            await self.exec("echo {{ i }} --> {{ cnt }}")

        await self.exec("echo Provided targets - {{ target }} ({{ environment }})")
        await self.exec("cat {{ target_file }}")
        await self.exec("cp {{ target_file }} {{ target_copy }}")
        await self.exec("cp {{ target_copy }} {{ task_result }}/target.txt")
        await self.exec("touch {{ workspace }}/stamp.txt", artifact="stamp.txt")

    async def postprocess(self) -> None:

        await self.exec("false")


@register
class DemoCat(TargetTask["DemoCat.Parameters"]):
    """Run ``cat`` on each target, treating target lines as file paths."""

    name = "demo-cat"
    description = "run 'cat' on the target"
    support_multi_target = False

    async def run(self) -> None:
        await self.exec_shell(
            'echo ~~ "{{ target }}" ~~ && cat "{{ target }}" && echo ~~~ ~~~'
        )


@register
class DemoSleep(TargetTask["DemoSleep.Parameters"]):
    """Sleep one second per target; useful for trying ``run --parallel``."""

    name = "demo-sleep"
    description = "sleep per target (for trying --parallel)"
    support_multi_target = False

    class Parameters(TargetParameters):
        """How long each run sleeps."""

        seconds: float = 1.0

    async def run(self) -> None:
        await self.exec_shell('sleep {{ seconds }} && echo "done: {{ target }}"')

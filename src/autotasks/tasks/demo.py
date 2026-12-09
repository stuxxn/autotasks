"""Demo task: renders parameters and runs them through the local executer."""

from autotasks.target import TargetParameters, TargetTask
from autotasks.task import register


@register
class Demo(TargetTask["Demo.Parameters"]):
    """Exercise the full pipeline, including target materialization."""

    name = "demo"
    description = "Echo a message, use the target, and create a stamp artifact."

    class Parameters(TargetParameters):
        """Demo parameters: a message and a repeat count."""

        message: str = "hello from the demo task"
        cnt: int

    async def setup(self) -> None:
        # The target is materialized before setup; no super() call needed.
        self.export("target_copy", str(self.task_raw / "target.txt"))
        await self.exec("echo [{{ workspace_name }}] {{ message }}")
        await self.exec("echo setup sees target file: {{ target_file }}")

    async def run(self) -> None:

        for i in range(self.parameters.cnt):
            self.export("i", i)
            await self.exec("echo {{ i }} --> {{ cnt }}")

        await self.exec("echo Provided target - {{ target }} ({{ environment }})")
        await self.exec("cat {{ target_file }}")
        await self.exec("cp {{ target_file }} {{ target_copy }}")
        await self.exec("cp {{ target_copy }} {{ task_result }}/target.txt")
        await self.exec("touch {{ workspace }}/stamp.txt", artifact="stamp.txt")

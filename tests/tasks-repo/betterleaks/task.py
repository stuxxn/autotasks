from autotasks import task
from autotasks.target import TargetParameters, TargetTask


@task.register
class BetterLeaks(TargetTask["BetterLeaks.Parameters"]):
    name = "betterleaks"
    description = "leak-check with helpers sticking to the task"

    class Parameters(TargetParameters):
        rules: list[str] = []

    async def run(self) -> None:

        self.export("report", "{{ task_raw }}/{{ target | filename }}-default.json")
        await self.exec(
            "betterleaks git -f json -r {{ report }} {{ target }}",
            artifact="{{ report }}",
            check=False,
        )

        for rule in self.parameters.rules:
            self.export("rule", rule)
            self.export(
                "report",
                "{{ task_raw }}/{{ target | filename }}-{{ rule | filename }}.json",
            )
            await self.exec(
                "betterleaks git -f json -r {{ report }} -c {{ rule }} {{ target }}",
                artifact="{{ report }}",
                check=False,
            )

    async def finalize(self) -> None:
        # Runs ONCE after all fan-out runs (base context, no per-run values):
        # rebuilds summary.txt from every report in task_raw — race-free by
        # construction and idempotent across invocations.
        await self.exec_shell(
            'bash "{{ task_dir }}/summarize.sh" "{{ task_raw }}" "{{ task_result }}"'
        )

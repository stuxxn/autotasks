"""Development and testing commands."""

import asyncio


def dev_dummy(target: str) -> None:
    print(f"Hello target - {target}")


async def dev_async(seconds: float = 1.0) -> None:
    """Async demo: sleep in the event loop, then stream a subprocess' output."""
    print(f"[async demo] sleeping for {seconds}s ...")
    await asyncio.sleep(seconds)

    print("[async demo] running subprocess (streamed) ...")
    proc = await asyncio.create_subprocess_exec(
        "sh",
        "-c",
        'for tick in 1 2 3; do echo "[async demo] tick $tick"; sleep 0.2; done',
        stdout=asyncio.subprocess.PIPE,
    )
    assert proc.stdout is not None  # guaranteed by stdout=PIPE
    async for line in proc.stdout:
        print(line.decode(), end="")
    code = await proc.wait()
    print(f"[async demo] subprocess exited with code {code}")

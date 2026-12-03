"""Run blocking file operations and external commands from asynchronous tasks.

Move file work to worker threads and capture subprocess output and errors.
Handle cancellation so temporary files are not removed while still in use,
and stop subprocesses when their task is cancelled.
"""

import asyncio
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path


async def run_file_work[T, **P](
    func: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs
) -> T:
    worker = asyncio.create_task(asyncio.to_thread(func, *args, **kwargs))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        # Finish using the temporary files before their caller removes them.
        with suppress(Exception):
            await worker
        raise


async def run_command(*args: str | Path, env: Mapping[str, str] | None = None) -> str:
    process = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env
    )
    try:
        stdout, stderr = await process.communicate()
    except asyncio.CancelledError:
        with suppress(ProcessLookupError):
            process.kill()
        await process.communicate()
        raise
    if process.returncode:
        detail = (
            stderr.decode(errors="replace").strip()
            or stdout.decode(errors="replace").strip()
            or f"exit {process.returncode}"
        )
        raise ValueError(f"{args[0]}: {detail}")
    return stdout.decode()

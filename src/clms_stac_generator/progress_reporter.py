"""Display compact batch progress and write detailed per-product CSV reports.

Track product status, elapsed time, and estimated remaining batch time. Flush
completed records to CSV with output metrics and full failure reasons; keep
optional machine-readable JSON separate from terminal progress.
"""

import asyncio
import csv
import json
import math
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from .templates import Product

FIELDS = (
    "run_id", "input_index", "total_products", "status", "input_name", "input_path",
    "product_name", "output_name", "output_path", "product_type", "year", "product_uuid",
    "started_utc", "finished_utc", "duration_seconds", "input_file_count", "input_size_bytes",
    "tar_created_utc", "tar_size_bytes", "tar_md5", "s3_path", "s3_path_without_dates",
    "error_type", "error_reason",
)
FINISHED = {"SUCCESS", "FAILED", "CANCELLED"}


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def duration_label(seconds: float | None) -> str:
    if seconds is None:
        return "calculating"
    seconds = max(0, math.ceil(seconds))
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    if hours:
        return f"{hours}hr" + (f" {minutes}min" if minutes else "")
    if minutes:
        return f"{minutes}min" + (f" {seconds}sec" if seconds else "")
    return f"{seconds}sec"


def one_line(value: str) -> str:
    return " ".join(value.split())


@dataclass
class ProductProgress:
    source: Path
    product: Product | None = None
    status: str = "PENDING"
    started_utc: str = ""
    started_clock: float | None = None
    input_file_count: int = 0
    input_size_bytes: int = 0


class BatchReporter:
    def __init__(
        self, sources: Sequence[Path], output_dir: Path, product_type: str,
        report_csv: Path | None = None, json_output: bool = False,
        clock: Callable[[], float] = time.perf_counter,
    ):
        self.jobs = [ProductProgress(source) for source in sources]
        self.output_dir = output_dir.resolve()
        self.product_type = product_type
        self.run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S_%fZ")
        self.path = (report_csv or self.output_dir / f"conversion_report_{self.run_id}.csv").resolve()
        self.json_output = json_output
        self.stream = sys.stderr if json_output else sys.stdout
        self.is_tty = self.stream.isatty()
        self.clock = clock
        self.batch_started = clock()
        self.discovery_complete = False
        self.completed = 0
        self._eta_anchor: tuple[float, float] | None = None
        self._live_width = 0
        self._file: TextIO | None = None
        self._writer: csv.DictWriter | None = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._file = self.path.open("x", encoding="utf-8-sig", newline="")
        except FileExistsError:
            raise FileExistsError(f"CSV report already exists: {self.path}; choose a new --report-csv path") from None
        try:
            self._writer = csv.DictWriter(self._file, fieldnames=FIELDS)
            self._writer.writeheader()
            self._file.flush()
        except BaseException:
            self._file.close()
            raise
        return self

    def __exit__(self, *exc):
        self.clear_live()
        if self._file is not None:
            self._file.close()

    def begin(self, index: int) -> None:
        job = self.jobs[index]
        job.started_utc = utc_now()
        job.started_clock = self.clock()

    def identify(self, index: int, product: Product, file_count: int, size_bytes: int) -> None:
        job = self.jobs[index]
        job.product = product
        job.input_file_count = file_count
        job.input_size_bytes = size_bytes

    def start(self, index: int) -> None:
        self.begin(index)
        self.jobs[index].status = "RUNNING"
        self.refresh_live()

    def eta_seconds(self) -> float | None:
        if self.completed == len(self.jobs):
            return 0
        if not self.discovery_complete:
            return None
        successes = [job for job in self.jobs if job.status == "SUCCESS"]
        if not successes:
            return None
        now = self.clock()
        if self._eta_anchor is None:
            processed = sum(max(1, job.input_size_bytes) for job in successes)
            remaining = sum(max(1, job.input_size_bytes) for job in self.jobs if job.status not in FINISHED)
            self._eta_anchor = (now, (now - self.batch_started) * remaining / processed)
        anchor, estimate = self._eta_anchor
        return max(0, estimate - (now - anchor))

    def line(self, index: int, *, live: bool = False, reason: str = "") -> str:
        job = self.jobs[index]
        name = f"{job.product.name}.tar" if job.product is not None else "-"
        number = min(self.completed + 1, len(self.jobs)) if live else self.completed
        status = "OK" if job.status == "SUCCESS" else job.status
        text = (
            f"{number}/{len(self.jobs)} IN:{one_line(job.source.name)} "
            f"OUT:{one_line(name)} STATUS:{status} ETA:{duration_label(self.eta_seconds())}"
        )
        if reason:
            short_reason = one_line(reason)
            if len(short_reason) > 180:
                short_reason = short_reason[:177] + "..."
            text += f" REASON:{short_reason}"
        return text

    def clear_live(self) -> None:
        if self._live_width:
            self.stream.write("\r" + " " * self._live_width + "\r")
            self.stream.flush()
            self._live_width = 0

    def refresh_live(self) -> None:
        if not self.is_tty:
            return
        index = next((i for i, job in enumerate(self.jobs) if job.status == "RUNNING"), None)
        if index is None:
            self.clear_live()
            return
        text = self.line(index, live=True)
        self.stream.write("\r" + text + " " * max(0, self._live_width - len(text)))
        self.stream.flush()
        self._live_width = len(text)

    async def live_updates(self) -> None:
        while True:
            await asyncio.sleep(1)
            self.refresh_live()

    def finish(
        self, index: int, status: str, *, result: dict | None = None,
        error: BaseException | None = None,
    ) -> None:
        job = self.jobs[index]
        if job.status in FINISHED:
            return
        if job.started_clock is None:
            self.begin(index)
        result = result or {}
        job.status = status
        self.completed += 1
        self._eta_anchor = None
        product = job.product
        reason = str(error) if error is not None else ""
        if error is not None and not reason:
            reason = type(error).__name__
        row = {
            "run_id": self.run_id,
            "input_index": index + 1,
            "total_products": len(self.jobs),
            "status": status,
            "input_name": job.source.name,
            "input_path": str(job.source.resolve()),
            "product_name": product.name if product else "",
            "output_name": f"{product.name}.tar" if product else "",
            "output_path": str(self.output_dir / f"{product.name}.tar") if product else "",
            "product_type": self.product_type,
            "year": product.template.year if product else "",
            "product_uuid": str(product.uuid) if product else "",
            "started_utc": job.started_utc,
            "finished_utc": utc_now(),
            "duration_seconds": round(self.clock() - job.started_clock, 3),
            "input_file_count": job.input_file_count,
            "input_size_bytes": job.input_size_bytes,
            "tar_created_utc": result.get("created", ""),
            "tar_size_bytes": result.get("size_bytes", ""),
            "tar_md5": result.get("md5", ""),
            "s3_path": result.get("s3_path", ""),
            "s3_path_without_dates": result.get("s3_path_without_dates", ""),
            "error_type": type(error).__name__ if error is not None else "",
            "error_reason": reason,
        }
        assert self._writer is not None and self._file is not None
        self._writer.writerow(row)
        self._file.flush()
        self.clear_live()
        print(self.line(index, reason=reason), file=self.stream, flush=True)
        if self.json_output and status == "SUCCESS":
            print(json.dumps(result, ensure_ascii=False), flush=True)
        self.refresh_live()

    def cancel_unfinished(self) -> None:
        for index, job in enumerate(self.jobs):
            if job.status not in FINISHED:
                self.finish(index, "CANCELLED", error=asyncio.CancelledError("Batch interrupted"))

    def summary(self) -> None:
        self.clear_live()
        counts = {status: sum(job.status == status for job in self.jobs) for status in FINISHED}
        print(
            f"Finished {self.completed}/{len(self.jobs)} OK:{counts['SUCCESS']} "
            f"FAILED:{counts['FAILED']} CANCELLED:{counts['CANCELLED']} "
            f"TIME:{duration_label(self.clock() - self.batch_started)} CSV:{self.path}",
            file=self.stream, flush=True,
        )

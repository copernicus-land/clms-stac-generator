"""Verify readable progress, CSV details, failure reasons, ETA, and cancellation."""

import asyncio
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clms_stac_generator.package_generator import convert_batch, main
from clms_stac_generator.settings import Settings
from clms_stac_generator.progress_reporter import BatchReporter, duration_label
from clms_stac_generator.templates import detect_product
from clms_stac_generator.templates.hrlslf_swf_vec.template import DATASET

NAMES = (
    "swf_2015_vec_AL065_3035_v012",
    "SWF_2018_VEC_E10N27_03035_V1_0",
    "SWF_S2021_VEC_E12N22_03035_V01_R01",
)


def delivery(root: Path, name: str) -> Path:
    folder = root / name
    folder.mkdir()
    (folder / f"{name}.fgb").write_bytes(b"data")
    (folder / f"{name}.xml").write_text("<metadata/>")
    return folder


def read_report(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def result_for(product, settings) -> dict:
    return {
        "path": str(settings.output_dir / (product.name + ".tar")),
        "product-uuid": str(product.uuid), "created": "2026-12-03T00:00:00Z",
        "size_bytes": 10240, "md5": "0" * 32,
        "s3_path": "/eodata/CLMS/" + product.name,
        "s3_path_without_dates": "/eodata/CLMS/" + product.name,
    }


class ReportingTest(unittest.IsolatedAsyncioTestCase):
    async def test_report_records_success_conversion_failure_and_identification_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            good = delivery(root, NAMES[0])
            bad = delivery(root, NAMES[1])
            unknown = delivery(root, "unrecognised-product")
            output = root / "out"
            reason = 'OGR failed, field "code"\nMissing geometry'

            async def convert(source, product, settings, inputs):
                if source == bad:
                    raise RuntimeError(reason)
                return result_for(product, settings)

            console, errors = io.StringIO(), io.StringIO()
            with patch("clms_stac_generator.package_generator.convert", side_effect=convert), patch("sys.stdout", console), patch("sys.stderr", errors):
                status = await convert_batch([good, bad, unknown], Settings(output_dir=output), DATASET)
            self.assertEqual(status, 1)
            reports = list(output.glob("conversion_report_*.csv"))
            self.assertEqual(len(reports), 1)
            self.assertTrue(reports[0].read_bytes().startswith(b"\xef\xbb\xbf"))
            rows = {r["input_name"]: r for r in read_report(reports[0])}
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[good.name]["status"], "SUCCESS")
            self.assertEqual(rows[good.name]["tar_size_bytes"], "10240")
            self.assertEqual(rows[good.name]["tar_md5"], "0" * 32)
            self.assertEqual(rows[good.name]["input_file_count"], "2")
            self.assertEqual(rows[good.name]["input_size_bytes"], str(4 + len("<metadata/>")))
            self.assertEqual(rows[good.name]["year"], "2015")
            self.assertTrue(rows[good.name]["output_name"].endswith(".tar"))
            self.assertEqual(rows[bad.name]["status"], "FAILED")
            self.assertEqual(rows[bad.name]["error_type"], "RuntimeError")
            self.assertEqual(rows[bad.name]["error_reason"], reason)
            self.assertEqual(rows[unknown.name]["status"], "FAILED")
            self.assertEqual(rows[unknown.name]["output_name"], "")
            self.assertIn("No FGB, GPKG or XML filename matches", rows[unknown.name]["error_reason"])
            lines = console.getvalue().splitlines()
            self.assertEqual(len(lines), 4)
            self.assertEqual(sum("STATUS:FAILED" in line for line in lines), 2)
            self.assertIn('REASON:OGR failed, field "code" Missing geometry', console.getvalue())
            self.assertIn("3/3", lines[-1])
            self.assertIn(str(reports[0].resolve()), lines[-1])
            self.assertEqual(errors.getvalue(), "")

    async def test_json_mode_keeps_stdout_machine_readable_and_reports_every_product(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            good, bad = delivery(root, NAMES[0]), delivery(root, NAMES[1])

            async def convert(source, product, settings, inputs):
                if source == bad:
                    raise ValueError("Missing product XML")
                return result_for(product, settings)

            stdout, stderr = io.StringIO(), io.StringIO()
            settings = Settings(output_dir=root / "out", report_csv=root / "detail.csv", json_output=True)
            with patch("clms_stac_generator.package_generator.convert", side_effect=convert), patch("sys.stdout", stdout), patch("sys.stderr", stderr):
                self.assertEqual(await convert_batch([good, bad], settings, DATASET), 1)
            records = [json.loads(line) for line in stdout.getvalue().splitlines()]
            self.assertEqual(len(records), 1)
            self.assertIn("product-uuid", records[0])
            self.assertIn("STATUS:OK", stderr.getvalue())
            self.assertIn("STATUS:FAILED", stderr.getvalue())
            self.assertIn("REASON:Missing product XML", stderr.getvalue())
            self.assertEqual(len(read_report(settings.report_csv)), 2)

    async def test_existing_report_is_not_overwritten_and_conversion_does_not_start(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = delivery(root, NAMES[0])
            report = root / "existing.csv"
            report.write_text("keep this report")
            with patch("clms_stac_generator.package_generator.convert") as convert:
                with self.assertRaisesRegex(FileExistsError, "CSV report already exists"):
                    await convert_batch([source], Settings(output_dir=root / "out", report_csv=report), DATASET)
                convert.assert_not_called()
            self.assertEqual(report.read_text(), "keep this report")

    async def test_report_inside_input_is_not_added_to_the_product(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = delivery(root, NAMES[0])
            settings = Settings(output_dir=root / "out", report_csv=source / "report.csv")
            seen = []

            async def convert(source, product, settings, inputs):
                seen.extend(inputs)
                return result_for(product, settings)

            with patch("clms_stac_generator.package_generator.convert", side_effect=convert), patch("sys.stdout", io.StringIO()):
                self.assertEqual(await convert_batch([source], settings, DATASET), 0)
            self.assertEqual({p.suffix for p in seen}, {".fgb", ".xml"})
            self.assertEqual(len(read_report(settings.report_csv)), 1)

    async def test_cancelled_batch_flushes_a_record_for_every_input(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sources = [delivery(root, name) for name in NAMES[:2]]
            settings = Settings(output_dir=root / "out", report_csv=root / "cancelled.csv", workers=1)
            entered = asyncio.Event()

            async def convert(*args):
                entered.set()
                await asyncio.Event().wait()

            with patch("clms_stac_generator.package_generator.convert", side_effect=convert), patch("sys.stdout", io.StringIO()):
                task = asyncio.create_task(convert_batch(sources, settings, DATASET))
                await asyncio.wait_for(entered.wait(), 3)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            rows = read_report(settings.report_csv)
            self.assertEqual(len(rows), 2)
            self.assertEqual({r["status"] for r in rows}, {"CANCELLED"})
            self.assertEqual({r["error_reason"] for r in rows}, {"Batch interrupted"})


class ProgressFormatTest(unittest.TestCase):
    def test_eta_uses_completed_work_and_live_line_refreshes(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        with tempfile.TemporaryDirectory() as temp:
            now = [0.0]
            terminal = Terminal()
            with patch("sys.stdout", terminal), BatchReporter(
                [Path(NAMES[0]), Path(NAMES[1])], Path(temp), DATASET, clock=lambda: now[0],
            ) as reporter:
                first, second = detect_product(NAMES[0]), detect_product(NAMES[1])
                reporter.identify(0, first, 2, 100)
                reporter.identify(1, second, 2, 300)
                reporter.discovery_complete = True
                reporter.start(0)
                self.assertIn("STATUS:RUNNING ETA:calculating", terminal.getvalue())
                now[0] = 10
                reporter.finish(0, "SUCCESS", result={"path": "first.tar"})
                self.assertEqual(reporter.eta_seconds(), 30)
                self.assertIn("1/2", terminal.getvalue())
                self.assertIn("STATUS:OK ETA:30sec", terminal.getvalue())
                reporter.start(1)
                now[0] = 20
                reporter.refresh_live()
                self.assertIn("STATUS:RUNNING ETA:20sec", terminal.getvalue())
                self.assertEqual(reporter.eta_seconds(), 20)
                reporter.finish(1, "SUCCESS", result={"path": "second.tar"})
                self.assertEqual(reporter.eta_seconds(), 0)
                reporter.summary()
                self.assertTrue(terminal.getvalue().endswith("\n"))

    def test_duration_labels(self):
        self.assertEqual(duration_label(None), "calculating")
        self.assertEqual(duration_label(0), "0sec")
        self.assertEqual(duration_label(1.2), "2sec")
        self.assertEqual(duration_label(61), "1min 1sec")
        self.assertEqual(duration_label(3600), "1hr")
        self.assertEqual(duration_label(3661), "1hr 1min")

    def test_cli_writes_custom_csv_and_readable_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = delivery(root, NAMES[0])
            report = root / "logs" / "details.csv"
            console = io.StringIO()
            with (
                patch("sys.stdout", console),
                patch("clms_stac_generator.package_generator.footprint", return_value=("EPSG:3035", {"type": "Point", "coordinates": [4, 50]}, [4, 50, 4, 50])),
            ):
                self.assertEqual(main([
                    str(source), "--product-type", DATASET, "--output-dir", str(root / "out"),
                    "--report-csv", str(report),
                ]), 0)
            self.assertIn("1/1 IN:", console.getvalue())
            self.assertIn("STATUS:OK ETA:0sec", console.getvalue())
            self.assertEqual(read_report(report)[0]["status"], "SUCCESS")

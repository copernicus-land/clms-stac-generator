"""Verify concurrent product scheduling, duplicate outputs, and batch failures."""

import asyncio
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from clms_stac_generator.package_generator import convert_batch
from clms_stac_generator.settings import Settings


class AsyncBatchTest(unittest.IsolatedAsyncioTestCase):
    async def test_worker_limit_and_order_for_the_same_output(self):
        prefix = "CLMS_UA_LCU_S2021_V025ha_AL001L1_TIRANA_03035_V01_R01"
        first = Path(f"{prefix}_20250620")
        duplicate = Path(f"{prefix}_20250621")
        another = Path(prefix.replace("S2021", "S2018").replace("TIRANA", "OTHER_CITY"))
        last = Path(prefix.replace("TIRANA", "THIRD_CITY"))
        active = 0
        peak = 0
        started = []
        full = asyncio.Event()
        release = asyncio.Event()

        async def convert(source, product, settings, inputs):
            nonlocal active, peak
            started.append(source)
            active += 1
            peak = max(peak, active)
            if active == 2:
                full.set()
            await release.wait()
            active -= 1
            if source == duplicate:
                raise FileExistsError(product.name)
            return {"path": str(source)}

        with (
            tempfile.TemporaryDirectory() as temp,
            patch("clms_stac_generator.package_generator.convert", side_effect=convert),
            patch("clms_stac_generator.package_generator.input_size", return_value=1),
            patch(
                "clms_stac_generator.package_generator.source_files",
                side_effect=lambda source, output_dir: [source / f"{source.name}.fgb"],
            ),
            redirect_stdout(StringIO()) as output,
            redirect_stderr(StringIO()) as errors,
        ):
            batch = asyncio.create_task(
                convert_batch(
                    [first, duplicate, another, last],
                    Settings(output_dir=Path(temp), workers=2, with_dates=False),
                    "clms_ua_land-cover-land-use_europe_V025ha_3yearly_v1",
                )
            )
            try:
                await asyncio.wait_for(full.wait(), timeout=2)
                self.assertEqual(started, [first, another])
            finally:
                release.set()
            self.assertEqual(await batch, 1)
        self.assertEqual(peak, 2)
        self.assertEqual(len(output.getvalue().splitlines()), 5)
        self.assertIn(duplicate.name, output.getvalue())
        self.assertIn("STATUS:FAILED", output.getvalue())
        self.assertEqual(errors.getvalue(), "")

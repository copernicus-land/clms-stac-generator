"""Verify staged filenames, XML references, file modes, and generated asset links."""

import os
import stat
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from clms_stac_generator.json_builder import ZipMetadata, build_documents
from clms_stac_generator.product_preparation import (
    identify_product,
    prepare_tree,
    source_files,
)


class ProductTreeTest(unittest.IsolatedAsyncioTestCase):
    async def test_staging_modes_and_xml_references_match_tar_contents(self):
        name = "CLMS_PA-LCU_S2021_V05ha_DU0001_3035_V01-R01"
        dated = f"{name}_20260227"
        delivery = "CLMS_PA_LCUC_S2021_DU0001_ALPALPS_V05ha_EU27_03035_V01_R01_20260227"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "arbitrary-local-folder"
            source.mkdir()
            metadata = source / "metadata"
            metadata.mkdir()
            source_data = source / f"{delivery}.fgb"
            source_data.write_bytes(b"flatgeobuf fixture bytes")
            source_data.chmod(0o664)
            source_data_mode = stat.S_IMODE(source_data.stat().st_mode)
            companion = metadata / "notes.txt"
            companion.write_text("Keep with product.")
            companion.chmod(0o660)
            companion_mode = stat.S_IMODE(companion.stat().st_mode)
            (metadata / "iso.xml").write_text(
                f'<metadata><file href="../{delivery}.gpkg" /></metadata>'
            )
            for with_dates in (False, True):
                with self.subTest(with_dates=with_dates):
                    inputs = source_files(source, root / "out")
                    product = identify_product(
                        inputs,
                        "clms_pa_land-cover-land-use_europe_V05ha_3yearly_v1",
                        with_dates,
                    )
                    target = root / str(with_dates)
                    target.mkdir()
                    data, xml, mtime = await prepare_tree(
                        source, target, root / "out", product, with_dates, inputs
                    )
                    expected = dated if with_dates else name
                    self.assertEqual(data.name, f"{expected}.fgb")
                    self.assertEqual(xml.name, f"{expected}.xml")
                    reference = ET.parse(xml).getroot().find("file")
                    assert reference is not None
                    self.assertEqual(reference.attrib["href"], data.name)
                    self.assertEqual(
                        (target / "metadata" / "notes.txt").read_text(),
                        companion.read_text(),
                    )
                    for path in target.rglob("*"):
                        if path.is_file():
                            if os.name == "nt":
                                # Windows chmod exposes a read-only flag rather
                                # than Unix owner/group permission bits.
                                self.assertTrue(path.stat().st_mode & stat.S_IWRITE)
                            else:
                                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
                    stac, odata = build_documents(
                        product,
                        target,
                        data,
                        xml,
                        mtime,
                        (
                            "EPSG:3035",
                            {"type": "Point", "coordinates": [20, 50]},
                            [20, 50, 20, 50],
                        ),
                        ZipMetadata(42, "0" * 32, "0" * 64, "2026-02-27T00:00:00Z"),
                    )
                    catalog_path = (
                        "/eodata/CLMS/land_cover_use_in_priority_areas/protected_areas/"
                        "clms_pa_land-cover-land-use_europe_V05ha_3yearly_v1/"
                        f"2021/01/01/{expected}"
                    )
                    asset = stac["assets"]["data"]
                    self.assertNotIn("description", stac["properties"])
                    self.assertEqual(
                        stac["links"][1]["wms:layers"], ["PA_LCU_2021_VECTOR"]
                    )
                    self.assertEqual(odata["S3Path"], catalog_path)
                    self.assertEqual(odata["Link"], asset["href"])
                    self.assertEqual(
                        asset["href"], f"s3:/{catalog_path}/{expected}.fgb"
                    )
                    self.assertTrue(
                        asset["alternate"]["https"]["href"].endswith(
                            f"/Nodes({expected})/Nodes({expected}.fgb)/$value"
                        )
                    )
            self.assertEqual(stat.S_IMODE(source_data.stat().st_mode), source_data_mode)
            self.assertEqual(stat.S_IMODE(companion.stat().st_mode), companion_mode)

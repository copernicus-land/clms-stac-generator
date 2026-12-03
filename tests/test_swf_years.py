"""Verify shared SWF templates and mixed-year package contents and JSON metadata."""

import io
import json
import os
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from clms_stac_generator.package_generator import main
from clms_stac_generator.product_preparation import external_legend_files
from clms_stac_generator.templates import detect_product
from clms_stac_generator.templates.hrlslf_swf_vec.template import DATASET, TEMPLATES_BY_YEAR

CASES = (
    ("swf_2015_vec_AL065_3035_v012", "CLMS_HRLSLF_SWF_S2015_VEC_AL065_03035_V01_R02", 2015, "swf_2015_vec_AL_3035_065_full.shp", 2014, 2016),
    ("SWF_2018_VEC_E10N27_03035_V1_0", "CLMS_HRLSLF_SWF_S2018_VEC_E10N27_03035_V01_R00", 2018, "E10N27_SWF_2018_VEC_eu_03035.gdb", 2017, 2019),
    ("SWF_S2021_VEC_E12N22_03035_V01_R01", "CLMS_HRLSLF_SWF_S2021_VEC_E12N22_03035_V01_R01", 2021, "SWF_S2021_VEC_E12N22_03035_V01_R01.gpkg", 2020, 2022),
)


class SwfYearsTest(unittest.TestCase):
    def test_shared_template_preserves_year_specific_coverage_and_styles(self):
        self.assertEqual(set(TEMPLATES_BY_YEAR), {2015, 2018, 2021})
        for year, template in TEMPLATES_BY_YEAR.items():
            self.assertEqual(template.dataset, DATASET)
            self.assertEqual(template.collection, DATASET)
            self.assertTrue(template.eodata_prefix.endswith(f"/{year}/01/01"))
            resources = list(template.legends.iterdir())
            self.assertEqual({Path(path.name).suffix for path in resources}, {".qml", ".sld", ".lyrx"})
            resource = next(path for path in resources if path.name.endswith(".sld"))
            style = ET.fromstring(resource.read_bytes())
            self.assertEqual(len(style.findall(".//{*}Rule")), 3 if year == 2015 else 1)
        self.assertEqual((TEMPLATES_BY_YEAR[2015].start_year, TEMPLATES_BY_YEAR[2015].end_year), (2014, 2016))
        self.assertEqual((TEMPLATES_BY_YEAR[2018].start_year, TEMPLATES_BY_YEAR[2018].end_year), (2017, 2019))

    def test_legacy_and_canonical_aliases_share_name_uuid_and_dates(self):
        for legacy, canonical, year, _, _, _ in CASES:
            with self.subTest(year=year):
                product = detect_product(legacy)
                assert product is not None
                self.assertEqual(product.name, canonical)
                self.assertEqual(product.template.year, year)
                for alias in (legacy.lower(), legacy + ".gdb", canonical, canonical.lower(), canonical + "_20261203"):
                    other = detect_product(alias)
                    assert other is not None
                    self.assertEqual((other.name, other.uuid), (canonical, product.uuid))
                dated = detect_product(legacy + "_20261203", with_dates=True)
                assert dated is not None
                self.assertEqual(dated.name, canonical + "_20261203")
                self.assertEqual(dated.uuid, product.uuid)
        product = detect_product("SWF_S2021_VEC_E12N22_DE_NL_3035_V1-R1")
        assert product is not None
        self.assertEqual(product.name, CASES[2][1])
        self.assertIsNone(detect_product("swf_2012_vec_AL065_3035_v012"))

    def test_one_mixed_batch_renames_files_xml_json_and_paths_for_all_years(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output, legends = root / "input", root / "out", root / "legends"
            source.mkdir()
            for legacy, canonical, year, reference, _, _ in CASES:
                folder = source / legacy
                folder.mkdir()
                (folder / f"{legacy}.fgb").write_bytes(f"FGB fixture {year}".encode())
                (folder / f"{legacy}.xml").write_text(
                    f'<metadata><file>{reference}</file><product>{legacy}</product>'
                    '<metadataUUID>keep-this-uuid</metadataUUID></metadata>', encoding="utf-8",
                )
                styles = legends / str(year)
                styles.mkdir(parents=True)
                (styles / f"swf-{year}.sld").write_text(f"<style>{year}</style>")
            stdout = io.StringIO()
            with (
                patch("clms_stac_generator.package_generator.footprint", return_value=("EPSG:3035", {"type": "Point", "coordinates": [4, 50]}, [4, 50, 4, 50])),
                patch.dict(os.environ, {"ZIPPER_BIN": "builtin"}),
                patch("sys.stdout", stdout),
            ):
                status = main([str(source), "--product-type", DATASET, "--output-dir", str(output), "--legend-folder", str(legends)])
            self.assertEqual(status, 0)
            self.assertEqual(len(stdout.getvalue().splitlines()), 4)
            self.assertEqual(stdout.getvalue().count("STATUS:OK"), 3)
            for legacy, canonical, year, _, start, end in CASES:
                with self.subTest(year=year), tarfile.open(output / f"{canonical}.tar") as archive:
                    names = {m.name for m in archive.getmembers() if m.isfile()}
                    self.assertEqual(names, {
                        f"{canonical}/{canonical}.fgb", f"{canonical}/{canonical}.xml",
                        f"{canonical}_stac.json", f"{canonical}_odata.json",
                        f"{canonical}/legends/swf-{year}.sld",
                    })
                    xml = ET.fromstring(archive.extractfile(f"{canonical}/{canonical}.xml").read())
                    self.assertEqual(xml.findtext("file"), canonical + ".fgb")
                    self.assertEqual(xml.findtext("product"), canonical)
                    self.assertEqual(xml.findtext("metadataUUID"), "keep-this-uuid")
                    stac = json.load(archive.extractfile(f"{canonical}_stac.json"))
                    odata = json.load(archive.extractfile(f"{canonical}_odata.json"))
                    self.assertEqual(stac["id"], canonical)
                    self.assertEqual(stac["properties"]["description"], TEMPLATES_BY_YEAR[year].description)
                    self.assertIn(str(year), stac["properties"]["description"])
                    self.assertEqual(odata["Name"], canonical)
                    self.assertEqual(odata["filename"], canonical)
                    self.assertEqual(stac["properties"]["datetime"], f"{year}-01-01T00:00:00.000000Z")
                    self.assertEqual(odata["ContentDate"], {"Start": f"{start}-01-01T00:00:00.000000Z", "End": f"{end}-12-31T23:59:59.999999Z"})
                    self.assertTrue(odata["S3Path"].endswith(f"/{year}/01/01/{canonical}"))
                    self.assertTrue(stac["assets"]["data"]["href"].endswith(f"/{canonical}/{canonical}.fgb"))
                    self.assertTrue(stac["assets"]["metadata"]["href"].endswith(f"/{canonical}/{canonical}.xml"))
                    attrs = {a["Name"]: a["Value"] for a in odata["Attributes"]}
                    expected_version = "v" + canonical.rsplit("_V", 1)[1].lower()
                    self.assertEqual(attrs["productVersion"], expected_version)
                self.assertTrue((source / legacy / f"{legacy}.fgb").exists())
                self.assertIn(legacy, (source / legacy / f"{legacy}.xml").read_text())

    def test_year_legend_root_requires_styles_for_selected_year(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "2015").mkdir()
            (root / "2015" / "style.sld").write_text("<style/>")
            self.assertEqual(len(external_legend_files(root)), 1)
            with self.assertRaisesRegex(ValueError, "year 2018"):
                external_legend_files(root, 2018)

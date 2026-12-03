"""Verify custom legend selection, validation, and inclusion in product packages."""

import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clms_stac_generator.package_generator import convert, main
from clms_stac_generator.settings import Settings
from clms_stac_generator.product_preparation import external_legend_files, identify_product, source_files
from clms_stac_generator.templates.hrlslf_swf_vec.template import DATASET

NAME = "swf_2015_vec_BE053_3035_v012"
CANONICAL = "CLMS_HRLSLF_SWF_S2015_VEC_BE053_03035_V01_R02"


class CustomLegendsTest(unittest.IsolatedAsyncioTestCase):
    async def test_one_tar_contains_data_xml_three_custom_styles_and_both_jsons(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, legends, output = root / "input", root / "my-legends", root / "out"
            for folder in (source, legends, output):
                folder.mkdir()
            (source / f"{NAME}.fgb").write_bytes(b"FGB fixture; footprint calculation mocked")
            (source / f"{NAME}.gdb.xml").write_text("<metadata/>")
            styles = {"my-style.qml": b"<qgis/>", "my-style.sld": b"<StyledLayerDescriptor/>", "my-style.lyrx": b'{"type":"CIMLayerDocument"}'}
            for name, content in styles.items():
                (legends / name).write_bytes(content)
            (legends / "notes.txt").write_text("Not a legend asset")
            inputs = source_files(source, output)
            product = identify_product(inputs, DATASET, False)
            settings = Settings(output_dir=output, legend_folder=legends, zipper_bin="builtin")
            with patch("clms_stac_generator.package_generator.footprint", return_value=(
                "EPSG:3035", {"type": "Point", "coordinates": [4, 50]}, [4, 50, 4, 50],
            )):
                result = await convert(source, product, settings, inputs)
            with tarfile.open(result["path"]) as archive:
                members = {member.name for member in archive.getmembers() if member.isfile()}
                expected = {
                    f"{CANONICAL}/{CANONICAL}.fgb", f"{CANONICAL}/{CANONICAL}.xml",
                    f"{CANONICAL}_stac.json", f"{CANONICAL}_odata.json",
                    *(f"{CANONICAL}/legends/{name}" for name in styles),
                }
                self.assertEqual(members, expected)
                stac = json.load(archive.extractfile(f"{CANONICAL}_stac.json"))
                odata = json.load(archive.extractfile(f"{CANONICAL}_odata.json"))
                assets = {asset["title"]: asset for asset in stac["assets"].values() if asset["roles"] == ["style"]}
                self.assertEqual(set(assets), set(styles))
                for name, content in styles.items():
                    with archive.extractfile(f"{CANONICAL}/legends/{name}") as handle:
                        self.assertEqual(handle.read(), content)
                    self.assertEqual(assets[name]["file:size"], len(content))
                    self.assertEqual(assets[name]["file:checksum"], "1220" + hashlib.sha256(content).hexdigest())
                self.assertEqual(odata["ContentLength"], stac["assets"]["Product"]["file:size"])
                self.assertEqual({c["Algorithm"] for c in odata["Checksum"]}, {"MD5", "BLAKE3"})
            self.assertEqual((legends / "my-style.qml").read_bytes(), styles["my-style.qml"])

    def test_invalid_legend_folder_is_rejected_before_conversion(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input"
            source.mkdir()
            (source / f"{NAME}.fgb").write_bytes(b"fixture")
            for folder in (root / "missing", root / "empty"):
                if folder.name == "empty":
                    folder.mkdir()
                    (folder / "notes.txt").write_text("No styles")
                with self.subTest(folder=folder), patch("sys.stderr", io.StringIO()), patch("clms_stac_generator.package_generator.convert_batch") as batch:
                    with self.assertRaises(SystemExit) as error:
                        main([str(source), "--product-type", DATASET, "--legend-folder", str(folder), "--output-dir", str(root / "out")])
                    self.assertEqual(error.exception.code, 2)
                    batch.assert_not_called()
                    self.assertFalse((root / "out").exists())

    def test_supported_style_extensions_are_case_insensitive(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "style.QML").write_text("<qgis/>")
            (folder / "style.SLD").write_text("<StyledLayerDescriptor/>")
            self.assertEqual({p.name for p in external_legend_files(folder)}, {"style.QML", "style.SLD"})

import json
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

from clms_stac_generator.cli import convert
from clms_stac_generator.config import Settings
from clms_stac_generator.metadata import ZipMetadata
from clms_stac_generator.product_tree import identify_product, source_files
from clms_stac_generator.templates import PRODUCT_TYPES, detect_product
from clms_stac_generator.templates.hrlslf_swf.template import DATASET, TEMPLATE
from clms_stac_generator.templates.hrlslf_swf_2015.template import TEMPLATE as SWF_2015

NAME = "swf_2015_vec_BE053_3035_v012"


class Swf2015Test(unittest.IsolatedAsyncioTestCase):
    def test_delivery_names_dates_and_version_are_preserved(self):
        product = detect_product(NAME)
        assert product is not None
        self.assertIs(product.template, SWF_2015)
        self.assertEqual(product.product_version, "v012")
        self.assertEqual(product.country, "BE")
        self.assertEqual(product.cell_id, "BE053_3035")
        for alias in (NAME.upper(), NAME + ".gdb", NAME + "_20180914"):
            with self.subTest(alias=alias):
                candidate = detect_product(alias)
                assert candidate is not None
                self.assertEqual(candidate.name, NAME)
                self.assertEqual(candidate.uuid, product.uuid)
        dated = detect_product(NAME + "_20180914", with_dates=True)
        assert dated is not None
        self.assertEqual(dated.name, NAME + "_20180914")
        self.assertEqual(dated.uuid, product.uuid)
        with self.assertRaises(ValueError):
            detect_product(NAME + "_20180230")

    def test_other_years_and_rasters_are_not_mislabeled(self):
        for name in (
            NAME.replace("2015", "2018"),
            NAME.replace("vec", "005m"),
            NAME.replace("BE053", "BE53"),
        ):
            self.assertIsNone(detect_product(name))
        name = "SWF_S2021_VEC_YT_32738_V01_R01"
        product = detect_product(name)
        assert product is not None
        self.assertIs(product.template, TEMPLATE)
        self.assertEqual(product.name, "CLMS_HRLSLF_" + name)
        self.assertEqual(product.product_version, "v01_r01")
        self.assertEqual(product.uuid, uuid5(NAMESPACE_URL, "clms2stac:CLMS_HRLSLF_" + name))

    async def test_tar_has_2015_metadata_and_rewritten_legacy_xml(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output = root / "delivery", root / "out"
            source.mkdir()
            output.mkdir()
            data = source / f"{NAME}.fgb"
            data.write_bytes(b"FGB fixture; GDAL is mocked in this packaging test")
            xml = source / f"{NAME}.gdb.xml"
            xml.write_text(
                '<gmd:MD_Metadata xmlns:gmd="http://www.isotc211.org/2005/gmd" '
                'xmlns:gco="http://www.isotc211.org/2005/gco">'
                '<file>swf_2015_vec_BE_3035_053_full.shp</file>'
                '<file>' + NAME + '.gdb</file>'
                '<gmd:MD_Format><gmd:name><gco:CharacterString>SHP</gco:CharacterString>'
                '</gmd:name><gmd:version><gco:CharacterString>unknown</gco:CharacterString>'
                '</gmd:version></gmd:MD_Format></gmd:MD_Metadata>',
                encoding="utf-8",
            )
            inputs = source_files(source, output)
            product = identify_product(inputs, DATASET, False)
            self.assertEqual(product.name, NAME)
            # Metadata filenames can identify a delivery with a generic vector filename.
            self.assertEqual(identify_product([xml], DATASET, False).uuid, product.uuid)
            self.assertIn(SWF_2015, PRODUCT_TYPES[DATASET])
            geo = (
                "EPSG:3035",
                {"type": "Polygon", "coordinates": [[[3, 50], [4, 50], [4, 51], [3, 50]]]},
                [3, 50, 4, 51],
            )
            with (
                patch("clms_stac_generator.cli.footprint", return_value=geo),
                patch.object(
                    ZipMetadata, "from_product",
                    return_value=ZipMetadata(42, "0" * 32, "0" * 64, "2026-12-02T00:00:00Z"),
                ),
            ):
                result = await convert(source, product, Settings(output_dir=output), inputs)
            with tarfile.open(result["path"]) as tar:
                def read(name):
                    handle = tar.extractfile(name)
                    assert handle is not None
                    return handle.read()

                stac = json.loads(read(f"{NAME}_stac.json"))
                odata = json.loads(read(f"{NAME}_odata.json"))
                self.assertEqual(stac["properties"]["datetime"], "2015-01-01T00:00:00.000000Z")
                self.assertEqual(odata["ContentDate"], {
                    "Start": "2014-01-01T00:00:00.000000Z",
                    "End": "2016-12-31T23:59:59.999999Z",
                })
                self.assertEqual(stac["properties"]["end_datetime"], odata["ContentDate"]["End"])
                self.assertEqual(odata["DatasetIdentifier"], DATASET)
                self.assertIn(f"/2015/01/01/{NAME}", odata["S3Path"])
                attributes = {a["Name"]: a["Value"] for a in odata["Attributes"]}
                self.assertEqual(attributes["productVersion"], "v012")
                self.assertEqual(attributes["SDIResourceIdentifier"], SWF_2015.sdi_id)
                self.assertEqual(stac["properties"]["region:country"], "BE")
                root_xml = ET.fromstring(read(f"{NAME}/{NAME}.xml"))
                self.assertEqual([node.text for node in root_xml.findall("file")], [f"{NAME}.fgb"] * 2)
                self.assertIn(b"FlatGeobuf", read(f"{NAME}/{NAME}.xml"))
                style = ET.fromstring(read(f"{NAME}/legends/clms_slf_small-woody-features_2015.sld"))
                codes = {node.text for node in style.findall(".//{http://www.opengis.net/ogc}Literal")}
                self.assertEqual(codes, {"1", "2", "3"})
            self.assertIn(".shp", xml.read_text(encoding="utf-8"))

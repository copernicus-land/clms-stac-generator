"""Verify SWF 2015 naming, bundled styles, and packaged metadata."""

import json
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

from clms_stac_generator.package_generator import convert
from clms_stac_generator.settings import Settings
from clms_stac_generator.json_builder import ZipMetadata
from clms_stac_generator.product_preparation import identify_product, source_files
from clms_stac_generator.templates import PRODUCT_TYPES, detect_product
from clms_stac_generator.templates.hrlslf_swf_vec.template import DATASET, TEMPLATES_BY_YEAR

TEMPLATE = TEMPLATES_BY_YEAR[2021]
SWF_2015 = TEMPLATES_BY_YEAR[2015]

INPUT_NAME = "swf_2015_vec_BE053_3035_v012"
NAME = "CLMS_HRLSLF_SWF_S2015_VEC_BE053_03035_V01_R02"


class Swf2015Test(unittest.IsolatedAsyncioTestCase):
    def test_delivery_names_dates_and_version_are_canonicalized(self):
        product = detect_product(INPUT_NAME)
        assert product is not None
        self.assertIs(product.template, SWF_2015)
        self.assertEqual(product.product_version, "v01_r02")
        self.assertEqual(product.country, "BE")
        self.assertEqual(product.cell_id, "BE053_03035")
        for alias in (INPUT_NAME.upper(), INPUT_NAME + ".gdb", INPUT_NAME + "_20180914", NAME):
            with self.subTest(alias=alias):
                candidate = detect_product(alias)
                assert candidate is not None
                self.assertEqual(candidate.name, NAME)
                self.assertEqual(candidate.uuid, product.uuid)
        dated = detect_product(INPUT_NAME + "_20180914", with_dates=True)
        assert dated is not None
        self.assertEqual(dated.name, NAME + "_20180914")
        self.assertEqual(dated.uuid, product.uuid)
        with self.assertRaises(ValueError):
            detect_product(NAME + "_20180230")

    def test_other_years_and_rasters_are_not_mislabeled(self):
        for name in (
            INPUT_NAME.replace("2015", "2012"),
            INPUT_NAME.replace("vec", "005m"),
            INPUT_NAME.replace("BE053", "BE53"),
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
            data = source / f"{INPUT_NAME}.fgb"
            data.write_bytes(b"FGB fixture; GDAL is mocked in this packaging test")
            xml = source / f"{INPUT_NAME}.gdb.xml"
            xml.write_text(
                '<gmd:MD_Metadata xmlns:gmd="http://www.isotc211.org/2005/gmd" '
                'xmlns:gco="http://www.isotc211.org/2005/gco">'
                '<file>swf_2015_vec_BE_3035_053_full.shp</file>'
                '<file>' + INPUT_NAME + '.gdb</file>'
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
                patch("clms_stac_generator.package_generator.footprint", return_value=geo),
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
                self.assertEqual(attributes["productVersion"], "v01_r02")
                self.assertEqual(attributes["SDIResourceIdentifier"], SWF_2015.sdi_id)
                self.assertEqual(stac["properties"]["region:country"], "BE")
                root_xml = ET.fromstring(read(f"{NAME}/{NAME}.xml"))
                self.assertEqual([node.text for node in root_xml.findall("file")], [f"{NAME}.fgb"] * 2)
                self.assertIn(b"FlatGeobuf", read(f"{NAME}/{NAME}.xml"))
                resource = next(path for path in SWF_2015.legends.iterdir() if path.name.endswith(".sld"))
                style = ET.fromstring(read(f"{NAME}/legends/{resource.name}"))
                classes = {node.text for node in style.findall(".//{http://www.opengis.net/ogc}Literal")}
                self.assertEqual(classes, {
                    "Linear structures of trees, hedges, bushes and scrub",
                    "Patchy structures of trees, hedges, bushes and scrub",
                    "Additional woody features",
                })
            self.assertIn(".shp", xml.read_text(encoding="utf-8"))

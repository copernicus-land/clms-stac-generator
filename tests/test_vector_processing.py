"""Verify CRS resolution, XML fallbacks, and compatibility checks for vector geometry."""

import copy
import json
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from pyproj import CRS, Transformer

from clms_stac_generator.vector_processing import footprint, resolve_crs, run_gdal


def legacy_crs() -> dict:
    definition = CRS.from_epsg(3035).to_json_dict()
    definition.pop("id", None)
    definition["name"] = "ETRS_1989_LAEA"
    base = definition["base_crs"]
    ensemble = base.pop("datum_ensemble")
    base["name"] = "GCS_ETRS_1989"
    base.pop("id", None)
    base["datum"] = {
        "type": "GeodeticReferenceFrame",
        "name": "European Terrestrial Reference System 1989",
        "ellipsoid": ensemble["ellipsoid"],
        "id": {"authority": "EPSG", "code": 6258},
    }
    definition["conversion"]["name"] = "unnamed"
    for parameter in definition["conversion"]["parameters"]:
        parameter["unit"] = (
            {"type": "AngularUnit", "name": "Degree", "conversion_factor": 0.0174532925199433}
            if parameter["unit"] == "degree"
            else {"type": "LinearUnit", "name": "Meter", "conversion_factor": 1}
        )
    definition["coordinate_system"]["axis"] = [
        {"name": "Easting", "abbreviation": "E", "direction": "east", "unit": "metre"},
        {"name": "Northing", "abbreviation": "N", "direction": "north", "unit": "metre"},
    ]
    return definition


def write_xml(path: Path, code: str = "3035") -> None:
    path.write_text(
        '<gmd:MD_Metadata xmlns:gmd="http://www.isotc211.org/2005/gmd" '
        'xmlns:gco="http://www.isotc211.org/2005/gco">'
        '<gmd:referenceSystemInfo><gmd:MD_ReferenceSystem>'
        '<gmd:referenceSystemIdentifier><gmd:RS_Identifier><gmd:code>'
        '<gco:CharacterString>http://www.opengis.net/def/crs/EPSG/0/' + code +
        '</gco:CharacterString></gmd:code></gmd:RS_Identifier>'
        '</gmd:referenceSystemIdentifier></gmd:MD_ReferenceSystem>'
        '</gmd:referenceSystemInfo></gmd:MD_Metadata>', encoding="utf-8",
    )


class VectorCrsTest(unittest.IsolatedAsyncioTestCase):
    def test_existing_top_level_authority_is_preserved(self):
        self.assertEqual(resolve_crs({"projjson": CRS.from_epsg(32631).to_json_dict()}, Path("data.fgb")), "EPSG:32631")

    def test_legacy_definition_recovers_xml_authority_with_equivalence_check(self):
        with tempfile.TemporaryDirectory() as temp:
            xml = Path(temp) / "metadata.xml"
            write_xml(xml)
            definition = legacy_crs()
            self.assertIsNone(CRS.from_json_dict(definition).to_authority(min_confidence=100))
            self.assertEqual(resolve_crs({"projjson": definition}, Path("data.fgb"), xml), "EPSG:3035")
            root = ET.parse(xml)
            for node in root.findall(".//{http://www.isotc211.org/2005/gmd}code/*"):
                node.tag = "{http://www.isotc211.org/2005/gmx}Anchor"
                node.text = "EPSG:3035"
            root.write(xml, encoding="utf-8", xml_declaration=True)
            self.assertEqual(resolve_crs({"projjson": definition}, Path("data.fgb"), xml), "EPSG:3035")
            # A different false easting must not be relabelled as EPSG:3035.
            wrong = copy.deepcopy(definition)
            wrong["conversion"]["parameters"][2]["value"] += 1
            with self.assertRaisesRegex(ValueError, "No authority CRS code"):
                resolve_crs({"projjson": wrong}, Path("data.fgb"), xml)
            write_xml(xml, "4326")
            with self.assertRaisesRegex(ValueError, "No authority CRS code"):
                resolve_crs({"projjson": definition}, Path("data.fgb"), xml)

    def test_missing_crs_is_not_guessed_from_filename_or_unrelated_xml_text(self):
        path = Path("swf_2015_vec_BE053_3035_v012.fgb")
        with self.assertRaisesRegex(ValueError, "Missing CRS definition"):
            resolve_crs({}, path)
        with tempfile.TemporaryDirectory() as temp:
            xml = Path(temp) / "metadata.xml"
            xml.write_text("<metadata><notes>EPSG:3035</notes></metadata>")
            with self.assertRaisesRegex(ValueError, "No authority CRS code"):
                resolve_crs({"projjson": legacy_crs()}, path, xml)

    @unittest.skipUnless(shutil.which("ogr2ogr") and shutil.which("ogrinfo"), "GDAL commands not installed")
    async def test_gdal_transforms_legacy_fgb_without_modifying_input(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            wkt = root / "legacy.wkt"
            wkt.write_text(CRS.from_json_dict(legacy_crs()).to_wkt())
            coordinates = [[3800000, 2940000], [4070000, 2940000], [4070000, 3160000], [3800000, 2940000]]
            source = root / "source.geojson"
            source.write_text(json.dumps({
                "type": "FeatureCollection", "features": [{
                    "type": "Feature", "properties": {},
                    "geometry": {"type": "Polygon", "coordinates": [coordinates]},
                }],
            }))
            fgb = root / "sample.fgb"
            xml = root / "metadata.xml"
            write_xml(xml)
            await run_gdal("ogr2ogr", "-f", "FlatGeobuf", fgb, source, "-a_srs", wkt)
            original = fgb.read_bytes()
            code, geometry, bbox = await footprint(fgb, xml)
            self.assertEqual(code, "EPSG:3035")
            self.assertEqual(geometry["type"], "Polygon")
            transform = Transformer.from_crs(3035, 4326, always_xy=True)
            points = [transform.transform(*point) for point in coordinates]
            expected = [min(x for x, _ in points), min(y for _, y in points), max(x for x, _ in points), max(y for _, y in points)]
            for value, reference in zip(bbox, expected):
                self.assertAlmostEqual(value, reference, places=6)
            self.assertEqual(fgb.read_bytes(), original)

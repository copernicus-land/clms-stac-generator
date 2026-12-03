"""Inspect and convert vectors, resolve CRS, and calculate STAC footprints.

Run GDAL to inspect layers and convert them to FlatGeobuf. Resolve the CRS from
the vector definition or compatible XML metadata, then calculate geographic
geometry and a bounding box for the JSON builder.
"""

import json
import math
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

from pyproj import CRS, datadir
from pyproj.exceptions import CRSError

from .async_tasks import run_command


async def run_gdal(*args: str | Path) -> str:
    # Keep GDAL's transformation database consistent with the CRS resolver.
    # This also avoids old system PROJ databases shadowing the packaged one.
    directory = datadir.get_data_dir()
    return await run_command(
        *args, env={**os.environ, "PROJ_DATA": directory, "PROJ_LIB": directory}
    )


async def inspect_layers(path: Path) -> list[dict]:
    details = json.loads(
        await run_gdal("ogrinfo", "-ro", "-al", "-so", "-json", path)
    )
    layers = details.get("layers", [])
    if not layers or any(len(layer.get("geometryFields", [])) != 1 for layer in layers):
        raise ValueError(
            f"Expected vector layers with one geometry field in {path.name}"
        )
    return layers


def is_urban_mask(name: str) -> bool:
    return bool(
        re.search(r"(?:^|[_ -])(?:um|urban[_ -]*mask)(?:$|[_ -])", name, re.IGNORECASE)
    )


async def conversion_layers(path: Path) -> list[str]:
    layers = [layer["name"] for layer in await inspect_layers(path)]
    main, *_ = sorted(
        layers,
        key=lambda name: (is_urban_mask(name), name.casefold() != path.stem.casefold()),
    )
    return [main, *(name for name in layers if name != main)]


async def convert_layer(source: Path, target: Path, layer: str) -> None:
    await run_gdal(
        "ogr2ogr", "-f", "FlatGeobuf", "-nln", target.stem, target, source, layer
    )


def equivalent_crs(source: CRS, declared: CRS) -> bool:
    if source.equals(declared, ignore_axis_order=True):
        return True
    # Older ESRI definitions describe ETRS89 as a datum; current EPSG describes
    # it as an ensemble under the same datum code. Normalise that representation
    # only when the datum identifier, ellipsoid and prime meridian agree, then
    # compare the complete projected definition (parameters and units included).
    if not source.is_projected or not declared.is_projected:
        return False
    source_base, declared_base = source.geodetic_crs, declared.geodetic_crs
    if source_base is None or declared_base is None:
        return False
    source_definition, declared_definition = source.to_json_dict(), declared.to_json_dict()

    def datum_id(definition: dict) -> dict | None:
        base = definition.get("base_crs", {})
        return (base.get("datum") or base.get("datum_ensemble") or {}).get("id")

    source_datum = datum_id(source_definition)
    declared_datum = datum_id(declared_definition)
    if source_datum and declared_datum:
        if source_datum != declared_datum:
            return False
    else:
        def datum_name(crs: CRS) -> str:
            name = re.sub(r"\s+ensemble$", "", crs.datum.name, flags=re.IGNORECASE)
            return re.sub(r"[^a-z0-9]", "", name.casefold())

        if datum_name(source_base) != datum_name(declared_base):
            return False
    if (
        source.ellipsoid.semi_major_metre != declared.ellipsoid.semi_major_metre
        or source.ellipsoid.inverse_flattening != declared.ellipsoid.inverse_flattening
        or source.prime_meridian.longitude * source.prime_meridian.unit_conversion_factor
        != declared.prime_meridian.longitude * declared.prime_meridian.unit_conversion_factor
    ):
        return False
    source_operation, declared_operation = source.coordinate_operation, declared.coordinate_operation
    if source_operation is None or declared_operation is None:
        return False
    if (
        source_operation.method_auth_name != declared_operation.method_auth_name
        or source_operation.method_code != declared_operation.method_code
    ):
        return False
    source_params = {
        (p.auth_name, p.code): p.value * p.unit_conversion_factor
        for p in source_operation.params
    }
    declared_params = {
        (p.auth_name, p.code): p.value * p.unit_conversion_factor
        for p in declared_operation.params
    }
    if source_params.keys() != declared_params.keys() or not all(
        math.isclose(value, declared_params[key], rel_tol=1e-14, abs_tol=1e-14)
        for key, value in source_params.items()
    ):
        return False
    source_axes = sorted((a.direction, a.unit_conversion_factor) for a in source.axis_info)
    declared_axes = sorted((a.direction, a.unit_conversion_factor) for a in declared.axis_info)
    return source_axes == declared_axes


def resolve_crs(coordinate_system: dict, path: Path, xml: Path | None = None) -> str:
    authority = coordinate_system.get("projjson", {}).get("id") or {}
    if authority.get("authority") and authority.get("code"):
        return f"{authority['authority']}:{authority['code']}"
    definition = coordinate_system.get("wkt") or coordinate_system.get("projjson")
    if not definition:
        raise ValueError(f"Missing CRS definition in {path.name}")
    try:
        source = CRS.from_user_input(definition)
        match = source.to_authority(min_confidence=100)
        if match:
            return ":".join(match)
        if xml is not None:
            root = ET.parse(xml).getroot()
            # Only inspect the ISO reference-system section, not arbitrary URLs
            # elsewhere in the metadata or the EPSG number in a filename.
            codes = root.findall(
                ".//{http://www.isotc211.org/2005/gmd}referenceSystemInfo"
                "//{http://www.isotc211.org/2005/gmd}code/*"
            )
            matches = set()
            for node in codes:
                if not node.text or not node.text.strip():
                    continue
                declared = CRS.from_user_input(node.text.strip())
                match = declared.to_authority(min_confidence=100)
                if match and equivalent_crs(source, declared):
                    matches.add(":".join(match))
            if len(matches) == 1:
                return matches.pop()
    except CRSError as exc:
        raise ValueError(f"Invalid CRS definition for {path.name}: {exc}") from exc
    raise ValueError(
        f"No authority CRS code in {path.name}; no unambiguous equivalent CRS "
        "was found in the vector definition or XML reference-system metadata"
    )


async def footprint(path: Path, xml: Path | None = None) -> tuple[str, dict, list[float]]:
    (layer,) = await inspect_layers(path)
    (field,) = layer["geometryFields"]
    proj_code = resolve_crs(field.get("coordinateSystem") or {}, path, xml)
    # A lightweight VRT supplies the verified authority code to SQLite's
    # ST_Transform. Merely returning it in metadata leaves GDAL using an
    # unresolvable synthetic OGR SRID for legacy FGB definitions.
    with TemporaryDirectory(prefix="clms-crs-") as temp:
        vrt = Path(temp) / "source.vrt"
        document = ET.Element("OGRVRTDataSource")
        vrt_layer = ET.SubElement(document, "OGRVRTLayer", name=layer["name"])
        ET.SubElement(vrt_layer, "SrcDataSource", relativeToVRT="0").text = str(path.resolve())
        ET.SubElement(vrt_layer, "SrcLayer").text = layer["name"]
        ET.SubElement(vrt_layer, "LayerSRS").text = proj_code
        ET.ElementTree(document).write(vrt, encoding="utf-8", xml_declaration=True)
        return await footprint_geometry(vrt, layer["name"], proj_code, path.name)


async def footprint_geometry(
    path: Path, name: str, proj_code: str, product_name: str,
) -> tuple[str, dict, list[float]]:
    layer_name = '"' + name.replace('"', '""') + '"'
    # Collect each feature's hull before computing the product hull.
    geojson = json.loads(
        await run_gdal(
            "ogr2ogr",
            "-f",
            "GeoJSON",
            "/vsistdout/",
            path,
            "-dialect",
            "SQLite",
            "-sql",
            "SELECT ST_ConvexHull(ST_Collect(ST_ConvexHull(ST_Transform(geometry, 4326))))"
            f" AS geometry FROM {layer_name}",
            "-dim",
            "XY",
            "-lco",
            "RFC7946=YES",
            "-lco",
            "WRITE_BBOX=YES",
        )
    )
    (feature,) = geojson["features"]
    if not feature.get("geometry") or len(feature.get("bbox", [])) != 4:
        raise ValueError(f"No usable WGS84 footprint in {product_name}")
    return proj_code, feature["geometry"], feature["bbox"]

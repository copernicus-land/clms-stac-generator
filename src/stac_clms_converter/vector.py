import json
import re
from pathlib import Path

from .async_io import run_command


async def inspect_layers(path: Path) -> list[dict]:
    details = json.loads(
        await run_command("ogrinfo", "-ro", "-al", "-so", "-json", path)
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
    await run_command(
        "ogr2ogr", "-f", "FlatGeobuf", "-nln", target.stem, target, source, layer
    )


async def footprint(path: Path) -> tuple[str, dict, list[float]]:
    (layer,) = await inspect_layers(path)
    (field,) = layer["geometryFields"]
    crs = (field.get("coordinateSystem") or {}).get("projjson", {}).get("id")
    if not crs or not crs.get("authority") or not crs.get("code"):
        raise ValueError(f"No authority CRS code in {path.name}")
    proj_code = f"{crs['authority']}:{crs['code']}"
    layer_name = '"' + layer["name"].replace('"', '""') + '"'
    # Collect each feature's hull before computing the product hull.
    geojson = json.loads(
        await run_command(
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
        raise ValueError(f"No usable WGS84 footprint in {path.name}")
    return proj_code, feature["geometry"], feature["bbox"]

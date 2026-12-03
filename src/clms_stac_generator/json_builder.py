"""Build STAC Item and OData product JSON from prepared product files.

Combine template values, geometry, assets, download links, and checksums into
Python dictionaries that the package generator writes as JSON. ZipMetadata
provides the downloadable ZIP size and checksums without saving a ZIP file.
"""

import hashlib
import mimetypes
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote
from uuid import UUID, uuid5

from .async_tasks import run_command, run_file_work
from .settings import BRAND_ID
from .templates import Product
from .vector_processing import is_urban_mask
from .wms_links import build_wms_link
from .zipper_sums import zip_sums

CDSE_PRODUCTS = "https://download.dataspace.copernicus.eu/odata/v1/Products"
CDSE_COLLECTIONS = "https://stac.dataspace.copernicus.eu/v1/collections"
DIAS = "https://dias.eodata.cloudferro.com"
CLMS_UUID = "ab6dc2ab-0baf-4378-8983-8d61c9ec80c7"
LOCATION_NAMESPACE = UUID("967d1a90-53f5-4c29-8a2b-130857fedc5d")
EVICTION_DATE = "9999-12-31T23:59:59.999999Z"
MEDIA_TYPES = {
    ".fgb": "application/flatgeobuf",
    ".xml": "application/xml",
    ".sld": "application/vnd.ogc.sld+xml",
    ".qml": "application/x-qgis-style",
    ".lyrx": "application/json",
}
STORAGE_SCHEMES = {
    "cdse-s3": {
        "type": "custom-s3",
        "class": "hot",
        "title": "Copernicus Data Space Ecosystem S3",
        "platform": "https://eodata.dataspace.copernicus.eu",
        "requester_pays": False,
    },
    "creodias-s3": {
        "type": "custom-s3",
        "class": "hot",
        "title": "CREODIAS S3",
        "platform": "https://eodata.cloudferro.com",
        "requester_pays": True,
    },
}


def utc_timestamp(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class ZipMetadata:
    size: int
    md5: str
    blake3: str
    origin_date: str

    @property
    def checksums(self) -> list[dict]:
        return [
            {"Algorithm": algorithm, "Value": value, "ChecksumDate": self.origin_date}
            for algorithm, value in (("MD5", self.md5), ("BLAKE3", self.blake3))
        ]

    @classmethod
    async def from_product(cls, zipper_bin: str, tree: Path) -> ZipMetadata:
        origin_date = utc_timestamp(datetime.now(UTC).replace(microsecond=0))
        if zipper_bin == "builtin":
            size, md5, blake3 = await run_file_work(zip_sums, tree, origin_date)
            return cls(size, md5, blake3, origin_date)
        result = (await run_command(zipper_bin, tree, origin_date)).strip()
        match = re.fullmatch(
            r"([0-9]+)\s+([0-9a-fA-F]{32})\s+([0-9a-fA-F]{64})", result
        )
        if not match or int(match[1]) <= 0:
            raise ValueError(f"Invalid zipper_sums output: {result[:200]!r}")
        return cls(int(match[1]), match[2].lower(), match[3].lower(), origin_date)


def dataset_attributes(product: Product) -> dict[str, str | int]:
    template = product.template
    attributes: dict[str, str | int] = {
        "areaOfInterest": "europe",
        "datasetShortName": template.short_name,
        "datasetAlias": template.dataset.split("_europe_", 1)[0],
        "fileFormat": "flatgeobuf",
        "datasetVersion": 1,
        "minimalMappingUnit": template.mmu,
        "minimalMappingUnitLabel": template.mmu_label,
        "minimalMappingWidth": template.mapping_width,
        "minimalMappingWidthLabel": f"{template.mapping_width}m",
        "temporalRepeatRate": "3yearly",
        "productVersion": product.product_version,
        "SDIResourceIdentifier": template.sdi_id,
        "cellID": product.cell_id,
        "missionShortName": "unspecified",
        "platformShortName": "unspecified",
        "platformAcronym": "unspecified",
        "instrumentShortName": "unspecified",
        "processingCenter": "unspecified",
    }
    if product.fua and product.city:
        attributes.update(fuaCode=product.fua, fuaName=product.city)
    if product.country:
        attributes["countryCode"] = product.country
    return attributes


def asset_key(
    path: Path, main: Path, xml: Path, product: Product
) -> tuple[str, list[str]]:
    suffix = path.suffix.lower()
    mask = product.template.requires_mask and is_urban_mask(path.stem)
    if path == main:
        return "data", ["data"]
    if path == xml:
        return "metadata", ["metadata"]
    if suffix == ".fgb":
        return ("data-urban-mask" if mask else "data"), ["data", "auxiliary"]
    if suffix == ".xml":
        return ("metadata-urban-mask" if mask else "metadata"), ["metadata"]
    if suffix in {".sld", ".qml", ".lyrx"}:
        role = ""
        if product.template.requires_mask:
            role = "-um" if mask else "-stl"
        return f"style-{suffix[1:]}{role}", ["style"]
    return "auxiliary", ["auxiliary"]


def build_assets(
    tree: Path, main: Path, xml: Path, product: Product, s3_prefix: str, download: str
) -> dict:
    assets = {}
    all_files = (path for path in sorted(tree.rglob("*")) if path.is_file())
    for path in (main, xml, *(path for path in all_files if path not in {main, xml})):
        relative = path.relative_to(tree)
        local_path = f"{product.name}/{relative.as_posix()}"
        nodes = "".join(
            f"/Nodes({quote(part, safe='')})"
            for part in (product.name, *relative.parts)
        )
        s3 = f"{s3_prefix}/{quote(relative.as_posix(), safe='/')}"
        key, roles = asset_key(path, main, xml, product)
        if key in assets or key == "auxiliary":
            key = f"{key}:{relative.as_posix()}"
        with path.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        assets[key] = {
            "href": s3,
            "title": path.name,
            "type": MEDIA_TYPES.get(path.suffix.lower())
            or mimetypes.guess_type(path.name)[0]
            or "application/octet-stream",
            "roles": roles,
            "file:size": path.stat().st_size,
            "file:checksum": f"1220{digest}",
            "file:local_path": local_path,
            "auth:refs": ["s3"],
            "storage:refs": list(STORAGE_SCHEMES),
            "alternate:name": "S3",
            "alternate": {
                "https": {
                    "href": f"{download}{nodes}/$value",
                    "alternate:name": "HTTPS",
                    "auth:refs": ["oidc"],
                },
            },
        }
    return assets


def build_documents(
    product: Product,
    tree: Path,
    main: Path,
    xml: Path,
    source_mtime: float,
    geo: tuple[str, dict, list[float]],
    archive: ZipMetadata,
) -> tuple[dict, dict]:
    template = product.template
    year = template.year
    start = f"{template.start_year or year}-01-01T00:00:00.000000Z"
    end = f"{template.end_year or year}-12-31T23:59:59.999999Z"
    nominal = f"{year}-01-01T00:00:00.000000Z"
    crs, geometry, bbox = geo
    attributes = dataset_attributes(product)
    prefix = f"{template.eodata_prefix}/{product.name}"
    s3_path = f"/eodata/{prefix}"
    location = f"{DIAS}/{quote(prefix, safe='/')}"
    product_uuid = str(product.uuid)
    download = f"{CDSE_PRODUCTS}({product_uuid})"
    assets = build_assets(
        tree,
        main,
        xml,
        product,
        f"s3://{quote(s3_path.lstrip('/'), safe='/')}",
        download,
    )
    product_size = sum(asset["file:size"] for asset in assets.values())
    assets["Product"] = {
        "href": f"{download}/$value",
        "type": "application/zip",
        "title": "Zipped product",
        "roles": ["data", "metadata", "archive"],
        "file:size": archive.size,
        "file:checksum": f"d50110{archive.md5}",
        "file:local_path": f"{product.name}.zip",
        "auth:refs": ["oidc"],
    }
    private = {
        "product_uuid": product_uuid,
        "product_name": product.name,
        "product_size": product_size,
        "visible": True,
        "collection_id": CLMS_UUID,
        "odata_attributes": attributes,
        "brands": {
            str(BRAND_ID): {
                "status": "ONLINE",
                "locations": [
                    {
                        "id": str(
                            uuid5(
                                LOCATION_NAMESPACE,
                                f"{product_uuid}:{BRAND_ID}:{location}",
                            )
                        ),
                        "url": location,
                        "status": "ONLINE",
                        "format": "EXTRACTED",
                        "content_length": archive.size,
                        "checksums": archive.checksums,
                        "s3_visible": True,
                        "zipper_use_fixed_metadata": True,
                    }
                ],
            },
        },
    }
    properties = {
        "datetime": nominal,
        "start_datetime": start,
        "end_datetime": end,
        **({"description": template.description} if template.description is not None else {}),
        "proj:code": crs,
        "product:uuid": product_uuid,
        "storage:schemes": STORAGE_SCHEMES,
        "auth:schemes": {
            "oidc": {
                "type": "openIdConnect",
                "openIdConnectUrl": (
                    "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/"
                    ".well-known/openid-configuration"
                ),
            },
            "s3": {"type": "s3"},
        },
        "_private": private,
    }
    if product.country:
        properties["region:country"] = product.country
    if product.city:
        properties["region:name"] = product.city.title()
    extensions = [
        f"https://stac-extensions.github.io/{extension}/schema.json"
        for extension in (
            "alternate-assets/v1.2.0",
            "authentication/v1.1.0",
            "file/v2.1.0",
            "projection/v2.0.0",
            "storage/v2.0.0",
        )
    ]
    links = [
        {
            "rel": "collection",
            "href": f"{CDSE_COLLECTIONS}/{product.collection}",
            "type": "application/json",
        }
    ]
    wms = build_wms_link(product)
    if wms is not None:
        extensions.append(
            "https://stac-extensions.github.io/web-map-links/v1.2.0/schema.json"
        )
        links.append(wms)
    stac = {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": extensions,
        "id": product.name,
        "collection": product.collection,
        "geometry": geometry,
        "bbox": bbox,
        "properties": properties,
        "links": links,
        "assets": assets,
    }
    odata = {
        "@odata.context": "$metadata#Products(Attributes())",
        "Id": product_uuid,
        "Name": product.name,
        "EvictionDate": EVICTION_DATE,
        "OriginDate": archive.origin_date,
        "Online": True,
        "ContentType": assets["data"]["type"],
        "ContentLength": archive.size,
        "Checksum": archive.checksums,
        "Link": assets["data"]["href"],
        "S3Path": s3_path,
        "CollectionName": "CLMS",
        "ProductType": template.product_type,
        "Component": template.component,
        "DatasetIdentifier": template.dataset,
        "originproc": "clms.proc",
        "platformname": "CLMS",
        "beginposition": start,
        "sourceCleanup": True,
        "sourcelatestorigin": utc_timestamp(datetime.fromtimestamp(source_mtime, UTC)),
        "filename": product.name,
        "TargetFormat": "EXTRACTED",
        "DecompressionStep": False,
        "CompressionType": None,
        "ContentDate": {"Start": start, "End": end},
        "NominalDate": nominal,
        "GeoFootprint": geometry,
        "Attributes": [
            {
                "Name": key,
                "ValueType": "Integer" if isinstance(value, int) else "String",
                "Value": value,
            }
            for key, value in attributes.items()
        ],
    }
    return stac, odata

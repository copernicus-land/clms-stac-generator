import argparse
import asyncio
import hashlib
import json
import os
import sys
import tarfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import BinaryIO

from pydantic import ValidationError

from .async_io import run_file_work
from .config import Settings
from .metadata import ZipMetadata, build_documents, utc_timestamp
from .product_tree import VECTOR_SUFFIXES, identify_product, prepare_tree, source_files
from .templates import PRODUCT_TYPES, TEMPLATES, Product, normalize_name
from .vector import footprint


def archive_files(workdir: Path, stream: BinaryIO) -> tuple[os.stat_result, str]:
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for path in sorted(workdir.iterdir()):
            archive.add(path, arcname=path.name)
    stream.flush()
    stat = os.fstat(stream.fileno())
    stream.seek(0)
    return stat, hashlib.file_digest(stream, "md5").hexdigest()


async def write_tar(workdir: Path, destination: Path, product: Product) -> dict:
    with NamedTemporaryFile(
        dir=destination.parent, prefix=".clms-", suffix=".tmp"
    ) as pending:
        stat, md5 = await run_file_work(archive_files, workdir, pending.file)
        # Both paths are on the same filesystem. link() fails if a concurrent
        # process has already published this product.
        try:
            os.link(pending.name, destination)
        except FileExistsError:
            raise FileExistsError(f"Output already exists: {destination}") from None
    return {
        "path": str(destination),
        "product-uuid": str(product.uuid),
        "created": utc_timestamp(
            datetime.fromtimestamp(stat.st_mtime, UTC).replace(microsecond=0)
        ),
        "size_bytes": stat.st_size,
        "file-size": (stat.st_size + 1024**2 - 1) // 1024**2,
        "md5": md5,
    }


async def convert(
    source: Path, product: Product, settings: Settings, inputs: list[Path]
) -> dict:
    destination = settings.output_dir / f"{product.name}.tar"
    if os.path.lexists(destination):
        raise FileExistsError(f"Output already exists: {destination}")
    with TemporaryDirectory(prefix="stac-clms-") as temp:
        workdir = Path(temp)
        tree = workdir / product.name
        tree.mkdir()
        main, xml, source_mtime = await prepare_tree(
            source, tree, settings.output_dir, product, settings.with_dates, inputs
        )
        geo = await footprint(main, xml)
        archive = await ZipMetadata.from_product(settings.zipper_bin, tree)

        def write_metadata() -> str:
            stac, odata = build_documents(
                product, tree, main, xml, source_mtime, geo, archive
            )
            for kind, document in (("stac", stac), ("odata", odata)):
                path = workdir / f"{product.name}_{kind}.json"
                path.write_text(
                    json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2)
                    + "\n",
                    encoding="utf-8",
                )
            return odata["S3Path"]

        s3_path = await run_file_work(write_metadata)
        result = await write_tar(workdir, destination, product)
        result["s3_path"] = s3_path
        prefix, _, name = s3_path.rpartition("/")
        result["s3_path_without_dates"] = f"{prefix}/{normalize_name(name, False)}"
        return result


async def convert_batch(
    products: list[Path], settings: Settings, product_type: str
) -> int:
    slots = asyncio.Semaphore(settings.workers)
    destinations: dict[str, asyncio.Lock] = {}

    async def convert_one(source: Path, product: Product, inputs: list[Path]) -> bool:
        try:
            # Keep input order for deliveries that resolve to the same TAR path.
            async with destinations.setdefault(product.name, asyncio.Lock()), slots:
                result = await convert(source, product, settings, inputs)
        except (OSError, ValueError, SyntaxError, tarfile.TarError) as exc:
            print(f"{source.name}: {exc}", file=sys.stderr)
            return False
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return True

    failed = False
    tasks = []
    async with asyncio.TaskGroup() as batch:
        for source in products:
            try:
                inputs = await run_file_work(source_files, source, settings.output_dir)
                product = identify_product(inputs, product_type, settings.with_dates)
            except (OSError, ValueError) as exc:
                print(f"{source.name}: {exc}", file=sys.stderr)
                failed = True
            else:
                tasks.append(batch.create_task(convert_one(source, product, inputs)))
    return int(failed or not all(task.result() for task in tasks))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build CDSE TAR packages from CLMS vectors."
    )
    parser.add_argument(
        "input", type=Path, help="Product directory or a directory of products"
    )
    parser.add_argument(
        "--product-type",
        choices=PRODUCT_TYPES,
        required=True,
        help="CDSE DatasetIdentifier for all products in INPUT",
    )
    parser.add_argument(
        "--output-dir", type=Path, help="Override OUTPUT_DIR (default: out)"
    )
    parser.add_argument(
        "--workers", type=int, help="Maximum products in progress (default: 2)"
    )
    parser.add_argument(
        "--with-dates",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Keep processing-date suffixes (overrides WITH_DATES)",
    )
    args = parser.parse_args(argv)
    overrides = {
        key: value
        for key, value in vars(args).items()
        if key not in {"input", "product_type"} and value is not None
    }
    try:
        settings = Settings(**overrides)
        source = args.input.resolve()
        if not source.is_dir():
            parser.error(f"Input directory does not exist: {source}")
        settings.output_dir = settings.output_dir.resolve()
        entries = sorted(source.iterdir())
        subdirs = [
            path
            for path in entries
            if path.is_dir() and path.resolve() != settings.output_dir
        ]
        if (
            any(
                path.is_file() and path.suffix.lower() in VECTOR_SUFFIXES | {".xml"}
                for path in entries
            )
            or (source / "metadata").is_dir()
            or (source / source.name).is_dir()
            or any(template.pattern.fullmatch(source.name) for template in TEMPLATES)
            or (len(subdirs) == 1 and any(path.is_file() for path in entries))
        ):
            products = [source]
        else:
            products = subdirs
        if not products:
            parser.error(f"No product directories in {source}")
        settings.output_dir.mkdir(parents=True, exist_ok=True)
    except (OSError, ValidationError) as exc:
        parser.error(str(exc))

    try:
        return asyncio.run(convert_batch(products, settings, args.product_type))
    except KeyboardInterrupt:
        return 130

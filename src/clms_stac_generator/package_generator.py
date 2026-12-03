"""Run the command-line conversion workflow and create one TAR per product.

Parse arguments, schedule concurrent products, prepare their files, build JSON
documents, and archive the results. Report each success or failure through the
progress reporter; existing output packages are preserved.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
import tarfile
from collections.abc import Sequence
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import BinaryIO

from .async_tasks import run_file_work
from .settings import Settings
from .json_builder import ZipMetadata, build_documents, utc_timestamp
from .product_preparation import (
    VECTOR_SUFFIXES, external_legend_files, identify_product, prepare_tree, source_files,
)
from .progress_reporter import BatchReporter
from .templates import PRODUCT_TYPES, TEMPLATES, Product, normalize_name
from .vector_processing import footprint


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
    if settings.legend_folder is not None:
        external_legend_files(settings.legend_folder, product.template.year)
    with TemporaryDirectory(prefix="stac-clms-") as temp:
        workdir = Path(temp)
        tree = workdir / product.name
        tree.mkdir()
        main, xml, source_mtime = await prepare_tree(
            source, tree, settings.output_dir, product, settings.with_dates, inputs,
            settings.legend_folder,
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

    with BatchReporter(
        products, settings.output_dir, product_type, settings.report_csv, settings.json_output,
    ) as reporter:
        async def convert_one(index: int, source: Path, product: Product, inputs: list[Path]) -> bool:
            try:
                # Keep input order for deliveries that resolve to the same TAR path.
                async with destinations.setdefault(product.name, asyncio.Lock()), slots:
                    reporter.start(index)
                    result = await convert(source, product, settings, inputs)
            except asyncio.CancelledError:
                reporter.finish(index, "CANCELLED", error=asyncio.CancelledError("Batch interrupted"))
                raise
            except Exception as exc:
                reporter.finish(index, "FAILED", error=exc)
                return False
            reporter.finish(index, "SUCCESS", result=result)
            return True

        failed = False
        tasks = []
        ticker = asyncio.create_task(reporter.live_updates()) if reporter.is_tty else None
        try:
            async with asyncio.TaskGroup() as batch:
                for index, source in enumerate(products):
                    reporter.begin(index)
                    try:
                        inputs = await run_file_work(source_files, source, settings.output_dir)
                        inputs = [path for path in inputs if path.resolve() != reporter.path]
                        product = identify_product(inputs, product_type, settings.with_dates)
                        reporter.identify(index, product, len(inputs), 0)
                        reporter.jobs[index].input_size_bytes = input_size(inputs)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        reporter.finish(index, "FAILED", error=exc)
                        failed = True
                    else:
                        tasks.append(batch.create_task(convert_one(index, source, product, inputs)))
                reporter.discovery_complete = True
        except BaseException:
            reporter.cancel_unfinished()
            raise
        finally:
            if ticker is not None:
                ticker.cancel()
                with suppress(asyncio.CancelledError):
                    await ticker
            reporter.summary()
        return int(failed or not all(task.result() for task in tasks))


def input_size(inputs: list[Path]) -> int:
    return sum(path.stat().st_size for path in inputs)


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
        "--legend-folder", type=Path,
        help="Folder containing .qml, .sld and .lyrx files to use instead of bundled legends",
    )
    parser.add_argument(
        "--workers", type=int, help="Maximum products in progress (default: 2)"
    )
    parser.add_argument(
        "--report-csv", type=Path,
        help="Detailed CSV report path (default: timestamped report in the output directory)",
    )
    parser.add_argument(
        "--json", dest="json_output", action="store_true", default=None,
        help="Emit success records as NDJSON on stdout; send readable progress to stderr",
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
        if settings.legend_folder is not None:
            settings.legend_folder = settings.legend_folder.absolute()
            external_legend_files(settings.legend_folder)
        entries = sorted(source.iterdir())
        subdirs = [
            path
            for path in entries
            if path.is_dir() and path.resolve() != settings.output_dir
            and path.resolve() != settings.legend_folder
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
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    try:
        return asyncio.run(convert_batch(products, settings, args.product_type))
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

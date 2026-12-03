"""Stream the CDSE stored-ZIP format into size, MD5, and BLAKE3 checksums.

Compatible with the bundled Go helper: sorted depth-first traversal, product
directory prefix, no directory entries or timestamp extras, UTF-8 flags on all
entries, UTC DOS timestamps, signed data descriptors, and Unix file modes.
No ZIP is written unless an output stream is explicitly supplied.
"""

import argparse
import hashlib
import os
import stat
import struct
import sys
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from blake3 import blake3

UINT16_MAX = 0xFFFF
UINT32_MAX = 0xFFFFFFFF
CHUNK_SIZE = 1024 * 1024
FLAGS = 0x0808  # UTF-8 and a trailing data descriptor, including ASCII names.


def dos_timestamp(origin_date: str) -> tuple[int, int]:
    value = datetime.fromisoformat(origin_date)
    if value.tzinfo is None:
        raise ValueError("Origin date must include a timezone")
    value = value.astimezone(UTC)
    if not 1980 <= value.year <= 2107:
        raise ValueError("ZIP timestamps require a year between 1980 and 2107")
    time = value.hour << 11 | value.minute << 5 | value.second // 2
    date = (value.year - 1980) << 9 | value.month << 5 | value.day
    return time, date


class ChecksumWriter:
    def __init__(self, output: BinaryIO | None = None):
        self.size = 0
        self.md5 = hashlib.md5(usedforsecurity=False)
        self.blake3 = blake3()
        self.output = output

    def write(self, data: bytes) -> None:
        if self.output is not None:
            written = self.output.write(data)
            if written != len(data):
                raise OSError("Incomplete ZIP write")
        self.size += len(data)
        self.md5.update(data)
        self.blake3.update(data)


def product_files(tree: Path):
    for path in sorted(tree.iterdir(), key=lambda p: p.name):
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            yield from product_files(path)
        elif stat.S_ISREG(mode):
            yield path
        else:
            raise ValueError(f"Expected a regular file or directory: {path}")


def local_header(name: bytes, size: int, timestamp: tuple[int, int]) -> bytes:
    # The reference helper selects this version using the known input size,
    # but leaves CRC/sizes zero because it always writes a data descriptor.
    version = 45 if size > UINT32_MAX else 20
    return struct.pack(
        "<I5H3I2H", 0x04034B50, version, FLAGS, 0, *timestamp,
        0, 0, 0, len(name), 0,
    ) + name


def data_descriptor(size: int, crc: int) -> bytes:
    format = "<IIQQ" if size >= UINT32_MAX else "<4I"
    return struct.pack(format, 0x08074B50, crc, size, size)


def central_header(
    name: bytes, size: int, crc: int, offset: int, mode: int,
    timestamp: tuple[int, int],
) -> bytes:
    large = size > UINT32_MAX or offset > UINT32_MAX
    extra = b""
    if large:
        # The reference includes the optional disk number, and uses sentinel
        # values for all three fields even if only one exceeds 32 bits.
        extra = struct.pack("<HH3QI", 1, 28, size, size, offset, 0)
    version = 45 if large else 20
    return struct.pack(
        "<I6H3I5H2I", 0x02014B50, 0x0300 | version, version,
        FLAGS, 0, *timestamp, crc,
        UINT32_MAX if extra else size, UINT32_MAX if extra else size,
        len(name), len(extra), 0, 0, 0,
        mode << 16 | (1 if mode & 0o200 == 0 else 0),
        UINT32_MAX if large else offset,
    ) + name + extra


def end_records(count: int, size: int, offset: int) -> bytes:
    extra = b""
    if count >= UINT16_MAX or size >= UINT32_MAX or offset >= UINT32_MAX:
        extra = struct.pack(
            "<IQ2H2I4Q", 0x06064B50, 44, 45, 45, 0, 0,
            count, count, size, offset,
        ) + struct.pack("<IIQI", 0x07064B50, 0, offset + size, 1)
    return extra + struct.pack(
        "<I4H2IH", 0x06054B50, 0, 0,
        min(count, UINT16_MAX), min(count, UINT16_MAX),
        min(size, UINT32_MAX), min(offset, UINT32_MAX), 0,
    )


def zip_sums(
    tree: Path, origin_date: str, *, output: BinaryIO | None = None,
) -> tuple[int, str, str]:
    """Return ZIP byte size, hexadecimal MD5, and hexadecimal BLAKE3."""
    tree = Path(tree).absolute()
    if not stat.S_ISDIR(tree.lstat().st_mode):
        raise ValueError(f"Expected a product directory: {tree}")
    timestamp = dos_timestamp(origin_date)
    writer = ChecksumWriter(output)
    directory = []
    for path in product_files(tree):
        name = f"{tree.name}/{path.relative_to(tree).as_posix()}".encode("utf-8")
        if len(name) > UINT16_MAX:
            raise ValueError(f"ZIP entry name is too long: {path}")
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            mode = stat.S_IFREG | (0o644 if os.name == "nt" else stat.S_IMODE(before.st_mode))
            offset = writer.size
            writer.write(local_header(name, before.st_size, timestamp))
            size, crc = 0, 0
            while chunk := handle.read(CHUNK_SIZE):
                size += len(chunk)
                crc = zlib.crc32(chunk, crc)
                writer.write(chunk)
            after = os.fstat(handle.fileno())
            if size != before.st_size or before.st_mtime_ns != after.st_mtime_ns:
                raise ValueError(f"File changed while checksumming: {path}")
        writer.write(data_descriptor(size, crc))
        directory.append(central_header(name, size, crc, offset, mode, timestamp))
    offset = writer.size
    for header in directory:
        writer.write(header)
    writer.write(end_records(len(directory), writer.size - offset, offset))
    return writer.size, writer.md5.hexdigest(), writer.blake3.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calculate CDSE ZIP size, MD5 and BLAKE3 without saving a ZIP.")
    parser.add_argument("input", type=Path, help="Product directory")
    parser.add_argument("origin_date", help="Origin timestamp, e.g. 2026-12-02T10:11:13Z")
    args = parser.parse_args(argv)
    try:
        print(*zip_sums(args.input, args.origin_date))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

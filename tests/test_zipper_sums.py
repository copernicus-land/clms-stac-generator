"""Verify streaming ZIP sizes and checksums against the expected ZIP format."""

import io
import os
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from clms_stac_generator.json_builder import ZipMetadata
from clms_stac_generator.zipper_sums import (
    UINT32_MAX,
    central_header,
    data_descriptor,
    dos_timestamp,
    end_records,
    local_header,
    main,
    zip_sums,
)

ORIGIN = "2026-12-02T10:11:13Z"

# Captured from the bundled Linux Go helper, using regular files with mode 0644.
# These verify byte compatibility, not just whether a ZIP can be extracted.
REFERENCE_CASES = (
    ({}, (22, "76cdb2bad9582d23c1f6f4d868218d6c", "cef4e6a6b5ae5e6e5bdf9d24a5f8c471ec2740a09c1d00545ef51bbd6f7b3020")),
    ({"hello.txt": b"hello"}, (153, "5b3e199305292ea651f31218d5a1094b", "3f880fc54554d558b15d9d8175e7aaadaf2b8c1a3484e38cfd6cdca758a4a0c4")),
    (
        {"z.txt": b"last", "a/inner.bin": bytes(range(256)), "a.txt": b"first", "a/empty": b""},
        (775, "2d9766f7252b675dedcbd5b7a067d496", "f45408e1a8996bfafb8848089949116d50e60ba22e248c88c8da3a7ffc57ee0b"),
    ),
    (
        {"café.txt": b"unicode", "notes with spaces.xml": b"<metadata/>"},
        (316, "e3b2b74efa7f0fed2ab539e2377a8c18", "c78564a1d3f52fb03095f9ba9471561e55ecfca48f9743c400e07c11265365ef"),
    ),
)


class ZipperSumsTest(unittest.IsolatedAsyncioTestCase):
    def test_native_checksums_match_linux_reference_and_zip_extracts(self):
        for files, expected in REFERENCE_CASES:
            with self.subTest(files=list(files)), tempfile.TemporaryDirectory() as temp:
                tree = Path(temp) / "product"
                tree.mkdir()
                (tree / "empty_directory").mkdir()
                for name, content in files.items():
                    path = tree / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                    path.chmod(0o644)
                    os.utime(path, (1234567890, 1234567890))
                self.assertEqual(zip_sums(tree, ORIGIN), expected)
                saved = io.BytesIO()
                self.assertEqual(zip_sums(tree, ORIGIN, output=saved), expected)
                self.assertEqual(saved.tell(), expected[0])
                with zipfile.ZipFile(saved) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(set(archive.namelist()), {f"product/{name}" for name in files})
                    for name, content in files.items():
                        self.assertEqual(archive.read(f"product/{name}"), content)
                        info = archive.getinfo(f"product/{name}")
                        self.assertEqual(info.date_time, (2026, 12, 2, 10, 11, 12))
                        self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
                        self.assertEqual(info.external_attr >> 16, 0o100644)
                self.assertEqual(list(tree.parent.glob("*.zip")), [])
                for name in files:
                    self.assertEqual(int((tree / name).stat().st_mtime), 1234567890)

    def test_origin_dates_are_utc_and_timezone_is_required(self):
        self.assertEqual(dos_timestamp(ORIGIN), dos_timestamp("2026-12-02T11:11:13+01:00"))
        for invalid in ("invalid", "2026-12-02T10:11:13", "1979-01-01T00:00:00Z"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                dos_timestamp(invalid)

    def test_zip64_header_boundaries(self):
        name, timestamp = b"product/large.bin", dos_timestamp(ORIGIN)
        for size in (2**31 + 1, UINT32_MAX, UINT32_MAX + 1):
            with self.subTest(size=size):
                local = local_header(name, size, timestamp)
                self.assertEqual(struct.unpack_from("<H", local, 4)[0], 45 if size > UINT32_MAX else 20)
                self.assertEqual(len(data_descriptor(size, 0)), 24 if size >= UINT32_MAX else 16)
                header = central_header(name, size, 0, 0, 0o100644, timestamp)
                if size > UINT32_MAX:
                    self.assertEqual(struct.unpack_from("<HH3QI", header, 46 + len(name)), (1, 28, size, size, 0, 0))
        # A small entry after a large one also needs ZIP64 offset metadata.
        header = central_header(name, 5, 0, UINT32_MAX + 1, 0o100644, timestamp)
        self.assertEqual(struct.unpack_from("<HH3QI", header, 46 + len(name)), (1, 28, 5, 5, UINT32_MAX + 1, 0))
        for count, size, offset in ((65535, 100, 200), (1, UINT32_MAX, 200), (1, 100, UINT32_MAX)):
            with self.subTest(count=count, size=size, offset=offset):
                record = end_records(count, size, offset)
                self.assertEqual(record[:4], b"PK\x06\x06")
                self.assertEqual(struct.unpack_from("<Q", record, 76 - 12)[0], offset + size)
                self.assertEqual(len(record), 98)

    async def test_builtin_metadata_does_not_launch_an_external_executable(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp) / "product"
            tree.mkdir()
            with patch("clms_stac_generator.json_builder.run_command", side_effect=AssertionError("External command used")):
                result = await ZipMetadata.from_product("builtin", tree)
            self.assertEqual((result.size, result.md5, result.blake3), REFERENCE_CASES[0][1])
            self.assertEqual({c["Algorithm"] for c in result.checksums}, {"MD5", "BLAKE3"})

    def test_cli_prints_the_original_three_column_format(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp) / "product"
            tree.mkdir()
            output = io.StringIO()
            with patch("sys.stdout", output):
                self.assertEqual(main([str(tree), ORIGIN]), 0)
            self.assertEqual(output.getvalue().split(), list(map(str, REFERENCE_CASES[0][1])))

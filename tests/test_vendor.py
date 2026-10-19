import asyncio
import http.client
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from networkman.backend.main import _download_vendor_table
from networkman.enrich.vendor import (
    RANDOMISED_MAC_LABEL,
    download_manuf,
    is_randomised_mac,
    load_vendor_table,
    lookup_vendor,
    parse_manuf,
)

# The layout of `tshark -G manuf`, which pads fields with spaces.
CURRENT_MANUF = """\
94:83:C4         \tGLTechno    \tGL Technologies (Hong Kong) Limited
E8:FF:1E         \tIEEERegi    \tIEEE Registration Authority
E8:FF:1E:A0/28   \tGeotab      \tGeotab Inc.
00:1B:C5:00:10/36\tOpenRBco    \tOpenRB.com, Direct SIA
"""

# The older in-tree file: comments, full-width prefixes, optional long names.
OLDER_MANUF = """\
# Wireshark manuf file
00:00:13\tCamex
00:00:18\tWebsterC\tWebster Computer Corporation\t# Appletalk/Ethernet Gateway
00:00:5A\tSkSchnei\t# (Schneider & Koch in Europe and Syskonnect outside of Europe)
00:1B:C5:00:00:00/36\tConvergi\tConverging Systems Inc.
<html>
"""


class VendorTests(unittest.TestCase):
    def test_reads_current_manuf_blocks(self) -> None:
        table = parse_manuf(CURRENT_MANUF)

        self.assertEqual(
            lookup_vendor("94:83:c4:65:11:9e", table),
            "GL Technologies (Hong Kong) Limited",
        )
        # The MA-M block wins over the MA-L entry that contains it.
        self.assertEqual(lookup_vendor("e8:ff:1e:a3:65:93", table), "Geotab Inc.")
        self.assertEqual(
            lookup_vendor("e8:ff:1e:33:65:93", table), "IEEE Registration Authority"
        )
        self.assertEqual(
            lookup_vendor("00:1b:c5:00:10:05", table), "OpenRB.com, Direct SIA"
        )
        self.assertIsNone(lookup_vendor("00:1b:c5:00:20:05", table))

    def test_reads_older_manuf_layout(self) -> None:
        table = parse_manuf(OLDER_MANUF)

        self.assertEqual(lookup_vendor("00:00:13:00:00:01", table), "Camex")
        self.assertEqual(
            lookup_vendor("00-00-18-00-00-01", table), "Webster Computer Corporation"
        )
        self.assertEqual(lookup_vendor("00:00:5a:00:00:01", table), "SkSchnei")
        self.assertEqual(
            lookup_vendor("00:1b:c5:00:00:05", table), "Converging Systems Inc."
        )
        self.assertEqual(len(table), 4)

    def test_locally_administered_macs_are_randomised(self) -> None:
        table = parse_manuf("02:62:C2\tVendor\tShould Not Match\n")

        self.assertTrue(is_randomised_mac("02:62:c2:4d:76:c8"))
        self.assertTrue(is_randomised_mac("92:48:b3:68:3c:d5"))
        self.assertFalse(is_randomised_mac("94:83:c4:65:11:9e"))
        self.assertEqual(
            lookup_vendor("02:62:c2:4d:76:c8", table), RANDOMISED_MAC_LABEL
        )

    def test_missing_table_is_empty(self) -> None:
        with TemporaryDirectory() as temp_dir:
            self.assertEqual(load_vendor_table(Path(temp_dir) / "manuf"), {})


def _manuf_response(body: bytes) -> MagicMock:
    response = MagicMock()
    response.__enter__.return_value.read.return_value = body
    return response


class DownloadTests(unittest.TestCase):
    def test_download_writes_table(self) -> None:
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "manuf"
            with patch(
                "networkman.enrich.vendor.urllib.request.urlopen",
                return_value=_manuf_response(CURRENT_MANUF.encode()),
            ):
                download_manuf(path)

            self.assertEqual(path.read_text(encoding="utf-8"), CURRENT_MANUF)

    def test_download_rejects_page_without_prefixes(self) -> None:
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "manuf"
            with (
                patch(
                    "networkman.enrich.vendor.urllib.request.urlopen",
                    return_value=_manuf_response(b"<html>Blocked</html>"),
                ),
                self.assertRaises(ValueError),
            ):
                download_manuf(path)

            self.assertEqual(list(Path(temp_dir).iterdir()), [])

    def test_broken_off_download_is_logged(self) -> None:
        with (
            TemporaryDirectory() as temp_dir,
            patch("networkman.backend.main.MANUF_PATH", Path(temp_dir) / "manuf"),
            patch(
                "networkman.backend.main.download_manuf",
                side_effect=http.client.IncompleteRead(b""),
            ),
        ):
            asyncio.run(_download_vendor_table())

    def test_table_is_read_again_after_download(self) -> None:
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "manuf"
            self.assertEqual(load_vendor_table(path), {})
            with (
                patch("networkman.backend.main.MANUF_PATH", path),
                patch(
                    "networkman.backend.main.download_manuf",
                    side_effect=lambda: path.write_text(
                        CURRENT_MANUF, encoding="utf-8"
                    ),
                ),
            ):
                asyncio.run(_download_vendor_table())

            self.assertEqual(len(load_vendor_table(path)), 4)


if __name__ == "__main__":
    unittest.main()

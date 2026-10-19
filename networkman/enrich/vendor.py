import urllib.request
from functools import cache
from pathlib import Path

from networkman.config import MANUF_PATH

MANUF_URL: str = "https://www.wireshark.org/download/automated/data/manuf"
RANDOMISED_MAC_LABEL: str = "Randomised MAC"

# Maps (prefix length in bits, prefix value) to the registered organisation.
type VendorTable = dict[tuple[int, int], str]


def download_manuf(path: Path = MANUF_PATH) -> None:
    """Download Wireshark's table of MAC prefixes and their vendors.

    Args:
        path: Where to store the table.

    Raises:
        OSError: If the download or the write fails.
        http.client.HTTPException: If the server breaks off the response.
        ValueError: If the response is not a ``manuf`` file, for example an error
            page from a proxy.
    """
    request = urllib.request.Request(MANUF_URL, headers={"User-Agent": "NetworkMan"})
    with urllib.request.urlopen(request, timeout=30) as response:
        manuf_bytes: bytes = response.read()
    if not parse_manuf(manuf_bytes.decode("utf-8")):
        raise ValueError(f"{MANUF_URL} returned no MAC prefixes")
    # Write next to the target first, so a failed write leaves no partial table.
    partial_path = path.with_suffix(".part")
    partial_path.write_bytes(manuf_bytes)
    partial_path.replace(path)


def parse_manuf(manuf_text: str) -> VendorTable:
    """Parse a Wireshark ``manuf`` file.

    Each line is a prefix, a short name and an optional long name, separated by
    tabs. A prefix is 3 octets, or more octets with a ``/bits`` suffix for the
    smaller IEEE blocks (MA-M and MA-S).

    Args:
        manuf_text: Contents of the file.

    Returns:
        The vendor of each prefix, preferring the long name.
    """
    table: VendorTable = {}
    for line in manuf_text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        fields = [field.strip() for field in line.split("\t")]
        if len(fields) < 2:
            continue
        prefix, _, mask = fields[0].partition("/")
        prefix_hex = prefix.replace(":", "").replace("-", "").replace(".", "")
        try:
            bits = int(mask) if mask else len(prefix_hex) * 4
            prefix_value = int(prefix_hex, 16) >> (len(prefix_hex) * 4 - bits)
        except ValueError:
            continue  # Not a prefix line, for example an HTML error page.
        # Older files have a comment as the third or fourth field.
        long_name = fields[2] if len(fields) > 2 else ""
        has_long_name = bool(long_name) and not long_name.startswith("#")
        table[(bits, prefix_value)] = long_name if has_long_name else fields[1]
    return table


@cache
def load_vendor_table(path: Path = MANUF_PATH) -> VendorTable:
    """Read and parse the vendor table once.

    Args:
        path: Location of the downloaded ``manuf`` file.

    Returns:
        The parsed table, or an empty table when the file is missing.
    """
    if not path.exists():
        return {}
    return parse_manuf(path.read_text(encoding="utf-8"))


def is_randomised_mac(mac: str) -> bool:
    """Return whether a MAC is locally administered instead of vendor-assigned.

    Phones and laptops use such a "private" MAC per Wi-Fi network, and virtual
    machines and containers use them too. The second-lowest bit of the first
    octet marks them.
    """
    return bool(int(mac[:2], 16) & 0b10)


def lookup_vendor(mac: str, table: VendorTable) -> str | None:
    """Return the vendor registered for a MAC address.

    Args:
        mac: MAC address with ``:`` or ``-`` separators.
        table: Parsed vendor table.

    Returns:
        The vendor of the longest matching prefix, ``RANDOMISED_MAC_LABEL`` for a
        locally administered MAC, or ``None`` when no prefix matches.
    """
    if is_randomised_mac(mac):
        return RANDOMISED_MAC_LABEL
    mac_value = int(mac.replace(":", "").replace("-", ""), 16)
    # IEEE block sizes, most specific first: MA-S, MA-M, then MA-L.
    for bits in (36, 28, 24):
        vendor = table.get((bits, mac_value >> (48 - bits)))
        if vendor is not None:
            return vendor
    return None

"""Merge the raw captures into one test fixture and anonymize it.

Every MAC, IP address, hostname, UUID and Hue bridge id is swapped for a random
value of the same length, so all lengths, offsets and TCP sequence numbers stay
valid and NFStream still sees the same flows. Data a byte search cannot reach is
blanked: HTTP bodies and cookies, QUIC Initial payloads and mDNS TXT records.

The original captures are not in git. Put them in output/ (which git ignores)
and run from the repository root:

    .venv/bin/python -m tests.data.make_fixture

tests/test_fixture.py checks the result whenever the originals are there.
"""

import argparse
import ipaddress
import random
import re
import struct
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from networkman.config import LAN_NETWORKS, OUTPUT_DIR

DEFAULT_SOURCES: tuple[Path, ...] = (
    OUTPUT_DIR / "capture.pcap",
    OUTPUT_DIR / "capture_large.pcap",
)
DEFAULT_FIXTURE: Path = Path(__file__).parent / "capture.pcap"
SEED: int = 20261018

PCAP_HEADER_SIZE: int = 24
PCAP_RECORD = struct.Struct("<IIII")
PCAP_MAGIC: bytes = bytes.fromhex("d4c3b2a1")

ETHERTYPE_IPV4: int = 0x0800
ETHERTYPE_ARP: int = 0x0806
ETHERTYPE_IPV6: int = 0x86DD
PROTO_ICMP: int = 1
PROTO_TCP: int = 6
PROTO_UDP: int = 17
PROTO_ICMPV6: int = 58

DNS_PORTS: frozenset[int] = frozenset({53, 5353})
MDNS_PORT: int = 5353
SSDP_PORT: int = 1900
QUIC_PORT: int = 443
DNS_TYPE_A: int = 1
DNS_TYPE_AAAA: int = 28
DNS_TYPE_TXT: int = 16
DNS_TYPE_SRV: int = 33
# Record types whose data starts with a domain name.
DNS_NAME_TYPES: frozenset[int] = frozenset({2, 5, 12, 47})

ICMP_ERROR_TYPES: frozenset[int] = frozenset({3, 11, 12})
# Frame offset and size of the ARP sender MAC, sender IP, target MAC and target IP.
ARP_FIELDS: tuple[tuple[int, int], ...] = ((22, 6), (28, 4), (32, 6), (38, 4))

STUN_COOKIE: bytes = bytes.fromhex("2112a442")
STUN_PLAIN_ADDRESS_TYPES: frozenset[int] = frozenset(
    {0x0001, 0x0002, 0x0004, 0x0005, 0x000B, 0x8023, 0x802B, 0x802C}
)
STUN_XOR_ADDRESS_TYPES: frozenset[int] = frozenset({0x0012, 0x0016, 0x0020, 0x8020})

KEEP_LABELS: frozenset[bytes] = frozenset(
    {b"www", b"local", b"arpa", b"in-addr", b"ip6", b"_tcp", b"_udp"}
    | {b"_services", b"_dns-sd"}
)
SENSITIVE_HTTP_HEADERS: frozenset[bytes] = frozenset(
    {b"cookie", b"set-cookie", b"authorization", b"referer", b"origin", b"location"}
)
SAME_LENGTH_DIGITS: dict[int, tuple[int, int]] = {1: (0, 9), 2: (10, 99), 3: (100, 255)}
# Kept so that NFStream and the LAN logic in config.py see the same structure.
LAN_IPV4: ipaddress.IPv4Network = next(
    network for network in LAN_NETWORKS if network.version == 4
)
KEEP_IPV4: frozenset[bytes] = frozenset(
    {
        LAN_IPV4.network_address.packed,
        (LAN_IPV4.network_address + 1).packed,
        LAN_IPV4.broadcast_address.packed,
    }
)
MIN_LABEL_LENGTH: int = 3
MAX_DRAWS: int = 10_000

IPV4_TEXT_RE = re.compile(rb"(?<![0-9.])(?:\d{1,3}\.){3}\d{1,3}(?![0-9])")
MAC_TEXT_RE = re.compile(
    rb"(?<![0-9A-Fa-f:-])[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}(?:\1[0-9A-Fa-f]{2}){4}"
    rb"(?![0-9A-Fa-f:-])"
)
UUID_RE = re.compile(
    rb"(?<![0-9A-Fa-f])[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}"
    rb"(?![0-9A-Fa-f])"
)
HTTP_START_RE = re.compile(
    rb"(?:GET|POST|PUT|DELETE|HEAD|OPTIONS|PATCH) \S+ HTTP/1\.[01]\r\n"
    rb"|HTTP/1\.[01] \d{3}"
)
HTTP_HOST_RE = re.compile(rb"(?im)^host:[ \t]*([^\r\n:]+)")
SSDP_BRIDGE_ID_RE = re.compile(rb"(?im)^hue-bridgeid:[ \t]*([0-9a-f]+)")

type PcapRecord = tuple[int, int, bytes]
type StreamKey = frozenset[tuple[bytes, int]]
type Trie = dict[int | None, Trie]


@dataclass(frozen=True)
class Layers:
    """Offsets of the headers in one Ethernet frame."""

    ethertype: int
    network: int
    end: int
    protocol: int | None = None
    transport: int | None = None
    payload: int | None = None
    src: bytes = b""
    dst: bytes = b""
    src_port: int = 0
    dst_port: int = 0

    @property
    def ports(self) -> tuple[int, int]:
        return self.src_port, self.dst_port

    def stream_key(self) -> StreamKey:
        return frozenset({(self.src, self.src_port), (self.dst, self.dst_port)})


@dataclass
class Tokens:
    """Identifying values found in a set of frames."""

    macs: set[bytes] = field(default_factory=set)
    ipv4: set[bytes] = field(default_factory=set)
    ipv6: set[bytes] = field(default_factory=set)
    names: set[bytes] = field(default_factory=set)
    uuids: set[bytes] = field(default_factory=set)
    bridge_ids: set[bytes] = field(default_factory=set)

    def overlap(self, other: Tokens) -> dict[str, int]:
        """Count the values of each kind that both token sets contain."""
        own_labels = {label for name in self.names for label in mapped_labels(name)}
        other_labels = {label for name in other.names for label in mapped_labels(name)}
        return {
            "macs": len(self.macs & other.macs),
            "ipv4": len(self.ipv4 & other.ipv4),
            "ipv6": len(self.ipv6 & other.ipv6),
            "name labels": len(own_labels & other_labels),
            "uuids": len(self.uuids & other.uuids),
            "bridge ids": len(self.bridge_ids & other.bridge_ids),
        }


@dataclass
class Mapping:
    """Same-length replacements for every token, plus the regexes that find them."""

    macs: dict[bytes, bytes]
    ipv4: dict[bytes, bytes]
    ipv6: dict[bytes, bytes]
    text: dict[bytes, bytes]
    uuids: dict[bytes, bytes]
    binary: dict[bytes, bytes]
    binary_re: re.Pattern[bytes]
    text_re: re.Pattern[bytes]


def read_pcap(path: Path) -> list[PcapRecord]:
    """Read a classic little-endian microsecond pcap with Ethernet frames.

    Raises:
        ValueError: If the file has another format or is cut off.
    """
    data = path.read_bytes()
    if data[:4] != PCAP_MAGIC or struct.unpack("<I", data[20:24])[0] != 1:
        raise ValueError(f"{path} is not a little-endian Ethernet pcap file")
    records: list[PcapRecord] = []
    offset = PCAP_HEADER_SIZE
    while offset < len(data):
        seconds, microseconds, captured, original = PCAP_RECORD.unpack_from(
            data, offset
        )
        if captured != original:
            raise ValueError(f"{path} has a truncated packet at byte {offset}")
        offset += PCAP_RECORD.size
        records.append((seconds, microseconds, data[offset : offset + captured]))
        offset += captured
    if offset != len(data):
        raise ValueError(f"{path} ends in the middle of a packet")
    return records


def write_pcap(path: Path, records: Iterable[PcapRecord]) -> None:
    """Write records as a classic pcap file with a 262144-byte snapshot length."""
    header = PCAP_MAGIC + struct.pack("<HHiIII", 2, 4, 0, 0, 262144, 1)
    chunks = [header]
    for seconds, microseconds, frame in records:
        chunks.append(PCAP_RECORD.pack(seconds, microseconds, len(frame), len(frame)))
        chunks.append(frame)
    path.write_bytes(b"".join(chunks))


def merge_pcaps(paths: Iterable[Path]) -> list[PcapRecord]:
    """Read pcap files and return all records sorted by timestamp."""
    records = [record for path in paths for record in read_pcap(path)]
    return sorted(records, key=lambda record: (record[0], record[1]))


def parse_layers(frame: bytes | bytearray) -> Layers | None:
    """Find the network and transport headers of an Ethernet frame."""
    if len(frame) < 14:
        return None
    ethertype = struct.unpack_from("!H", frame, 12)[0]
    if ethertype == ETHERTYPE_ARP:
        return Layers(ethertype, 14, len(frame))
    if ethertype == ETHERTYPE_IPV4:
        header_length = (frame[14] & 0x0F) * 4
        end = min(14 + struct.unpack_from("!H", frame, 16)[0], len(frame))
        protocol, transport = frame[23], 14 + header_length
        src, dst = bytes(frame[26:30]), bytes(frame[30:34])
    elif ethertype == ETHERTYPE_IPV6:
        end = min(54 + struct.unpack_from("!H", frame, 18)[0], len(frame))
        protocol, transport = frame[20], 54
        src, dst = bytes(frame[22:38]), bytes(frame[38:54])
    else:
        return None

    if protocol == PROTO_UDP:
        src_port, dst_port = struct.unpack_from("!HH", frame, transport)
        payload = transport + 8
    elif protocol == PROTO_TCP:
        src_port, dst_port = struct.unpack_from("!HH", frame, transport)
        payload = transport + (frame[transport + 12] >> 4) * 4
    elif protocol in (PROTO_ICMP, PROTO_ICMPV6):
        src_port = dst_port = 0
        payload = transport + 8
    else:
        src_port = dst_port = 0
        payload = transport
    return Layers(
        ethertype,
        14,
        end,
        protocol,
        transport,
        min(payload, end),
        src,
        dst,
        src_port,
        dst_port,
    )


def read_dns_name(message: bytes, offset: int) -> tuple[list[bytes], int]:
    """Read a possibly compressed DNS name.

    Returns:
        The labels and the offset right after the name at its original position.

    Raises:
        ValueError: If the name runs past the message or loops.
    """
    labels: list[bytes] = []
    end: int | None = None
    for _ in range(128):
        if offset >= len(message):
            raise ValueError("DNS name runs past the message")
        length = message[offset]
        if length == 0:
            return labels, offset + 1 if end is None else end
        if length & 0xC0 == 0xC0:
            if end is None:
                end = offset + 2
            offset = struct.unpack_from("!H", message, offset)[0] & 0x3FFF
            continue
        labels.append(message[offset + 1 : offset + 1 + length])
        offset += 1 + length
    raise ValueError("DNS name has a pointer loop")


def parse_dns(message: bytes) -> tuple[list[bytes], list[tuple[int, int, int]]]:
    """Parse the names and resource records of a DNS message.

    Returns:
        Every name in the message as dotted bytes, and each record as
        ``(type, data offset, data length)``.

    Raises:
        ValueError: If the message is malformed.
        struct.error: If a fixed-size field runs past the message.
    """
    questions, answers, authorities, additionals = struct.unpack_from(
        "!HHHH", message, 4
    )
    names: list[bytes] = []
    records: list[tuple[int, int, int]] = []
    offset = 12
    for _ in range(questions):
        labels, offset = read_dns_name(message, offset)
        names.append(b".".join(labels))
        offset += 4
    for _ in range(answers + authorities + additionals):
        labels, offset = read_dns_name(message, offset)
        names.append(b".".join(labels))
        record_type, _, _, data_length = struct.unpack_from("!HHIH", message, offset)
        offset += 10
        if offset + data_length > len(message):
            raise ValueError("DNS record data runs past the message")
        if record_type in DNS_NAME_TYPES:
            names.append(b".".join(read_dns_name(message, offset)[0]))
        elif record_type == DNS_TYPE_SRV:
            names.append(b".".join(read_dns_name(message, offset + 6)[0]))
        records.append((record_type, offset, data_length))
        offset += data_length
    return names, records


def stun_addresses(payload: bytes) -> list[bytes]:
    """Return the IPv4 addresses inside a STUN message, XOR decoded."""
    for message in (payload, payload[2:]):  # TCP framing adds a 2-byte length
        if len(message) >= 20 and not message[0] & 0xC0 and message[4:8] == STUN_COOKIE:
            break
    else:
        return []
    addresses: list[bytes] = []
    end = min(20 + struct.unpack_from("!H", message, 2)[0], len(message))
    offset = 20
    while offset + 4 <= end:
        attribute, length = struct.unpack_from("!HH", message, offset)
        value = message[offset + 4 : offset + 4 + length]
        is_xor = attribute in STUN_XOR_ADDRESS_TYPES
        if (is_xor or attribute in STUN_PLAIN_ADDRESS_TYPES) and len(value) >= 8:
            if value[1] == 1:
                address = value[4:8]
                addresses.append(xor_bytes(address, STUN_COOKIE) if is_xor else address)
        offset += 4 + length + (-length % 4)
    return addresses


def tls_server_name(payload: bytes) -> bytes | None:
    """Return the server name of a TLS ClientHello, if the payload starts one."""
    if len(payload) < 44 or payload[0] != 0x16 or payload[5] != 1:
        return None
    offset = 43
    offset += 1 + payload[offset]  # session id
    offset += 2 + struct.unpack_from("!H", payload, offset)[0]  # cipher suites
    offset += 1 + payload[offset]  # compression methods
    end = offset + 2 + struct.unpack_from("!H", payload, offset)[0]
    offset += 2
    while offset + 4 <= min(end, len(payload)):
        extension, length = struct.unpack_from("!HH", payload, offset)
        if extension == 0:
            return payload[offset + 9 : offset + 4 + length]
        offset += 4 + length
    return None


def xor_bytes(left: bytes, right: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(left, right, strict=True))


def is_mapped_mac(mac: bytes) -> bool:
    """Return whether a MAC belongs to one interface (not group or all zeros)."""
    return not mac[0] & 1 and mac != bytes(6)


def is_mapped_ipv4(address: bytes) -> bool:
    ip = ipaddress.IPv4Address(address)
    return not (
        ip.is_multicast
        or ip.is_unspecified
        or ip.is_loopback
        or ip.is_reserved  # 240.0.0.0/4, which also holds netmasks such as 255.255.255.0
        or address in KEEP_IPV4
    )


def is_mapped_ipv6(address: bytes) -> bool:
    ip = ipaddress.IPv6Address(address)
    return not (ip.is_multicast or ip.is_unspecified or ip.is_loopback)


def mapped_labels(name: bytes) -> list[bytes]:
    """Return the lowercase labels of a name that get a pseudonym.

    The last label of a multi-label name (``com``, ``local``) and the labels in
    ``KEEP_LABELS`` stay, so names keep their shape. Labels of one or two
    characters stay too: in DNS wire format they are too short to find safely.
    """
    labels = [label.lower() for label in name.split(b".") if label]
    if len(labels) > 1:
        labels = labels[:-1]
    return [
        label
        for label in labels
        if len(label) >= MIN_LABEL_LENGTH and label not in KEEP_LABELS
    ]


def collect_tokens(frames: Iterable[bytes]) -> Tokens:
    """Collect every identifying value in the frames."""
    tokens = Tokens()
    for frame in frames:
        layers = parse_layers(frame)
        tokens.macs.update(
            mac for mac in (frame[0:6], frame[6:12]) if is_mapped_mac(mac)
        )
        if layers is None:
            continue
        if layers.ethertype == ETHERTYPE_ARP:
            arp = frame[14:42]
            tokens.macs.update(
                mac for mac in (arp[8:14], arp[18:24]) if is_mapped_mac(mac)
            )
            tokens.ipv4.update(
                ip for ip in (arp[14:18], arp[24:28]) if is_mapped_ipv4(ip)
            )
            continue
        if layers.ethertype == ETHERTYPE_IPV4:
            tokens.ipv4.update(
                ip for ip in (layers.src, layers.dst) if is_mapped_ipv4(ip)
            )
        else:
            tokens.ipv6.update(
                ip for ip in (layers.src, layers.dst) if is_mapped_ipv6(ip)
            )
        if layers.payload is None:
            continue
        payload = frame[layers.payload : layers.end]
        collect_payload_tokens(tokens, layers, payload)
    return tokens


def collect_payload_tokens(tokens: Tokens, layers: Layers, payload: bytes) -> None:
    """Add the identifying values inside one transport payload."""
    if layers.protocol == PROTO_UDP and DNS_PORTS & set(layers.ports):
        try:
            names, records = parse_dns(payload)
        except ValueError, struct.error:
            names, records = [], []
        tokens.names.update(name for name in names if name)
        for record_type, offset, length in records:
            data = payload[offset : offset + length]
            if record_type == DNS_TYPE_A and length == 4 and is_mapped_ipv4(data):
                tokens.ipv4.add(data)
            elif record_type == DNS_TYPE_AAAA and length == 16 and is_mapped_ipv6(data):
                tokens.ipv6.add(data)
    if layers.protocol in (PROTO_UDP, PROTO_TCP):
        tokens.ipv4.update(ip for ip in stun_addresses(payload) if is_mapped_ipv4(ip))
    if layers.protocol == PROTO_TCP:
        try:
            server_name = tls_server_name(payload)
        except struct.error, IndexError:
            server_name = None
        if server_name:
            tokens.names.add(server_name)
        if HTTP_START_RE.match(payload):
            for match in HTTP_HOST_RE.finditer(payload):
                host = match.group(1).strip()
                if host and not IPV4_TEXT_RE.fullmatch(host):
                    tokens.names.add(host)
    for match in IPV4_TEXT_RE.finditer(payload):
        try:
            address = ipaddress.IPv4Address(match.group().decode()).packed
        except ipaddress.AddressValueError:
            continue
        if is_mapped_ipv4(address):
            tokens.ipv4.add(address)
    for match in MAC_TEXT_RE.finditer(payload):
        mac = bytes.fromhex(match.group().decode().replace(match.group(1).decode(), ""))
        if is_mapped_mac(mac):
            tokens.macs.add(mac)
    tokens.uuids.update(match.group().lower() for match in UUID_RE.finditer(payload))
    if SSDP_PORT in layers.ports:
        tokens.bridge_ids.update(
            match.group(1).lower() for match in SSDP_BRIDGE_ID_RE.finditer(payload)
        )


def draw_unique[T](draw: Callable[[], T], taken: set[T]) -> T:
    """Draw values until one is not taken, then mark it taken.

    Raises:
        RuntimeError: If no free value turns up.
    """
    for _ in range(MAX_DRAWS):
        value = draw()
        if value not in taken:
            taken.add(value)
            return value
    raise RuntimeError("Could not draw a unique pseudonym")


def random_octet(rng: random.Random, digits: int) -> int:
    low, high = SAME_LENGTH_DIGITS[digits]
    return rng.randint(low, high)


def pseudonym_ipv4(rng: random.Random, address: bytes) -> bytes:
    """Draw an address with the same digit count per octet as the original.

    Non-public addresses keep their /24 network; public ones stay public.
    """
    octets = list(address)
    digits = [len(str(octet)) for octet in octets]
    if not ipaddress.IPv4Address(address).is_global:
        return bytes([*octets[:3], random_octet(rng, digits[3])])
    while True:
        candidate = bytes(random_octet(rng, count) for count in digits)
        if ipaddress.IPv4Address(candidate).is_global:
            return candidate


def pseudonym_label(rng: random.Random, label: bytes) -> bytes:
    """Draw random lowercase letters (digits for a number) of the same length."""
    if label.isdigit():
        return bytes(rng.choice(b"0123456789") for _ in label)
    prefix = b"_" if label.startswith(b"_") else b""
    letters = bytes(
        rng.choice(b"abcdefghijklmnopqrstuvwxyz") for _ in label[len(prefix) :]
    )
    return prefix + letters


def random_hex(rng: random.Random, template: bytes) -> bytes:
    """Replace every hex digit of the template with a random one."""
    return bytes(
        rng.choice(b"0123456789abcdef")
        if chr(char) in "0123456789abcdefABCDEF"
        else char
        for char in template
    )


def build_mapping(tokens: Tokens, rng: random.Random) -> Mapping:
    """Give every token a same-length pseudonym that is no original value."""
    taken_macs: set[bytes] = set(tokens.macs)
    macs = {
        mac: draw_unique(lambda mac=mac: mac[:3] + rng.randbytes(3), taken_macs)
        for mac in sorted(tokens.macs)
    }
    taken_ipv4: set[bytes] = set(tokens.ipv4) | KEEP_IPV4
    ipv4 = {
        ip: draw_unique(lambda ip=ip: pseudonym_ipv4(rng, ip), taken_ipv4)
        for ip in sorted(tokens.ipv4)
    }
    taken_ipv6: set[bytes] = set(tokens.ipv6)
    ipv6 = {
        ip: draw_unique(lambda ip=ip: ip[:8] + rng.randbytes(8), taken_ipv6)
        for ip in sorted(tokens.ipv6)
    }

    labels = sorted({label for name in tokens.names for label in mapped_labels(name)})
    taken_labels: set[bytes] = set(labels)
    label_map = {
        label: draw_unique(
            lambda label=label: pseudonym_label(rng, label), taken_labels
        )
        for label in labels
    }
    text: dict[bytes, bytes] = {}
    for name in sorted(tokens.names):
        renamed = b".".join(
            label_map.get(label.lower(), label) for label in name.split(b".")
        )
        if renamed.lower() != name.lower():
            text[name.lower()] = renamed
    for label, renamed in label_map.items():
        if len(label) >= 4:
            text[label] = renamed
        elif len(label) == 3:  # DNS wire format: length byte, then the label
            text[b"\x03" + label] = b"\x03" + renamed
    taken_ids: set[bytes] = set(tokens.bridge_ids)
    for bridge_id in sorted(tokens.bridge_ids):
        text[bridge_id] = draw_unique(lambda b=bridge_id: random_hex(rng, b), taken_ids)
    taken_uuids: set[bytes] = set(tokens.uuids)
    uuids = {
        uuid: draw_unique(lambda uuid=uuid: random_hex(rng, uuid), taken_uuids)
        for uuid in sorted(tokens.uuids)
    }

    binary: dict[bytes, bytes] = {**macs, **ipv6, **ipv4}
    binary |= {
        xor_bytes(ip, STUN_COOKIE): xor_bytes(renamed, STUN_COOKIE)
        for ip, renamed in ipv4.items()
    }
    return Mapping(
        macs=macs,
        ipv4=ipv4,
        ipv6=ipv6,
        text=text,
        uuids=uuids,
        binary=binary,
        binary_re=alternation(binary, re.DOTALL),
        text_re=alternation(text, re.IGNORECASE | re.DOTALL),
    )


def alternation(keys: Iterable[bytes], flags: int) -> re.Pattern[bytes]:
    """Compile one regex that matches any key, preferring the longest.

    The keys go into a trie first. A plain alternation of a few hundred keys is
    tried key by key at every byte, which takes minutes on the full fixture.
    """
    trie: Trie = {}
    for key in keys:
        node = trie
        for byte in key:
            node = node.setdefault(byte, {})
        node[None] = {}
    return re.compile(trie_pattern(trie) if trie else b"(?!)", flags)


def trie_pattern(node: Trie) -> bytes:
    """Write a trie as a regex; an optional tail makes longer keys win."""
    branches = [
        re.escape(bytes([byte])) + trie_pattern(child)
        for byte, child in sorted(item for item in node.items() if item[0] is not None)
    ]
    if not branches:
        return b""
    body = branches[0] if len(branches) == 1 else b"(?:" + b"|".join(branches) + b")"
    return b"(?:" + body + b")?" if None in node else body


def same_case(original: bytes, renamed: bytes) -> bytes:
    return renamed.upper() if original.upper() == original else renamed.lower()


def replace_tokens(data: bytes, mapping: Mapping) -> bytes:
    """Replace every token inside a payload with its pseudonym."""
    data = mapping.binary_re.sub(lambda m: mapping.binary[m.group()], data)
    data = mapping.text_re.sub(lambda m: mapping.text[m.group().lower()], data)

    def ipv4_text(match: re.Match[bytes]) -> bytes:
        try:
            address = ipaddress.IPv4Address(match.group().decode()).packed
        except ipaddress.AddressValueError:
            return match.group()
        renamed = mapping.ipv4.get(address)
        return (
            str(ipaddress.IPv4Address(renamed)).encode() if renamed else match.group()
        )

    def mac_text(match: re.Match[bytes]) -> bytes:
        separator = match.group(1)
        mac = bytes.fromhex(match.group().decode().replace(separator.decode(), ""))
        renamed = mapping.macs.get(mac)
        if renamed is None:
            return match.group()
        return same_case(match.group(), renamed.hex(separator.decode()).encode())

    def uuid_text(match: re.Match[bytes]) -> bytes:
        renamed = mapping.uuids.get(match.group().lower(), match.group())
        return same_case(match.group(), renamed)

    data = IPV4_TEXT_RE.sub(ipv4_text, data)
    data = MAC_TEXT_RE.sub(mac_text, data)
    return UUID_RE.sub(uuid_text, data)


def find_http_streams(frames: Iterable[bytes]) -> set[StreamKey]:
    """Return the TCP connections that carry plain HTTP/1."""
    streams: set[StreamKey] = set()
    for frame in frames:
        layers = parse_layers(frame)
        if layers is None or layers.protocol != PROTO_TCP or layers.payload is None:
            continue
        if HTTP_START_RE.match(frame, layers.payload, layers.end):
            streams.add(layers.stream_key())
    return streams


def blank_http(payload: bytearray) -> None:
    """Blank cookies, referrers, query strings and bodies in an HTTP segment.

    A segment that does not start an HTTP message is body or upgraded data, so it
    is zeroed completely.
    """
    if HTTP_START_RE.match(payload) is None:
        payload[:] = bytes(len(payload))
        return
    header_end = payload.find(b"\r\n\r\n")
    head_end = len(payload) if header_end == -1 else header_end
    line_end = payload.find(b"\r\n")
    query = payload.find(b"?", 0, line_end)
    version = payload.rfind(b" HTTP/", 0, line_end)
    if not payload.startswith(b"HTTP/") and 0 <= query < version:
        payload[query + 1 : version] = b"x" * (version - query - 1)
    position = line_end + 2
    while position < head_end:
        next_line = payload.find(b"\r\n", position, head_end)
        next_line = head_end if next_line == -1 else next_line
        colon = payload.find(b":", position, next_line)
        header = bytes(payload[position:colon]).strip().lower()
        if colon != -1 and header in SENSITIVE_HTTP_HEADERS:
            payload[colon + 1 : next_line] = b" " * (next_line - colon - 1)
        position = next_line + 2
    if header_end != -1:
        body = header_end + 4
        payload[body:] = bytes(len(payload) - body)


def quic_varint(data: bytes | bytearray, offset: int) -> tuple[int, int]:
    """Read a QUIC variable-length integer and return it with the next offset."""
    length = 1 << (data[offset] >> 6)
    value = data[offset] & 0x3F
    for byte in data[offset + 1 : offset + length]:
        value = (value << 8) | byte
    return value, offset + length


def blank_quic_initial(payload: bytearray, rng: random.Random) -> None:
    """Overwrite the protected part of a QUIC Initial packet with random bytes.

    Initial packets are encrypted with keys derived from the packet itself, so
    their contents, including the TLS server name, are readable to anyone.
    """
    if len(payload) < 7 or payload[0] & 0xF0 != 0xC0:
        return
    offset = 5
    offset += 1 + payload[offset]  # destination connection id
    offset += 1 + payload[offset]  # source connection id
    token_length, offset = quic_varint(payload, offset)
    offset += token_length
    length, offset = quic_varint(payload, offset)
    end = min(offset + length, len(payload))
    payload[offset:end] = rng.randbytes(end - offset)


def blank_mdns_txt(payload: bytearray) -> None:
    """Replace every string in mDNS TXT records with ``x`` characters."""
    try:
        _, records = parse_dns(bytes(payload))
    except ValueError, struct.error:
        return
    for record_type, offset, length in records:
        if record_type != DNS_TYPE_TXT:
            continue
        position, end = offset, offset + length
        while position < end:
            size = payload[position]
            stop = min(position + 1 + size, end)
            payload[position + 1 : stop] = b"x" * (stop - position - 1)
            position = stop


def checksum(data: bytes | bytearray) -> int:
    """Return the Internet checksum (RFC 1071) of the data."""
    if len(data) % 2:
        data = bytes(data) + b"\x00"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def fix_checksums(frame: bytearray, layers: Layers) -> None:
    """Recompute the IP header and transport checksums after editing a frame."""
    if layers.transport is None:
        return
    transport = layers.transport
    segment = frame[transport : layers.end]
    if layers.ethertype == ETHERTYPE_IPV4:
        frame[24:26] = b"\x00\x00"
        frame[24:26] = struct.pack("!H", checksum(frame[14:transport]))
        pseudo = frame[26:34] + struct.pack("!BBH", 0, layers.protocol, len(segment))
    else:
        pseudo = frame[22:54] + struct.pack("!IxxxB", len(segment), layers.protocol)

    field_offsets = {PROTO_TCP: 16, PROTO_UDP: 6, PROTO_ICMP: 2, PROTO_ICMPV6: 2}
    field_offset = field_offsets.get(layers.protocol)
    if field_offset is None or len(segment) < field_offset + 2:
        return
    if layers.protocol == PROTO_UDP and layers.ethertype == ETHERTYPE_IPV4:
        if segment[6:8] == b"\x00\x00":  # IPv4 UDP without a checksum
            return
    is_icmp_error = layers.protocol == PROTO_ICMP and segment[0] in ICMP_ERROR_TYPES
    if is_icmp_error and len(segment) >= 28 and segment[8] >> 4 == 4:
        # An ICMP error quotes the IPv4 header of the packet that caused it.
        quoted_length = (segment[8] & 0x0F) * 4
        segment[18:20] = b"\x00\x00"
        segment[18:20] = struct.pack("!H", checksum(segment[8 : 8 + quoted_length]))
    segment[field_offset : field_offset + 2] = b"\x00\x00"
    covered = segment if layers.protocol == PROTO_ICMP else pseudo + segment
    value = checksum(covered)
    if layers.protocol == PROTO_UDP and value == 0:
        value = 0xFFFF
    segment[field_offset : field_offset + 2] = struct.pack("!H", value)
    frame[transport : layers.end] = segment


def anonymize_frame(
    frame: bytes,
    mapping: Mapping,
    http_streams: set[StreamKey],
    rng: random.Random,
) -> bytes:
    """Return the frame with every identifying value replaced or blanked."""
    edited = bytearray(frame)
    for offset in (0, 6):
        mac = frame[offset : offset + 6]
        edited[offset : offset + 6] = mapping.macs.get(mac, mac)
    layers = parse_layers(frame)
    if layers is None:
        return bytes(edited)
    if layers.ethertype == ETHERTYPE_ARP:
        for offset, size in ARP_FIELDS:
            table = mapping.macs if size == 6 else mapping.ipv4
            value = frame[offset : offset + size]
            edited[offset : offset + size] = table.get(value, value)
        return bytes(edited)

    table = mapping.ipv4 if layers.ethertype == ETHERTYPE_IPV4 else mapping.ipv6
    src_offset, dst_offset = (
        (26, 30) if layers.ethertype == ETHERTYPE_IPV4 else (22, 38)
    )
    edited[src_offset : src_offset + len(layers.src)] = table.get(
        layers.src, layers.src
    )
    edited[dst_offset : dst_offset + len(layers.dst)] = table.get(
        layers.dst, layers.dst
    )

    if layers.payload is not None:
        payload = bytearray(replace_tokens(frame[layers.payload : layers.end], mapping))
        if layers.protocol == PROTO_TCP and layers.stream_key() in http_streams:
            blank_http(payload)
        if layers.protocol == PROTO_UDP and QUIC_PORT in layers.ports:
            blank_quic_initial(payload, rng)
        if layers.protocol == PROTO_UDP and MDNS_PORT in layers.ports:
            blank_mdns_txt(payload)
        edited[layers.payload : layers.end] = payload
    fix_checksums(edited, layers)
    return bytes(edited)


def anonymize(records: list[PcapRecord], seed: int = SEED) -> list[PcapRecord]:
    """Anonymize merged records; the same seed always gives the same output."""
    rng = random.Random(seed)
    frames = [frame for _, _, frame in records]
    mapping = build_mapping(collect_tokens(frames), rng)
    http_streams = find_http_streams(frames)
    return [
        (seconds, microseconds, anonymize_frame(frame, mapping, http_streams, rng))
        for seconds, microseconds, frame in records
    ]


def text_leaks(frames: Iterable[bytes], tokens: Tokens) -> Counter[str]:
    """Count frames that still contain an original MAC or name as raw bytes.

    Binary IPv4 addresses are left to ``Tokens.overlap``: 4 random bytes match
    one of them somewhere in the ciphertext of a large capture by chance.
    """
    labels = {label for name in tokens.names for label in mapped_labels(name)}
    patterns: dict[str, re.Pattern[bytes]] = {
        "mac": alternation(tokens.macs, re.DOTALL),
        # Shorter labels turn up in ciphertext by chance.
        "name label": alternation(
            (label for label in labels if len(label) >= 5), re.IGNORECASE | re.DOTALL
        ),
        "uuid": alternation(tokens.uuids, re.IGNORECASE),
    }
    leaks: Counter[str] = Counter()
    for frame in frames:
        for kind, pattern in patterns.items():
            if pattern.search(frame):
                leaks[kind] += 1
    return leaks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sources", nargs="*", type=Path, default=list(DEFAULT_SOURCES))
    parser.add_argument("--output", type=Path, default=DEFAULT_FIXTURE)
    arguments = parser.parse_args()
    records = merge_pcaps(arguments.sources)
    write_pcap(arguments.output, anonymize(records))
    print(f"Wrote {len(records)} packets to {arguments.output}")


if __name__ == "__main__":
    main()

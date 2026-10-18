# Leak scan for the NetworkMan pcaps (scratch tool, run 2026-10-17).
# Usage: python -I 2026-10-17-pcap-leak-scan.py ORIGINAL.pcap [...]
# Collects names, IPs, STUN-XOR IPs and MACs from the files and counts where they appear in payloads.
# For the fixture check, collect tokens from the originals and scan the fixture instead.
import ipaddress
import re
import struct
import sys
from collections import Counter

sys.path.insert(0, sys.argv[0].rsplit("/", 1)[0])


def records(path):
    with open(path, "rb") as fh:
        fh.read(24)
        while hdr := fh.read(16):
            ts, us, incl, orig = struct.unpack("<IIII", hdr)
            yield fh.read(incl)


def parse(pkt):
    et = struct.unpack("!H", pkt[12:14])[0]
    if et == 0x0800:
        ihl = (pkt[14] & 15) * 4
        proto = pkt[23]
        src, dst = pkt[26:30], pkt[30:34]
        l4 = 14 + ihl
    elif et == 0x86DD:
        proto = pkt[20]
        src, dst = pkt[22:38], pkt[38:54]
        l4 = 54
    else:
        return et, None, None, None, None, b""
    sp = dp = 0
    pl = b""
    if proto == 17:
        sp, dp = struct.unpack("!HH", pkt[l4 : l4 + 4])
        pl = pkt[l4 + 8 :]
    elif proto == 6:
        sp, dp = struct.unpack("!HH", pkt[l4 : l4 + 4])
        pl = pkt[l4 + (pkt[l4 + 12] >> 4) * 4 :]
    elif proto == 1:
        pl = pkt[l4 + 8 :]
    return et, proto, src, dst, (sp, dp), pl


def dns_names(pl):
    out = set()

    def name(off, depth=0):
        labels = []
        while off < len(pl) and depth < 20:
            n = pl[off]
            if n == 0:
                return labels, off + 1
            if n & 0xC0 == 0xC0:
                ptr = struct.unpack("!H", pl[off : off + 2])[0] & 0x3FFF
                more, _ = name(ptr, depth + 1)
                return labels + more, off + 2
            labels.append(pl[off + 1 : off + 1 + n])
            off += 1 + n
        return labels, off

    try:
        qd, an, ns, ar = struct.unpack("!HHHH", pl[4:12])
        off = 12
        for _ in range(qd):
            l, off = name(off)
            out.add(b".".join(l))
            off += 4
        for _ in range(an + ns + ar):
            l, off = name(off)
            out.add(b".".join(l))
            typ, cls, ttl, rdlen = struct.unpack("!HHIH", pl[off : off + 10])
            off += 10
            if typ in (5, 12, 2):  # CNAME PTR NS
                l, _ = name(off)
                out.add(b".".join(l))
            off += rdlen
    except Exception:
        pass
    return out


def sni(pl):
    try:
        if pl[0] != 0x16 or pl[5] != 1:
            return None
        off = 9 + 2 + 32
        off += 1 + pl[off]
        off += 2 + struct.unpack("!H", pl[off : off + 2])[0]
        off += 1 + pl[off]
        end = off + 2 + struct.unpack("!H", pl[off : off + 2])[0]
        off += 2
        while off < end:
            t, l = struct.unpack("!HH", pl[off : off + 4])
            if t == 0:
                return pl[off + 9 : off + 4 + l]
            off += 4 + l
    except Exception:
        return None


files = sys.argv[1:]
names, ips, macs = set(), set(), set()
for f in files:
    for pkt in records(f):
        macs.update([pkt[0:6], pkt[6:12]])
        et, proto, src, dst, ports, pl = parse(pkt)
        if proto is None:
            continue
        for a in (src, dst):
            ip = ipaddress.ip_address(a)
            if not (ip.is_multicast or ip.is_unspecified or a == b"\xff" * 4):
                ips.add(a)
        if ports and 53 in ports or ports and 5353 in ports:
            names |= dns_names(pl)
        if proto == 6 and (s := sni(pl)):
            names.add(s)
macs = {m for m in macs if not m[0] & 1}
labels = {l for n in names for l in n.split(b".") if len(l) >= 4} - {
    b"local",
    b"arpa",
    b"_tcp",
    b"_udp",
    b"addr",
    b"in-addr",
    b"_services",
    b"_dns-sd",
}
print(
    "distinct names",
    len(names),
    "labels>=4",
    len(labels),
    "ips",
    len(ips),
    "macs",
    len(macs),
)
pub = [a for a in ips if ipaddress.ip_address(a).is_global]
lan = [a for a in ips if not ipaddress.ip_address(a).is_global]
print("ipv4 public", sum(len(a) == 4 for a in pub), "private/other", len(lan))
cookie = bytes.fromhex("2112a442")
tokens = {}
for l in labels:
    tokens[l] = "name-label"
for a in ips:
    tokens[a] = "ip-bin"
    if len(a) == 4:
        tokens[bytes(x ^ y for x, y in zip(a, cookie))] = "ip-xor(stun)"
        tokens[str(ipaddress.ip_address(a)).encode()] = "ip-text"
for m in macs:
    tokens[m] = "mac-bin"
    tokens[m.hex(":").encode()] = "mac-text"
    tokens[m.hex(":").upper().encode()] = "mac-text"
hits = Counter()
pat = re.compile(
    b"|".join(
        re.escape(t) for t in sorted(tokens, key=len, reverse=True) if len(t) >= 4
    )
)
for f in files:
    for pkt in records(f):
        et, proto, src, dst, ports, pl = parse(pkt)
        if et == 0x0806:
            continue
        if not pl:
            continue
        p = min(ports) if ports and min(ports) < 10000 else (-1 if ports else 0)
        kind = {6: "tcp", 17: "udp", 1: "icmp"}.get(proto, str(proto))
        for m in set(pat.findall(pl)):
            hits[(kind, p, tokens[m])] += 1
for k, v in sorted(hits.items(), key=lambda kv: -kv[1]):
    print(v, *k)

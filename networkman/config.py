from ipaddress import IPv4Network, IPv6Network, ip_network
from pathlib import Path

ROOT_DIR: Path = Path(__file__).parent.parent

OUTPUT_DIR: Path = ROOT_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = OUTPUT_DIR / "networkman.db"
# Wireshark's MAC vendor table, downloaded by the backend when it is missing.
MANUF_PATH: Path = OUTPUT_DIR / "manuf"

# Beyond these networks a flow's MAC is the next-hop router, not a device.
LAN_NETWORKS: tuple[IPv4Network | IPv6Network, ...] = (
    ip_network("192.168.8.0/24"),
    ip_network("fe80::/10"),
)

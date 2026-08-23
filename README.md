# NetworkMan

NetworkMan is a personal network traffic analyzer. It captures flows, stores
them in SQLite, enriches LAN devices with MAC vendor and reverse-DNS
information, and presents the results through a FastAPI backend and Astro
frontend.

## Features

- Live packet capture through NFStream
- SQLite storage for capture runs, flows, devices, IP addresses, and timestamps
- Device vendor lookup and reverse-DNS hostname refresh
- Flow activity, filtering, and live server-sent event updates
- Astro dashboard for capture status, flows, and device activity
- Optional device display names

## Requirements

- Python 3.14
- `uv` for Python dependencies
- Live capture: Linux and NFStream/Npcap-compatible packet capture support
- Frontend: Node.js 22.12 or newer and Bun; setup documentation recommends
  Node.js 24
- SQLite is built into the backend; no separate database server is required

NFStream live capture is disabled when it cannot load. The backend and
frontend can still use data already stored in SQLite.

## Installation

From the repository root:

```sh
uv sync
```

To install the backend without NFStream:

```sh
uv sync --no-group capture
```

Install and enable the configured repository hooks with:

```sh
uv tool install prek
prek install
```

Install the frontend dependencies:

```sh
cd frontend
bun install
```

## Usage

### Run the backend

On Linux, live capture needs elevated permissions:

```sh
sudo .venv/bin/fastapi dev
```

The API entry point is `networkman.backend.main:app`, and the backend listens
on `127.0.0.1:8000`.

### Run the frontend

```sh
cd frontend
bun astro dev
```

The frontend expects the backend at `http://127.0.0.1:8000`.

### Capture flows

Start a standalone capture worker:

```sh
sudo .venv/bin/python -m networkman.capture.worker <interface>
```

Replace `<interface>` with the interface name, for example `enp34s0`. Stop it
with `Ctrl+C`.

The dashboard also exposes capture start and stop controls when live capture is
available.

## Notebook use

The repository includes `networkman/read_output.ipynb` for exploratory flow
analysis. The notebook is a legacy/secondary tool: it currently refers to
`networkman.config.OUTPUT_FILEPATH`, which is not present in the current
SQLite-based implementation, and reads Parquet data. Verify and update it
before relying on it. The supported persisted data location is
`output/networkman.db`.

## Data and privacy

NetworkMan stores potentially identifying network data, including MAC addresses,
IP addresses, hostnames, device names, packet metadata, fingerprints, process
names, and requested server names.

- Do not commit `output/networkman.db`, vendor-table downloads, captures, or
  notebooks containing captured data.
- Review captures before sharing dashboards, notebooks, exports, screenshots,
  or database files.
- Use anonymized or synthetic addresses and device names for examples and
  public reports.
- Keep the database and enrichment files in `output/` private and restrict
  access to the host running NetworkMan.
- The backend downloads a Wireshark MAC vendor table to `output/manuf` and
  performs reverse-DNS lookups for recently seen LAN devices.

## Testing and validation

No test runner or test package script is configured in `pyproject.toml`, and
no test files are present in the current working tree. The frontend has a
configured production build:

```sh
cd frontend
bun run build
```

Python linting and formatting hooks are configured in `prek.toml`; hook
installation is documented above.

## Limitations

- Live capture is designed for Linux; NFStream can be unavailable on other
  platforms and may require Npcap or similar packet capture support.
- LAN classification is currently fixed to `192.168.8.0/24` and
  `fe80::/10` in `networkman/config.py`.
- Device hostnames depend on the network resolver and reverse-DNS
  configuration.
- The Wireshark vendor table is downloaded only when `output/manuf` is missing;
  vendor lookup may remain empty if downloading fails.
- Flows that are still open when a capture stops are not saved.
- The existing notebook still reflects a previous Parquet workflow and needs
  adaptation to SQLite.

## License

This project is licensed under the GNU Affero General Public License v3. See
`LICENSE`.
# How to set up this project

This describes how to set up this project for development.

General instructions are not available yet, and will come later.

## Frontend

### Requirements

- Node.JS version 24
- [Bun](https://bun.com/docs)

### Installation

1. Clone the repository
2. `cd frontend`
3. Run `bun install` to install the frontend dependencies

### Run frontend server

1. `cd frontend`
2. Run `bun astro dev` to start the development server

## Backend

## Requirements

- [UV package manager](https://docs.astral.sh)
- [ruff](https://github.com/astral-sh/ruff) (`uv tool install ruff`)
- [prek](https://github.com/j178/prek) (`uv tool install prek`)
- [lychee](https://github.com/lycheeverse/lychee) (`uv tool install lychee`)
- Linux PC (For NFStream capture). On other machines the backend and frontend still run, with live capture disabled.

### Installation

1. Clone the repository
2. `uv sync` (use `uv sync --no-group capture` to skip NFStream)
3. `prek install` to install the prek hooks.

### Do a first capture

1. Start a capture on an interface with `sudo .venv/bin/python -m networkman.capture.worker enp34s0`, replacing `enp34s0` with the interface name.
2. Stop the capture with `Ctrl+C`.

### Run backend server

1. Run `sudo .venv/bin/fastapi dev` to start the backend as root.
2. The database in `output/` will be owned by root. Keep running the backend this way, or change ownership of the files in `output/` after it stops.
3. On its first start, the backend downloads Wireshark's MAC vendor table to `output/manuf`. If the download fails, the Vendor column stays empty and the backend tries again on its next start. Delete the file and restart to get a newer table.
4. Every 10 minutes the backend looks up the hostname of each device seen in the last 30 minutes, with a reverse DNS lookup of its IPv4 address. The router answers these for its DHCP clients. To check, run `dig -x` with the IPv4 address of one of your devices, for example `dig -x 192.168.8.185`. If that returns no name:
   - With AdGuard Home on a GL.iNet router, open AdGuard Home's settings, go to Settings > DNS settings, and enter `127.0.0.1:53` under "Private reverse DNS servers". Keep "Use private reverse DNS resolvers" turned on. Without this, AdGuard Home can send the lookup to your ISP's DNS server, which does not know your devices.
   - A device that sent no hostname when it got its address has no name in DNS. Names you set yourself on the router's Clients page are not in DNS either.

   NetworkMan does not store its own lookups as flows.

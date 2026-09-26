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
- Linux PC (For NFStream capture)

### Installation

1. Clone the repository
2. `uv sync --group backend`
3. `prek install` to install the prek hooks.

### Do a first capture

1. Active the virtual environment
2. Edit `SOURCE` in `networkman/main.py`. You can either set a .pcap file, or a network interface.
3. `uv run networkman.main.py`. Network interface capture requires elevated permissions, .pcap file does not.
4. Stop live capture with `Ctrl+C`SOURCE

### Run backend server

1. Active the virtual environment
2. `uv run fastapi dev`

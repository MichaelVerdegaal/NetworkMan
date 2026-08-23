# NetworkMan Frontend

This directory contains the Astro dashboard for the NetworkMan backend.

## Requirements

- Node.js 22.12 or newer (Node.js 24 is recommended in project setup)
- Bun

The Astro configuration uses the Node standalone adapter.

## Installation

```sh
bun install
```

## Development

Start the FastAPI backend first:

```sh
sudo .venv/bin/fastapi dev
```

Then start the frontend:

```sh
bun astro dev
```

The frontend connects to `http://127.0.0.1:8000`.

## Commands

| Command | Action |
| --- | --- |
| `bun install` | Install dependencies |
| `bun astro dev` | Start the development server |
| `bun run build` | Build the production site |
| `bun run preview` | Preview the production build |

See the repository root `README.md` for capture setup, data storage, privacy,
and project limitations.

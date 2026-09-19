# How to set up this project

This describes how to set up this project for development.

General instructions are not available yet, and will come later.

## Requirements

### Backend

- [UV package manager](https://docs.astral.sh)
- [ruff](https://github.com/astral-sh/ruff) (`uv tool install ruff`)
- [prek](https://github.com/j178/prek) (`uv tool install prek`)
- [lychee](https://github.com/lycheeverse/lychee) (`uv tool install lychee`)
- Device running a Linux OS

### Frontend

- Node.JS version 24
- [Bun](https://bun.com/docs)

## Steps

### Backend

1. Clone the repository
2. Run `prek install` to install the hooks which run each `git commit`.
3. Run `uv sync` to create a virtual environment and install dependencies
4. TODO: once application develops more.

### Frontend

1. Clone the repository
2. Run `bun install` to install the frontend dependencies
3. Run `bun astro dev` to start the development server

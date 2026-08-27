# How to set up this project

## General use

### Requirements

- [UV package manager](https://docs.astral.sh)
- Device running a Linux OS

### Steps

1. Clone the repository
2. Run `uv sync --no-dev` to create a virtual environment and install dependencies
3. TODO: once application develops more.

## Development

### Requirements

- [UV package manager](https://docs.astral.sh)
- [ruff](https://github.com/astral-sh/ruff) (`uv tool install ruff`)
- [prek](https://github.com/j178/prek) (`uv tool install prek`)
- [lychee](https://github.com/lycheeverse/lychee) (`uv tool install lychee`)
- Device running a Linux OS

### Steps

1. Clone the repository
2. Run `prek install` to install hooks which run each `git commit`.
3. Run `uv sync --dev` to create a virtual environment and install dependencies
4. TODO: once application develops more.

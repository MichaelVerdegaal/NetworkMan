# Plan: Device and flow interactions

Status: complete Goal: Let users inspect recent flow peers for a LAN device in a Drawer and navigate from a flow endpoint back to that device. Add MAC-based flow filtering while resolving device identity from LAN IP ownership, not from raw endpoint MACs that may represent a router.

## Context

- `networkman/backend/main.py:27-77` -- `/flows` currently accepts `start` and `end`; `/devices` returns known LAN devices.
- `networkman/backend/schemas.py:5-30` -- flow records expose raw endpoint MAC/IP values; device records expose MAC and associated IPs.
- `networkman/db/queries.py:9-58` -- flow queries are newest-first, date-filterable, and limited to 100; device addresses are eager-loaded for device queries.
- `networkman/db/models.py:66-139` -- `DeviceAddress` records historical LAN IP ownership; flow comments warn raw endpoint MAC identifies a device only for LAN endpoints.
- `networkman/main.py:143-154` -- ingestion records device ownership only for non-group LAN addresses.
- `frontend/src/components/Table.astro:13-111` -- shared table fetches data server-side and renders serializable column metadata; it has no row-action or link renderer today.
- `frontend/src/pages/devices.astro:1-31` and `frontend/src/pages/flows.astro:1-60` -- current device and flow tables use the shared component.
- `frontend/src/components/Navigation.astro:1-28` -- frontend navigation uses ordinary links.
- `frontend/package.json:3-22` -- `accessible-astro-components` is declared at `^5.8.0`; `bun run build` is available, with no configured test/lint/typecheck script.
- User-provided Drawer documentation -- Drawer uses a unique trigger ID and supports a default content slot.
- No automated test suite or applicable `AGENTS.md` was found in the repository review.

## Decisions

- The Drawer lists unique peers observed in flows involving the selected device; it does not claim those peers are physically attached to the device. (user)
- Link only endpoints resolvable to a known LAN device through the IP-to-device association; do not link remote next-hop MACs. (assumed)
- The Drawer is based on flows returned by the existing API, which is currently capped at the latest 100 records; present this as recent observed peers, not a complete history. (assumed)
- Use `/devices?mac=<address>` as the deep link to select/open a device Drawer, and `/flows?mac=<address>` as the backend flow filter. (assumed)

## Phases

### 1. Add MAC-aware flow queries [x]

Agent: pragmatic-coder Files: `networkman/db/queries.py`, `networkman/backend/main.py`, `networkman/backend/schemas.py`, `tests/test_queries.py` Change: Add an optional `mac` filter to `GET /flows`, matching either endpoint to the selected device through `DeviceAddress` and the corresponding flow IP. Keep existing date bounds, newest-first ordering, and 100-row limit. Expose nullable resolved source/destination device MAC values for links, based on the LAN IP association at the flow observation time; preserve existing raw MAC fields. Add focused standard-library `unittest` coverage for matching either direction, excluding unrelated/remote endpoints, and composing with date bounds. Interface: `GET /flows?mac=<MAC>&start=<timestamp>&end=<timestamp>`; each flow adds nullable `src_device_mac` and `dst_device_mac` fields. Verify: `uv run python -m unittest discover -s tests` (5 tests passed) Budget: about 100 changed lines

### 2. Add device peer Drawers [x]

Agent: pragmatic-coder Files: `frontend/src/components/Table.astro`, `frontend/src/pages/devices.astro`, `frontend/src/pages/api/flows.ts` Change: Add opt-in row-action support to the shared table and use it on Devices to render an accessible per-device trigger and matching Drawer. Load peers on demand through a same-origin Astro endpoint that forwards the MAC-filtered request to the backend; the browser cannot use the server-only `127.0.0.1:8000` URL. Deduplicate peer endpoints and show a clear empty/loading state. Read the `mac` page query parameter so a deep-linked device opens its Drawer; keep ordinary device table behavior unchanged when no MAC is selected. Verify: `bun run build` from `frontend` (passed); browser-tested row action and `?mac=` deep link with the local capture database. Budget: about 120 changed lines

### 3. Link flow endpoints to devices [x]

Agent: pragmatic-coder Files: `frontend/src/components/Table.astro`, `frontend/src/pages/flows.astro` Change: Add opt-in cell-link rendering to the shared table. Make source/destination device cells link to `/devices?mac=...` only when the backend supplies a resolved device MAC; leave unresolved endpoints as plain text. Preserve the raw MAC display and existing date-filter behavior. Verify: `bun run build` from `frontend` (passed); browser-tested a resolved endpoint link to the matching Drawer and an unassociated non-LAN endpoint remaining unlinked. Budget: about 70 changed lines

Implementation note: the shared table uses `linkKey` for resolved device MACs and `rowAction` for accessible action buttons. Drawer peer fetches use `frontend/src/pages/api/flows.ts` because the browser cannot access the table's server-only backend URL.

## Out of scope

- Discovering actual Wi-Fi association, switch-port, or router topology data.
- Changing the existing 100-flow API limit or adding historical pagination.
- Filtering flow peers by the selected date range in the Drawer.
- Making arbitrary flow fields clickable or changing the table's general visual design.

## Stop and ask if

- A flow's endpoint IP has overlapping or ambiguous device-ownership intervals at its observation time; leave it unresolved rather than choose a device.
- Drawer trigger wiring in the installed component package does not work with the per-row action pattern described in its documentation.
- The UI needs a complete peer history rather than peers from the existing bounded recent-flow response.

## Log

- 2026-10-16 research: confirmed the current API/data contracts and frontend table constraints; user selected observed flow peers as Drawer contents.
- 2026-10-16 phase 1: backend query tests passed; Ruff lint and formatting passed on changed Python files.
- 2026-10-16 phase 2: frontend build passed; clicked a device row action and verified 16 observed peers, then verified a `?mac=` URL opens the matching Drawer.
- 2026-10-16 phase 3: frontend build passed; verified a resolved endpoint links to its device and an unassociated endpoint remains plain text.
- 2026-10-16 phase 1: added MAC filtering and timestamp-aware, unambiguous endpoint resolution; backend tests pass.

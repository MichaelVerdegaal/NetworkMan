# Live capture brief

Instructions for a coding agent. Build the stages in order. Each stage leaves the app working, so stop after any stage and check it. Do not add features, endpoints, props or files beyond what is listed. If a step does not work as described, stop and report it. Do not work around it.

Repo state: commit `781713e` (main). Background: `notes/2026-10-17-live-capture-research.md`. This brief is not a tested patch. Only the parts marked **Verified** were run (2026-10-17, NFStream 6.6.0, Python 3.14 from `uv sync`, FastAPI 0.141.1, Astro 7.3.8, `@astrojs/node` 11.1.7).

## Decisions (from M, 2026-10-17)

- Capture only from a network interface. The UI has no pcap option. A pcap stays only as a test fixture.
- A flow counts in a minute when it is recorded into the database, that is, after it expired. Store a `recorded_at` timestamp and bucket on it.
- Store bytes, packets, and all NFStream layer-7 fields. `n_dissections=20`.
- Store the process name and pid (`system_visibility_mode=1`). The backend runs as root anyway.
- Keep committing `output/networkman.db`. Merge the two pcaps into one and anonymize it, including names inside packets (stage 6).
- New Capture page, placed before Devices in the navbar.
- Flows still active when Stop is pressed are lost. That is accepted.
- Live updates use SSE.
- No Docker for now. No separate capture container.
- Not answered: sparkline heights or plain on/off. Default used here: heights from the flow count, `·` for a minute without flows.

## What was verified

1. **Stop by SIGINT works.** A non-daemon worker started with `multiprocessing.get_context("spawn")` called `os.setsid()` and iterated `NFStreamer` on `lo`. `os.kill(pid, SIGINT)` ended it in 0.25 s with exit code 0. The meter and system-visibility processes were gone afterwards. NFStream caught the `KeyboardInterrupt` itself, so the `for` loop just ended and the worker's `finally` ran.
2. **Active flows are lost on stop.** A connection that was still open at stop never appeared.
3. **Quiet interface stall.** On `lo`, two of three finished connections never came out, because no later packet moved NFStream's clock past `idle_timeout`. On a home LAN there is normally background traffic, so this is smaller, but the UI must not promise "instant".
4. **Process names work for sockets that live longer than about 100 ms.** A Python client that held its socket for 1 s got `system_process_name='python'` and its pid. Five short `curl` requests got `''` and `-1`.
5. **SSE passes through an Astro endpoint without buffering.** FastAPI `EventSourceResponse` → Astro endpoint returning `new Response(upstream.body)` → built Node standalone server → `curl -N`. Events arrived once a second, on time. When the client disconnected, FastAPI's generator got `CancelledError` (the `signal: request.signal` in the proxy fetch carries the disconnect upstream).
6. With `n_dissections=20`, the committed pcaps give app names and server names (511 and 1295 flows; DNS, TLS, STUN, HTTP, QUIC, mDNS, SSDP). Today's `n_dissections=1` is why these fields were weak.

## Stage 1: ingest module and schema

### `networkman/db/models.py`

Add `CaptureRun`:

| Column       | Type                            | Notes                                                                         |
| ------------ | ------------------------------- | ----------------------------------------------------------------------------- |
| `id`         | int, primary key, autoincrement |                                                                               |
| `interface`  | str                             |                                                                               |
| `pid`        | int or null                     | Worker pid. Because of `setsid()` it is also the process group id.            |
| `status`     | str                             | `CheckConstraint("status IN ('running', 'stopped', 'interrupted', 'error')")` |
| `error`      | str or null                     |                                                                               |
| `started_at` | `UTCDateTime`                   |                                                                               |
| `stopped_at` | `UTCDateTime` or null           |                                                                               |
| `flow_count` | int, default 0                  |                                                                               |
| `settings`   | str                             | JSON of the NFStreamer arguments used                                         |

Change `Flow`:

- Replace the composite primary key with `id: Mapped[int] = mapped_column(primary_key=True)`. Keep the `src_ip`/`dst_ip` foreign keys and the index on `first_seen`.
- Add `capture_run_id` (foreign key to `capture_runs.id`), `nfstream_id` (int), and `UniqueConstraint("capture_run_id", "nfstream_id")`. NFStream's `id` restarts at 0 every run.
- Add `recorded_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)`.
- Add these NFStream fields, with the same names: `ip_version`, `bidirectional_duration_ms`, `bidirectional_packets`, `bidirectional_bytes`, `src2dst_packets`, `src2dst_bytes`, `dst2src_packets`, `dst2src_bytes`, `application_name`, `application_category_name`, `application_is_guessed`, `application_confidence`, `requested_server_name`, `client_fingerprint`, `server_fingerprint`, `user_agent`, `content_type`, `system_process_name`, `system_process_pid`.
- Store `application_confidence` as the `FlowApplicationConfidence` name, as `main.py` does today.

`init_db()` does not alter existing tables. Delete `output/networkman.db` (and `-shm`/`-wal`) and let `init_db()` create it again. The 569 old flows are lost; the new database fills from live captures. Commit the new, empty database.

Extend `FlowSchema` in `networkman/backend/schemas.py` with `id`, `capture_run_id`, `recorded_at` and the new fields. Add `CaptureRunSchema` with all `CaptureRun` columns except `pid` and `settings`.

### `networkman/capture/ingest.py` (new)

Move `is_lan_address`, `is_group_address`, `note_seen` and `upsert_seen` out of `networkman/main.py` unchanged. Add:

```python
def write_batch(session: Session, run_id: int, flows: list[NFlow]) -> None:
    """Write one batch of expired flows, with their addresses and devices."""
```

It does what the loop and the final `with SessionFactory.begin()` block in `main.py` do today, for one batch: addresses first (`on_conflict_do_nothing`), then devices and device addresses (`upsert_seen`), then the flows. Every flow in the batch gets the same `recorded_at = datetime.now(UTC)` and the `capture_run_id`. It also adds `len(flows)` to `capture_runs.flow_count`. Do not build a Polars DataFrame.

Delete `networkman/main.py` and `networkman/list_adapters.py` (stage 3 moves the adapter listing to the API). Remove `OUTPUT_FILEPATH` from `config.py`. Leave `read_output.ipynb` alone; it already reads a file that nothing writes.

### `networkman/capture/streamer.py`

Remove the pcap branch and the `max_nflows` argument. New defaults: `n_dissections=20`, `idle_timeout=10`, `active_timeout=60`, `n_meters=1`, `system_visibility_mode=True`, and always `max_nflows=0`. Keep `n_meters=1`: one meter sees every packet, so its clock keeps moving.

### Test

`tests/test_ingest.py`: read `output/capture.pcap` with `NFStreamer(source=..., n_dissections=20, system_visibility_mode=0)` (a pcap needs the visibility mode off), write it with `write_batch` into a temporary database, and check the flow count and that some rows have `application_name` and `requested_server_name`. This is the only place a pcap is read.

## Stage 2: capture worker

### `networkman/capture/worker.py` (new)

**Verified** shape (the test version wrote to a file instead of the database):

```python
def run_capture(run_id: int, interface: str) -> None:
    """Capture flows from an interface until SIGINT, in its own process."""
    os.setsid()
    status: str = "stopped"
    error: str | None = None
    batch: list[NFlow] = []
    last_write: float = time.monotonic()
    try:
        streamer: NFStreamer = init_streamer(interface)
        for flow in streamer:
            batch.append(flow)
            if len(batch) >= 200 or time.monotonic() - last_write >= 1:
                with SessionFactory.begin() as session:
                    write_batch(session, run_id, batch)
                batch.clear()
                last_write = time.monotonic()
    except KeyboardInterrupt:
        pass  # SIGINT arrived during a database write, not inside NFStream
    except Exception as exc:  # the run row must record why it died
        status, error = "error", repr(exc)
    finally:
        with SessionFactory.begin() as session:
            if batch:
                write_batch(session, run_id, batch)
            finish_run(session, run_id, status, error)
```

`finish_run` sets `status`, `error` and `stopped_at`. Put it in `ingest.py`.

Note: a batch is written when the next flow arrives after 1 s, not on a timer. On a busy LAN that is fine.

Add a `__main__` block so the worker can be tested from a terminal before the API exists: `sudo .venv/bin/python -m networkman.capture.worker enp34s0` creates a run row, starts `run_capture` in a spawned process as stage 3 does, and waits on `join()`. Because of `setsid()`, Ctrl+C reaches only this parent, so catch `KeyboardInterrupt` there and send `SIGINT` to the worker's pid.

## Stage 3: API

### `networkman/backend/capture.py` (new): capture manager

A small class held in `app.state.capture`, created in the lifespan.

- `start(interface)`: under an `asyncio.Lock`. If a worker is alive, return the current status. Otherwise check that `interface` is in the adapter list (else 422), insert a `capture_runs` row (`status="running"`, settings JSON), start `mp.get_context("spawn").Process(target=run_capture, args=(run_id, interface), daemon=False)`, store its pid in the row.
- `stop()`: under the lock. `os.kill(pid, SIGINT)`, then `await asyncio.to_thread(process.join, 10)`. If still alive, `os.killpg(pid, SIGKILL)` and mark the run `interrupted`.
- Lifespan startup: for every row with `status="running"`, try `os.killpg(row.pid, SIGINT)` (ignore `ProcessLookupError`), then mark it `interrupted`. This catches a worker left behind when the API was killed hard. Lifespan shutdown: `await stop()`.

Run uvicorn with one worker. `fastapi dev` reloads stop the capture through the lifespan shutdown; that is expected.

### Routes in `networkman/backend/main.py`

| Route                            | Returns                                                                                                                                    |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `GET /interfaces`                | `{"interfaces": [{"name", "ips"}]}` from `ifaddr.get_adapters(include_unconfigured=False)`                                                 |
| `GET /capture/status`            | `{"running": bool, "run": CaptureRunSchema \| null}` (the latest run)                                                                      |
| `POST /capture/start`            | body `{"interface": str}`, returns the status                                                                                              |
| `POST /capture/stop`             | returns the status                                                                                                                         |
| `GET /capture/events`            | SSE, see below                                                                                                                             |
| `GET /flows/activity?minutes=60` | `{"end": <start of current minute, UTC>, "counts": [int, ...]}`, oldest first, last entry is the current minute, bucketed on `recorded_at` |

`GET /capture/events` (`response_class=EventSourceResponse`, `from fastapi.sse import EventSourceResponse, ServerSentEvent`). A loop that every second, in `asyncio.to_thread`, reads:

- flows with `id > last_id`, oldest first, at most 100. Each is sent as `ServerSentEvent(event="flow", id=str(flow.id), data=FlowSchema...)`.
- the status. Send `event="status"` once at connect and again whenever `running`, `run.id` or `run.status` changes, so two open tabs agree.

`last_id` starts from the `Last-Event-ID` header when present, else from `max(flows.id) - 20` so the page shows the last 20 flows right away. FastAPI sends a keep-alive comment every 15 s by itself.

### Running it

Capture needs root (raw sockets), and the process names need root too. Run the backend as root: `sudo .venv/bin/fastapi dev`. The database then belongs to root; keep running it this way, or `chown` the `output/` files back after.

Check with curl: start, `curl -N localhost:8000/capture/events`, stop.

## Stage 4: frontend wiring

- `frontend/src/backend.ts` (new): `export const BACKEND_URL = "http://127.0.0.1:8000";`. Use it in `Table.astro` instead of the hard-coded URL.
- `frontend/src/pages/api/capture/[action].ts` (new, `prerender = false`): `POST` forwards to `${BACKEND_URL}/capture/${action}` for `start` and `stop` only (else 404), passing the JSON body and returning the backend's status code and body.
- `frontend/src/pages/api/capture/events.ts` (new). **Verified:**

```ts
import type { APIRoute } from "astro";
import { BACKEND_URL } from "../../../backend";

export const prerender = false;

export const GET: APIRoute = async ({ request }) => {
  const upstream = await fetch(`${BACKEND_URL}/capture/events`, {
    signal: request.signal,
    headers: { "Last-Event-ID": request.headers.get("Last-Event-ID") ?? "" },
  });
  return new Response(upstream.body, {
    headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" },
  });
};
```

(The verified version had no `Last-Event-ID` forwarding; only drop the header when it is empty.)

- `Navigation.astro`: add `{ endpoint: "/capture", text: "Capture" }` before Devices.

## Stage 5: Capture page and its components

### `frontend/src/pages/capture.astro` (new, `prerender = false`)

Frontmatter fetches `/interfaces`, `/capture/status` and `/flows/activity?minutes=60`, so the first render is correct without a flash. The page has:

1. `<CaptureControl>`: an interface `<select>` (default `enp34s0` when present), one Start/Stop button, and a status line: `<ascii-spinner>` plus text such as "capturing on enp34s0 since 14:02, 312 flows" or "stopped".
2. `<FlowSparkline>`: the last 60 minutes.
3. A list of the latest 20 flows (time, src, dst, protocol, application, server name, process). A plain list, not the DataTable.
4. One line of help text: "Flows appear after they go quiet (about 10 s) or every 60 s for long connections. Flows still open when you press Stop are not saved."

### `<capture-control>` custom element (in `CaptureControl.astro`)

Same pattern as `DateRangeInput.astro`.

- Button click: `POST /api/capture/start` with `{interface}` or `/api/capture/stop`, then render the status from the response. Disable the button while the request runs.
- One `EventSource("/api/capture/events")`. `status` events update the button, the status line and the spinner. `flow` events prepend to the list (keep 20) and call `sparkline.add(flow.recorded_at)`.
- Close the `EventSource` on `visibilitychange` to hidden and open it again when visible. Over HTTP/1.1 a browser allows 6 connections per host, shared by all tabs.

### `AsciiSpinner.astro`: `<ascii-spinner>`

Use `mount()` from `ascii.rest` (0.2.1 is installed; its `mount(el, piece, options)` takes a piece object and handles `prefers-reduced-motion` and hidden tabs). Pass a one-row piece of your own:

```ts
const FRAMES: string[] = ["█······", "·█·····", "··█····", "···█···", "····█··", "·····█·", "······█",
  "·····█·", "····█··", "···█···", "··█····", "·█·····"];
const scanner = {
  meta: { name: "scanner", category: "ui", note: "one block sweeping a row", cols: 7, rows: 1, fps: 12 },
  default: () => (t: number) => FRAMES[Math.floor(t * 12) % FRAMES.length],
};
```

Start on the `active` attribute, call the returned stop function when it is removed. Show nothing (or `·······`) when stopped. The glyphs get `aria-hidden="true"`. The text next to it sits in a `role="status"` element that changes only when the capture starts or stops. Avoid braille spinners: Paper Mono has no braille glyphs.

### `FlowSparkline.astro`: `<flow-sparkline>`

Do not use the ascii.rest sparkline piece: it draws 0 as `▁`, the same as a small count.

- Props: `end` and `counts` from `/flows/activity`, written as `data-*` attributes.
- One cell per minute, newest on the right. `·` for 0. For a count `c >= 1`: `"▁▂▃▄▅▆▇█"[Math.round(7 * Math.log(c) / Math.log(max))]` with `max` the largest count in the window (use `▁` when `max` is 1).
- Draw the current minute in a secondary colour; it is still filling.
- `add(recordedAt)`: increment the cell of that minute. A `setInterval` checks every 10 s whether the minute changed and shifts the window.
- `role="img"` and an `aria-label` such as "flows in 23 of the last 60 minutes, at most 412 in one minute", updated once a minute.
- 60 characters do not fit a phone screen; let only the strip scroll horizontally (`overflow-x: auto`).

## Stage 6: one anonymized pcap fixture, names included

Independent of stages 1 to 5, and the biggest single stage. Rough guess: 1.5 to 3 days, against half a day for an addresses-only version. Do it last.

Goal: one file, `tests/data/capture.pcap`, from which nobody can recover a MAC, an IP, a hostname, a device name, a cookie or a device id of M's network, while NFStream still produces the same flows from it.

Tool: a stdlib-only script `tests/data/make_fixture.py`. No new dependency. Fixed random seed, so two runs give the same bytes.

### What the two pcaps contain (measured 2026-10-17)

Both are classic pcap, little-endian, microseconds, Ethernet, snaplen 262144, no truncated packets, no VLAN tags. 40,958 packets: IPv4 40,520, ARP 420, IPv6 18. No DHCP, NBNS or LLMNR. Where private data sits:

| Where                                                            | What                                                                                                                                                                                                                 |
| ---------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| TCP 80 to the router (408 requests), 8080/8081/8082 to LAN hosts | Admin UI and API traffic. Request headers include `Cookie` (408), `Referer`, `Origin`. Bodies are JSON with client MACs, IPs and hostnames. 24 responses are gzip, so the text inside is invisible to a byte search. |
| UDP 53                                                           | Query and answer names; A records hold IPs.                                                                                                                                                                          |
| UDP 5353 (mDNS)                                                  | Instance names (often device names), TXT records.                                                                                                                                                                    |
| UDP 1900 (SSDP)                                                  | `LOCATION` URLs with LAN IPs, `USN` with device UUIDs.                                                                                                                                                               |
| UDP high ports, some TCP 443 (STUN)                              | `XOR-MAPPED-ADDRESS`: the public IP, XORed with `0x2112A442`.                                                                                                                                                        |
| TCP 443                                                          | TLS ClientHello SNI (115), plaintext TLS 1.2 certificates with names.                                                                                                                                                |
| UDP 443 (QUIC)                                                   | 37 Initial packets. The SNI is encrypted, but with keys anyone can derive from the packet, and nDPI does exactly that. A byte search cannot see it.                                                                  |
| ICMP                                                             | Error messages that carry the IP and UDP header of the packet that caused them, plus a DNS query.                                                                                                                    |
| Anywhere                                                         | 442 packets contain a UUID.                                                                                                                                                                                          |

A scan for leftover tokens (below) found the original names, IP text, MAC text and STUN-encoded IPs in all of these.

### Method

1. **Merge.** Write all records of both files, sorted by timestamp. They do not overlap in time (2026-09-12 and 2026-10-03).
2. **Collect tokens** from the original packets:
    - unicast MACs (Ethernet headers), as 6 bytes and as `aa:bb:..` text in lower and upper case;
    - unicast IPs (IP headers), as 4 or 16 bytes, as dotted text, and for IPv4 also XORed with `21 12 a4 42` (STUN);
    - names: DNS and mDNS question and answer names (follow compression pointers), CNAME/PTR/SRV targets, and TLS SNI. Use the full dotted name, every label of 4 or more characters, and every label of 3 characters with its length byte in front (`\x03kpn`), which is how it appears in DNS wire format;
    - UUIDs, by `UUID_RE` over every payload.
3. **Map each token to a pseudonym of the same length.** Same length keeps every IP, UDP and TCP length, offset and sequence number valid.
    - MAC: keep the first 3 bytes (the vendor OUI, useful for device identification later), random last 3.
    - IPv4: replace each octet with a random number with the same digit count, so dotted text keeps its length. `192.168.8.x` keeps its `192.168.8.` prefix (the LAN logic in `config.py` needs it), `.1` and `.255` stay. Public addresses must stay public; draw again if not.
    - IPv6 (18 packets): keep `fe80::` and multicast prefixes, random rest.
    - Name labels: random lowercase letters of the same length. Keep the last label (`com`, `nl`) and these labels: `www`, `local`, `arpa`, `in-addr`, `ip6`, `_tcp`, `_udp`, `_services`, `_dns-sd`.
    - UUID: random UUID.
4. **Replace in the whole frame**, from byte 0, longest tokens first, one combined regex. This covers headers, ARP, DNS answers, ICMP-embedded headers, SSDP, HTTP, certificates and STUN with one rule. A 4-byte IP that matches by chance inside ciphertext gets changed too; that is harmless.
5. **Blank what a byte search cannot see**, overwriting with spaces or zeros at the same length:
    - HTTP on TCP 80, 8080, 8081, 8082: in a segment that starts with a method or `HTTP/1.`, keep the start line and header names, blank the values of `Cookie`, `Set-Cookie`, `Authorization`, `Referer` and `Origin`, blank the query string after `?`, and blank everything after the first `\r\n\r\n`. Blank every other segment on those ports completely. `Host`, `User-Agent` and `Content-Type` stay (after token replacement), so nDPI still fills those fields.
    - QUIC Initial packets (UDP 443, first byte `& 0xF0 == 0xC0`): parse the long header (version, DCID, SCID, token, length) and replace the protected payload after it with random bytes. nDPI then still sees QUIC, but no SNI.
    - mDNS TXT record data: replace each string with `x` characters of the same length.
6. **Recompute checksums**: IPv4 header, TCP, UDP (leave an IPv4 UDP checksum of 0 as 0), ICMP, ICMPv6, and the IPv4 header inside ICMP errors.

### Acceptance checks (put them in `tests/test_fixture.py`, skipped when the original pcaps are gone)

1. **No leftovers.** Collect the tokens from the originals as in step 2 and scan `tests/data/capture.pcap`: zero hits. A working scanner for names, IPs, STUN IPs and MACs is in `notes/2026-10-17-pcap-leak-scan.py` (run on 2026-10-17 against the originals; add UUIDs). Note that it cannot see inside gzip or QUIC, which is why step 5 blanks those.
2. **Same flows.** NFStream with `n_dissections=20` on the merged, unmodified file and on the fixture gives the same flow count and the same `protocol` and `application_name` per flow, except where the name drove the classification: QUIC flows lose their server name, and name-based app labels (such as a specific Google service) may fall back to the generic protocol. Report how many changed.
3. **Stable.** Two runs give identical files.

Then point the stage 1 test at `tests/data/capture.pcap`, delete `output/capture.pcap` and `output/capture_large.pcap`, and keep the originals somewhere outside the repo in case the script needs a fix later.

Limits that stay: packet sizes, timing and the order of connections are unchanged, so traffic patterns are still visible. Encrypted contents are untouched (nobody can read them anyway).

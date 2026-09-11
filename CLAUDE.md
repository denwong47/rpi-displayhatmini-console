# rpi-displayhatmini-console

A Python app that drives a Pimoroni Display HAT Mini on a Raspberry Pi, rendering
rotating "panels" (clock, network status, ...) to the small screen. Async, built
on Pydantic models used as the extension mechanism (not just data validation).

## Core architecture: two protocol classes

The app is built around two Pydantic `BaseModel` classes that act as protocols
(abstract base classes with a public/private method split). Both live under
`src/rpi_displayhatmini_console/` and are the main extension points — new
panels or new physical devices are added by subclassing one of these.

### `CanGenerateFrame` (`frame/protocols.py`)

Anything that can draw content onto a `DisplayFrame` (a PIL `Image`, aliased in
`frame/common.py`). Subclasses implement:

- `def context(self) -> AsyncContextManager[None]` — **instance**-scoped async
  context manager (unlike `CanDisplayFrame.context()`, which is a classmethod).
  Entered once for the lifetime of the frame generator, separately from the
  per-cycle `update`/`render` calls, so a panel can start/stop background
  tasks it owns (e.g. `NetworkFrame`'s ping monitors, below). Defaults to a
  no-op (`contextlib.asynccontextmanager` that just `yield`s), so panels don't
  need to override it unless they actually own background state.
- `async def update(self)` — mutate internal state (e.g. re-read the clock,
  re-check network interfaces). Called once per display cycle before render.
  This is distinct from `context()`: `update` runs every cycle and is
  timeout-bounded by the caller (see `CanDisplayFrame.display()` below);
  `context()` runs once and owns anything long-lived/background.
- `def _render(self, *, frame)` — draw onto the given frame in place.

Public API built on top of those hooks:

- `render(frame=None)` — calls `_render`, creating a frame via `frame.common.new_frame()`
  if none is given. This is what callers use; `_render` is the override point.
- `compose(*others, name=...)` / `compose_flat(*others, name=...)` — combine
  multiple generators into a `CompositeFrame` (flat version merges nested
  composites instead of nesting them).

`CompositeFrame` is itself a `CanGenerateFrame` whose `members: list[CanGenerateFrame]`
are updated concurrently (`asyncio.gather`) and rendered in sequence onto the
same frame. It also overrides `context()` to enter every member's context via
an internal `AsyncExitStack`, so composing frame generators composes their
background-task lifecycles too. This is how multiple panels get combined into
one screen — `__main__.py` wraps `ClockFrame` + `NetworkFrame` in a
`CompositeFrame` named `"displayhat-mini-panel"`.

Every `CanGenerateFrame` has a required `name: str` field (used for
identification/debugging/logging).

**Implementations so far:**
- `panels/clock/frame.py::ClockFrame` — draws time (blinking colon) + date,
  centered, using `FontPalette.CLOCK_FACE` / `CLOCK_DATE`. `update()` is a
  no-op (state comes from `datetime.now()` at render time). No `context()`
  override — nothing background to run.
- `panels/network/frame.py::NetworkFrame` — renders two sections:
  - **"Interfaces"** — one row per configured interface (`config.NET_INTERFACES`),
    label (interface name) + value (its IP, live via `utils.interfaces.get_ip_addresses()`
    in the `ip_addresses` property, read at render time).
  - **"Connectivity"** — one row per configured health-check host
    (`config.PING_HOSTS`), label (host) + value (avg/max latency in ms, or
    "unreachable"), derived from `ping_history[host].summary`.

  Each row is drawn via the private `_draw_row()` helper: the label in
  `FontPalette.LABEL_TECHNICAL` (blue, constant-width ShareTechMono), then the
  value immediately after it (offset by the label's measured
  `ImageText.Text.get_length()` plus `LABEL_VALUE_GAP`) in the existing
  `FontPalette.BODY_TECHNICAL` (grey). `_draw_title()` draws each section
  heading in `FontPalette.TITLE`. Both loops stop (and log a warning) if a row
  would exceed the frame height.

  `update()` is a no-op — interfaces/pings aren't polled per-cycle. Instead,
  `context()` starts one background `asyncio.Task` per host in `ping_history`
  running `utils.ping.recurring_ping_host()` forever, writing each result into
  `self.ping_history[host]`; tasks are cancelled and awaited on exit. `_render`
  only ever reads the latest cached `PingResponse` — it never blocks on the
  network.

  `ping_history: dict[IPvAnyAddress, PingResponse]` is pre-populated (via
  `default_factory`) with every host from `config.PING_HOSTS` mapped to
  `PingResponse.empty(host)`, specifically so its *keys* never change after
  construction — only the background tasks mutate existing values, so nothing
  needs to guard against the dict resizing while `_render` iterates it.

Aside from `NetworkFrame`'s ping monitors, panels currently do their "update"
work at render time rather than in `update()` — `update()` exists mainly for
panels with more expensive per-cycle state refresh, and to give
`CanDisplayFrame.display()` a timeout hook (see below).

### `CanDisplayFrame` (`device/protocol.py`)

Anything that can push a rendered `DisplayFrame` to physical (or virtual)
hardware. Subclasses implement:

- `dimensions: tuple[int, int]` — screen size.
- `classmethod context()` — async context manager for setup/teardown of
  device resources (GPIO, SPI, etc.); must be entered before instantiating.
- `_display_frame(self, frame)` — push a rendered frame to the hardware.

Public API:

- `display(*, frame_generator: CanGenerateFrame)` — the main loop entry point.
  Calls `frame_generator.update()` under a 5s timeout (`utils.futures.timeout`,
  logs+continues on timeout or on exception rather than raising), then
  `frame_generator.render()`, then `self._display_frame(frame)`.
- `new_frame()` classmethod — convenience wrapper around `frame.common.new_frame(cls.dimensions)`.

**Implementation so far:**
- `device/pimoroni_displayhatmini.py::Device` — the only `CanDisplayFrame`
  impl. Wraps the `ST7789` SPI driver + `RPi.GPIO` for buttons/LEDs/backlight
  on the actual Pimoroni HAT Mini pinout (see `Pin` enum). `context()` handles
  `GPIO.setmode`/`GPIO.cleanup`; the pydantic `@model_validator(mode="after")`
  does the rest of the hardware bring-up (buttons, PWM-driven LEDs/backlight,
  ST7789 init) once the model is constructed. Has a documented FIXME: GPIO
  setup is global-state and doesn't coexist with other GPIO users yet.

Both protocol classes use a shared camelCase-alias Pydantic `ConfigDict`
(`frame/common.py:FRAME_MODEL_CONFIG`, `device/common.py:DEVICE_MODEL_CONFIG`;
currently identical) and `arbitrary_types_allowed=True` so non-pydantic types
(PIL `Image`, `GPIO.PWM`, `ST7789`) can be stored as fields.

## How it's wired together (`__main__.py`)

```
DeviceClass = pimoroni_displayhatmini.Device

async with DeviceClass.context():
    device = Device()
    frames = [ClockFrame(...), NetworkFrame(...)]
    panel = CompositeFrame(name=..., members=frames)

    async with AsyncExitStack() as stack:
        for f in frames:
            await stack.enter_async_context(f.context())

        loop:
            await device.display(frame_generator=panel)
            sleep until next 1s tick
```

The `AsyncExitStack` enters each panel's instance `context()` once, before the
loop starts, so any background tasks a panel owns (e.g. `NetworkFrame`'s ping
monitors) are running for the whole session and get torn down on exit/exception.

To add a new panel: subclass `CanGenerateFrame`, implement `update`/`_render`
(and `context()` if it needs background tasks/resources), add it to the
`frames` list in `display_manager()` (or compose it separately).

To add a new device/screen: subclass `CanDisplayFrame`, implement `context`,
`_display_frame`, and set `DeviceClass` in `__main__.py`.

## Supporting modules

- `frame/common.py` — `DisplayFrame` type alias (PIL `Image`), `Dimensions`,
  `ColourPalette` enum (RGB tuples for text roles), `new_frame()`, `dim_to_tuple()`.
- `frame/text.py` — `FontPalette` enum of `TextFont` (font file + size + colour)
  and `draw_text()` helper (wraps `PIL.ImageDraw`/`ImageText`, supports a
  `draw_if` predicate to conditionally skip drawing). Fonts are loaded from the
  separate `rpi_displayhatmini_fonts` data package (`data/rpi_displayhatmini_fonts/`).
  `FontPalette.LABEL_TECHNICAL` (blue, same ShareTechMono/size as
  `BODY_TECHNICAL`) is the "label" half of a label+value row, e.g. in `NetworkFrame`.
- `utils/futures.py` — `race()`, `timeout()`, and `wait_at_least()` asyncio
  helpers. `timeout` is used by `CanDisplayFrame.display()` to bound panel
  `update()` calls; `wait_at_least` rate-limits a loop iteration to a minimum
  duration (used by `utils/ping.py`'s `recurring_ping_host`).
- `utils/interfaces.py` — `get_ip_addresses()` via `netifaces`, used by `NetworkFrame`.
- `utils/ping.py` — async ping utilities, ported/adapted from the sibling
  `nr5103e-manager` repo's `func/ping.py` + `models/ping.py`. `ping_host()`
  pings once via `asyncping3` and never raises (timeouts/errors become an
  unsuccessful `PingResponse`). `recurring_ping_host()` is an `AsyncGenerator`
  that pings forever, chaining each `PingResponse` to the one before it via
  `previous_result` so `success_rate()`/`summary` give a rolling view instead
  of flickering on one dropped packet — `status` (`PingStatus.HEALTHY` /
  `UNSTABLE` / `OFFLINE`) is inferred from that rolling rate. Driven by
  `NetworkFrame.context()`, one task per host in `config.PING_HOSTS`. The
  original's multi-host `recurring_ping_all_hosts()` (shared buffer +
  `stop_signal`) was deliberately left out — `NetworkFrame` runs its own task
  per host directly instead, since it already owns `ping_history`.
- `utils/__init__.py` — re-exports `futures`, `interfaces`, `ping` as
  submodule attributes (mirrors `frame/__init__.py`). This isn't cosmetic:
  under the project's editable install, submodule attribute access (e.g.
  `utils.ping.foo` after only `from ... import utils`) otherwise depends on
  that submodule having existed at the last `pip install -e` (its import
  finder snapshots the package at install time), so a new `utils/*.py` file
  can silently fail to resolve as an attribute until this re-export exists —
  and would be flat-out broken under a normal (non-editable) install
  regardless. `device/__init__.py` and the `panels/*/__init__.py` files don't
  have this problem since nothing does attribute-style access into them.
- `config.py` — `NET_INTERFACES: list[str]` (from `NET_INTERFACES` env var, or
  autodetected physical interfaces excluding loopback/docker/veth/bridge/vpn-ish
  names), `PING_HOSTS: list[IPvAnyAddress]` (from `PING_HOSTS` env var — each
  entry parsed/validated via `split_env(..., transform=IPvAnyAddress)` — default
  `1.1.1.1,8.8.8.8`; consumed by `NetworkFrame`'s connectivity section, keyed
  the same way in `ping_history`), and the `split_env()` helper behind both.
- `logger.py` — re-exports loguru's `logger` as-is (no `logger.add()`/`logger.remove()`
  customization). loguru's default sink already writes DEBUG+ to stderr, so
  this is sufficient; a customized sink here must be preceded by `logger.remove()`
  or messages get logged twice (loguru's implicit default sink, plus the new one).

## Known rough edges / incomplete areas

- `tests/` exists but is empty — no test coverage yet.
- `device/pimoroni_displayhatmini.py` GPIO setup is global and not
  composable with other GPIO consumers (documented FIXME at top of file).
- `fastapi`/`uvicorn`/`httpx2` are declared as dependencies in `pyproject.toml`
  but not yet used anywhere in `src/` — presumably for a planned HTTP control
  surface. (`asyncping3` *is* now used, by `utils/ping.py`.)
- `panels/clock/__init__.py`, `panels/network/__init__.py`, `device/__init__.py`
  are empty (no re-exports yet) — import via the submodule path, e.g.
  `from .panels.clock.frame import ClockFrame`.
- `builders/lgpio/` is a vendored copy of the `lgpio` C/Python library sources
  (for building `rpi-lgpio`, the Pi 5 GPIO backend named in the `rpi5` optional
  dependency group) — not part of the application code.

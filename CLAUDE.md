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
same frame — members later in the list draw on top of earlier ones, so members
that occupy the same screen space will visually overlap. This is how panels
get combined into one screen: `__main__.py` builds a single `CompositeFrame`
named `"displayhat-mini-panel"` and, by construction, only ever puts *one*
full-screen "dynamic" panel in `members` at a time (see `PanelType` and
"How it's wired together" below) — that's what keeps `ClockFrame` and
`NetworkFrame` from being drawn on top of each other.
`CompositeFrame` also overrides `context()` to enter every member's context
via an internal `AsyncExitStack`, so composing frame generators composes
their background-task lifecycles too.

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
    (`config.PING_HOSTS`), label (host) + a `frame.progress.ProgressBar`
    (see below) showing latency instead of a raw ms value: 0ms → 0%,
    `LATENCY_FULL_SCALE_MS` (100ms) or above → 100%; a host with no
    successful ping yet reads 100% (worst case), via `_latency_progress()` —
    plus the actual "avg/max ms" (or "offline") trailing the bar in small
    `FontPalette.CAPTION_TECHNICAL` text, via `_format_latency()`. ("offline"
    rather than the more obvious "unreachable" specifically because it has to
    fit in the leftover width after the label column and bar — an 11-char
    word didn't, and got silently clipped by the frame edge until caught by
    an actual render.)

  Rows are drawn via `_draw_row()` (Interfaces: label + text value) or
  `_draw_latency_row()` (Connectivity: label + `ProgressBar` + trailing
  caption) — both use `FontPalette.LABEL_TECHNICAL` (blue, constant-width
  mono) for the label, then start the value/bar at a shared fixed
  minimum column offset (`max(label length, LABEL_COLUMN_WIDTH)` +
  `LABEL_VALUE_GAP`, so both sections' values line up in one column
  regardless of label length). `_draw_title()` draws each section heading in
  `FontPalette.TITLE`. All loops stop (and log a warning) if a row would
  exceed the frame height — but note this only guards *vertical* overflow;
  nothing currently guards horizontal overflow off the right edge, so a long
  enough trailing caption (or label) can still get silently clipped rather
  than wrapping or erroring — worth remembering before widening any of this
  row's text.

  `latency_bar: ProgressBar` is a single reusable instance (`exclude`d from
  the model's own serialization) — `_draw_latency_row()` overwrites its
  `.progress` and re-renders it once per host per frame, rather than
  constructing a new `ProgressBar` per host per frame.

  `update()` is a no-op — interfaces/pings aren't polled per-cycle. Instead,
  `context()` starts one background `asyncio.Task` per host in `ping_history`
  running `utils.ping.recurring_ping_host(host, min_interval=PING_INTERVAL)`
  (module constant, default 5s) forever, writing each result into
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

## Static vs. Dynamic panels, and `PanelType` (`panels/types.py`)

Panels are split into two roles (this is a usage convention `__main__.py`
applies on top of `CanGenerateFrame`, not a distinct protocol type):

- **Static** — always rendered, regardless of what else is showing. Meant for
  things like a persistent status bar overlaid on every screen. Currently
  none exist (`static_frames = []` in `__main__.py`); the plumbing is there
  for when one is added.
- **Dynamic** — full-screen panels the user switches between with the
  buttons; only *one* is ever in the composite's `members` at a time (this is
  literally what prevents `ClockFrame` and `NetworkFrame` from overlapping —
  see `CompositeFrame` above).

`PanelType` is an `Enum` mapping a panel identity to its `CanGenerateFrame`
subclass:

```python
class PanelType(Enum):
    CLOCK = ClockFrame
    NETWORK = NetworkFrame
    DEFAULT = CLOCK  # alias, not a distinct member — see below

    @classmethod
    def instantiate_mapping(cls) -> dict[Self, CanGenerateFrame]:
        return {pt: pt.value(name=pt.name.lower()) for pt in cls}
```

`DEFAULT = CLOCK` makes `DEFAULT` a Python `Enum` *alias* for `CLOCK` (same
value ⇒ same member), not a separate entry — `for pt in cls` (and therefore
`instantiate_mapping()`'s dict) only ever yields `CLOCK` and `NETWORK`, but
`PanelType.DEFAULT is PanelType.CLOCK` is `True`, so `dynamic_frames[PanelType.DEFAULT]`
correctly resolves to the same `ClockFrame` instance. To add a new dynamic
panel: add a `PanelType` member for its `CanGenerateFrame` subclass; it's
picked up by `instantiate_mapping()` automatically.

## Buttons → panel switching (`device/pimoroni_displayhatmini.py` + `__main__.py`)

`BUTTON_TO_PANEL_MAPPING: dict[Pin, PanelType]` (in `pimoroni_displayhatmini.py`,
next to `Pin`) currently maps `BUTTON_A → CLOCK`, `BUTTON_B → NETWORK` (`X`/`Y`
unmapped for now). `Device.on_button_pressed(*, pin, callback, bouncetime=...)`
registers `callback(self, channel)` as an `asyncio.Task` via `GPIO.add_event_detect`.

**Gotcha:** despite its name, `on_button_pressed` fires on `GPIO.BOTH` edges —
press *and* release — not just press. Any callback must call
`device.read_button(pin)` itself and bail out if it's not currently pressed;
`__main__.py`'s `switch_panel` does exactly this. Don't assume one call ==
one press.

## How it's wired together (`__main__.py`)

```
DeviceClass = pimoroni_displayhatmini.Device

async with DeviceClass.context():
    device = Device()
    static_frames = []                                    # always shown
    dynamic_frames = PanelType.instantiate_mapping()       # {CLOCK: ClockFrame(...), NETWORK: NetworkFrame(...)}
    panel = CompositeFrame(name=..., members=[*static_frames, dynamic_frames[PanelType.DEFAULT]])

    async def switch_panel(active_device, channel):
        pin = Pin(channel)
        if not active_device.read_button(pin):
            return                                         # ignore the release edge
        panel_type = BUTTON_TO_PANEL_MAPPING.get(pin)
        if panel_type is None:
            return                                         # button isn't mapped
        panel.members = [*static_frames, dynamic_frames[panel_type]]

    async with AsyncExitStack() as stack:
        for f in [*static_frames, *dynamic_frames.values()]:
            await stack.enter_async_context(f.context())   # ALL dynamic frames, not just the active one

        for pin in BUTTON_TO_PANEL_MAPPING:
            await device.on_button_pressed(pin=pin, callback=switch_panel)

        loop:
            await device.display(frame_generator=panel)
            sleep until next 1s tick
```

Two things worth calling out about this shape:

- Every dynamic frame's `context()` is entered up front — not just the
  currently-active one — so e.g. `NetworkFrame`'s ping monitors keep running
  (and its `ping_history` stays warm) even while `ClockFrame` is on-screen,
  instead of restarting cold every time the user switches to it.
- `panel.members` is a plain mutable Pydantic field; `switch_panel` reassigns
  it directly (`panel.members = [...]`, not `panel = CompositeFrame(...)`) —
  `panel` is the same object the render loop already holds a reference to, so
  the very next `device.display(frame_generator=panel)` picks up the change
  with no extra plumbing. There's no `validate_assignment` on this model, so
  this is a cheap plain attribute set, not a revalidation.

To add a new panel: subclass `CanGenerateFrame`, implement `update`/`_render`
(and `context()` if it needs background tasks/resources); for a static panel,
add it to `static_frames`; for a dynamic one, add a `PanelType` member (see
above) and, if it should be reachable by a button, an entry in
`BUTTON_TO_PANEL_MAPPING`.

To add a new device/screen: subclass `CanDisplayFrame`, implement `context`,
`_display_frame`, and set `DeviceClass` in `__main__.py`.

## Supporting modules

- `frame/common.py` — `DisplayFrame` type alias (PIL `Image`), `Dimensions`,
  `ColourPalette` enum (RGB tuples for text/fill roles — includes a full
  "traffic light" trio, `SUCCESS_TEXT`/`WARNING_TEXT`/`ERROR_TEXT`, reused by
  `frame/progress.py`'s default palette), `new_frame()`, `dim_to_tuple()`.
- `frame/text.py` — `FontPalette` enum of `TextFont` (font file + size + colour)
  and `draw_text()` helper (wraps `PIL.ImageDraw`/`ImageText`; `anchor` accepts
  `"lt"/"rt"/"lb"/"rb"/"mm"/"lm"` — `"lm"` (left-middle) added specifically to
  vertically-center a trailing caption against a `ProgressBar` of different
  height; PIL supports more anchor codes than this if another combination is
  needed later — widen the `Literal` in the two `@overload`s and the
  implementation together, all three currently must match. Also supports a
  `draw_if` predicate to conditionally skip drawing). Fonts are loaded from the
  separate `rpi_displayhatmini_fonts` data package (`data/rpi_displayhatmini_fonts/`).
  `FontPalette.LABEL_TECHNICAL` (blue, same mono face/size as `BODY_TECHNICAL`)
  is the "label" half of a label+value row; `FontPalette.CAPTION_TECHNICAL`
  (grey, same mono face, smaller/16pt) is for small trailing annotations, e.g.
  `NetworkFrame`'s "avg/max ms" text after its latency bar. Note: nothing here
  measures whether text will fit before drawing it — text that runs past the
  frame's right edge is just silently clipped, not wrapped or resized.
- `frame/progress.py` — `ProgressBar`: a rectangle "traffic light" progress
  bar for a `DisplayFrame`. `progress: float` (0–1, bounds-validated) is a
  plain mutable field — this model turns on `validate_assignment` specifically
  so that mutating `.progress` directly stays safe, instead of needing a
  setter method or a fresh instance every frame. `render(frame, *, pos, size)`
  is called explicitly by the owner whenever it wants to draw the current
  state — the bar doesn't render itself on mutation. `ProgressPalette` holds
  `low`/`mid`/`high` fill colours (binned via `low_threshold`/`high_threshold`,
  default thirds) plus an optional `outline`; which end means "good" is up to
  the caller (`low`/`high` are purely positional) — `TRAFFIC_LIGHT_PALETTE`
  (green→yellow→red, using the `ColourPalette.SUCCESS_TEXT`/`WARNING_TEXT`/
  `ERROR_TEXT` colours) is the only preset so far, used for "low is good"
  cases like `NetworkFrame`'s latency bars.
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
  `1.1.1.1,8.8.8.8`, built via `TypeAdapter(IPvAnyAddress).validate_python(...)`;
  consumed by `NetworkFrame`'s connectivity section, keyed the same way in
  `ping_history`), and the `split_env()` helper behind both. Note: calling
  `IPvAnyAddress(...)` directly *works* at runtime (it validates and returns
  the parsed `IPv4Address`/`IPv6Address`), but its declared return type doesn't
  match `Callable[[str], E]`'s `E`, hence the `cast(...)` around it passed as
  `transform=` and the `TypeAdapter` used for the literal default values.
- `logger.py` — re-exports loguru's `logger` as-is (no `logger.add()`/`logger.remove()`
  customization). loguru's default sink already writes DEBUG+ to stderr, so
  this is sufficient; a customized sink here must be preceded by `logger.remove()`
  or messages get logged twice (loguru's implicit default sink, plus the new one).

## Known rough edges / incomplete areas

- `tests/` exists but is empty — no test coverage yet.
- **This dev sandbox cannot import `device/pimoroni_displayhatmini.py` at
  all**, let alone run it: `import RPi.GPIO` (actually the `rpi-lgpio` Pi 5
  backend here) fails with `ImportError: liblgpio.so.1: cannot open shared
  object file` (the native lib from vendored `builders/lgpio/` isn't built in
  this environment), and `Device.initialize()` also opens a real ST7789 SPI
  device. Verifying anything in this module — including the button→panel
  wiring in `__main__.py` — needs either the real Pi, or stubbing
  `sys.modules["RPi.GPIO"]`/`sys.modules["ST7789"]` with fakes before import
  (done once, ad hoc, to verify the button-switching logic; not currently a
  committed test).
- `device/pimoroni_displayhatmini.py` GPIO setup is global and not
  composable with other GPIO consumers (documented FIXME at top of file).
- `fastapi`/`uvicorn`/`httpx2` are declared as dependencies in `pyproject.toml`
  but not yet used anywhere in `src/` — presumably for a planned HTTP control
  surface. (`asyncping3` *is* now used, by `utils/ping.py`.)
- `panels/clock/__init__.py`, `panels/network/__init__.py`, `panels/__init__.py`,
  `device/__init__.py` are empty (no re-exports yet) — import via the
  submodule path, e.g. `from .panels.clock.frame import ClockFrame`.
- `BUTTON_TO_PANEL_MAPPING` only covers `BUTTON_A`/`BUTTON_B`; `BUTTON_X`/`BUTTON_Y`
  are wired up in `Pin`/`on_button_pressed` but not currently mapped to anything.
- `builders/lgpio/` is a vendored copy of the `lgpio` C/Python library sources
  (for building `rpi-lgpio`, the Pi 5 GPIO backend named in the `rpi5` optional
  dependency group) — not part of the application code.

## Running as a service (`systemd/`)

- `rpi-displayhatmini-console.service` — systemd unit; runs the installed
  `rpi_displayhatmini_console` console-script (from `[project.scripts]` in
  `pyproject.toml`) as an unprivileged user relying on `gpio`/`spi` group
  membership for hardware access (not root). `WorkingDirectory`/`ExecStart`
  paths and the `User`/`Group` are placeholders (`/opt/rpi-displayhatmini-console`,
  `pi`) — adjust to the actual install location/user.
- `rpi-displayhatmini-console.env.example` — template for the optional
  `EnvironmentFile=` (`/etc/default/rpi-displayhatmini-console`) the unit
  reads `NET_INTERFACES`/`PING_HOSTS` from; the unit still starts fine if
  this file is absent (`EnvironmentFile=-...`).
- Not yet written: an install script/doc walking through venv setup on the
  Pi, `systemctl enable --now`, etc. — currently just the unit + env template.

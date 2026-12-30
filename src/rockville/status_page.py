# Copyright © 2026 Michael Shields
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The live status page: pure rendering of the bridge's state to HTML.

`StatusData` is a snapshot the bridge builds on demand; the render functions
here are pure so they unit-test without a socket. `render_status_content`
produces the inner HTML pushed over Server-Sent Events; `render_status_page`
wraps it in a full document with a reconnecting `EventSource` client.
"""

import html
import json
from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True, slots=True)
class DeviceStatus:
    """A single device's state for display on the status page."""

    name: str
    duid: str
    present: bool
    online: bool
    local: bool
    payloads: dict[str, str]
    last_poll: float | None = None
    poll_failed: bool = False


@dataclass(frozen=True, slots=True)
class StatusData:
    """A full snapshot of the bridge's state for display."""

    bridge_name: str
    version: str
    mqtt_url: str
    mqtt_connected: bool
    roborock_authenticated: bool
    devices: tuple[DeviceStatus, ...]


def _badge(*, ok: bool, yes: str, no: str) -> str:
    cls = "ok" if ok else "bad"
    return f'<span class="badge {cls}">{html.escape(yes if ok else no)}</span>'


def _issue(device: DeviceStatus) -> str:
    if not device.present:
        return "Not found"
    if not device.online:
        return "Offline"
    if device.poll_failed:
        return "Poll failed"
    if "error" in device.payloads:
        error = json.loads(device.payloads["error"])
        if error["code"]:
            return f"{error['name']} ({error['code']})"
    return ""


def _meter(label: str, percent: int) -> str:
    return (
        f'<span class="level">{html.escape(label)} <b>{percent}%</b>'
        f'<meter min="0" max="100" value="{percent}" '
        f'aria-label="{html.escape(label)}"></meter></span>'
    )


def _device_html(device: DeviceStatus, index: int) -> str:
    if not device.present:
        conn = '<span class="badge bad">not found</span>'
    elif not device.online:
        conn = '<span class="badge bad">offline</span>'
    elif device.local:
        conn = '<span class="badge ok">local</span>'
    else:
        conn = '<span class="badge warn">cloud</span>'
    values = device.payloads
    levels = _meter("Battery", int(values["battery"])) if "battery" in values else ""
    for key, value in sorted(values.items()):
        if key.startswith("consumable/"):
            label = key.removeprefix("consumable/").replace("_", " ").capitalize()
            levels += _meter(f"{label} left", json.loads(value)["percent"])
    state = html.escape(values.get("state", "No state received yet."))
    if (not device.online or device.poll_failed) and ("state" in values or levels):
        state = f'<span class="warn">Cached</span> {state}'
    last = (
        datetime.fromtimestamp(device.last_poll, UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
        if device.last_poll is not None
        else "None"
    )
    rows = "".join(
        f"<tr><th>{html.escape(key)}</th><td>{html.escape(value)}</td></tr>"
        for key, value in sorted(values.items())
    )
    return (
        f'<details id="vac-{index}"><summary>'
        f"<span><strong>{html.escape(device.name)}</strong> {conn}</span>"
        f'<span>{state}</span><span class="levels">{levels}</span>'
        f"<small>Last successful poll · {last}</small></summary>"
        f"<p>DUID <code>{html.escape(device.duid)}</code></p>"
        f"<table>{rows}</table></details>"
    )


def render_status_content(data: StatusData) -> str:
    """Render the inner status HTML pushed over SSE and embedded in the page."""
    devices = "".join(_device_html(d, i) for i, d in enumerate(data.devices))
    issues = "".join(
        f'<li><a href="#vac-{i}">{html.escape(d.name)}</a> · {html.escape(issue)}</li>'
        for i, d in enumerate(data.devices)
        if (issue := _issue(d))
    )
    attention = (
        '<section class="attention"><h2>Needs attention</h2>'
        f"<ul>{issues}</ul></section>"
        if issues
        else ""
    )
    mqtt = _badge(ok=data.mqtt_connected, yes="connected", no="disconnected")
    auth = _badge(ok=data.roborock_authenticated, yes="authenticated", no="auth error")
    return (
        f"<header><h1>{html.escape(data.bridge_name)}</h1>"
        f"<small>version {html.escape(data.version)}</small></header>"
        f'<section class="status"><span>MQTT {mqtt}</span>'
        f"<span>Roborock {auth}</span>"
        f"<code>{html.escape(data.mqtt_url)}</code></section>"
        f"{attention}<section><h2>Vacuums</h2>{devices}</section>"
    )


def render_status_page(data: StatusData) -> str:
    """Render the full HTML document with a reconnecting SSE client."""
    return (
        "<!doctype html>"
        "<html lang=en><head><meta charset=utf-8>"
        '<meta name=viewport content="width=device-width, initial-scale=1">'
        f"<title>{html.escape(data.bridge_name)}</title><style>{_STYLE}</style></head>"
        '<body><div id="stale" role="status" hidden>'
        "Live updates lost. Showing the last snapshot while reconnecting.</div>"
        f"<main>{render_status_content(data)}</main>"
        f"<script>{_SCRIPT}</script></body></html>"
    )


_STYLE = """
:root {
  color-scheme: light dark;
  --page:#eef2f5; --panel:#fff; --ink:#182f43; --muted:#4c6275;
  --line:#dbe3e9; --accent:#1269a2; --ok:#11623f; --warn:#874800; --bad:#ac2330;
}
@media (prefers-color-scheme: dark) {
  :root {
    --page:#0c141c; --panel:#16222d; --ink:#e1ebf3; --muted:#adbfce;
    --line:#334555; --accent:#78c7ff; --ok:#7adeb5; --warn:#ffd58e; --bad:#ff928e;
  }
}
body { font: 1rem/1.45 system-ui; font-variant-numeric: tabular-nums;
  max-width:54rem; margin:auto; padding:1rem; overflow-wrap:anywhere;
  color:var(--ink); background:var(--page); }
header,.status { display:flex; flex-wrap:wrap; gap:.5rem 1.5rem;
  justify-content:space-between; align-items:baseline; }
h1,h2,ul { margin:0; }
h1 { font-size:1.65rem; }
h2 { font-size:1.15rem; }
section,#stale { background:var(--panel); padding:1rem; border-radius:.5rem;
  margin-top:1rem; border:1px solid var(--line); }
.attention,#stale { color:var(--warn); border-left:4px solid; }
#stale { position:sticky; top:0; z-index:1; }
a { color:inherit; font-weight:600; }
small,code,th,.level { color:var(--muted); }
.badge { font-weight:600; font-size:.88rem; }
.ok { color:var(--ok); }
.warn { color:var(--warn); }
.bad { color:var(--bad); }
details { margin-top:.75rem; padding-top:.75rem; border-top:1px solid var(--line); }
summary { cursor:pointer; color:var(--ink); }
summary > span:first-child { margin-right:1rem; }
.levels { display:grid;
  grid-template-columns:repeat(auto-fit,minmax(min(8rem,100%),1fr));
  gap:.5rem 1rem; margin:.6rem 0; }
.level { font-size:.85rem; }
.level b { color:var(--ink); float:right; }
meter { display:block; width:100%; height:.75rem; }
meter::-webkit-meter-bar { background:var(--line); border:none; }
meter::-webkit-meter-optimum-value { background:var(--accent); }
table { width:100%; text-align:left; border-collapse:collapse; table-layout:fixed;
  font:.85rem/1.5 monospace; }
th,td { padding:.25rem; border-top:1px solid var(--line); vertical-align:top; }
th { width:32%; font-weight:normal; }
"""

_SCRIPT = """
const content = document.querySelector('main');
const stale = document.getElementById('stale');
content.addEventListener('click', event => {
  const link = event.target.closest('.attention a');
  if (!link) return;
  event.preventDefault();
  const row = document.querySelector(link.hash);
  row.open = true;
  row.querySelector('summary').focus();
  row.scrollIntoView();
});
const src = new EventSource('/events');
src.onerror = () => { stale.hidden = false; };
src.onmessage = event => {
  const open = Array.from(content.querySelectorAll('details[open]'), row => row.id);
  const focused = document.activeElement.closest('details')?.id;
  const link = document.activeElement.closest('.attention a')?.hash;
  content.innerHTML = event.data;
  for (const id of open) document.getElementById(id)?.setAttribute('open', '');
  if (focused || link) {
    const selector = focused ? '#' + focused + ' summary' : 'a[href="' + link + '"]';
    content.querySelector(selector)?.focus({preventScroll:true});
  }
  stale.hidden = true;
};
"""

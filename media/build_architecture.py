#!/usr/bin/env python3
"""Build media/architecture.svg and media/architecture.png in Ritvik's Grok Bot README style.

Visual language is taken from:
- ritvikindupuri/grok-bot-aws-attack-path-team
- ritvikindupuri/grok-bot-Windows-Detection-Response
- ritvikindupuri/grok-bot-container-hardening-team
- ritvikindupuri/AgentPot  (scripts/build_architecture.py)

White canvas, "How X works" title, Grok Bot avatars (colored body + two white
capsule eyes), light gray rounded panels, gray arrows, DENIED/ALLOWED pills,
and numbered peach callouts. Linux Tux is the Simple Icons mark reused from
EscapeArmed's docs/assets/icons (same kit AgentPot/EscapeArmed use).
"""
from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICONS = Path(__file__).resolve().parent / "icons"
OUT_SVG = Path(__file__).resolve().parent / "architecture.svg"
OUT_PNG = Path(__file__).resolve().parent / "architecture.png"

# Official Grok Bot app colors (GROK_BOT_COLORS) plus AgentPot accent tokens.
YELLOW = "#FF9800"
VIOLET = "#9159FE"
BLUE = "#1084FE"
GREEN = "#00C972"
RED = "#FB2B3E"
LINE = "#9AA0A6"
PANEL = "#F7F8F9"
BORDER = "#E4E6EA"
CARD = "#FFFFFF"
INK = "#1F2328"
MUTED = "#5B616A"
ACCENT_BOX = "#FFF4E8"
ACCENT_EDGE = "#F3D5B0"
ACCENT_TEXT = "#C2410C"
BG = "#FFFFFF"
DENY = "#E11D48"
ALLOW = "#15803D"

W, H = 1200, 1120


def prefix_ids(svg: str, prefix: str) -> str:
    svg = re.sub(r'\bid="([^"]+)"', lambda m: f'id="{prefix}{m.group(1)}"', svg)
    svg = re.sub(r"url\(#([^)]+)\)", lambda m: f"url(#{prefix}{m.group(1)})", svg)
    return svg


def icon_inner(name: str) -> str:
    raw = (ICONS / f"{name}.svg").read_text()
    raw = re.sub(r"<\?xml[^>]*>", "", raw)
    raw = re.sub(r"<svg[^>]*>", "", raw, count=1)
    raw = raw.replace("</svg>", "")
    return prefix_ids(raw, f"{name}-")


def icon_at(name: str, x: float, y: float, size: float, label: str = "") -> str:
    inner = icon_inner(name)
    lab = (
        f'<text class="icon-label" y="{size / 2 + 16:.1f}" text-anchor="middle">{label}</text>'
        if label
        else ""
    )
    return f'''  <g transform="translate({x:.1f},{y:.1f})">
    <g transform="translate({-size / 2:.1f},{-size / 2:.1f}) scale({size / 24:.4f})">{inner}</g>
    {lab}
  </g>'''


def eyes() -> str:
    # Same upright white capsules AgentPot uses on Grok Bot avatars.
    return (
        '<rect x="-11" y="-8" width="7" height="16" rx="3.5" fill="#FFFFFF"/>'
        '<rect x="4" y="-8" width="7" height="16" rx="3.5" fill="#FFFFFF"/>'
    )


def rounded_hex_path(radius: float = 36, corner: float = 7) -> str:
    verts = [
        (radius * math.cos(math.radians(i * 60 - 30)), radius * math.sin(math.radians(i * 60 - 30)))
        for i in range(6)
    ]
    parts = []
    for i in range(6):
        prev, cur, nxt = verts[i - 1], verts[i], verts[(i + 1) % 6]

        def unit(a, b):
            dx, dy = a[0] - b[0], a[1] - b[1]
            mag = math.hypot(dx, dy) or 1
            return (dx / mag, dy / mag)

        p1 = (cur[0] + unit(prev, cur)[0] * corner, cur[1] + unit(prev, cur)[1] * corner)
        p2 = (cur[0] + unit(nxt, cur)[0] * corner, cur[1] + unit(nxt, cur)[1] * corner)
        cmd = "M" if i == 0 else "L"
        parts.append(f"{cmd} {p1[0]:.2f},{p1[1]:.2f}")
        parts.append(f"Q {cur[0]:.2f},{cur[1]:.2f} {p2[0]:.2f},{p2[1]:.2f}")
    parts.append("Z")
    return " ".join(parts)


def body_for(kind: str, color: str) -> str:
    if kind == "hex":
        return f'<path d="{rounded_hex_path()}" fill="{color}"/>'
    if kind == "flower":
        petals = [
            f'<ellipse cx="0" cy="-22" rx="12" ry="18" fill="{color}" transform="rotate({i * 72 - 90})"/>'
            for i in range(5)
        ]
        return "".join(petals) + f'<circle cx="0" cy="0" r="14" fill="{color}"/>'
    if kind == "shield":
        return (
            f'<path fill="{color}" d="M0,-34 L28,-24 C28,-24 28,6 28,10 '
            f'C16,28 4,34 0,36 C-4,34 -16,28 -28,10 C-28,6 -28,-24 -28,-24 Z"/>'
        )
    if kind == "capsule":
        return f'<rect x="-38" y="-22" width="76" height="44" rx="22" fill="{color}"/>'
    if kind == "cloud":
        return (
            f'<path fill="{color}" d="M-8,-16 C-8,-26 2,-32 12,-28 C18,-36 32,-34 34,-24 '
            f'C44,-24 50,-14 46,-6 C52,4 46,16 34,16 H-16 C-28,16 -34,4 -28,-4 C-34,-10 -22,-16 -8,-16 Z"/>'
        )
    return f'<circle r="32" fill="{color}"/>'


def avatar(x: float, y: float, kind: str, color: str, tilt: float, name: str, cap: str) -> str:
    return f'''  <g transform="translate({x},{y})">
    <title>{name}</title>
    <g transform="rotate({tilt})">{body_for(kind, color)}</g>
    {eyes()}
    <text class="name" y="52" text-anchor="middle">{name}</text>
    <text class="cap" y="70" text-anchor="middle">{cap}</text>
  </g>'''


def panel(x, y, w, h, label=""):
    lab = f'<text class="group" x="{x + 18}" y="{y + 24}">{label}</text>' if label else ""
    return f'  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{PANEL}" stroke="{BORDER}"/>\n{lab}'


def card(x, y, w, h):
    return f'  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{CARD}" stroke="{BORDER}"/>'


def callout(x, y, w, n, line1, line2=""):
    h = 58 if line2 else 38
    second = f'<tspan x="14" dy="16">{line2}</tspan>' if line2 else ""
    return f'''  <g transform="translate({x},{y})">
    <rect x="0" y="0" width="{w}" height="{h}" rx="10" fill="{ACCENT_BOX}" stroke="{ACCENT_EDGE}"/>
    <text class="callout" x="14" y="22"><tspan fill="{ACCENT_TEXT}" font-weight="600">{n}. </tspan>{line1}{second}</text>
  </g>'''


def arrow(x1, y1, x2, y2, dashed=False, color=LINE, marker="arrow"):
    dash = 'stroke-dasharray="6 5"' if dashed else ""
    return (
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" '
        f'stroke-width="1.8" {dash} marker-end="url(#{marker})"/>'
    )


def pill(x, y, label, kind="deny"):
    if kind == "deny":
        bg, edge, fill = "#FFF1F2", "#FECDD3", DENY
    elif kind == "allow":
        bg, edge, fill = "#F0FDF4", "#BBF7D0", ALLOW
    else:
        bg, edge, fill = "#FFFFFF", "#E2E8F0", MUTED
    tw = len(label) * 7.2 + 18
    return (
        f'<g transform="translate({x},{y})">'
        f'<rect x="{-tw / 2:.1f}" y="-11" width="{tw:.1f}" height="22" rx="11" fill="{bg}" stroke="{edge}"/>'
        f'<text class="pill" y="4" text-anchor="middle" fill="{fill}">{label}</text>'
        f"</g>"
    )


def globe(x, y, r=16, color=BLUE):
    return f'''  <g transform="translate({x},{y})">
    <circle r="{r}" fill="none" stroke="{color}" stroke-width="2"/>
    <ellipse rx="{r * 0.45:.1f}" ry="{r}" fill="none" stroke="{color}" stroke-width="1.6"/>
    <path d="M{-r},{0} H{r} M{0},{-r} V{r}" fill="none" stroke="{color}" stroke-width="1.6"/>
    <path d="M{-r * 0.85:.1f},{-r * 0.4:.1f} Q0,{-r * 0.15:.1f} {r * 0.85:.1f},{-r * 0.4:.1f}" fill="none" stroke="{color}" stroke-width="1.4"/>
    <path d="M{-r * 0.85:.1f},{r * 0.4:.1f} Q0,{r * 0.15:.1f} {r * 0.85:.1f},{r * 0.4:.1f}" fill="none" stroke="{color}" stroke-width="1.4"/>
  </g>'''


def lock_icon(x, y, color=VIOLET):
    return f'''  <g transform="translate({x},{y})">
    <rect x="-11" y="-2" width="22" height="16" rx="3" fill="{color}"/>
    <path d="M-7,-2 V-9 a7,7 0 0 1 14,0 V-2" fill="none" stroke="{color}" stroke-width="2.4"/>
    <circle cx="0" cy="6" r="2.2" fill="#FFFFFF"/>
  </g>'''


def list_icon(x, y, color=MUTED):
    return f'''  <g transform="translate({x},{y})">
    <rect x="-12" y="-14" width="24" height="28" rx="3" fill="#111827"/>
    <rect x="-8" y="-9" width="16" height="2.2" rx="1" fill="#EDEEF0"/>
    <rect x="-8" y="-3" width="12" height="2" rx="1" fill="#9BA1AE"/>
    <rect x="-8" y="3" width="14" height="2" rx="1" fill="#9BA1AE"/>
    <rect x="-8" y="9" width="10" height="2" rx="1" fill="#9BA1AE"/>
  </g>'''


def build() -> str:
    bits: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="How BotJail works">',
        f'<rect width="{W}" height="{H}" fill="{BG}"/>',
        f"""<defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M0 0 L10 5 L0 10 z" fill="{LINE}"/>
    </marker>
    <marker id="arrow-deny" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M0 0 L10 5 L0 10 z" fill="{DENY}"/>
    </marker>
    <marker id="arrow-allow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M0 0 L10 5 L0 10 z" fill="{ALLOW}"/>
    </marker>
  </defs>
  <style>
    text {{ font-family: Inter, ui-sans-serif, system-ui, -apple-system, 'Segoe UI', sans-serif; fill: {INK}; }}
    .title {{ font-size: 28px; font-weight: 700; }}
    .name {{ font-size: 14px; font-weight: 700; }}
    .cap {{ font-size: 12px; fill: {MUTED}; }}
    .group {{ font-size: 12px; font-weight: 600; fill: {MUTED}; }}
    .icon-label {{ font-size: 11px; fill: {MUTED}; }}
    .callout {{ font-size: 12.5px; fill: {INK}; }}
    .box-title {{ font-size: 14px; font-weight: 700; }}
    .box-cap {{ font-size: 12px; fill: {MUTED}; }}
    .pill {{ font-size: 10px; font-weight: 700; }}
    .tiny {{ font-size: 11px; fill: {MUTED}; }}
  </style>""",
        f'<text class="title" x="{W / 2}" y="44" text-anchor="middle">How BotJail works</text>',
    ]

    # --- 1. Shared bot computer ---
    bits.append(panel(40, 68, 740, 200, "Shared bot computer"))
    bits.append(avatar(200, 148, "hex", YELLOW, 22, "bot-a", "Grok Bot agent"))
    bits.append(avatar(540, 148, "hex", VIOLET, -10, "bot-b", "Grok Bot agent"))
    bits.append(icon_at("linux", 370, 140, 34, ""))
    bits.append('<text class="tiny" x="370" y="172" text-anchor="middle">Linux</text>')
    bits.append(callout(800, 88, 360, "1", "Each Grok Bot gets its own", "Linux user and a 700 home."))

    bits.append(arrow(370, 268, 370, 308))
    bits.append('<text class="tiny" x="430" y="296" text-anchor="middle">botjail run</text>')

    # --- 2. Per-bot sandbox ---
    bits.append(panel(40, 310, 740, 270, "Per-bot Linux user + bubblewrap sandbox"))
    bits.append(card(70, 350, 310, 150))
    bits.append(icon_at("linux", 120, 400, 36, ""))
    bits.append('<text class="box-title" x="230" y="392" text-anchor="start">botjail-a</text>')
    bits.append('<text class="box-cap" x="230" y="412" text-anchor="start">uid 9181  ·  home 700</text>')
    bits.append('<text class="box-cap" x="230" y="430" text-anchor="start">bwrap: only this home</text>')
    bits.append('<text class="box-cap" x="230" y="448" text-anchor="start">/usr and /etc are read-only</text>')

    bits.append(card(440, 350, 310, 150))
    bits.append(icon_at("linux", 490, 400, 36, ""))
    bits.append('<text class="box-title" x="600" y="392" text-anchor="start">botjail-b</text>')
    bits.append('<text class="box-cap" x="600" y="412" text-anchor="start">uid 9182  ·  home 700</text>')
    bits.append('<text class="box-cap" x="600" y="430" text-anchor="start">bwrap: only this home</text>')
    bits.append('<text class="box-cap" x="600" y="448" text-anchor="start">/usr and /etc are read-only</text>')

    # Cross-bot DENIED path under the two cards, clearly labeled.
    bits.append(arrow(550, 512, 300, 512, dashed=True, color=DENY, marker="arrow-deny"))
    bits.append(pill(425, 512, "DENIED", "deny"))
    bits.append('<text class="tiny" x="425" y="536" text-anchor="middle">bot-b reads bot-a files  ·  sandbox and mode 700</text>')

    bits.append(callout(800, 360, 360, "2", "The other bot's home is not", "mounted. Direct reads are denied."))

    bits.append(arrow(370, 580, 370, 618))

    # --- 3. Control plane: broker + egress ---
    bits.append(panel(40, 620, 740, 270, "Secret broker and egress control"))
    bits.append(card(70, 656, 310, 210))
    bits.append(lock_icon(225, 686, VIOLET))
    bits.append('<text class="box-title" x="225" y="724" text-anchor="middle">Secret broker</text>')
    bits.append('<text class="box-cap" x="225" y="742" text-anchor="middle">Unix socket  ·  SO_PEERCRED</text>')
    bits.append('<text class="tiny" x="225" y="760" text-anchor="middle">authorizes by the calling Linux UID</text>')
    bits.append(pill(225, 786, "bot-a own secret  ALLOWED", "allow"))
    bits.append(pill(225, 814, "bot-b asks for bot-a  DENIED", "deny"))

    bits.append(card(440, 656, 310, 210))
    bits.append(globe(595, 686, 15, BLUE))
    bits.append('<text class="box-title" x="595" y="724" text-anchor="middle">Proxy + nftables</text>')
    bits.append('<text class="box-cap" x="595" y="742" text-anchor="middle">one CONNECT port per bot</text>')
    bits.append('<text class="tiny" x="595" y="760" text-anchor="middle">nftables matches skuid; DNS + proxy only</text>')
    bits.append(pill(595, 786, "example.com  ALLOWED", "allow"))
    bits.append(pill(515, 814, "example.org  DENIED", "deny"))
    bits.append(pill(675, 814, "direct  DENIED", "deny"))

    bits.append(callout(800, 640, 360, "3", "The broker trusts SO_PEERCRED,", "not the bot's word."))
    bits.append(callout(800, 710, 360, "4", "The proxy allowlists hosts.", "nftables drops proxy bypasses."))

    bits.append(arrow(370, 890, 370, 926))

    # --- 4. Audit log ---
    bits.append(panel(40, 928, 740, 140, "Audit log and inotify monitor"))
    bits.append(list_icon(100, 1000))
    bits.append('<text class="box-title" x="130" y="980">var/logs/audit.log</text>')
    bits.append('<text class="box-cap" x="130" y="1000">Every botjail run, broker decision, proxy allow or deny,</text>')
    bits.append('<text class="box-cap" x="130" y="1018">and inotify event under a bot home is recorded here.</text>')
    bits.append('<text class="tiny" x="130" y="1040">Failed opens are not always visible to inotify; those denials come from the command, broker, or proxy.</text>')
    bits.append(callout(800, 960, 360, "5", "You can tail the audit and proxy", "logs after a denial."))

    bits.append("</svg>")
    return "\n".join(bits)


def render_png(svg_path: Path, png_path: Path) -> None:
    html = f"""<!doctype html><meta charset="utf-8">
<style>
  html,body{{margin:0;background:#fff;}}
  @font-face {{
    font-family: Inter;
    src: url('file:///usr/share/fonts/truetype/sand-box/google/Inter/Inter-VariableFont_opsz,wght.ttf') format('truetype');
  }}
</style>
<img src="architecture.svg" width="{W}" height="{H}" alt="">
"""
    html_path = svg_path.parent / "_architecture_preview.html"
    html_path.write_text(html)
    chrome = "/usr/bin/google-chrome"
    out = subprocess.run(
        [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--window-size={W},{H}",
            f"--screenshot={png_path}",
            f"file://{html_path}",
        ],
        capture_output=True,
        text=True,
    )
    html_path.unlink(missing_ok=True)
    if out.returncode != 0 or not png_path.exists():
        # Fallback: rsvg-convert
        fb = subprocess.run(
            ["rsvg-convert", "-w", str(W), str(svg_path), "-o", str(png_path)],
            capture_output=True,
            text=True,
        )
        if fb.returncode != 0 or not png_path.exists():
            raise SystemExit(f"render failed\nchrome: {out.stderr[-500:]}\nrsvg: {fb.stderr[-500:]}")
        print("rendered with rsvg-convert (chrome failed)")
    else:
        print("rendered with chrome")


def main() -> int:
    svg = build()
    OUT_SVG.write_text(svg)
    render_png(OUT_SVG, OUT_PNG)
    print(f"wrote {OUT_SVG} ({OUT_SVG.stat().st_size} bytes)")
    print(f"wrote {OUT_PNG} ({OUT_PNG.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

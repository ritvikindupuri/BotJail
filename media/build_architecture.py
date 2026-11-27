#!/usr/bin/env python3
"""Build media/architecture.svg and media/architecture.png in Ritvik's Grok Bot README style.

Visual language follows the Grok Bot team diagrams (especially
grok-bot-aws-attack-path-team): white canvas, Inter, Grok Bot avatars,
light gray rounded panels, short labels, ALLOWED/DENIED pills, and
numbered peach callouts along a top-to-bottom flow.

This script measures every string with Inter via PIL ImageFont.getlength
and asserts that no text or pill extends outside its container (24px
card padding). Rendered at 2x for the README PNG.
"""
from __future__ import annotations

import math
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageFont

HERE = Path(__file__).resolve().parent
ICONS = HERE / "icons"
OUT_SVG = HERE / "architecture.svg"
OUT_PNG = HERE / "architecture.png"
CROP_DIR = Path("/tmp/botjail-arch-crops")
FONT_PATH = Path(
    "/usr/share/fonts/truetype/sand-box/google/Inter/Inter-VariableFont_opsz,wght.ttf"
)

YELLOW = "#FF9800"
VIOLET = "#9159FE"
BLUE = "#1084FE"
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

# Logical (1x) canvas. PNG is rendered at SCALE.
W, H = 1120, 1050
SCALE = 2
PAD = 24  # minimum card / panel content padding
PILL_H = 24
PILL_GAP = 10
ICON = 32
TITLE_SIZE = 15
CAP_SIZE = 12
PILL_SIZE = 11
NAME_SIZE = 14
GROUP_SIZE = 12
PAGE_TITLE = 28
CALLOUT_SIZE = 13


def font(size: float, weight: int = 400) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONT_PATH), int(round(size)))
    opsz = min(max(float(size), 14.0), 32.0)
    f.set_variation_by_axes([opsz, float(weight)])
    return f


def text_w(s: str, size: float, weight: int = 400) -> float:
    # Slightly conservative vs Chrome's Inter so asserts stay valid at 2x.
    return float(font(size, weight).getlength(s)) * 1.02


@dataclass
class Box:
    name: str
    x: float
    y: float
    w: float
    h: float

    @property
    def l(self) -> float:
        return self.x

    @property
    def r(self) -> float:
        return self.x + self.w

    @property
    def t(self) -> float:
        return self.y

    @property
    def b(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


@dataclass
class Layout:
    errors: list[str] = field(default_factory=list)
    boxes: list[Box] = field(default_factory=list)
    svg: list[str] = field(default_factory=list)

    def add_box(self, name: str, x: float, y: float, w: float, h: float) -> Box:
        b = Box(name, x, y, w, h)
        self.boxes.append(b)
        return b

    def check_text(
        self,
        label: str,
        raw: str,
        left: float,
        right: float,
        container: Box,
        pad: float = PAD,
    ) -> None:
        if left < container.l + pad - 0.01 or right > container.r - pad + 0.01:
            self.errors.append(
                f"{label}: {raw!r} [{left:.1f},{right:.1f}] escapes {container.name} "
                f"[{container.l + pad:.1f},{container.r - pad:.1f}] (width={right-left:.1f})"
            )

    def text(
        self,
        raw: str,
        x: float,
        y: float,
        *,
        size: float,
        weight: int = 400,
        anchor: str = "start",
        fill: str = INK,
        cls: str = "",
        container: Box | None = None,
        pad: float = PAD,
    ) -> float:
        w = text_w(raw, size, weight)
        if anchor == "middle":
            left, right = x - w / 2, x + w / 2
            anchor_attr = ' text-anchor="middle"'
        elif anchor == "end":
            left, right = x - w, x
            anchor_attr = ' text-anchor="end"'
        else:
            left, right = x, x + w
            anchor_attr = ""
        if container is not None:
            self.check_text(container.name, raw, left, right, container, pad)
        cls_attr = f' class="{cls}"' if cls else ""
        fill_attr = f' fill="{fill}"'
        self.svg.append(
            f'<text{cls_attr} x="{x:.1f}" y="{y:.1f}" font-size="{size}" '
            f'font-weight="{weight}"{anchor_attr}{fill_attr}>{esc(raw)}</text>'
        )
        return w


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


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


def icon_at(name: str, x: float, y: float, size: float) -> str:
    inner = icon_inner(name)
    return (
        f'<g transform="translate({x:.1f},{y:.1f})">'
        f'<g transform="translate({-size / 2:.1f},{-size / 2:.1f}) scale({size / 24:.4f})">'
        f"{inner}</g></g>"
    )


def eyes() -> str:
    return (
        '<rect x="-11" y="-8" width="7" height="16" rx="3.5" fill="#FFFFFF"/>'
        '<rect x="4" y="-8" width="7" height="16" rx="3.5" fill="#FFFFFF"/>'
    )


def rounded_hex_path(radius: float = 34, corner: float = 7) -> str:
    verts = [
        (
            radius * math.cos(math.radians(i * 60 - 30)),
            radius * math.sin(math.radians(i * 60 - 30)),
        )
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


def lock_icon(x: float, y: float, color: str = VIOLET) -> str:
    return (
        f'<g transform="translate({x:.1f},{y:.1f})">'
        f'<rect x="-10" y="-1" width="20" height="15" rx="3" fill="{color}"/>'
        f'<path d="M-6,-1 V-8 a6,6 0 0 1 12,0 V-1" fill="none" stroke="{color}" stroke-width="2.2"/>'
        f'<circle cx="0" cy="6.5" r="2" fill="#FFFFFF"/></g>'
    )


def globe_icon(x: float, y: float, r: float = 14, color: str = BLUE) -> str:
    return (
        f'<g transform="translate({x:.1f},{y:.1f})">'
        f'<circle r="{r}" fill="none" stroke="{color}" stroke-width="2"/>'
        f'<ellipse rx="{r * 0.45:.1f}" ry="{r}" fill="none" stroke="{color}" stroke-width="1.6"/>'
        f'<path d="M{-r},0 H{r} M0,{-r} V{r}" fill="none" stroke="{color}" stroke-width="1.6"/>'
        f'<path d="M{-r * 0.85:.1f},{-r * 0.4:.1f} Q0,{-r * 0.15:.1f} {r * 0.85:.1f},{-r * 0.4:.1f}" '
        f'fill="none" stroke="{color}" stroke-width="1.4"/>'
        f'<path d="M{-r * 0.85:.1f},{r * 0.4:.1f} Q0,{r * 0.15:.1f} {r * 0.85:.1f},{r * 0.4:.1f}" '
        f'fill="none" stroke="{color}" stroke-width="1.4"/>'
        f"</g>"
    )


def list_icon(x: float, y: float) -> str:
    return (
        f'<g transform="translate({x:.1f},{y:.1f})">'
        f'<rect x="-11" y="-13" width="22" height="26" rx="3" fill="#111827"/>'
        f'<rect x="-7" y="-8" width="14" height="2.1" rx="1" fill="#EDEEF0"/>'
        f'<rect x="-7" y="-2.5" width="11" height="2" rx="1" fill="#9BA1AE"/>'
        f'<rect x="-7" y="3" width="13" height="2" rx="1" fill="#9BA1AE"/>'
        f'<rect x="-7" y="8.5" width="9" height="2" rx="1" fill="#9BA1AE"/>'
        f"</g>"
    )


def build() -> tuple[str, Layout]:
    L = Layout()
    L.svg.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" role="img" aria-label="How BotJail works">'
    )
    L.svg.append(f'<rect width="{W}" height="{H}" fill="{BG}"/>')
    L.svg.append(
        f"""<defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M0 0 L10 5 L0 10 z" fill="{LINE}"/>
    </marker>
    <marker id="arrow-deny" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M0 0 L10 5 L0 10 z" fill="{DENY}"/>
    </marker>
  </defs>
  <style>
    text {{ font-family: Inter, ui-sans-serif, system-ui, -apple-system, 'Segoe UI', sans-serif; fill: {INK}; }}
  </style>"""
    )

    page = L.add_box("page", 0, 0, W, H)
    L.text("How BotJail works", W / 2, 42, size=PAGE_TITLE, weight=700, anchor="middle", container=page, pad=40)

    margin = 48
    panel_w = W - 2 * margin
    px = margin

    def panel(name: str, x: float, y: float, w: float, h: float, label: str) -> Box:
        b = L.add_box(name, x, y, w, h)
        L.svg.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{PANEL}" stroke="{BORDER}"/>'
        )
        L.text(label, x + 18, y + 22, size=GROUP_SIZE, weight=600, fill=MUTED, container=b, pad=16)
        return b

    def card_rect(name: str, x: float, y: float, w: float, h: float) -> Box:
        b = L.add_box(name, x, y, w, h)
        L.svg.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{CARD}" stroke="{BORDER}"/>'
        )
        return b

    def icon_title_row(card: Box, icon_fn, title: str, cap: str, y: float) -> float:
        """Icon left of title+caption, vertically centered. Returns bottom y of the row."""
        title_h = TITLE_SIZE
        cap_h = CAP_SIZE + 4
        text_block_h = title_h + cap_h
        row_h = max(ICON, text_block_h)
        cy = y + row_h / 2
        icon_x = card.x + PAD + ICON / 2
        text_x = card.x + PAD + ICON + 12
        L.svg.append(icon_fn(icon_x, cy))
        # Title baseline ~ 0.35em above center of title line
        title_cy = cy - (cap_h / 2)
        cap_cy = cy + (title_h / 2)
        L.text(title, text_x, title_cy + TITLE_SIZE * 0.35, size=TITLE_SIZE, weight=700, container=card)
        L.text(cap, text_x, cap_cy + CAP_SIZE * 0.35, size=CAP_SIZE, weight=400, fill=MUTED, container=card)
        return y + row_h

    def pills(card: Box, items: list[tuple[str, str]], top: float) -> None:
        labels = [lab for lab, _kind in items]
        inner = card.w - 2 * PAD
        needed = max(text_w(lab, PILL_SIZE, 700) + 20 for lab in labels)
        if needed > inner + 0.01:
            L.errors.append(
                f"{card.name}: pills need {needed:.1f}px, inner width is {inner:.1f}px"
            )
        pw = min(inner, max(needed, 160))
        cx = card.cx
        for i, (lab, kind) in enumerate(items):
            cy = top + PILL_H / 2 + i * (PILL_H + PILL_GAP)
            if kind == "allow":
                bg, edge, fill = "#F0FDF4", "#BBF7D0", ALLOW
            else:
                bg, edge, fill = "#FFF1F2", "#FECDD3", DENY
            left = cx - pw / 2
            right = cx + pw / 2
            L.check_text(card.name + " pill", lab, left, right, card, PAD)
            if cy - PILL_H / 2 < card.t + PAD - 0.01 or cy + PILL_H / 2 > card.b - PAD + 0.01:
                L.errors.append(f"{card.name}: pill {lab!r} vertical overflow")
            L.svg.append(
                f'<rect x="{left:.1f}" y="{cy - PILL_H / 2:.1f}" width="{pw:.1f}" height="{PILL_H}" '
                f'rx="{PILL_H / 2}" fill="{bg}" stroke="{edge}"/>'
            )
            L.text(
                lab,
                cx,
                cy + PILL_SIZE * 0.35,
                size=PILL_SIZE,
                weight=700,
                anchor="middle",
                fill=fill,
                container=card,
            )

    def arrow(x1, y1, x2, y2, *, deny=False):
        color = DENY if deny else LINE
        marker = "arrow-deny" if deny else "arrow"
        dash = ' stroke-dasharray="6 5"' if deny else ""
        L.svg.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" '
            f'stroke-width="1.8"{dash} marker-end="url(#{marker})"/>'
        )

    def pill_on_arrow(x, y, label, kind, container: Box):
        """A single pill sitting on an arrow, must stay inside the panel."""
        pw = text_w(label, PILL_SIZE, 700) + 20
        ph = 22
        if kind == "deny":
            bg, edge, fill = "#FFF1F2", "#FECDD3", DENY
        else:
            bg, edge, fill = "#F0FDF4", "#BBF7D0", ALLOW
        left, right = x - pw / 2, x + pw / 2
        L.check_text(container.name + " arrow-pill", label, left, right, container, 12)
        L.svg.append(
            f'<rect x="{left:.1f}" y="{y - ph / 2:.1f}" width="{pw:.1f}" height="{ph}" '
            f'rx="{ph / 2}" fill="{bg}" stroke="{edge}"/>'
        )
        L.text(label, x, y + PILL_SIZE * 0.35, size=PILL_SIZE, weight=700, anchor="middle", fill=fill, container=container, pad=12)

    # ----- Panel 1: shared computer -----
    p1 = panel("shared-computer", px, 64, panel_w, 176, "Shared bot computer")
    # Tight trio centered in the panel, not stretched to the edges.
    mid_y = p1.y + 28 + (p1.h - 28) / 2  # below group label
    gap = 56
    cluster = 150 + gap + 90 + gap + 150
    left_cx = p1.cx - cluster / 2 + 75
    linux_cx = p1.cx
    right_cx = p1.cx + cluster / 2 - 75

    def avatar(cx: float, cy: float, color: str, tilt: float, name: str, cap: str, box_name: str) -> None:
        # Approximate tight bounding box around avatar + labels for asserts.
        b = L.add_box(box_name, cx - 70, cy - 44, 140, 128)
        L.svg.append(f'<g transform="translate({cx:.1f},{cy:.1f})">')
        L.svg.append(f'<g transform="rotate({tilt})"><path d="{rounded_hex_path()}" fill="{color}"/></g>')
        L.svg.append(eyes())
        L.svg.append("</g>")
        L.text(name, cx, cy + 50, size=NAME_SIZE, weight=700, anchor="middle", container=b, pad=4)
        L.text(cap, cx, cy + 68, size=CAP_SIZE, weight=400, fill=MUTED, anchor="middle", container=b, pad=4)

    avatar_cy = mid_y - 6
    avatar(left_cx, avatar_cy, YELLOW, 18, "bot-a", "Grok Bot agent", "avatar-a")
    avatar(right_cx, avatar_cy, VIOLET, -10, "bot-b", "Grok Bot agent", "avatar-b")

    # Linux mark sits tight above its label, group centered with the avatars.
    linux_box = L.add_box("linux-host", linux_cx - 50, mid_y - 40, 100, 80)
    L.svg.append(icon_at("linux", linux_cx, mid_y - 8, 36))
    L.text("Linux host", linux_cx, mid_y + 28, size=CAP_SIZE, weight=600, fill=MUTED, anchor="middle", container=linux_box, pad=0)

    # Arrow 1
    a1_y1, a1_y2 = p1.b + 6, p1.b + 34
    arrow(p1.cx, a1_y1, p1.cx, a1_y2)
    L.text("botjail run", p1.cx + 52, (a1_y1 + a1_y2) / 2 + 4, size=11, weight=500, fill=MUTED, anchor="middle", container=page, pad=20)

    # ----- Panel 2: sandboxes -----
    # Hug the icon + two short lines, with 24px padding. Do not share the
    # wider control-card width, which left these cards mostly blank.
    sb_text = max(text_w("botjail-a", TITLE_SIZE, 700), text_w("Only this home", CAP_SIZE, 400))
    sb_w = PAD + ICON + 12 + sb_text + PAD
    sb_h = PAD + max(ICON, TITLE_SIZE + CAP_SIZE + 4) + PAD
    pair_gap = 140
    p2_h = 40 + sb_h + 24
    p2 = panel("sandboxes", px, a1_y2 + 8, panel_w, p2_h, "Per-bot sandbox")
    pair_w = sb_w * 2 + pair_gap
    cax = p2.cx - pair_w / 2
    cay = p2.y + 40
    ca = card_rect("sandbox-a", cax, cay, sb_w, sb_h)
    cb = card_rect("sandbox-b", cax + sb_w + pair_gap, cay, sb_w, sb_h)
    icon_title_row(ca, lambda x, y: icon_at("linux", x, y, ICON), "botjail-a", "Only this home", ca.y + PAD)
    icon_title_row(cb, lambda x, y: icon_at("linux", x, y, ICON), "botjail-b", "Only this home", cb.y + PAD)

    # DENIED path in the gap, vertically centered with the cards — not on the cards.
    gap_cx = ca.r + pair_gap / 2
    gap_cy = ca.cy
    arrow(cb.x - 8, gap_cy, ca.r + 8, gap_cy, deny=True)
    pill_on_arrow(gap_cx, gap_cy, "DENIED", "deny", p2)

    a2_y1, a2_y2 = p2.b + 6, p2.b + 34
    arrow(p2.cx, a2_y1, p2.cx, a2_y2)

    # ----- Panel 3: broker + egress -----
    # Same width and top alignment; height hugs the pill count so the
    # two-pill broker card is not mostly blank.
    title_row_h = max(ICON, TITLE_SIZE + CAP_SIZE + 4)
    def card_h(n_pills: int) -> float:
        return PAD + title_row_h + 12 + n_pills * PILL_H + max(0, n_pills - 1) * PILL_GAP + PAD
    broker_h = card_h(2)
    egress_h = card_h(3)
    ctrl_w = 300
    ctrl_gap = 140
    p3_h = 40 + max(broker_h, egress_h) + 24
    p3 = panel("control", px, a2_y2 + 8, panel_w, p3_h, "Secrets and egress")
    pair3_w = ctrl_w * 2 + ctrl_gap
    c3x = p3.cx - pair3_w / 2
    c3y = p3.y + 40
    broker = card_rect("broker", c3x, c3y, ctrl_w, broker_h)
    egress = card_rect("egress", c3x + ctrl_w + ctrl_gap, c3y, ctrl_w, egress_h)
    row_b = icon_title_row(broker, lambda x, y: lock_icon(x, y, VIOLET), "Secret broker", "Own secrets only", broker.y + PAD)
    row_e = icon_title_row(egress, lambda x, y: globe_icon(x, y, 14, BLUE), "Egress", "Proxy and nftables", egress.y + PAD)
    pills(broker, [("own secret  ALLOWED", "allow"), ("cross-bot  DENIED", "deny")], row_b + 12)
    pills(egress, [
        ("example.com  ALLOWED", "allow"),
        ("example.org  DENIED", "deny"),
        ("direct  DENIED", "deny"),
    ], row_e + 12)

    a3_y1, a3_y2 = p3.b + 6, p3.b + 34
    arrow(p3.cx, a3_y1, p3.cx, a3_y2)

    # ----- Panel 4: audit (full-width thin bar, icon left of title) -----
    p4_h = 40 + 80
    p4 = panel("audit", px, a3_y2 + 8, panel_w, p4_h, "Audit")
    audit = card_rect("audit-card", p4.x + 20, p4.y + 36, p4.w - 40, 68)
    icon_title_row(audit, list_icon, "Audit log", "Runs, denials, and file events", audit.y + (audit.h - 36) / 2)

    # ----- Callouts along the bottom, two rows, like the AWS team figure -----
    notes = [
        "Each bot gets its own Linux user and home.",
        "The sandbox hides every other home.",
        "A bot can only read its own secrets.",
        "Listed hosts only. Direct traffic is dropped.",
        "Runs and denials go to the audit log.",
    ]
    cy0 = p4.b + 24
    gap_c = 14
    # Row of 3, then a centered row of 2, all the same width.
    cw3 = (panel_w - 2 * gap_c) / 3
    ch = 44
    for i, note in enumerate(notes[:3]):
        x = px + i * (cw3 + gap_c)
        box = L.add_box(f"callout-{i+1}", x, cy0, cw3, ch)
        L.svg.append(
            f'<rect x="{x}" y="{cy0}" width="{cw3}" height="{ch}" rx="10" fill="{ACCENT_BOX}" stroke="{ACCENT_EDGE}"/>'
        )
        label = f"{i+1}. {note}"
        L.text(
            label,
            x + 16,
            cy0 + 27,
            size=CALLOUT_SIZE,
            weight=400,
            fill=INK,
            container=box,
            pad=16,
        )
        # Number in accent color is part of the same string for measurement;
        # redraw the number in accent? Keep it simple and style via tspan but measure full string.
        # Replace last text with tspan version — already measured as full string.
        L.svg[-1] = (
            f'<text x="{x + 16:.1f}" y="{cy0 + 27:.1f}" font-size="{CALLOUT_SIZE}" font-weight="400">'
            f'<tspan fill="{ACCENT_TEXT}" font-weight="600">{i+1}. </tspan>'
            f'<tspan fill="{INK}">{esc(note)}</tspan></text>'
        )

    cy1 = cy0 + ch + 12
    cw2 = cw3  # same size as the row above
    row2_w = 2 * cw2 + gap_c
    x0 = px + (panel_w - row2_w) / 2
    for j, note in enumerate(notes[3:]):
        i = j + 3
        x = x0 + j * (cw2 + gap_c)
        box = L.add_box(f"callout-{i+1}", x, cy1, cw2, ch)
        L.svg.append(
            f'<rect x="{x}" y="{cy1}" width="{cw2}" height="{ch}" rx="10" fill="{ACCENT_BOX}" stroke="{ACCENT_EDGE}"/>'
        )
        L.text(f"{i+1}. {note}", x + 16, cy1 + 27, size=CALLOUT_SIZE, weight=400, container=box, pad=16)
        L.svg[-1] = (
            f'<text x="{x + 16:.1f}" y="{cy1 + 27:.1f}" font-size="{CALLOUT_SIZE}" font-weight="400">'
            f'<tspan fill="{ACCENT_TEXT}" font-weight="600">{i+1}. </tspan>'
            f'<tspan fill="{INK}">{esc(note)}</tspan></text>'
        )

    # Ensure callouts fit on the canvas.
    if cy1 + ch + 24 > H:
        L.errors.append(f"canvas too short: content ends at {cy1 + ch + 24:.0f}, H={H}")

    L.svg.append("</svg>")
    return "\n".join(L.svg), L


def render_png(svg_path: Path, png_path: Path) -> None:
    html = f"""<!doctype html><meta charset="utf-8">
<style>
  html,body{{margin:0;background:#fff;}}
  @font-face {{
    font-family: Inter;
    src: url('file://{FONT_PATH}') format('truetype');
    font-weight: 100 900;
  }}
</style>
<img src="architecture.svg" width="{W}" height="{H}" alt="">
"""
    html_path = svg_path.parent / "_architecture_preview.html"
    html_path.write_text(html)
    out = subprocess.run(
        [
            "/usr/bin/google-chrome",
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            f"--force-device-scale-factor={SCALE}",
            f"--window-size={W},{H}",
            f"--screenshot={png_path}",
            f"file://{html_path}",
        ],
        capture_output=True,
        text=True,
    )
    html_path.unlink(missing_ok=True)
    if out.returncode != 0 or not png_path.exists():
        fb = subprocess.run(
            ["rsvg-convert", "-w", str(W * SCALE), str(svg_path), "-o", str(png_path)],
            capture_output=True,
            text=True,
        )
        if fb.returncode != 0 or not png_path.exists():
            raise SystemExit(f"render failed\nchrome: {out.stderr[-500:]}\nrsvg: {fb.stderr[-500:]}")
        print("rendered with rsvg-convert (chrome failed)")
    else:
        print(f"rendered with chrome at {SCALE}x")


def write_crops(layout: Layout, png_path: Path) -> None:
    CROP_DIR.mkdir(parents=True, exist_ok=True)
    im = Image.open(png_path)
    pw, ph = im.size
    sx, sy = pw / W, ph / H

    def crop(name: str, x: float, y: float, w: float, h: float, pad: float = 10) -> Path:
        box = (
            max(0, int((x - pad) * sx)),
            max(0, int((y - pad) * sy)),
            min(pw, int((x + w + pad) * sx)),
            min(ph, int((y + h + pad) * sy)),
        )
        dest = CROP_DIR / f"{name}.png"
        im.crop(box).save(dest)
        return dest

    crop("full", 0, 0, W, H, pad=0)
    for b in layout.boxes:
        if b.name in {"page"}:
            continue
        crop(b.name, b.x, b.y, b.w, b.h)
    # Section slices
    # derive from boxes
    by = {b.name: b for b in layout.boxes}
    crop("section-title-shared", 0, 0, W, by["shared-computer"].b + 40, pad=0)
    crop("section-sandbox", 0, by["sandboxes"].t - 40, W, by["sandboxes"].h + 50, pad=0)
    crop("section-control", 0, by["control"].t - 40, W, by["control"].h + 50, pad=0)
    crop("section-audit-callouts", 0, by["audit"].t - 30, W, H - (by["audit"].t - 30), pad=0)
    print(f"wrote crops to {CROP_DIR}")


def main() -> int:
    svg, layout = build()
    if layout.errors:
        print("LAYOUT ASSERTIONS FAILED:", file=sys.stderr)
        for e in layout.errors:
            print(" -", e, file=sys.stderr)
        # Still write SVG so we can inspect, but do not overwrite a good PNG blindly.
        OUT_SVG.write_text(svg)
        return 1
    OUT_SVG.write_text(svg)
    render_png(OUT_SVG, OUT_PNG)
    write_crops(layout, OUT_PNG)
    print(f"wrote {OUT_SVG} ({OUT_SVG.stat().st_size} bytes)")
    print(f"wrote {OUT_PNG} ({OUT_PNG.stat().st_size} bytes, {Image.open(OUT_PNG).size})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

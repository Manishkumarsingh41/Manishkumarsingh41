#!/usr/bin/env python3
"""Build every animated panel of this GitHub profile.

    python scripts/build_profile.py

Reads profile.json and writes assets/*.svg. Python 3.9+, no packages needed.
When GITHUB_TOKEN is set (GitHub Actions sets it by itself) it also reads the
public GitHub numbers and redraws the languages, activity and snake pictures.
Without a token those files are left as they are.

Based on "Wired GitHub Profile" by Gh0st2222, MIT licence, see scripts/LICENSE.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import re
import sys
import urllib.request
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
FONT = ('ui-monospace,SFMono-Regular,Menlo,Consolas,"DejaVu Sans Mono",'
        '"Liberation Mono","Courier New",monospace')
CW = 0.602  # widest character width, in em, of the fonts above
HALF = 410  # width of a small card; two fit side by side on a computer

# --------------------------------------------------------------------------
# Themes. Set "theme" in profile.json to one of these names.
# --------------------------------------------------------------------------


def _theme(bg0, bg1, card, bar, track, border, accent, accent2, text, hi, muted, dots):
    return dict(bg0=bg0, bg1=bg1, card=card, bar=bar, track=track, border=border, accent=accent,
                accent2=accent2, text=text, hi=hi, muted=muted, dots=dots.split(","))


THEMES = {
    "space": _theme("#05030F", "#1A0E3D", "#0A0619", "#140B2E", "#221650", "#7A4BF7", "#B79CFF", "#FFCC59",
                    "#DDD5F5", "#F5F2FF", "#9C90C4", "#1C1340,#3D2787,#5B37C0,#8E63FF,#FFCC59"),
    "violet": _theme("#07040d", "#19092b", "#0c0716", "#150b24", "#211238", "#7a1fff", "#b44cff", "#ff4fd8",
                     "#e9e1f5", "#f8f2ff", "#9b8eb8", "#1a1428,#2e1a52,#5b2bb0,#9a3cff,#ff4fd8"),
    "matrix": _theme("#010a04", "#041c0d", "#030d06", "#06190d", "#0a2414", "#0f7a3a", "#00ff66", "#b6ffd3",
                     "#d6f5e3", "#eafff1", "#62a87c", "#0b1c11,#0a3d1f,#0f7a3a,#00c24e,#00ff66"),
    "emerald": _theme("#040907", "#0b1b15", "#07100c", "#0b1913", "#10271e", "#15803d", "#4ade80", "#5eead4",
                      "#dcefe4", "#f0fff6", "#6fa18a", "#14211a,#14532d,#15803d,#22c55e,#86efac"),
    "crimson": _theme("#05050a", "#1a0611", "#0b0b14", "#150a14", "#1f1220", "#ff1f4b", "#ff4d70", "#00e5ff",
                      "#dfe3f0", "#f4f6ff", "#8a93b3", "#1c1620,#3b0d1e,#7a1230,#c4163f,#ff1f4b"),
    "amber": _theme("#080500", "#1c1100", "#0d0900", "#170f02", "#261a05", "#c77700", "#ffb000", "#ffe08a",
                    "#ffe9b8", "#fff6df", "#a88d50", "#1f180a,#3d2a00,#7a5400,#c78a00,#ffb000"),
    "dark": _theme("#050506", "#111114", "#0a0a0c", "#121318", "#191b22", "#4a4e58", "#e6e8ee", "#b9bdc7",
                   "#d5d9e2", "#f6f7fa", "#8a8f9d", "#1b1b21,#2c2e35,#4b4f5a,#8b909c,#e6e8ee"),
}

# --------------------------------------------------------------------------
# Drawing helpers
# --------------------------------------------------------------------------


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def cut(s: str, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def wrap(s: str, n: int, max_lines: int) -> list[str]:
    lines, cur = [], ""
    for word in str(s).split():
        if cur and len(cur) + 1 + len(word) > n:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[: max_lines - 1] + [cut(" ".join(lines[max_lines - 1:]), n)]
    return lines


def text(x, y, s, size, fill, weight=None, anchor=None, extra="") -> str:
    a = f' font-weight="{weight}"' if weight else ""
    a += f' text-anchor="{anchor}"' if anchor else ""
    return f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" fill="{fill}"{a}{extra} xml:space="preserve">{esc(s)}</text>'


def svg(w, h, label, body, defs="", css="", gap=0) -> str:
    """One stand-alone SVG. People who ask for less motion get the still picture."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-gap} 0 {w + 2 * gap} {h + 3 * gap}" width="{w + 2 * gap}" height="{h + 3 * gap}" role="img" '
        f'aria-label="{esc(label)}">\n<title>{esc(label)}</title>\n'
        f'<defs>{defs}</defs>\n<style>text{{font-family:{FONT}}}{css}'
        f'@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}</style>\n{body}\n</svg>\n'
    )


def panel(t, w, h, title, label, body, cta="", defs="", css="", title_size=13) -> str:
    """Cut-corner card with a title bar."""
    c = 14
    pts = f"{c},1 {w - 1},1 {w - 1},{h - c} {w - c},{h - 1} 1,{h - 1} 1,{c}"
    frame = (
        f'<polygon points="{pts}" fill="url(#bg)"/>'
        f'<polygon points="{pts}" fill="url(#scan)"/>'
        f'<polygon class="edge" points="{pts}" fill="none" stroke="{t["border"]}" stroke-width="1.5"/>'
        f'<path d="M12 24V12h12" fill="none" stroke="{t["accent"]}" stroke-width="1.5" stroke-opacity=".8"/>'
        f'<path d="M{w - 40} {h - 10}h22" stroke="{t["accent2"]}" stroke-width="2" stroke-opacity=".8"/>'
        + text(22, 34, title, title_size, t["accent"], 700, extra=' letter-spacing="2"')
        + (text(w - 22, 34, cta, 13, t["accent2"], 700, "end") if cta else "")
        + f'<path d="M22 47H{w - 22}" stroke="{t["muted"]}" stroke-opacity=".32"/>'
    )
    d = (
        f'<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{t["card"]}"/>'
        f'<stop offset="1" stop-color="{t["bar"]}"/></linearGradient>'
        '<pattern id="scan" width="4" height="4" patternUnits="userSpaceOnUse">'
        '<rect width="4" height="1" fill="#000" opacity=".2"/></pattern>'
    ) + defs
    base = ".edge{animation:edge 5s ease-in-out infinite}@keyframes edge{50%{stroke-opacity:.5}}"
    return svg(w, h, label, frame + body, d, base + css, 3 if w == HALF else 0)


def chips(t, items, x0, y0, right, size=12, gap=7, line=27):
    """Small outlined labels that wrap. Returns the drawing and the next free y."""
    out, x, y = [], x0, y0
    for it in items:
        w = round(len(it) * size * CW + 15)
        if x > x0 and x + w > right:
            x, y = x0, y + line
        out.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="21" rx="4" fill="{t["track"]}" fill-opacity=".7" '
            f'stroke="{t["border"]}" stroke-opacity=".6"/>' + text(x + w / 2, y + 15, it, size, t["hi"], anchor="middle"))
        x += w + gap
    return "".join(out), y + line


# --------------------------------------------------------------------------
# Scene pieces: rocket, satellites, black hole
# --------------------------------------------------------------------------

ROCKET_CSS = (
    ".land{animation:land 11s -1.3s infinite}"
    "@keyframes land{0%{transform:translateY(var(--drop));opacity:0;animation-timing-function:cubic-bezier(.16,.62,.35,1)}"
    "5%{opacity:1}52%,94%{transform:translateY(0);opacity:1}99%,100%{transform:translateY(0);opacity:0}}"
    ".burn{opacity:0;animation:burn 11s -1.3s infinite}@keyframes burn{0%,51%{opacity:1}53%,100%{opacity:0}}"
    ".flick{animation:flick .16s ease-in-out infinite alternate}@keyframes flick{to{transform:scaleY(.68)}}"
    ".dust{opacity:0;animation:dust 11s -1.3s infinite}"
    "@keyframes dust{0%,46%{opacity:0;transform:scaleX(.3)}52%{opacity:.75}64%,100%{opacity:0;transform:scaleX(1.5)}}"
    ".down{animation:down 11s -1.3s infinite}@keyframes down{0%,52%{opacity:0}54%,95%{opacity:1}99%,100%{opacity:0}}"
)


def rocket(t, x, ground, s, drop) -> str:
    """Rocket whose feet stand on y=ground. Still picture: landed, engine off."""
    return (
        f'<g transform="translate({x} {ground}) scale({s})">'
        f'<g class="dust"><ellipse rx="34" ry="5" fill="{t["hi"]}" fill-opacity=".5"/></g>'
        f'<g class="land" style="--drop:{-drop / s:.0f}px">'
        f'<g class="burn" transform="translate(0 -9)"><g class="flick">'
        f'<path d="M-6 0Q-9 16 0 34Q9 16 6 0Z" fill="{t["accent2"]}"/>'
        f'<path d="M-3 0Q-4 9 0 18Q4 9 3 0Z" fill="#fff"/></g></g>'
        f'<path d="M-7 -16L-17 0M7 -16L17 0M-21 0h8M13 0h8" stroke="{t["muted"]}" stroke-width="2.4" fill="none" stroke-linecap="round"/>'
        f'<path d="M-8 -26L-16 -10L-8 -13ZM8 -26L16 -10L8 -13Z" fill="{t["border"]}"/>'
        f'<path d="M-8 -11V-50Q-8 -68 0 -78Q8 -68 8 -50V-11Z" fill="{t["hi"]}"/>'
        f'<path d="M2 -11V-75Q8 -66 8 -50V-11Z" fill="{t["muted"]}" fill-opacity=".45"/>'
        f'<path d="M-8 -57Q-6 -70 0 -78Q6 -70 8 -57Z" fill="{t["border"]}"/>'
        f'<circle cy="-44" r="3.6" fill="{t["bg0"]}" stroke="{t["accent2"]}" stroke-width="1.6"/>'
        f'<path d="M-5 -11h10l2 5h-14z" fill="{t["muted"]}"/>'
        f'</g></g>'
    )


def orbit(t, rx, squash, tilt, sats, secs, back=False) -> str:
    """Tilted ring with satellites that stay upright while they travel round it."""
    ring = f'<circle r="{rx}" fill="none" stroke="{t["accent"]}" stroke-opacity=".38" vector-effect="non-scaling-stroke"/>'
    cls = "spin back" if back else "spin"
    dots = ""
    for a in sats:
        r = math.radians(a)
        dots += (
            f'<g transform="translate({rx * math.cos(r):.1f} {rx * math.sin(r):.1f})"><g class="{cls} rev" style="animation-duration:{secs}s">'
            f'<g transform="scale(1 {1 / squash:.3f}) rotate({-tilt})"><rect x="-9" y="-1.6" width="18" height="3.2" rx=".8" fill="{t["border"]}"/>'
            f'<rect x="-2.8" y="-2.8" width="5.6" height="5.6" rx="1.2" fill="{t["accent2"]}"/></g></g></g>')
    return (f'<g transform="rotate({tilt}) scale(1 {squash})">{ring}'
            f'<g class="{cls}" style="animation-duration:{secs}s">{dots}</g></g>')


SPIN_CSS = (
    ".spin{animation:spin 20s linear infinite}.back{animation-direction:reverse}"
    ".rev{animation-direction:reverse}.back.rev{animation-direction:normal}@keyframes spin{to{transform:rotate(360deg)}}"
)


def black_hole(t, r) -> str:
    """Dark disc with a glowing ring that passes in front of it."""
    return (
        f'<circle r="{r * 3.1}" fill="url(#halo)"/>'
        f'<g transform="rotate(-14)"><ellipse rx="{r * 2.35:.1f}" ry="{r * .36:.1f}" fill="none" stroke="url(#disk)" stroke-width="{r * .2:.1f}" filter="url(#soft)"/></g>'
        f'<circle r="{r * 1.18:.1f}" fill="none" stroke="url(#ring)" stroke-width="{r * .2:.1f}" filter="url(#soft)"/>'
        f'<circle r="{r}" fill="#000"/>'
        f'<circle r="{r * 1.05:.1f}" fill="none" stroke="{t["hi"]}" stroke-opacity=".85" stroke-width="1.4"/>'
        f'<g transform="rotate(-14)"><path d="M{-r * 2.35:.1f} 0A{r * 2.35:.1f} {r * .36:.1f} 0 0 0 {r * 2.35:.1f} 0" fill="none" stroke="url(#disk)" stroke-width="{r * .22:.1f}" filter="url(#soft)"/></g>'
    )


def hole_defs(t) -> str:
    return (
        f'<radialGradient id="halo"><stop offset=".25" stop-color="{t["border"]}" stop-opacity=".5"/>'
        f'<stop offset="1" stop-color="{t["border"]}" stop-opacity="0"/></radialGradient>'
        f'<linearGradient id="ring" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{t["accent2"]}"/>'
        f'<stop offset="1" stop-color="{t["border"]}"/></linearGradient>'
        f'<linearGradient id="disk"><stop offset="0" stop-color="{t["border"]}" stop-opacity="0"/>'
        f'<stop offset=".22" stop-color="{t["accent2"]}"/><stop offset=".5" stop-color="{t["hi"]}"/>'
        f'<stop offset=".78" stop-color="{t["accent"]}"/><stop offset="1" stop-color="{t["border"]}" stop-opacity="0"/></linearGradient>'
        '<filter id="soft" x="-20%" y="-60%" width="140%" height="220%"><feGaussianBlur stdDeviation="2.6" result="b"/>'
        '<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>'
    )


def stars(t, w, h, n, seed) -> str:
    out, v = [], seed
    for i in range(n):
        v = (v * 48271) % 2147483647
        x = v % w
        v = (v * 48271) % 2147483647
        y = v % h
        tw = f' class="tw" style="animation-delay:-{v % 5000}ms"' if i % 3 == 0 else ""
        out.append(f'<circle cx="{x}" cy="{y}" r="{.7 + (v % 9) / 10:.1f}" fill="{t["hi"]}" opacity="{.25 + (v % 5) / 10:.2f}"{tw}/>')
    return "".join(out)


STAR_CSS = ".tw{animation:tw 4s ease-in-out infinite}@keyframes tw{50%{opacity:.08}}"


def floor(t, w, top, bottom, cx) -> str:
    """Moving grid that runs towards the reader."""
    lines = "".join(
        f'<path d="M{cx + dx} {top}L{cx + dx * 6} {bottom}" stroke="{t["border"]}" stroke-opacity=".34"/>'
        for dx in range(-int(w * .62), int(w * .62) + 1, 24))
    d, moving = bottom - top, ""
    for k in range(6):
        moving += (f'<path class="roll" d="M0 {top}H{w}" stroke="{t["border"]}" style="animation-delay:{-k * .6:.1f}s"/>')
    css = (".roll{stroke-opacity:.3;animation:roll 3.6s linear infinite}@keyframes roll{0%{transform:translateY(0);stroke-opacity:.05}"
           f"25%{{transform:translateY({d * .07:.0f}px)}}50%{{transform:translateY({d * .26:.0f}px);stroke-opacity:.5}}"
           f"75%{{transform:translateY({d * .58:.0f}px)}}100%{{transform:translateY({d}px);stroke-opacity:.5}}}}")
    return lines + moving + f'<path d="M0 {top}H{w}" stroke="{t["accent"]}" stroke-width="1.6"/>', css


def pad(t, x, y, rx) -> str:
    return (f'<ellipse cx="{x}" cy="{y}" rx="{rx}" ry="{rx * .17:.1f}" fill="{t["bg0"]}" stroke="{t["accent2"]}" stroke-width="1.8"/>'
            f'<ellipse cx="{x}" cy="{y}" rx="{rx * .56:.1f}" ry="{rx * .09:.1f}" fill="none" stroke="{t["accent2"]}" stroke-opacity=".6"/>')


GLITCH_CSS = (
    ".g{animation:0s steps(1,end) infinite}.g1{animation-name:g1}.g2{animation-name:g2}.g{animation-duration:7s}"
    "@keyframes g1{0%,90%,100%{transform:translate(0)}91%{transform:translate(-12px,3px)}93%{transform:translate(8px,-2px)}95%{transform:translate(-5px)}97%{transform:translate(0)}}"
    "@keyframes g2{0%,90%,100%{transform:translate(0)}91%{transform:translate(12px,-3px)}93%{transform:translate(-8px,2px)}95%{transform:translate(5px)}97%{transform:translate(0)}}"
)


def big_name(t, lines, x, y, size, lead) -> str:
    out = ""
    for i, s in enumerate(lines):
        yy = y + i * lead
        a = ' letter-spacing="0"'
        out += (text(x - 3, yy, s, size, t["border"], 800, extra=a + ' class="g g1"')
                + text(x + 3, yy, s, size, t["accent2"], 800, extra=a + ' class="g g2" fill-opacity=".75"')
                + text(x, yy, s, size, t["hi"], 800, extra=a))
    return out


# --------------------------------------------------------------------------
# Wide panels, each with a computer and a phone version
# --------------------------------------------------------------------------


def header(t, p, phone=False) -> str:
    w, h = (400, 470) if phone else (1000, 380)
    defs = hole_defs(t) + (
        f'<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{t["bg0"]}"/>'
        f'<stop offset=".74" stop-color="{t["bg1"]}"/><stop offset="1" stop-color="{t["bg0"]}"/></linearGradient>'
        f'<clipPath id="fr"><rect width="{w}" height="{h}" rx="10"/></clipPath>'
        '<pattern id="scan" width="4" height="4" patternUnits="userSpaceOnUse"><rect width="4" height="1" fill="#000" opacity=".2"/></pattern>')
    label = f'{p["name"]}. {p["headline"]}. {p["pitch"]} {p["status"].capitalize()}.'
    css = SPIN_CSS + ROCKET_CSS + STAR_CSS + GLITCH_CSS + ".on{animation:on 1.8s ease-in-out infinite}@keyframes on{50%{opacity:.25}}"
    tick = "     //     ".join(p["ticker"]) + "     //     "
    if phone:
        top, bottom, cx = 366, 440, 200
        size = min(54, int(352 / (max(map(len, p["name_lines"])) * CW)))
        front = (
            f'<circle class="on" cx="25" cy="27" r="4.5" fill="{t["accent2"]}"/>'
            + text(37, 32, p["status"], 14, t["accent2"], 700, extra=' letter-spacing="1.5"')
            + big_name(t, p["name_lines"], 20, 88, size, size + 2)
            + "".join(text(20, 174 + i * 22, s, 15.5, t["accent"], 700) for i, s in enumerate(p["headline_short"])))
        hx, hy, r, rx, rs, drop = 132, 286, 27, 306, .92, 170
        ring = orbit(t, 104, .3, -14, (20, 200), 26)
        fs, ty = 13, 460
    else:
        top, bottom, cx = 276, 348, 500
        size = min(74, int(520 / (max(map(len, p["name_lines"])) * CW)))
        front = (
            f'<circle class="on" cx="830" cy="30" r="5" fill="{t["accent2"]}"/>'
            + text(844, 35, p["status"], 14, t["accent2"], 700, extra=' letter-spacing="2"')
            + big_name(t, p["name_lines"], 44, 98, size, size + 2)
            + text(46, 212, p["headline"], 16.5, t["accent"], 700)
            + text(46, 242, p["pitch"], 15.5, t["text"]))
        hx, hy, r, rx, rs, drop = 742, 142, 42, 908, 1.28, 250
        ring = orbit(t, 172, .3, -14, (10, 130, 250), 34)
        fs, ty = 12.5, 369
    grid, fcss = floor(t, w, top, bottom, cx)
    ground = top + (28 if phone else 32)
    tw = len(tick) * fs * CW * 1.02
    body = (
        f'<g clip-path="url(#fr)"><rect width="{w}" height="{h}" fill="url(#sky)"/>{stars(t, w, top - 6, 26 if phone else 60, 77)}'
        f'<g transform="translate({hx} {hy})">{ring}{black_hole(t, r)}</g>{grid}'
        f'{pad(t, rx, ground, 40 if phone else 52)}{rocket(t, rx, ground, rs, drop)}'
        + ("" if phone else f'<g class="down">{text(rx, ground + 26, "LANDED", 11.5, t["accent2"], 700, "middle", " letter-spacing=" + chr(34) + "2" + chr(34))}</g>')
        + f'<rect width="{w}" height="{h}" fill="url(#scan)"/>{front}'
        f'<rect y="{bottom}" width="{w}" height="{h - bottom}" fill="{t["bg0"]}"/><path d="M0 {bottom + .5}H{w}" stroke="{t["border"]}" stroke-opacity=".8"/>'
        f'<g class="tick">' + "".join(
            f'<text x="{k * tw:.0f}" y="{ty}" font-size="{fs}" fill="{t["text"]}" textLength="{tw:.0f}" xml:space="preserve">{esc(tick)}</text>'
            for k in range(2))
        + f'</g></g><rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="10" fill="none" stroke="{t["border"]}" stroke-width="1.5"/>'
        f'<path d="M14 36V14h22M{w - 14} 36V14H{w - 36}" fill="none" stroke="{t["accent"]}" stroke-width="2" stroke-opacity="{0 if phone else .85}"/>')
    css += fcss + f".tick{{animation:tick {tw / 34:.0f}s linear infinite}}@keyframes tick{{to{{transform:translateX(-{tw:.0f}px)}}}}"
    return svg(w, h, label, body, defs, css)


def terminal(t, p, phone=False) -> str:
    fs = 14.5 if phone else 16.5
    cols = 41 if phone else 57
    step = 27 if phone else 29
    x, y = (20, 76) if phone else (40, 88)
    rows, n, clock, said = [], 0, .4, []

    def line(parts, secs):
        nonlocal n, clock
        spans = "".join(f'<tspan fill="{c}"{" font-weight=" + chr(34) + "700" + chr(34) if b else ""}>{esc(s)}</tspan>' for s, c, b in parts)
        chars = sum(len(s) for s, _, _ in parts)
        rows.append(
            f'<text class="ty" x="{x}" y="{y + n * step}" font-size="{fs}" xml:space="preserve" '
            f'style="animation-duration:{secs}s;animation-delay:{clock:.2f}s;animation-timing-function:steps({chars},end)">{spans}</text>')
        n += 1
        clock += secs

    for block in p["terminal"]:
        said.append(block["cmd"])
        line([("$ ", t["accent2"], True), (cut(block["cmd"], cols - 2), t["hi"], False)], .35)
        clock += .08
        for o in block["out"]:
            if isinstance(o, list):
                k, v = o
                dots = "." * max(3, min(cols, 50) - len(k) - len(v) - 4)
                line([(f"> {k} ", t["muted"], False), (dots + " ", t["border"], False), (v, t["accent"], True)], .28)
                said.append(f"{k}: {v}")
            else:
                line([(cut(o, cols), t["accent"], True)], .3)
                said.append(o)
        clock += .15
    w = 400 if phone else 1000
    h = y + n * step + 28
    cur = (f'<text x="{x}" y="{y + n * step}" font-size="{fs}" fill="{t["accent2"]}" font-weight="700" class="late" style="animation-delay:{clock:.2f}s">$</text>'
           f'<rect class="cur" x="{x + fs * CW * 2:.0f}" y="{y + n * step - fs * .82:.0f}" width="{fs * .58:.0f}" height="{fs:.0f}" fill="{t["accent"]}" style="animation-delay:{clock:.2f}s"/>')
    side = ""
    if not phone:
        sx, sw = 640, 324
        art = ["     /\\     ", "    /  \\    ", "   |    |   ", "   | () |   ", "   |    |   ", "  /|    |\\  ", " /_|____|_\\ ", "    /||\\    "]
        side = (f'<g transform="translate({sx} 68)"><rect width="{sw}" height="{h - 92}" rx="8" fill="{t["track"]}" fill-opacity=".4" stroke="{t["border"]}" stroke-opacity=".5"/>'
                + "".join(text(sw / 2, 36 + i * 16.5, s, 14, t["accent2"] if i == 7 else t["accent"], 700, "middle", ' class="lift"') for i, s in enumerate(art))
                + f'<path d="M18 {36 + 8 * 16.5:.0f}H{sw - 18}" stroke="{t["muted"]}" stroke-opacity=".35"/>'
                + "".join(text(18, 194 + i * 26, k, 13.5, t["muted"]) + text(96, 194 + i * 26, cut(v, 25), 13.5, t["hi"], 700)
                          for i, (k, v) in enumerate(p["neofetch"])) + "</g>")
        said += [f"{k}: {v}" for k, v in p["neofetch"]]
    user = p["username"].lower()
    body = (
        f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="10" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.5"/>'
        f'<path d="M1.5 42V11Q1.5 1.5 11 1.5H{w - 11}Q{w - 1.5} 1.5 {w - 1.5} 11V42Z" fill="{t["bar"]}"/><path d="M1 42H{w - 1}" stroke="{t["border"]}" stroke-opacity=".55"/>'
        f'<circle cx="24" cy="21.5" r="5.5" fill="{t["border"]}"/><circle cx="43" cy="21.5" r="5.5" fill="{t["muted"]}"/><circle cx="62" cy="21.5" r="5.5" fill="{t["accent2"]}"/>'
        + text(w / 2 + (30 if phone else 0), 26, f"{user}: ~", 13, t["muted"], anchor="middle")
        + f'<rect x="2" y="43" width="{w - 4}" height="{h - 45}" fill="url(#scan)"/>' + "".join(rows) + cur + side)
    defs = '<pattern id="scan" width="4" height="4" patternUnits="userSpaceOnUse"><rect width="4" height="1" fill="#000" opacity=".2"/></pattern>'
    css = (".ty{animation:ty .5s both}@keyframes ty{from{clip-path:inset(-20% 100% -20% 0)}to{clip-path:inset(-20% -2% -20% 0)}}"
           ".late{animation:late .01s both}@keyframes late{from{opacity:0}to{opacity:1}}"
           ".cur{animation:cur 1.1s steps(1,end) infinite both}@keyframes cur{0%{opacity:0}1%{opacity:1}50%{opacity:0}}")
    return svg(w, h, "Terminal. " + ". ".join(said) + ".", body, defs, css)


def footer(t, p, phone=False) -> str:
    w, h = (400, 128) if phone else (1000, 150)
    m = 58 if phone else 64

    def beat(x):
        return f"H{x}L{x + 14} {m - 38}L{x + 28} {m + 32}L{x + 41} {m - 15}L{x + 54} {m}"

    wave = f"M0 {m}" + "".join(beat(x) for x in ((60, 270) if phone else (120, 480, 830))) + f"H{w}"
    body = (
        f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="10" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.5"/>'
        + "".join(f'<path d="M{x} 2V{h - 2}" stroke="{t["muted"]}" stroke-opacity=".07"/>' for x in range(50, w, 50))
        + f'<path d="{wave}" fill="none" stroke="{t["accent"]}" stroke-opacity=".3" stroke-width="2" stroke-linejoin="round"/>'
        f'<path class="pulse" d="{wave}" pathLength="1000" fill="none" stroke="{t["accent2"]}" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round" stroke-dasharray="150 1200"/>'
        + text(w / 2, h - 22, p["footer"], 14 if phone else 15, t["hi"], 700, "middle", f' letter-spacing="{0 if phone else 2}"'))
    css = ".pulse{stroke-dashoffset:150;animation:pulse 4.5s linear infinite}@keyframes pulse{to{stroke-dashoffset:-1000}}"
    return svg(w, h, p["footer"], body, "", css)


def divider(t, p) -> str:
    body = (
        f'<path d="M0 15H446M554 15H1000" stroke="{t["muted"]}" stroke-opacity=".45"/>'
        f'<rect class="run" y="14" width="160" height="2" fill="url(#g)"/>'
        f'<path d="M460 15l11-7 11 7-11 7zM518 15l11-7 11 7-11 7z" fill="none" stroke="{t["border"]}" stroke-width="1.5"/>'
        f'<path class="on" d="M489 15l11-7 11 7-11 7z" fill="{t["accent2"]}"/>')
    defs = (f'<linearGradient id="g"><stop offset="0" stop-color="{t["border"]}" stop-opacity="0"/><stop offset=".5" stop-color="{t["border"]}"/>'
            f'<stop offset="1" stop-color="{t["border"]}" stop-opacity="0"/></linearGradient>')
    css = ".run{transform:translateX(-200px);animation:run 5s linear infinite}@keyframes run{to{transform:translateX(1000px)}}.on{animation:on 2.2s infinite}@keyframes on{50%{opacity:.35}}"
    return svg(1000, 30, "", body, defs, css).replace('role="img" aria-label=""', 'aria-hidden="true"').replace("<title></title>\n", "")


# --------------------------------------------------------------------------
# Small cards
# --------------------------------------------------------------------------


def row(t, y, key, val, color=None, x=118) -> str:
    return text(22, y, key, 14, t["muted"]) + text(x, y, cut(val, 32), 14.5, color or t["hi"], 700)


def identity(t, p) -> str:
    body = "".join(row(t, 78 + i * 32, k, v, t["accent2"] if k == "role" else None) for i, (k, v) in enumerate(p["identity"][:5]))
    return panel(t, HALF, 230, "IDENTITY", "Identity. " + ". ".join(f"{k}: {v}" for k, v in p["identity"]) + ".", body)


def availability(t, p) -> str:
    a = p["availability"]
    body = (
        text(22, 78, "status", 14, t["muted"]) + f'<circle class="on" cx="124" cy="73" r="5" fill="{t["accent2"]}"/>'
        + text(137, 78, p["status"], 14.5, t["accent2"], 800) + text(22, 108, "roles", 14, t["muted"])
        + "".join(text(118, 108 + i * 20, s, 14, t["hi"], 700) for i, s in enumerate(a["roles"][:2]))
        + "".join(row(t, 156 + i * 26, k, v) for i, (k, v) in enumerate(a["rows"][:3])))
    label = f'{p["status"].capitalize()}. Roles: {" ".join(a["roles"])}. ' + ". ".join(f"{k}: {v}" for k, v in a["rows"]) + ". Email me."
    return panel(t, HALF, 230, "AVAILABILITY", label, body, "email me ↗", css=".on{animation:on 1.8s infinite}@keyframes on{50%{opacity:.25}}")


def mission(t, p, m) -> str:
    css, defs = STAR_CSS, '<clipPath id="win"><rect x="22" y="58" width="366" height="112" rx="6"/></clipPath>'
    win = f'<rect x="22" y="58" width="366" height="112" rx="6" fill="{t["bg0"]}"/><g clip-path="url(#win)"><g transform="translate(22 58)">{stars(t, 366, 108, 22, 5 if m["scene"] == "rocket" else 9)}</g>'
    if m["scene"] == "rocket":
        css += ROCKET_CSS
        win += (f'<path d="M22 156H388V170H22Z" fill="{t["bar"]}"/><path d="M22 156H388" stroke="{t["accent"]}" stroke-opacity=".8"/>'
                f'<path d="M171 155H239" stroke="{t["accent2"]}" stroke-width="4"/>'
                + "".join(f'<path class="wind" d="M{x} {y}h{l}" stroke="{t["accent"]}" stroke-opacity=".5" style="animation-delay:-{d}s"/>' for x, y, l, d in ((40, 84, 34, 0), (60, 112, 22, 1.1), (30, 134, 40, 2.2), (70, 70, 26, 2.9)))
                + rocket(t, 205, 153, .84, 130))
        css += ".wind{animation:wind 4s linear infinite}@keyframes wind{from{transform:translateX(-90px)}to{transform:translateX(380px)}}"
    else:
        css += SPIN_CSS
        defs += (f'<radialGradient id="gl" cx=".35" cy=".3" r=".8"><stop offset="0" stop-color="{t["accent"]}"/><stop offset=".55" stop-color="{t["border"]}"/>'
                 f'<stop offset="1" stop-color="{t["bg1"]}"/></radialGradient>')
        globe = (f'<circle r="27" fill="url(#gl)"/><g fill="none" stroke="{t["hi"]}" stroke-opacity=".4"><ellipse rx="11" ry="27"/><ellipse rx="22" ry="27"/>'
                 f'<path d="M-27 0H27M-23.5 -13H23.5M-23.5 13H23.5"/></g>')
        win += (f'<g transform="translate(205 114)">{orbit(t, 132, .26, 12, (0, 90, 180, 270), 17)}{orbit(t, 104, .34, -22, (30, 150, 270), 13, True)}{globe}</g>')
    win += f'</g><rect x="22" y="58" width="366" height="112" rx="6" fill="none" stroke="{t["border"]}" stroke-opacity=".55"/>'
    body = win
    for i, (k, a, b) in enumerate(m["metrics"][:2]):
        y = 200 + i * 29
        body += text(22, y, k, 13.5, t["text"])
        body += (f'<text x="388" y="{y}" text-anchor="end" font-size="16" xml:space="preserve"><tspan fill="{t["muted"]}">{esc(a)} → </tspan>'
                 f'<tspan fill="{t["accent2"]}" font-weight="800">{esc(b)}</tspan></text>')
    body += text(22, 260, m["note"], 13, t["muted"])
    label = f'{m["title"].capitalize()}. ' + ". ".join(f"{k}: from {a} to {b}" for k, a, b in m["metrics"]) + f'. {m["note"]}.'
    return panel(t, HALF, 280, m["title"], label, body, m["cta"], defs, css)


def project(t, p, q) -> str:
    lines = wrap(q["text"], 41, 3)
    c, _ = chips(t, q["tags"], 22, 153, 392)
    body = text(22, 68, q["sub"], 13.5, t["accent2"]) + "".join(text(22, 93 + i * 20, s, 14.5, t["text"]) for i, s in enumerate(lines)) + c
    label = f'{q["title"]}: {q["sub"]}. {q["text"]} Built with {", ".join(q["tags"])}.'
    out = panel(t, HALF, 190, "", label, body, "↗")
    title = text(22, 35, q["title"], 18, t["hi"], 800)
    return out.replace(f'<text x="22" y="34" font-size="13" fill="{t["accent"]}" font-weight="700" letter-spacing="2" xml:space="preserve"></text>', title)


def research(t, p) -> str:
    r = p["research"]
    body = (text(22, 98, r["number"], 42, t["accent2"], 800)
            + "".join(text(190, 80 + i * 20, s, 14, t["text"]) for i, s in enumerate(r["caption"]))
            + text(22, 138, r["title"], 17, t["hi"], 800)
            + "".join(text(22, 162 + i * 20, s, 14, t["text"]) for i, s in enumerate(wrap(r["text"], 43, 2)))
            + text(22, 212, r["foot"], 13, t["muted"]))
    return panel(t, HALF, 230, "RESEARCH", f'Research. {r["title"]}: {r["text"]} {r["number"]} {" ".join(r["caption"])}. {r["foot"]}.', body, "read paper ↗")


def achievements(t, p) -> str:
    body = "".join(
        f'<path d="M22 {72 + i * 52}l6-6 6 6-6 6z" fill="{t["accent2"]}"/>' + text(46, 77 + i * 52, a, 15.5, t["hi"], 800) + text(46, 97 + i * 52, b, 13.5, t["muted"])
        for i, (a, b) in enumerate(p["achievements"][:3]))
    return panel(t, HALF, 230, "ACHIEVEMENTS", "Achievements. " + ". ".join(f"{a}, {b}" for a, b in p["achievements"]) + ".", body)


def stack(t, p, s) -> str:
    y, body = 62, ""
    for k, items in s["rows"]:
        c, ny = chips(t, items, 92, y, 392)
        body += text(22, y + 15, k, 13.5, t["accent2"], 700) + c
        y = ny + 7
    return panel(t, HALF, 262, s["title"], f'{s["title"].capitalize()}. ' + ". ".join(f'{k}: {", ".join(v)}' for k, v in s["rows"]) + ".", body)


def button(t, p, b) -> str:
    _, label, strong = b
    w = 146
    fill, ink = (t["accent2"], t["bg0"]) if strong else (t["bar"], t["hi"])
    body = (f'<path d="M9 1H{w - 1}V31L{w - 9} 39H1V9Z" fill="{fill}" stroke="{t["accent2"] if strong else t["border"]}" stroke-width="1.5"/>'
            + text(w / 2, 25, label, 14.5, ink, 700, "middle"))
    return svg(w, 40, label, body, gap=2)


# --------------------------------------------------------------------------
# Live numbers from GitHub
# --------------------------------------------------------------------------

QUERY = """query($login:String!){user(login:$login){
  repositories(first:100,privacy:PUBLIC,ownerAffiliations:OWNER,orderBy:{field:PUSHED_AT,direction:DESC}){
    totalCount nodes{isFork stargazerCount languages(first:12,orderBy:{field:SIZE,direction:DESC}){edges{size node{name}}}}}
  contributionsCollection{contributionCalendar{totalContributions weeks{contributionDays{date weekday contributionCount}}}}}}"""


def fetch(login: str, token: str) -> dict:
    req = urllib.request.Request(
        "https://api.github.com/graphql", method="POST",
        data=json.dumps({"query": QUERY, "variables": {"login": login}}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json", "User-Agent": "profile-builder"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode())
    user = (data.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub sent no user data: {data.get('errors')}")
    return user


def numbers(user: dict, hide: list[str]) -> dict:
    repos = user["repositories"]
    size: dict[str, float] = {}
    for r in repos["nodes"]:
        if r["isFork"]:
            continue
        for e in (r.get("languages") or {}).get("edges") or []:
            size[e["node"]["name"]] = size.get(e["node"]["name"], 0) + e["size"]
    total = sum(size.values())
    langs = sorted(((n, 100 * s / total) for n, s in size.items() if n not in hide), key=lambda x: -x[1])[:5] if total else []
    cal = user["contributionsCollection"]["contributionCalendar"]
    weeks = [[(d["weekday"], d["contributionCount"], d["date"]) for d in w["contributionDays"]] for w in cal["weeks"]]
    if not weeks or not any(weeks):
        raise RuntimeError("GitHub sent an empty contribution calendar")
    return dict(langs=langs, other=max(0.0, 100 - sum(p for _, p in langs)), repos=repos["totalCount"],
                stars=sum(r["stargazerCount"] for r in repos["nodes"]), contributions=cal["totalContributions"], weeks=weeks)


def languages(t, p, s) -> str:
    rows = s["langs"] + ([("Other", s["other"])] if s["other"] >= .05 else [])
    top = max((v for _, v in rows), default=1)
    body = ""
    for i, (n, v) in enumerate(rows):
        y = 78 + i * 26
        w = max(3, v / top * 150)
        body += (text(22, y, cut(n, 17), 13.5, t["hi"], 700) + f'<rect x="170" y="{y - 10}" width="150" height="11" rx="2" fill="{t["track"]}"/>'
                 f'<rect x="170" y="{y - 10}" width="{w:.1f}" height="11" rx="2" fill="{t["muted"] if n == "Other" else t["border"]}"/>'
                 + text(388, y, f"{v:.1f}%", 13.5, t["text"], 700, "end"))
    label = "Languages by code size in my public repositories. " + ", ".join(f"{n} {v:.1f}%" for n, v in rows) + "."
    return panel(t, HALF, 230, "LANGUAGES", label, body).replace("</svg>", text(388, 34, "by code size", 12.5, t["muted"], anchor="end") + "\n</svg>")


def activity(t, p, s) -> str:
    body = ""
    for x, v, k in ((22, s["contributions"], "contributions"), (170, s["repos"], "public repos"), (302, s["stars"], "stars")):
        body += text(x, 92, f"{v:,}", 30, t["accent2"] if x == 22 else t["hi"], 800) + text(x, 112, k, 13, t["muted"])
    weekly = [sum(c for _, c, _ in w) for w in s["weeks"]][-53:]
    top, x0, x1, y0, y1 = max(max(weekly), 1), 22, 388, 188, 130
    pts = [(x0 + i * (x1 - x0) / max(1, len(weekly) - 1), y0 - v / top * (y0 - y1)) for i, v in enumerate(weekly)]
    line = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    body += (f'<path d="{line}L{x1} {y0}L{x0} {y0}Z" fill="url(#area)"/><path d="{line}" fill="none" stroke="{t["accent"]}" stroke-width="2" stroke-linejoin="round"/>'
             f'<path class="scan" d="{line}" pathLength="1000" fill="none" stroke="{t["accent2"]}" stroke-width="2.6" stroke-linecap="round" stroke-dasharray="60 1100"/>'
             f'<path d="M{x0} {y0}H{x1}" stroke="{t["muted"]}" stroke-opacity=".4"/>' + text(x0, 207, "1 year ago", 12.5, t["muted"]) + text(x1, 207, "now", 12.5, t["muted"], anchor="end"))
    defs = (f'<linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{t["border"]}" stop-opacity=".55"/>'
            f'<stop offset="1" stop-color="{t["border"]}" stop-opacity=".03"/></linearGradient>')
    css = ".scan{stroke-dashoffset:60;animation:scan 5s linear infinite}@keyframes scan{to{stroke-dashoffset:-1000}}"
    label = f'{s["contributions"]:,} contributions in the last year, {s["repos"]} public repositories, {s["stars"]} stars.'
    return panel(t, HALF, 230, "GITHUB, LAST YEAR", label, body, defs=defs, css=css)


def snake_route(cells: dict, cols: int) -> tuple[list, dict]:
    """Walk to the nearest filled day, leaning left to right, never turning back on itself."""
    left, pos, face = {c for c, n in cells.items() if n}, (-1, 3), (1, 0)
    route, eaten = [pos], {}
    while left:
        start = min(x for x, _ in left)
        goal = min(left, key=lambda c: (abs(c[0] - pos[0]) + abs(c[1] - pos[1]) + 1.4 * (c[0] - start), c))
        seen, todo = {(pos, face): None}, deque([(pos, face)])
        while todo:
            state = todo.popleft()
            (x, y), f = state
            if (x, y) == goal:
                break
            for d in (f, (0, 1), (0, -1), (1, 0), (-1, 0)):
                nxt = ((x + d[0], y + d[1]), d)
                if d != (-f[0], -f[1]) and -1 <= nxt[0][0] <= cols and -1 <= nxt[0][1] <= 7 and nxt not in seen:
                    seen[nxt] = state
                    todo.append(nxt)
        path = []
        while state != (pos, face):
            path.append(state)
            state = seen[state]
        for (c, f) in reversed(path):
            route.append(c)
            pos, face = c, f
            if c in left:
                left.discard(c)
                eaten[c] = len(route) - 1
    y = pos[1]
    route += [(x, y) for x in range(pos[0] + 1, cols + 7)]
    return route, eaten


def snake(t, p, s, phone=False) -> str:
    weeks = s["weeks"][-20:] if phone else s["weeks"][-53:]
    cols, pitch, box, x0, y0 = len(weeks), 17.6, 13.6, 25 if phone else 34, 82
    cells = {(x, wd): c for x, w in enumerate(weeks) for wd, c, _ in w}
    filled = sorted(c for w in s["weeks"] for _, c, _ in w if c)
    q = [filled[int(len(filled) * k)] for k in (.25, .5, .75)] if filled else [1, 1, 1]

    def level(c):
        return 0 if not c else 1 + sum(c > k for k in q)

    route, eaten = snake_route(cells, cols)
    steps, sec = len(route), len(route) * .085
    css, body, last = "", "", ""
    for x, w in enumerate(weeks):
        name = dt.date.fromisoformat(w[0][2]).strftime("%b")
        if name != last and x < cols - 2 and (x == 0 or w[0][2][8:] <= "07"):
            body += text(x0 + x * pitch, 72, name, 12, t["muted"])
            last = name
    for (x, y), c in sorted(cells.items()):
        cls = ""
        if (x, y) in eaten:
            k = eaten[(x, y)] / steps * 100
            css += f"@keyframes e{x}_{y}{{0%,{k:.2f}%{{fill:{t['dots'][level(c)]}}}{k + .01:.2f}%,99.5%{{fill:{t['dots'][0]}}}}}"
            cls = f' style="animation:e{x}_{y} {sec:.1f}s linear infinite"'
        body += f'<rect x="{x0 + x * pitch:.1f}" y="{y0 + y * pitch:.1f}" width="{box}" height="{box}" rx="3" fill="{t["dots"][level(c)]}"{cls}/>'
    keys = [f"{i / (steps - 1) * 100:.2f}%{{transform:translate({a * pitch:.1f}px,{b * pitch:.1f}px)}}" for i, (a, b) in enumerate(route)
            if i in (0, steps - 1) or (a - route[i - 1][0], b - route[i - 1][1]) != (route[i + 1][0] - a, route[i + 1][1] - b)]
    css += "@keyframes mv{" + "".join(keys) + "}"
    a, b = route[0]
    for i in range(4, -1, -1):
        d = i * 1.1
        body += (f'<rect class="sn" x="{x0 + d / 2 - .3:.1f}" y="{y0 + d / 2 - .3:.1f}" width="{box + .6 - d:.1f}" height="{box + .6 - d:.1f}" rx="{4.4 - i * .3:.1f}" '
                 f'fill="{t["hi"] if i == 0 else t["accent"]}" style="animation-delay:{i * .085:.3f}s"/>')
    css += f".sn{{transform:translate({(a - 4) * pitch:.0f}px,{b * pitch:.0f}px);animation:mv {sec:.1f}s linear infinite both}}"
    h = round(y0 + 7 * pitch + 24)
    w = 400 if phone else 1000
    defs = f'<clipPath id="win"><rect x="3" y="50" width="{w - 6}" height="{h - 54}"/></clipPath>'
    label = "A snake eats my latest GitHub contributions." if phone else f'A snake eats my {s["contributions"]:,} GitHub contributions from the last year.'
    return panel(t, w, h, "CONTRIBUTION SNAKE", label, f'<g clip-path="url(#win)">{body}</g>', defs=defs, css=css, title_size=13 if phone else 15)


# --------------------------------------------------------------------------


def main() -> int:
    p = json.loads((ROOT / "profile.json").read_text(encoding="utf-8"))
    if p.get("theme") not in THEMES:
        print(f'Unknown theme "{p.get("theme")}". Use one of: {", ".join(THEMES)}', file=sys.stderr)
        return 1
    t = THEMES[p["theme"]]
    out = {
        "header": header(t, p), "header-phone": header(t, p, True), "terminal": terminal(t, p), "terminal-phone": terminal(t, p, True),
        "footer": footer(t, p), "footer-phone": footer(t, p, True), "divider": divider(t, p), "identity": identity(t, p),
        "availability": availability(t, p), "research": research(t, p), "achievements": achievements(t, p),
    }
    out.update({m["file"]: mission(t, p, m) for m in p["missions"]})
    out.update({q["file"]: project(t, p, q) for q in p["projects"]})
    out.update({s["file"]: stack(t, p, s) for s in p["stack"]})
    out.update({b[0]: button(t, p, b) for b in p["buttons"]})

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        try:
            s = numbers(fetch(p["username"], token), p.get("hide_languages", []))
            out.update(activity=activity(t, p, s), snake=snake(t, p, s))
            out["snake-phone"] = snake(t, p, s, True)
            if s["langs"]:
                out["languages"] = languages(t, p, s)
        except Exception as e:  # keep the last good pictures when GitHub does not answer
            print(f"::warning::GitHub numbers were not updated this time: {e}")
    else:
        print("No GITHUB_TOKEN, so languages, activity and snake keep their last numbers.")

    ASSETS.mkdir(exist_ok=True)
    for name, code in out.items():
        if not re.fullmatch(r"[a-z0-9-]+", name):
            print(f'File name "{name}" may only use a-z, 0-9 and "-"', file=sys.stderr)
            return 1
        (ASSETS / f"{name}.svg").write_text(code, encoding="utf-8")
    print(f"Built {len(out)} panels with the {p['theme']} theme.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

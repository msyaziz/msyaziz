#!/usr/bin/env python3
"""Generate Gruvbox Dark & Light neofetch-style GitHub profile SVGs.

Uses only the Python standard library for SVG rendering and GitHub API stats
updates so GitHub Actions requires zero external packages. Pillow is imported
lazily only when ``--photo`` is provided.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import html
import json
import os
from pathlib import Path
import sys
from typing import Any
import urllib.error
import urllib.request

# ---------------------------------------------------------------------------
# Profile configuration
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"
ASCII_DARK_PATH = ASSETS_DIR / "ascii_dark.txt"
ASCII_LIGHT_PATH = ASSETS_DIR / "ascii_light.txt"
STATS_CACHE_PATH = ASSETS_DIR / "stats_cache.json"
DARK_SVG_PATH = ROOT_DIR / "dark_mode.svg"
LIGHT_SVG_PATH = ROOT_DIR / "light_mode.svg"

USERNAME = "msyaziz"
INCLUDE_FORKS = False

SVG_WIDTH = 900
SVG_HEIGHT = 480
ASCII_COLS = 74
ASCII_ROWS = 42
BRAILLE_COLS = 58
BRAILLE_ROWS = 29
BLOCKS_COLS = 64
BLOCKS_ROWS = 34
# Default line-height ratio (relative to font-size). 1.35 matches editor
# line spacing so Braille rows keep clear vertical gaps; use 1.20 for tight
# 1:1 square dots.
BRAILLE_LINE_HEIGHT_RATIO = 1.35

# Ramps ordered from darkest pixel (index 0) to brightest pixel (last index).
ASCII_RAMP_DARK = " .:-=+*#%@"
ASCII_RAMP_LIGHT = "@%#*+=-:. "
BLOCKS_RAMP_DARK = " ░▒▓█"
BLOCKS_RAMP_LIGHT = "█▓▒░ "

FONT_FAMILY = (
    "'JetBrains Mono', 'Fira Code', 'SFMono-Regular', "
    "Consolas, 'Liberation Mono', Menlo, monospace"
)

ABOUT_LINES: list[tuple[str, str]] = [
    ("Role", "Informatics Student"),
    ("Focus", "Backend, Systems & Networking"),
]

TECH_STACK_LINES: list[tuple[str, str]] = [
    ("Languages", "PHP, C, C++, Python, JavaScript"),
    ("Frontend", "HTML, CSS"),
    ("Backend", "Node.js, Express, REST API, PDO"),
    ("Databases", "PostgreSQL, MariaDB, MySQL"),
    ("Infra & Ops", "Linux, Bash, Docker, Nginx, Git"),
    ("Networking", "Cloudflare Tunnel, Tailscale, SSH, HTTP/DNS"),
]

# Replace or remove placeholder Email / LinkedIn entries before publishing.
CONTACT_LINES: list[tuple[str, str]] = [
    ("GitHub", "github.com/msyaziz"),
#    ("Email", "zzsyukron@gmail.com"),
    ("LinkedIn", "linkedin.com/in/muhammadazizsyukron"),
]

THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "bg": "#282828",
        "titlebar": "#1d2021",
        "border": "#504945",
        "divider": "#3c3836",
        "fg": "#ebdbb2",
        "muted": "#928374",
        "ascii": "#ebdbb2",
        "header": "#fabd2f",
        "section": "#fe8019",
        "key": "#83a598",
        "stat_value": "#b8bb26",
        "dots": ("#fb4934", "#fabd2f", "#b8bb26"),
        "swatches": (
            "#282828",
            "#cc241d",
            "#98971a",
            "#d79921",
            "#458588",
            "#b16286",
            "#689d6a",
            "#a89984",
        ),
    },
    "light": {
        "bg": "#fbf1c7",
        "titlebar": "#f2e5bc",
        "border": "#d5c4a1",
        "divider": "#d5c4a1",
        "fg": "#3c3836",
        "muted": "#7c6f64",
        "ascii": "#3c3836",
        "header": "#b57614",
        "section": "#af3a03",
        "key": "#076678",
        "stat_value": "#79740e",
        "dots": ("#cc241d", "#d79921", "#79740e"),
        "swatches": (
            "#3c3836",
            "#9d0006",
            "#79740e",
            "#b57614",
            "#076678",
            "#8f3f71",
            "#427b58",
            "#7c6f64",
        ),
    },
}


# ---------------------------------------------------------------------------
# Photo -> ASCII conversion (lazy Pillow import)
# ---------------------------------------------------------------------------

def _crop_square_portrait_bias(image: Any) -> Any:
    """Crop image to a 1:1 square biased upward for portrait headshots."""
    width, height = image.size
    if width == height:
        return image
    if height > width:
        side = width
        top = int((height - side) * 0.15)
        return image.crop((0, top, side, top + side))
    side = height
    left = (width - side) // 2
    return image.crop((left, 0, left + side, side))


def _has_dark_background(image: Any) -> bool:
    """Detect whether a portrait image has a dark studio background via corners."""
    w, h = image.size
    patch = max(4, min(w, h) // 16)
    corners = [
        image.crop((0, 0, patch, patch)),
        image.crop((w - patch, 0, w, patch)),
        image.crop((0, h - patch, patch, h)),
        image.crop((w - patch, h - patch, w, h)),
    ]
    means = []
    for c in corners:
        px = list(c.get_flattened_data()) if hasattr(c, "get_flattened_data") else list(c.getdata())
        means.append(sum(px) / max(1, len(px)))
    return (sum(means) / len(means)) < 32


def _get_pixels(image: Any) -> list[int]:
    if hasattr(image, "get_flattened_data"):
        return list(image.get_flattened_data())
    return list(image.getdata())


def _render_ramp_text(
    image: Any,
    cols: int,
    rows: int,
    ramp: str,
    resample: Any,
    gamma: float = 0.72,
    skip_dark_bg: bool = False,
    bg_cut: int = 6,
) -> str:
    resized = image.resize((cols, rows), resample)
    pixels = _get_pixels(resized)
    ramp_last = len(ramp) - 1
    lines: list[str] = []
    for row in range(rows):
        start = row * cols
        chars: list[str] = []
        for value in pixels[start : start + cols]:
            if value <= bg_cut and (skip_dark_bg or ramp[0] == " "):
                chars.append(" ")
            else:
                norm = max(0.0, (value - bg_cut) / max(1.0, 255.0 - bg_cut)) ** gamma
                chars.append(ramp[min(ramp_last, max(0, round(norm * ramp_last)))])
        lines.append("".join(chars))
    return "\n".join(lines) + "\n"


def _render_braille_text(
    image: Any,
    cols: int,
    rows: int,
    resample: Any,
    dark_mode: bool,
    gamma: float = 0.72,
    contrast: float = 1.25,
    skip_dark_bg: bool = True,
    bg_cut: int = 6,
    image_enhance_mod: Any = None,
    dither_enum: Any = None,
) -> str:
    bw, bh = cols * 2, rows * 4
    work = image
    if image_enhance_mod is not None:
        work = image_enhance_mod.Contrast(work).enhance(contrast)
    work = work.resize((bw, bh), resample)
    lut = [
        0 if i <= bg_cut else min(255, int(((i - bg_cut) / max(1.0, 255.0 - bg_cut)) ** gamma * 255))
        for i in range(256)
    ]
    work = work.point(lut)
    dithered = work.convert("1", dither=dither_enum)
    px_orig = work.load()
    px = dithered.load()
    dot_bits = (
        (0, 0, 0x01), (0, 1, 0x02), (0, 2, 0x04), (0, 3, 0x40),
        (1, 0, 0x08), (1, 1, 0x10), (1, 2, 0x20), (1, 3, 0x80),
    )
    lines: list[str] = []
    for r in range(rows):
        chars: list[str] = []
        for c in range(cols):
            code = 0
            for dx, dy, bit in dot_bits:
                x, y = c * 2 + dx, r * 4 + dy
                val = px[x, y]
                orig = px_orig[x, y]
                if dark_mode:
                    if val > 0:
                        code |= bit
                else:
                    if skip_dark_bg:
                        if orig > 0 and val == 0:
                            code |= bit
                    else:
                        if val == 0:
                            code |= bit
            chars.append(chr(0x2800 + code) if code else " ")
        lines.append("".join(chars))
    return "\n".join(lines) + "\n"


def convert_photo_to_ascii(
    photo_path: Path,
    invert: bool = False,
    style: str = "braille",
) -> None:
    """Convert a portrait image into dark and light text-art files."""
    if not photo_path.is_file():
        raise FileNotFoundError(f"Photo not found: {photo_path}")

    try:
        from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    except ImportError as exc:
        raise RuntimeError(
            "Pillow is required for --photo. Install it with: pip install pillow"
        ) from exc

    with Image.open(photo_path) as raw_img:
        img = ImageOps.exif_transpose(raw_img).convert("L")
        img = _crop_square_portrait_bias(img)
        img = img.filter(ImageFilter.UnsharpMask(radius=2.0, percent=170, threshold=2))
        img = ImageOps.autocontrast(img, cutoff=0.5)
        if invert:
            img = ImageOps.invert(img)
        dark_bg = _has_dark_background(img)
        resample = getattr(Image, "Resampling", Image).LANCZOS
        dither_enum = getattr(Image, "Dither", Image).FLOYDSTEINBERG

        if style == "braille":
            dark_ascii = _render_braille_text(
                img, BRAILLE_COLS, BRAILLE_ROWS, resample,
                dark_mode=True, gamma=0.72, contrast=1.25,
                skip_dark_bg=dark_bg, image_enhance_mod=ImageEnhance,
                dither_enum=dither_enum,
            )
            light_ascii = _render_braille_text(
                img, BRAILLE_COLS, BRAILLE_ROWS, resample,
                dark_mode=False, gamma=0.72, contrast=1.40,
                skip_dark_bg=dark_bg, image_enhance_mod=ImageEnhance,
                dither_enum=dither_enum,
            )
        elif style == "blocks":
            dark_ascii = _render_ramp_text(
                img, BLOCKS_COLS, BLOCKS_ROWS, BLOCKS_RAMP_DARK, resample,
                gamma=0.70, skip_dark_bg=dark_bg,
            )
            light_ascii = _render_ramp_text(
                img, BLOCKS_COLS, BLOCKS_ROWS, BLOCKS_RAMP_LIGHT, resample,
                gamma=0.74, skip_dark_bg=dark_bg,
            )
        else:
            dark_ascii = _render_ramp_text(
                img, ASCII_COLS, ASCII_ROWS, ASCII_RAMP_DARK, resample,
                gamma=0.72, skip_dark_bg=dark_bg,
            )
            light_ascii = _render_ramp_text(
                img, ASCII_COLS, ASCII_ROWS, ASCII_RAMP_LIGHT, resample,
                gamma=0.76, skip_dark_bg=dark_bg,
            )

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    ASCII_DARK_PATH.write_text(dark_ascii, encoding="utf-8")
    ASCII_LIGHT_PATH.write_text(light_ascii, encoding="utf-8")


# ---------------------------------------------------------------------------
# GitHub stats fetching (stdlib only)
# ---------------------------------------------------------------------------

def load_stats_cache() -> dict[str, Any]:
    default: dict[str, Any] = {
        "username": USERNAME,
        "repos": 0,
        "stars": 0,
        "commits_1y": 0,
        "followers": 0,
        "updated_at": None,
    }
    if not STATS_CACHE_PATH.is_file():
        return default
    try:
        data = json.loads(STATS_CACHE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            default.update(data)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Warning: failed to read {STATS_CACHE_PATH}: {exc}", file=sys.stderr)
    return default


def _http_json(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any] | None = None,
) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def _fetch_rest_stats(username: str, token: str | None) -> dict[str, int]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "msyaziz-profile-readme-builder",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    user_data = _http_json(f"https://api.github.com/users/{username}", headers)
    repos_count = int(user_data.get("public_repos", 0))
    followers_count = int(user_data.get("followers", 0))

    total_stars = 0
    page = 1
    while True:
        repos_url = (
            f"https://api.github.com/users/{username}/repos"
            f"?per_page=100&type=owner&page={page}"
        )
        repos_page = _http_json(repos_url, headers)
        if not isinstance(repos_page, list) or not repos_page:
            break
        for repo in repos_page:
            if not INCLUDE_FORKS and repo.get("fork"):
                continue
            total_stars += int(repo.get("stargazers_count", 0))
        if len(repos_page) < 100:
            break
        page += 1

    return {
        "repos": repos_count,
        "stars": total_stars,
        "followers": followers_count,
    }


def _fetch_commits_1y(username: str, token: str) -> int:
    now = datetime.now(timezone.utc)
    one_year_ago = now - timedelta(days=365)

    query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          totalCommitContributions
          restrictedContributionsCount
        }
      }
    }
    """
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "msyaziz-profile-readme-builder",
    }
    payload = {
        "query": query,
        "variables": {
            "login": username,
            "from": one_year_ago.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "to": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
    }
    result = _http_json("https://api.github.com/graphql", headers, payload)
    if result.get("errors"):
        raise RuntimeError(f"GraphQL errors: {result['errors']}")
    collection = (
        result.get("data", {})
        .get("user", {})
        .get("contributionsCollection", {})
    )
    return int(collection.get("totalCommitContributions", 0)) + int(
        collection.get("restrictedContributionsCount", 0)
    )


def update_stats_cache(username: str) -> dict[str, Any]:
    """Fetch GitHub stats and merge them into stats_cache.json safely."""
    stats = load_stats_cache()
    stats["username"] = username
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    updated_any = False

    try:
        rest_stats = _fetch_rest_stats(username, token)
        stats.update(rest_stats)
        updated_any = True
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        print(
            f"Warning: REST stats update failed for {username}: {exc}. "
            "Keeping cached values.",
            file=sys.stderr,
        )

    if token:
        try:
            stats["commits_1y"] = _fetch_commits_1y(username, token)
            updated_any = True
        except (urllib.error.URLError, TimeoutError, ValueError, RuntimeError, OSError) as exc:
            print(
                f"Warning: GraphQL commits update failed for {username}: {exc}. "
                "Keeping cached commits_1y.",
                file=sys.stderr,
            )
    else:
        print(
            "Warning: GH_TOKEN/GITHUB_TOKEN not set; keeping cached commits_1y.",
            file=sys.stderr,
        )

    if updated_any:
        stats["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    STATS_CACHE_PATH.write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    return stats


# ---------------------------------------------------------------------------
# SVG rendering
# ---------------------------------------------------------------------------

def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def _read_ascii_lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        return []
    cols = max(len(line) for line in lines)
    return [line.ljust(cols) for line in lines]


def _format_int(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "0"


def render_svg(
    theme_name: str,
    ascii_lines: list[str],
    stats: dict[str, Any],
    username: str,
    line_height: float | None = None,
) -> str:
    """Render a 900x480 Gruvbox terminal SVG for the requested theme."""
    t = THEMES[theme_name]
    title_text = f"{username}@github"

    # Auto-size portrait art cleanly inside the left panel (x=12..354, y=62..454)
    rows = max(1, len(ascii_lines))
    cols = max(1, max((len(ln) for ln in ascii_lines), default=1))
    is_braille = any("\u2800" <= ch <= "\u28ff" for ln in ascii_lines for ch in ln)
    char_w_ratio = 0.60
    if line_height is not None:
        lh_ratio = line_height
    elif is_braille:
        lh_ratio = BRAILLE_LINE_HEIGHT_RATIO
    else:
        lh_ratio = (cols / rows) * char_w_ratio
    box_w = 308.0
    box_h = 360.0
    ascii_fsize = min(12.0, box_w / (cols * char_w_ratio), box_h / (rows * lh_ratio))
    ascii_step_y = ascii_fsize * lh_ratio
    art_w = cols * ascii_fsize * char_w_ratio
    art_h = rows * ascii_step_y
    ascii_x = 12.0 + (342.0 - art_w) / 2.0
    ascii_start_y = 60.0 + (396.0 - art_h) / 2.0 + ascii_fsize * 0.85

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{SVG_WIDTH}" '
        f'height="{SVG_HEIGHT}" viewBox="0 0 {SVG_WIDTH} {SVG_HEIGHT}" '
        f'role="img" aria-label="{_esc(title_text)} profile terminal">',
        "  <style>",
        f"    .mono {{ font-family: {FONT_FAMILY}; }}",
        f"    .ascii {{ font-size: {ascii_fsize:.2f}px; fill: {t['ascii']}; white-space: pre; }}",
        f"    .titlebar-text {{ font-size: 12px; fill: {t['muted']}; font-weight: 600; }}",
        f"    .header {{ font-size: 14px; fill: {t['header']}; font-weight: 700; }}",
        f"    .sep {{ font-size: 12px; fill: {t['muted']}; }}",
        f"    .section {{ font-size: 12px; fill: {t['section']}; font-weight: 700; }}",
        f"    .key {{ font-size: 12.5px; fill: {t['key']}; font-weight: 600; }}",
        f"    .val {{ font-size: 12.5px; fill: {t['fg']}; }}",
        f"    .stat {{ font-size: 12.5px; fill: {t['stat_value']}; font-weight: 700; }}",
        "  </style>",
        "",
        "  <!-- Terminal window frame -->",
        f'  <rect x="12" y="12" width="{SVG_WIDTH - 24}" height="{SVG_HEIGHT - 24}" '
        f'rx="12" fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1.5" />',
        f'  <path d="M24 12 H{SVG_WIDTH - 24} A12 12 0 0 1 {SVG_WIDTH - 12} 24 V48 '
        f'H12 V24 A12 12 0 0 1 24 12 Z" fill="{t["titlebar"]}" />',
        f'  <line x1="12" y1="48" x2="{SVG_WIDTH - 12}" y2="48" '
        f'stroke="{t["divider"]}" stroke-width="1" />',
    ]

    # Window control dots
    for idx, color in enumerate(t["dots"]):
        cx = 34 + idx * 18
        parts.append(f'  <circle cx="{cx}" cy="30" r="5.5" fill="{color}" />')

    # Centered title bar text
    parts.append(
        f'  <text x="{SVG_WIDTH // 2}" y="34" text-anchor="middle" '
        f'class="mono titlebar-text">{_esc(title_text)}</text>'
    )

    # Vertical divider between ASCII portrait and info blocks
    parts.append(
        f'  <line x1="354" y1="68" x2="354" y2="448" '
        f'stroke="{t["divider"]}" stroke-width="1" stroke-dasharray="3,4" />'
    )

    # Left panel: auto-centered portrait text art
    parts.append("")
    parts.append("  <!-- ASCII / Braille portrait -->")
    for row_idx, line in enumerate(ascii_lines):
        y = ascii_start_y + row_idx * ascii_step_y
        # Convert spaces to NBSP so every SVG renderer preserves column alignment.
        safe_line = _esc(line).replace(" ", "&#160;")
        parts.append(
            f'  <text x="{ascii_x:.1f}" y="{y:.1f}" class="mono ascii" '
            f'xml:space="preserve">{safe_line}</text>'
        )

    # Right panel: neofetch-style profile blocks
    x_left = 376
    x_val = 482
    parts.append("")
    parts.append("  <!-- Profile header -->")
    parts.append(
        f'  <text x="{x_left}" y="76" class="mono header">{_esc(title_text)}</text>'
    )
    parts.append(
        f'  <text x="{x_left}" y="92" class="mono sep">{_esc("-" * len(title_text))}</text>'
    )

    def add_section(title: str, rows: list[tuple[str, str]], start_y: int) -> int:
        parts.append("")
        parts.append(
            f'  <text x="{x_left}" y="{start_y}" class="mono section">'
            f"[{_esc(title)}]</text>"
        )
        y = start_y + 17
        for key, value in rows:
            parts.append(
                f'  <text x="{x_left}" y="{y}" class="mono key">{_esc(key)}</text>'
            )
            parts.append(
                f'  <text x="{x_val}" y="{y}" class="mono val">{_esc(value)}</text>'
            )
            y += 17
        return y

    next_y = add_section("About", ABOUT_LINES, 116)
    next_y = add_section("Tech Stack", TECH_STACK_LINES, next_y + 9)
    next_y = add_section("Contact", CONTACT_LINES, next_y + 9)

    # GitHub Stats block (2x2 compact grid)
    stats_y = next_y + 9
    parts.append("")
    parts.append(
        f'  <text x="{x_left}" y="{stats_y}" class="mono section">[GitHub Stats]</text>'
    )
    row1_y = stats_y + 17
    row2_y = row1_y + 17

    col2_key_x = 610
    col2_val_x = 702

    parts.extend(
        [
            f'  <text x="{x_left}" y="{row1_y}" class="mono key">Repos</text>',
            f'  <text x="{x_val}" y="{row1_y}" class="mono stat">'
            f'{_esc(_format_int(stats.get("repos", 0)))}</text>',
            f'  <text x="{col2_key_x}" y="{row1_y}" class="mono key">Stars</text>',
            f'  <text x="{col2_val_x}" y="{row1_y}" class="mono stat">'
            f'{_esc(_format_int(stats.get("stars", 0)))}</text>',
            f'  <text x="{x_left}" y="{row2_y}" class="mono key">Commits (1y)</text>',
            f'  <text x="{x_val}" y="{row2_y}" class="mono stat">'
            f'{_esc(_format_int(stats.get("commits_1y", 0)))}</text>',
            f'  <text x="{col2_key_x}" y="{row2_y}" class="mono key">Followers</text>',
            f'  <text x="{col2_val_x}" y="{row2_y}" class="mono stat">'
            f'{_esc(_format_int(stats.get("followers", 0)))}</text>',
        ]
    )

    # Gruvbox color swatch strip
    swatch_y = 432
    parts.append("")
    parts.append("  <!-- Gruvbox palette swatches -->")
    for idx, swatch_color in enumerate(t["swatches"]):
        sx = x_left + idx * 32
        parts.append(
            f'  <rect x="{sx}" y="{swatch_y}" width="26" height="12" rx="3" '
            f'fill="{swatch_color}" stroke="{t["border"]}" stroke-width="0.6" />'
        )

    parts.append("</svg>")
    parts.append("")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate dark_mode.svg and light_mode.svg for GitHub profile."
    )
    parser.add_argument(
        "--photo",
        type=Path,
        help="Path to a source portrait image to convert into ASCII art.",
    )
    parser.add_argument(
        "--invert",
        action="store_true",
        help="Invert image brightness before mapping (for bright backgrounds).",
    )
    parser.add_argument(
        "--style",
        choices=("braille", "blocks", "ascii"),
        default="braille",
        help="Portrait rendering style: braille (sharpest, default), blocks, or ascii.",
    )
    parser.add_argument(
        "--line-height",
        type=float,
        default=None,
        help=(
            f"Override portrait line-height ratio relative to font-size "
            f"(default for braille: {BRAILLE_LINE_HEIGHT_RATIO}, try 1.20 for tight dots "
            f"or 1.45 for taller spacing)."
        ),
    )
    parser.add_argument(
        "--update-stats",
        action="store_true",
        help="Fetch GitHub stats via REST/GraphQL API and update assets/stats_cache.json.",
    )
    parser.add_argument(
        "--username",
        default=USERNAME,
        help=f"GitHub username (default: {USERNAME}).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if args.photo is not None:
        convert_photo_to_ascii(args.photo, invert=args.invert, style=args.style)

    if args.update_stats:
        stats = update_stats_cache(args.username)
    else:
        stats = load_stats_cache()

    dark_ascii = _read_ascii_lines(ASCII_DARK_PATH)
    light_ascii = _read_ascii_lines(ASCII_LIGHT_PATH)

    DARK_SVG_PATH.write_text(
        render_svg("dark", dark_ascii, stats, args.username, line_height=args.line_height),
        encoding="utf-8",
    )
    LIGHT_SVG_PATH.write_text(
        render_svg("light", light_ascii, stats, args.username, line_height=args.line_height),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

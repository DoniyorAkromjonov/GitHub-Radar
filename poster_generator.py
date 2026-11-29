"""Reusable Pillow renderer for GitHub Radar editorial poster templates.

This renderer is intentionally separate from Telegram publishing until the
visual previews are reviewed. Pass real repository/article dictionaries and
optional local logo/image paths to the public render functions.
"""
from __future__ import annotations

from datetime import datetime
import math
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
SIZE = (1122, 1402)
WHITE = (246, 247, 249)
MUTED = (178, 185, 192)
RED = (242, 66, 64)
BLUE = (104, 160, 255)


def _font(size: int, style: str = "regular") -> ImageFont.FreeTypeFont:
    names = {
        "regular": "segoeui.ttf", "bold": "segoeuib.ttf", "italic": "segoeuii.ttf",
        "bold_italic": "segoeuiz.ttf", "mono": "consola.ttf",
    }
    path = Path("C:/Windows/Fonts") / names.get(style, "arial.ttf")
    if not path.exists():
        return ImageFont.load_default()
    return ImageFont.truetype(str(path), size=size)


def _cover(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    image = image.convert("RGB")
    width, height = size
    ratio = max(width / image.width, height / image.height)
    resized = image.resize((round(image.width * ratio), round(image.height * ratio)), Image.Resampling.LANCZOS)
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in str(text).split():
        trial = f"{line} {word}".strip()
        if line and draw.textbbox((0, 0), trial, font=font)[2] > max_width:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return lines


def _draw_wrapped(
    draw: ImageDraw.ImageDraw, text: str, xy: tuple[int, int], font: ImageFont.FreeTypeFont,
    fill: tuple[int, ...], max_width: int, max_lines: int | None = None, line_gap: int = 9,
) -> int:
    lines = _wrap(draw, text, font, max_width)
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
        while lines[-1] and draw.textbbox((0, 0), lines[-1] + "…", font=font)[2] > max_width:
            lines[-1] = lines[-1][:-1]
        lines[-1] = lines[-1].rstrip(" ,.;:") + "…"
    x, y = xy
    line_height = draw.textbbox((0, 0), "AgЙ", font=font)[3] + line_gap
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += line_height
    return y


def _header(image: Image.Image, news: bool = False) -> None:
    draw = ImageDraw.Draw(image, "RGBA")
    draw.ellipse((48, 33, 122, 107), fill=(250, 251, 252, 255))
    logo = Image.open(ASSETS / "github_invertocat_black.png").convert("RGBA")
    bbox = logo.getchannel("A").getbbox()
    if bbox:
        logo = logo.crop(bbox)
    logo.thumbnail((56, 56), Image.Resampling.LANCZOS)
    image.alpha_composite(logo, dest=(85 - logo.width // 2, 70 - logo.height // 2))
    draw = ImageDraw.Draw(image, "RGBA")
    draw.text((143, 33), "GitHub Radar", font=_font(40, "bold"), fill=WHITE)
    # Keep the tagline below the large wordmark so the two text baselines never collide.
    draw.text((146, 86), "WE SCAN. YOU DISCOVER.", font=_font(17, "mono"), fill=(218, 222, 228))
    if news:
        draw.rounded_rectangle((892, 43, 1062, 99), radius=20, fill=(35, 17, 30, 220), outline=(242, 66, 64, 190), width=2)
        draw.ellipse((913, 64, 929, 80), fill=RED)
        draw.text((944, 56), "NEWS", font=_font(25, "bold"), fill=(255, 228, 228))


def _draw_repo_mark(draw: ImageDraw.ImageDraw, name: str, box: tuple[int, int, int, int], dark: bool = False) -> None:
    x0, y0, x1, y1 = box
    base = (24, 27, 31) if not dark else (232, 235, 238)
    fg = (240, 243, 246) if not dark else (22, 25, 29)
    draw.rounded_rectangle(box, radius=18, fill=base, outline=(115, 122, 130), width=2)
    initial = (name[:1] or "R").upper()
    font = _font(42, "bold")
    bounds = draw.textbbox((0, 0), initial, font=font)
    text_width, text_height = bounds[2] - bounds[0], bounds[3] - bounds[1]
    draw.text(((x0 + x1 - text_width) // 2, (y0 + y1 - text_height) // 2 - 5), initial, font=font, fill=fg)
    draw.rounded_rectangle((x0 + 20, y1 - 11, x1 - 20, y1 - 7), radius=2, fill=RED)


def _format_date(value: str | None) -> str:
    if not value:
        return "—"
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%d.%m.%Y")
    except (ValueError, AttributeError):
        try:
            return datetime.strptime(value[:25], "%a, %d %b %Y %H:%M:%S").strftime("%d.%m.%Y")
        except ValueError:
            return value[:10]


def _draw_tags(draw: ImageDraw.ImageDraw, tags: list[str], x: int, y: int, max_width: int, dark: bool = False) -> int:
    font = _font(21, "mono")
    fg = (236, 239, 243) if not dark else (23, 27, 31)
    outline = (82, 90, 98) if not dark else (80, 87, 94)
    cursor_x, cursor_y = x, y
    for tag in tags[:6]:
        label = str(tag).replace("-", " ").upper()
        tw = draw.textbbox((0, 0), label, font=font)[2]
        box_w = tw + 36
        if cursor_x + box_w > x + max_width:
            cursor_x = x
            cursor_y += 53
        chip_fill = (12, 15, 18, 70) if not dark else (244, 246, 248, 190)
        draw.rounded_rectangle((cursor_x, cursor_y, cursor_x + box_w, cursor_y + 46), radius=21,
                               fill=chip_fill, outline=outline, width=2)
        draw.text((cursor_x + 18, cursor_y + 10), label, font=font, fill=fg)
        cursor_x += box_w + 12
    return cursor_y + 46


def _metal_panel(image: Image.Image, size: tuple[int, int], xy: tuple[int, int]) -> None:
    panel = Image.open(ASSETS / "poster_metal_panel.png").convert("RGBA")
    panel = panel.resize(size, Image.Resampling.LANCZOS)
    image.alpha_composite(panel, dest=xy)


def _draw_external_link(draw: ImageDraw.ImageDraw, xy: tuple[int, int], color: tuple[int, int, int]) -> None:
    x, y = xy
    draw.rounded_rectangle((x, y + 5, x + 25, y + 28), radius=4, outline=color, width=2)
    draw.line((x + 12, y + 18, x + 29, y + 1), fill=color, width=3)
    draw.line((x + 18, y + 1, x + 29, y + 1, x + 29, y + 12), fill=color, width=3)


def _draw_stat_icon(draw: ImageDraw.ImageDraw, kind: str, xy: tuple[int, int], color: tuple[int, int, int]) -> None:
    x, y = xy
    if kind == "star":
        points = []
        for index in range(10):
            radius = 13 if index % 2 == 0 else 6
            angle = -math.pi / 2 + index * math.pi / 5
            points.append((x + 14 + math.cos(angle) * radius, y + 14 + math.sin(angle) * radius))
        draw.polygon(points, fill=color)
    elif kind == "fork":
        draw.line((x + 14, y + 27, x + 14, y + 8), fill=color, width=3)
        draw.line((x + 14, y + 19, x + 25, y + 8), fill=color, width=3)
        draw.line((x + 14, y + 13, x + 5, y + 5), fill=color, width=3)
        for cx, cy in ((14, 27), (25, 8), (5, 5)):
            draw.ellipse((x + cx - 3, y + cy - 3, x + cx + 3, y + cy + 3), fill=color)
    else:
        draw.ellipse((x + 1, y + 1, x + 27, y + 27), outline=color, width=3)
        draw.line((x + 14, y + 6, x + 14, y + 14, x + 21, y + 18), fill=color, width=3)


def render_repository(repo: dict[str, Any], layout: str, output_path: Path) -> Path:
    """Render a repository poster; layout is 'manga' or 'minimal'."""
    if layout not in {"manga", "minimal"}:
        raise ValueError("layout must be 'manga' or 'minimal'")
    background_name = "poster_background_manga.png" if layout == "manga" else "poster_background_minimal.png"
    image = _cover(Image.open(ASSETS / background_name), SIZE).convert("RGBA")
    _header(image)
    draw = ImageDraw.Draw(image, "RGBA")
    if layout == "manga":
        _metal_panel(image, (1030, 895), (46, 274))
        draw = ImageDraw.Draw(image, "RGBA")
        dark = True
        content_x, content_width, top = 157, 808, 338
    else:
        # Keep the same steel identity, with a dark glass surface for the more spacious variant.
        _metal_panel(image, (1000, 870), (61, 288))
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay, "RGBA")
        od.rounded_rectangle((132, 318, 990, 1135), radius=42, fill=(11, 14, 18, 150), outline=(235, 238, 241, 115), width=2)
        image.alpha_composite(overlay)
        draw = ImageDraw.Draw(image, "RGBA")
        dark = False
        content_x, content_width, top = 157, 808, 357

    ink = (21, 24, 28) if dark else WHITE
    secondary = (44, 49, 55) if dark else (220, 226, 234)
    draw.text((content_x + 152, top), "REPOSITORY", font=_font(20, "mono"), fill=secondary)
    # A small GitHub mark here labels the repository as a GitHub item; the
    # official mark remains a separate pictogram from the GitHub Radar name.
    mark_file = "github_invertocat_black.png" if dark else "github_invertocat_white.png"
    mark = Image.open(ASSETS / mark_file).convert("RGBA")
    bbox = mark.getchannel("A").getbbox()
    if bbox:
        mark = mark.crop(bbox)
    mark.thumbnail((25, 25), Image.Resampling.LANCZOS)
    image.alpha_composite(mark, dest=(content_x + 286, top - 1))
    draw = ImageDraw.Draw(image, "RGBA")

    project_name = str(repo.get("name", "repository")).split("/")[-1]
    owner = str(repo.get("owner") or (str(repo.get("name", "")).split("/")[0] if "/" in str(repo.get("name", "")) else ""))
    icon_box = (content_x, top + 42, content_x + 112, top + 154)
    logo_path = repo.get("logo_path")
    if logo_path and Path(logo_path).exists():
        _rounded_image(image, Image.open(logo_path), icon_box, radius=24)
        draw = ImageDraw.Draw(image, "RGBA")
    else:
        _draw_repo_mark(draw, project_name, icon_box, dark=dark)
    text_x = content_x + 145
    title_size = 66 if layout == "manga" else 70
    while title_size > 46:
        title_font = _font(title_size, "bold_italic")
        if draw.textbbox((0, 0), project_name, font=title_font)[2] <= content_width - 155:
            break
        title_size -= 2
    title_y = top + 32
    draw.text((text_x, title_y), project_name, font=title_font, fill=ink)
    subtitle = str(repo.get("poster_subtitle") or (f"Open-source project by {owner}" if owner else "Open-source project"))
    _draw_wrapped(draw, subtitle, (text_x + 2, top + 108), _font(24, "regular"), secondary, content_width - 165, max_lines=2, line_gap=2)

    desc_y = top + 184
    # The short Russian AI summary is preferred over the original English GitHub description.
    desc = repo.get("poster_summary") or repo.get("description") or "Open-source developer project."
    draw.rounded_rectangle((content_x, desc_y + 2, content_x + 5, desc_y + 116), radius=2, fill=RED)
    desc_end = _draw_wrapped(draw, desc, (content_x + 24, desc_y), _font(36, "regular"), ink,
                             content_width - 34, max_lines=3, line_gap=9)

    topic_list = list(repo.get("topics") or [])
    if repo.get("language"):
        topic_list.insert(0, repo["language"])
    if not topic_list:
        topic_list = ["Open source", "Developer tools"]
    tag_y = max(desc_end + 20, top + 344)
    draw.text((content_x, tag_y), "TECH / TOPICS", font=_font(19, "mono"), fill=RED)
    _draw_tags(draw, topic_list[:4], content_x, tag_y + 36, content_width, dark=dark)

    stats_y = top + 500
    draw.line((content_x, stats_y, content_x + content_width, stats_y), fill=(75, 82, 89, 185), width=2)
    draw.text((content_x, stats_y + 16), "REPOSITORY DATA", font=_font(18, "mono"), fill=RED)
    stat_font = _font(32, "bold")
    detail_font = _font(18, "mono")
    stat_y = stats_y + 52
    columns: list[tuple[str, str, str]] = []
    if repo.get("stars") is not None:
        columns.append(("star", f"{int(repo['stars']):,}".replace(",", " "), "STARS"))
    if repo.get("forks") is not None:
        columns.append(("fork", f"{int(repo['forks']):,}".replace(",", " "), "FORKS"))
    if repo.get("open_issues_count") is not None:
        columns.append(("issue", f"{int(repo['open_issues_count']):,}".replace(",", " "), "ISSUES"))
    if repo.get("created_at"):
        columns.append(("clock", _format_date(repo.get("created_at")), "CREATED"))
    if not columns:
        columns.append(("star", "—", "STATS"))
    col_width = content_width // len(columns)
    for index, (icon, value, label) in enumerate(columns):
        x = content_x + index * col_width
        _draw_stat_icon(draw, icon, (x, stat_y + 4), RED)
        draw.text((x + 37, stat_y), value, font=_font(29 if len(value) > 8 else 32, "bold"), fill=ink)
        draw.text((x + 37, stat_y + 43), label, font=detail_font, fill=secondary)

    link_y = stats_y + 126
    draw.rounded_rectangle((content_x, link_y, content_x + content_width, link_y + 48), radius=14,
                           fill=(20, 23, 27, 155), outline=(80, 87, 94), width=1)
    link = str(repo.get("url", ""))
    label = link.replace("https://", "").replace("http://", "")
    _draw_external_link(draw, (content_x + 16, link_y + 9), RED)
    draw.text((content_x + 58, link_y + 11), label[:64], font=_font(20, "mono"), fill=(240, 243, 247))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(output_path, quality=94)
    return output_path


def _rounded_image(image: Image.Image, source: Image.Image, box: tuple[int, int, int, int], radius: int = 24) -> None:
    x0, y0, x1, y1 = box
    cropped = _cover(source, (x1 - x0, y1 - y0)).convert("RGBA")
    mask = Image.new("L", cropped.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, cropped.width - 1, cropped.height - 1), radius=radius, fill=255)
    cropped.putalpha(mask)
    image.alpha_composite(cropped, (x0, y0))


def render_news(article: dict[str, Any], output_path: Path) -> Path:
    """Render a cinematic news poster from article data and optional image path."""
    image = _cover(Image.open(ASSETS / "poster_background_news.png"), SIZE).convert("RGBA")
    # Darken the lower half gently so the article card remains readable on mobile.
    shade = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade, "RGBA")
    for y in range(340, SIZE[1]):
        alpha = min(190, int((y - 340) / 5) + 20)
        sd.line((0, y, SIZE[0], y), fill=(3, 5, 12, alpha))
    image.alpha_composite(shade)
    _header(image, news=True)
    draw = ImageDraw.Draw(image, "RGBA")

    title = str(article.get("headline_ru") or article.get("title") or "Technology update")
    draw.text((72, 173), "THE SIGNAL", font=_font(17, "mono"), fill=(163, 187, 255))
    headline_end = _draw_wrapped(draw, title, (70, 208), _font(58, "bold_italic"), WHITE, 970, max_lines=2, line_gap=6)

    card_top = max(headline_end + 24, 405)
    card_box = (54, card_top, 1068, 1347)
    glass = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glass, "RGBA")
    gd.rounded_rectangle(card_box, radius=32, fill=(7, 12, 24, 210), outline=(145, 169, 210, 145), width=2)
    image.alpha_composite(glass)
    draw = ImageDraw.Draw(image, "RGBA")

    source = str(article.get("source") or "TECH NEWS")
    date = _format_date(article.get("published_at"))
    draw.rounded_rectangle((87, card_top + 25, 292, card_top + 70), radius=16, fill=(74, 23, 39, 225), outline=(255, 83, 100, 160), width=1)
    draw.text((105, card_top + 35), str(article.get("label") or "UPDATE").upper(), font=_font(19, "mono"), fill=(255, 216, 220))
    draw.text((312, card_top + 37), f"{source.upper()}  /  {date}", font=_font(18, "mono"), fill=(196, 206, 220))

    image_path = article.get("image_path")
    if image_path and Path(image_path).exists():
        hero = Image.open(image_path)
        hero_label = "SOURCE IMAGE"
    elif any(word in (title + " " + str(article.get("summary", ""))).lower()
             for word in ("hack", "breach", "cyber", "security", "data center", "сервер", "взлом", "кибер")):
        hero = Image.open(ASSETS / "news_server_art.png")
        hero_label = "ILLUSTRATIVE VISUAL"
    else:
        # Keep the fallback topical but neutral; never imply an unrelated photo is the event image.
        globe = _cover(Image.open(ASSETS / "poster_background_news.png"), SIZE)
        hero = globe.crop((180, 80, 1080, 540))
        hero_label = "EDITORIAL VISUAL"
    hero_box = (86, card_top + 92, 1036, card_top + 545)
    _rounded_image(image, hero, hero_box, radius=24)
    # Add a compact glass label over the image, rather than text baked into it.
    draw = ImageDraw.Draw(image, "RGBA")
    draw.rounded_rectangle((109, card_top + 114, 379, card_top + 160), radius=14, fill=(6, 10, 17, 185), outline=(230, 238, 250, 75), width=1)
    draw.text((126, card_top + 125), hero_label, font=_font(18, "mono"), fill=(225, 231, 242))

    summary_y = card_top + 580
    draw.text((88, summary_y), "WHAT HAPPENED", font=_font(19, "mono"), fill=(159, 183, 255))
    summary = str(article.get("summary") or article.get("subtitle") or "")
    summary_end = _draw_wrapped(draw, summary, (88, summary_y + 38), _font(28, "regular"), (239, 242, 247), 900, max_lines=3, line_gap=8)

    points = list(article.get("key_points") or [])[:3]
    if not points and summary:
        points = [sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", summary) if len(sentence.strip()) > 24][:3]
    if points:
        point_y = max(summary_end + 15, card_top + 770)
        for point in points:
            draw.ellipse((91, point_y + 8, 102, point_y + 19), fill=BLUE)
            point_y = _draw_wrapped(draw, point, (120, point_y), _font(22, "regular"), (224, 230, 239), 865, max_lines=1, line_gap=4) + 6

    link = str(article.get("url") or "")
    draw.line((88, 1283, 1034, 1283), fill=(142, 161, 191, 110), width=1)
    draw.text((88, 1301), "SOURCE", font=_font(16, "mono"), fill=(154, 175, 213))
    source_label = urlparse(link).netloc or link.replace("https://", "").replace("http://", "")
    draw.text((177, 1297), source_label[:77], font=_font(18, "mono"), fill=(237, 240, 246))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(output_path, quality=94)
    return output_path

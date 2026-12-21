"""Generate cohesive 9:16 (1080x1920) Reel covers (<reel>/cover.png) + 1:1 feed grid preview.

Usage:
    python episodes/shorts/_kit/make_banners.py              # all 17 reels
    python episodes/shorts/_kit/make_banners.py reel-04      # matching reels only
"""
import json
import math
import pathlib
import random
import sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont

SHORTS = pathlib.Path(__file__).resolve().parent.parent
KIT = pathlib.Path(__file__).resolve().parent

BG = (7, 9, 13)
SURFACE = (15, 23, 42)
INK = (241, 245, 249)
MUTED = (148, 163, 184)
CYAN = (56, 189, 248)
ORANGE = (249, 115, 22)

# Populate REELS = [(dir_name, series_kicker, CYAN|ORANGE, hero_rel_or_None, [(line, is_accent), ...]), ...]
REELS = []


def load_font(size, mono=False):
    candidates = (
        ["C:/Windows/Fonts/consolab.ttf", "C:/Windows/Fonts/arialbd.ttf"]
        if mono
        else ["C:/Windows/Fonts/bahnschrift.ttf", "C:/Windows/Fonts/arialbd.ttf"]
    )
    for path in candidates:
        if pathlib.Path(path).exists():
            f = ImageFont.truetype(path, size)
            if "bahnschrift" in path.lower():
                try:
                    f.set_variation_by_axes([700, 85])
                except Exception:
                    pass
            return f
    return ImageFont.load_default()


def cover_crop_916(img_path):
    im = Image.open(img_path).convert("RGB")
    w, h = im.size
    target_ratio = 1080 / 1920
    cur_ratio = w / h
    if cur_ratio > target_ratio:
        nw = int(h * target_ratio)
        x0 = (w - nw) // 2
        im = im.crop((x0, 0, x0 + nw, h))
    else:
        nh = int(w / target_ratio)
        y0 = (h - nh) // 2
        im = im.crop((0, y0, w, y0 + nh))
    return im.resize((1080, 1920), Image.Resampling.LANCZOS)


def procedural_backdrop(seed_name, accent):
    im = Image.new("RGB", (1080, 1920), BG)
    draw = ImageDraw.Draw(im)
    # Radial glow in upper-center
    glow = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for r in range(640, 20, -24):
        alpha = int(18 * (1 - r / 640))
        gd.ellipse((540 - r, 860 - r, 540 + r, 860 + r), fill=(*accent, alpha))
    glow = glow.filter(ImageFilter.GaussianBlur(40))
    im = Image.alpha_composite(im.convert("RGBA"), glow).convert("RGB")
    draw = ImageDraw.Draw(im)

    # Subtle engineering grid
    for x in range(0, 1080, 90):
        draw.line([(x, 0), (x, 1920)], fill=(22, 32, 48), width=1)
    for y in range(0, 1920, 90):
        draw.line([(0, y), (1080, y)], fill=(22, 32, 48), width=1)

    # Orbital telemetry rings
    rng = random.Random(seed_name)
    for rad in (280, 420, 580):
        draw.ellipse((540 - rad, 960 - rad, 540 + rad, 960 + rad), outline=(*accent, 45) if False else (35, 52, 76), width=2)
    # Subtle stars / particles
    for _ in range(95):
        x = rng.randint(20, 1060)
        y = rng.randint(40, 1880)
        s = rng.choice([1, 1, 2, 3])
        c = INK if rng.random() > 0.25 else accent
        draw.ellipse((x, y, x + s, y + s), fill=c)
    return im


def make_cover(dir_name, kicker, accent, hero_name, lines):
    reel_dir = SHORTS / dir_name
    if hero_name and (reel_dir / "assets" / "images" / hero_name).exists():
        base = cover_crop_916(reel_dir / "assets" / "images" / hero_name)
    else:
        base = procedural_backdrop(dir_name, accent)

    # Dark scrim for crisp readability across 9:16 and 1:1 grid
    overlay = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(1920):
        # Stronger darkness in middle band (y 480..1440) and top/bottom edges
        mid_dist = abs(y - 960) / 960
        a = int(178 - 38 * mid_dist)
        if y < 320 or y > 1600:
            a = max(a, 185)
        od.line([(0, y), (1080, y)], fill=(7, 9, 13, a))
    # Subtle accent bar at very top & bottom of 1:1 center-safe zone
    im = Image.alpha_composite(base.convert("RGBA"), overlay)
    draw = ImageDraw.Draw(im)

    # Center-safe 1:1 zone is y = 420..1500, x = 90..990
    f_kick = load_font(30, mono=True)
    f_brand = load_font(28, mono=True)
    # Pick headline font size so widest line fits inside 880px
    size = 112
    while size >= 72:
        f_head = load_font(size, mono=False)
        max_w = max(draw.textbbox((0, 0), txt, font=f_head)[2] for txt, _ in lines)
        if max_w <= 860:
            break
        size -= 4

    line_h = int(size * 1.08)
    total_h = len(lines) * line_h
    # Center headline vertically around y=960
    y_head = 960 - total_h // 2 + 10

    # Kicker pill above headline (centered)
    kb = draw.textbbox((0, 0), kicker, font=f_kick)
    kw, kh = kb[2] - kb[0], kb[3] - kb[1]
    kx = (1080 - kw) // 2
    ky = y_head - 92
    pad_x, pad_y = 22, 12
    draw.rectangle((kx - pad_x, ky - pad_y, kx + kw + pad_x, ky + kh + pad_y),
                   fill=(15, 23, 42, 225), outline=(*accent, 210), width=2)
    draw.rectangle((kx - pad_x, ky - pad_y, kx - pad_x + 7, ky + kh + pad_y), fill=(*accent, 255))
    draw.text((kx, ky - 2), kicker, font=f_kick, fill=(*accent, 255))

    # Headline lines (centered with clean shadow)
    for i, (txt, is_acc) in enumerate(lines):
        tb = draw.textbbox((0, 0), txt, font=f_head)
        tw = tb[2] - tb[0]
        tx = (1080 - tw) // 2
        ty = y_head + i * line_h
        draw.text((tx + 3, ty + 4), txt, font=f_head, fill=(0, 0, 0, 190))
        color = (*accent, 255) if is_acc else (*INK, 255)
        draw.text((tx, ty), txt, font=f_head, fill=color)

    # Bottom signature inside 1:1 grid (y ~ 1340)
    by = max(y_head + total_h + 62, 1290)
    draw.rectangle((480, by, 600, by + 5), fill=(*accent, 255))
    brand = "CHANNEL"
    cfg_p = reel_dir.parent.parent.parent / "channel.json"
    if cfg_p.is_file():
        try:
            brand = str(json.loads(cfg_p.read_text(encoding="utf-8")).get("name", "CHANNEL")).upper()
        except Exception:
            pass
    bb = draw.textbbox((0, 0), brand, font=f_brand)
    bw = bb[2] - bb[0]
    draw.text(((1080 - bw) // 2, by + 22), brand, font=f_brand, fill=(*MUTED, 255))

    out_path = reel_dir / "cover.png"
    im.convert("RGB").save(out_path, optimize=True)
    return out_path


def make_grid_preview(paths):
    cols, rows = 6, 3
    cell = 360
    gap = 12
    grid = Image.new("RGB", (cols * cell + (cols + 1) * gap, rows * cell + (rows + 1) * gap), (12, 16, 24))
    for idx, p in enumerate(paths):
        im = Image.open(p)
        # 1:1 center crop (y = 420..1500)
        sq = im.crop((0, 420, 1080, 1500)).resize((cell, cell), Image.Resampling.LANCZOS)
        r, c = divmod(idx, cols)
        x = gap + c * (cell + gap)
        y = gap + r * (cell + gap)
        grid.paste(sq, (x, y))
    out = KIT / "banners_grid.png"
    grid.save(out)
    return out


def main():
    flt = sys.argv[1:]
    paths = []
    for row in REELS:
        if flt and not any(f in row[0] for f in flt):
            continue
        p = make_cover(*row)
        paths.append(p)
        print(f"cover -> {row[0]}/cover.png")
    if len(paths) > 1:
        g = make_grid_preview(paths)
        print(f"grid  -> {g.relative_to(SHORTS.parent.parent)}")


if __name__ == "__main__":
    main()

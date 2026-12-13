#!/usr/bin/env python3
"""HeroPet Sprite Sheet Slicer, Background Cleaner & Placeholder GIF Generator.

Usage examples:
    # Process a horizontal 4-frame sprite sheet PNG into a clean 130x130 GIF
    python tools/sprite_processor.py raw_sprites/deku_happy.png -o assets/deku/happy.gif --cols 4 --rows 1 --fps 8

    # Clean a raw animated GIF (removes solid or checkerboard backgrounds, prevents frame smearing)
    python tools/sprite_processor.py raw_sprites/bakugo_angry.gif -o assets/bakugo/angry.gif

    # Generate all 18 placeholder animated GIFs (9 states x 2 characters)
    python tools/sprite_processor.py --generate-placeholders
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from collections import Counter, deque
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageSequence

SPRITE_SIZE: Tuple[int, int] = (130, 130)
CHARACTERS: Tuple[str, ...] = ("deku", "bakugo")
STATES: Tuple[str, ...] = (
    "idle",
    "happy",
    "angry",
    "sleepy",
    "sad",
    "jealous",
    "eating",
    "gaming",
    "trolling",
)

ColorRGB = Tuple[int, int, int]
ColorRGBA = Tuple[int, int, int, int]


def _color_distance(c1: ColorRGB, c2: ColorRGB) -> float:
    """Return Euclidean distance in RGB space."""
    dr = c1[0] - c2[0]
    dg = c1[1] - c2[1]
    db = c1[2] - c2[2]
    return math.sqrt(dr * dr + dg * dg + db * db)


def _min_bg_distance(rgb: ColorRGB, bg_colors: Sequence[ColorRGB]) -> Tuple[float, ColorRGB]:
    """Return (minimum distance, closest background color)."""
    best_dist = float("inf")
    best_color = bg_colors[0]
    for bg in bg_colors:
        d = _color_distance(rgb, bg)
        if d < best_dist:
            best_dist = d
            best_color = bg
    return best_dist, best_color


def _quantize_color(rgb: ColorRGB, step: int = 8) -> ColorRGB:
    """Bucket an RGB color for robust border frequency counting."""
    return (
        (rgb[0] // step) * step,
        (rgb[1] // step) * step,
        (rgb[2] // step) * step,
    )


def detect_background_colors(
    image: Image.Image,
    explicit_bg: Optional[ColorRGB] = None,
) -> List[ColorRGB]:
    """Detect 1 (solid) or 2 (checkerboard) background colors from image borders.

    If the image already has substantial border transparency, returns an empty list
    so existing alpha transparency is respected (while still allowing defringing).
    """
    if explicit_bg is not None:
        return [explicit_bg]

    rgba = image.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()

    border_opaque: List[ColorRGB] = []
    border_total = 0

    # Sample top/bottom rows and left/right columns
    for x in range(w):
        for y in (0, h - 1):
            border_total += 1
            r, g, b, a = px[x, y]
            if a > 200:
                border_opaque.append((r, g, b))
    for y in range(1, h - 1):
        for x in (0, w - 1):
            border_total += 1
            r, g, b, a = px[x, y]
            if a > 200:
                border_opaque.append((r, g, b))

    # If most border pixels are already transparent, keep native transparency
    if not border_opaque or len(border_opaque) < border_total * 0.35:
        return []

    buckets: Counter[ColorRGB] = Counter(_quantize_color(c, step=8) for c in border_opaque)
    most_common = buckets.most_common(4)

    # Compute exact average RGB for top buckets
    top_colors: List[Tuple[ColorRGB, int]] = []
    for bucket, count in most_common:
        members = [c for c in border_opaque if _quantize_color(c, step=8) == bucket]
        avg = (
            sum(c[0] for c in members) // len(members),
            sum(c[1] for c in members) // len(members),
            sum(c[2] for c in members) // len(members),
        )
        top_colors.append((avg, count))

    primary_color, primary_count = top_colors[0]
    bg_colors = [primary_color]

    # Detect checkerboard background: a second neutral/grayish color occupying a large share of borders
    if len(top_colors) >= 2:
        second_color, second_count = top_colors[1]
        total_opaque = len(border_opaque)
        is_neutral_1 = (max(primary_color) - min(primary_color)) <= 24
        is_neutral_2 = (max(second_color) - min(second_color)) <= 24
        distinct = _color_distance(primary_color, second_color) >= 18
        both_significant = (
            second_count >= total_opaque * 0.18
            and (primary_count + second_count) >= total_opaque * 0.65
        )
        if is_neutral_1 and is_neutral_2 and distinct and both_significant:
            bg_colors.append(second_color)

    return bg_colors


def remove_background(
    image: Image.Image,
    tolerance: float = 34.0,
    soft_edge: float = 28.0,
    explicit_bg: Optional[ColorRGB] = None,
    defringe: bool = True,
) -> Image.Image:
    """Cleanly remove solid or checkerboard backgrounds via border flood-fill.

    Preserves interior regions of the sprite (such as white eyes or highlights)
    and applies anti-aliased alpha feathering + background color decontamination
    to eliminate white halo edges on dark desktops.
    """
    rgba = image.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()

    bg_colors = detect_background_colors(rgba, explicit_bg=explicit_bg)

    if bg_colors:
        visited = [[False] * w for _ in range(h)]
        is_bg = [[False] * w for _ in range(h)]
        queue: deque[Tuple[int, int]] = deque()

        def _seed_if_bg(x: int, y: int) -> None:
            if visited[y][x]:
                return
            r, g, b, a = px[x, y]
            if a < 20:
                visited[y][x] = True
                is_bg[y][x] = True
                queue.append((x, y))
                return
            dist, _ = _min_bg_distance((r, g, b), bg_colors)
            if dist <= tolerance:
                visited[y][x] = True
                is_bg[y][x] = True
                queue.append((x, y))

        # Seed flood-fill from all four borders
        for x in range(w):
            _seed_if_bg(x, 0)
            _seed_if_bg(x, h - 1)
        for y in range(h):
            _seed_if_bg(0, y)
            _seed_if_bg(w - 1, y)

        # 4-connected BFS for exact background removal
        while queue:
            cx, cy = queue.popleft()
            px[cx, cy] = (0, 0, 0, 0)
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if 0 <= nx < w and 0 <= ny < h and not visited[ny][nx]:
                    r, g, b, a = px[nx, ny]
                    if a < 20:
                        visited[ny][nx] = True
                        is_bg[ny][nx] = True
                        queue.append((nx, ny))
                    else:
                        dist, _ = _min_bg_distance((r, g, b), bg_colors)
                        if dist <= tolerance:
                            visited[ny][nx] = True
                            is_bg[ny][nx] = True
                            queue.append((nx, ny))

        # Anti-aliased border feathering & color decontamination (halo removal)
        if defringe and soft_edge > 0:
            edge_pixels: List[Tuple[int, int]] = []
            for y in range(h):
                for x in range(w):
                    if is_bg[y][x]:
                        continue
                    # Check 8-connected neighborhood for removed background
                    touches_bg = False
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            nx, ny = x + dx, y + dy
                            if 0 <= nx < w and 0 <= ny < h and is_bg[ny][nx]:
                                touches_bg = True
                                break
                        if touches_bg:
                            break
                    if touches_bg:
                        edge_pixels.append((x, y))

            for x, y in edge_pixels:
                r, g, b, a = px[x, y]
                if a == 0:
                    continue
                dist, nearest_bg = _min_bg_distance((r, g, b), bg_colors)
                if dist < tolerance + soft_edge:
                    # Smoothly ramp alpha across the soft transition band
                    factor = max(0.0, min(1.0, (dist - tolerance * 0.55) / (soft_edge + tolerance * 0.45)))
                    new_a = int(round(a * factor))
                    if new_a < 32:
                        px[x, y] = (0, 0, 0, 0)
                    else:
                        # Decontaminate RGB by removing background color spill:
                        # C_obs = alpha * C_fg + (1 - alpha) * C_bg
                        alpha_f = max(0.25, factor)
                        nr = int(max(0, min(255, (r - (1.0 - alpha_f) * nearest_bg[0]) / alpha_f)))
                        ng = int(max(0, min(255, (g - (1.0 - alpha_f) * nearest_bg[1]) / alpha_f)))
                        nb = int(max(0, min(255, (b - (1.0 - alpha_f) * nearest_bg[2]) / alpha_f)))
                        px[x, y] = (nr, ng, nb, new_a)
    elif defringe:
        # Source image already had alpha; strip faint white-fringe pixels on semi-transparent borders
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                if 0 < a < 180:
                    # If very bright and low-alpha, it's likely a white matte halo
                    if a < 45 and r > 215 and g > 215 and b > 215:
                        px[x, y] = (0, 0, 0, 0)
                    else:
                        # Subtle un-premultiplication against white if close to white
                        alpha_f = a / 255.0
                        if r > 200 and g > 200 and b > 200:
                            nr = int(max(0, min(255, (r - (1.0 - alpha_f) * 255.0) / max(0.3, alpha_f))))
                            ng = int(max(0, min(255, (g - (1.0 - alpha_f) * 255.0) / max(0.3, alpha_f))))
                            nb = int(max(0, min(255, (b - (1.0 - alpha_f) * 255.0) / max(0.3, alpha_f))))
                            px[x, y] = (nr, ng, nb, a)

    return rgba


def slice_sprite_sheet(
    image: Image.Image,
    cols: int = 1,
    rows: int = 1,
    max_frames: Optional[int] = None,
    skip_empty: bool = True,
) -> List[Image.Image]:
    """Slice a grid sprite sheet into individual RGBA frames (left-to-right, top-to-bottom)."""
    rgba = image.convert("RGBA")
    w, h = rgba.size
    cell_w = w / max(1, cols)
    cell_h = h / max(1, rows)

    frames: List[Image.Image] = []
    for row in range(rows):
        for col in range(cols):
            left = int(round(col * cell_w))
            top = int(round(row * cell_h))
            right = int(round((col + 1) * cell_w))
            bottom = int(round((row + 1) * cell_h))
            cell = rgba.crop((left, top, right, bottom))
            if skip_empty and cell.getbbox() is None:
                continue
            frames.append(cell)
            if max_frames is not None and len(frames) >= max_frames:
                return frames

    return frames if frames else [rgba]


def fit_frames_to_canvas(
    frames: Sequence[Image.Image],
    size: Tuple[int, int] = SPRITE_SIZE,
    padding: int = 6,
    align: str = "bottom",
) -> List[Image.Image]:
    """Resize all frames consistently using a unified bounding box so sprites never jitter.

    Preserves aspect ratio with LANCZOS resampling and places the sprite on a
    clean transparent canvas of `size` (default 130x130).
    """
    target_w, target_h = size
    usable_w = max(1, target_w - padding * 2)
    usable_h = max(1, target_h - padding * 2)

    # Compute union bounding box across all frames of equal dimensions
    same_dims = len({f.size for f in frames}) == 1
    union_bbox: Optional[Tuple[int, int, int, int]] = None
    if same_dims:
        for f in frames:
            bb = f.getbbox()
            if bb is None:
                continue
            if union_bbox is None:
                union_bbox = bb
            else:
                union_bbox = (
                    min(union_bbox[0], bb[0]),
                    min(union_bbox[1], bb[1]),
                    max(union_bbox[2], bb[2]),
                    max(union_bbox[3], bb[3]),
                )

    result: List[Image.Image] = []
    for f in frames:
        rgba = f.convert("RGBA")
        crop_box = union_bbox if union_bbox is not None else rgba.getbbox()
        cropped = rgba.crop(crop_box) if crop_box is not None else rgba
        cw, ch = cropped.size
        if cw == 0 or ch == 0:
            result.append(Image.new("RGBA", size, (0, 0, 0, 0)))
            continue

        scale = min(usable_w / cw, usable_h / ch)
        new_w = max(1, int(round(cw * scale)))
        new_h = max(1, int(round(ch * scale)))
        resized = cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)

        canvas = Image.new("RGBA", size, (0, 0, 0, 0))
        offset_x = (target_w - new_w) // 2
        if align == "bottom":
            offset_y = target_h - padding - new_h
        elif align == "top":
            offset_y = padding
        else:
            offset_y = (target_h - new_h) // 2

        canvas.alpha_composite(resized, (offset_x, offset_y))
        result.append(canvas)

    return result


def quantize_frame_for_transparent_gif(
    rgba_frame: Image.Image,
    alpha_threshold: int = 115,
) -> Image.Image:
    """Convert an RGBA frame into a 256-color palette frame with clean 1-bit transparency.

    Uses palette index 255 exclusively for transparent pixels and snaps crisp
    edges cleanly so transparent GIFs have zero halo artifacts on dark desktops.
    """
    rgba = rgba_frame.convert("RGBA")
    w, h = rgba.size
    alpha = rgba.getchannel("A")

    # Build binary mask: 255 = transparent, 0 = opaque
    transparent_mask = alpha.point(lambda a: 255 if a < alpha_threshold else 0)

    # Composite opaque pixels onto a neutral dark backing before quantizing
    # so semi-transparent edge pixels never pull bright white into the palette
    backing = Image.new("RGBA", (w, h), (24, 24, 30, 255))
    backing.alpha_composite(rgba)
    rgb = backing.convert("RGB")

    # Quantize to 255 colors (indices 0..254), reserving index 255 for transparency
    paletted = rgb.quantize(colors=255, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)

    # Ensure full 256-entry palette with index 255 set to distinct magenta key
    raw_palette = paletted.getpalette() or []
    if len(raw_palette) < 768:
        raw_palette.extend([0] * (768 - len(raw_palette)))
    raw_palette[255 * 3 : 255 * 3 + 3] = [255, 0, 255]
    paletted.putpalette(raw_palette)

    # Stamp transparency index 255 onto all transparent pixels
    paletted.paste(255, mask=transparent_mask)
    paletted.info["transparency"] = 255
    return paletted


def save_transparent_gif(
    rgba_frames: Sequence[Image.Image],
    output_path: Path | str,
    durations: int | Sequence[int] = 120,
    alpha_threshold: int = 115,
) -> Path:
    """Export RGBA frames as a crisp looping transparent GIF with disposal=2."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    paletted_frames = [
        quantize_frame_for_transparent_gif(frame, alpha_threshold=alpha_threshold)
        for frame in rgba_frames
    ]

    if isinstance(durations, int):
        duration_list: List[int] = [max(20, durations)] * len(paletted_frames)
    else:
        duration_list = [max(20, int(d)) for d in durations]
        if len(duration_list) != len(paletted_frames):
            duration_list = [duration_list[0] if duration_list else 120] * len(paletted_frames)

    paletted_frames[0].save(
        out,
        format="GIF",
        save_all=True,
        append_images=paletted_frames[1:],
        loop=0,
        duration=duration_list,
        disposal=2,  # Restore to background color so frames never smear/overlap
        transparency=255,
        optimize=False,
    )
    return out


def process_sprite_file(
    input_path: Path | str,
    output_path: Path | str,
    cols: int = 1,
    rows: int = 1,
    fps: Optional[float] = None,
    size: Tuple[int, int] = SPRITE_SIZE,
    tolerance: float = 34.0,
    soft_edge: float = 28.0,
    explicit_bg: Optional[ColorRGB] = None,
    defringe: bool = True,
    align: str = "bottom",
    animate_static: bool = False,
) -> Path:
    """Process a PNG, sprite sheet, or raw GIF into a clean 130x130 transparent GIF."""
    inp = Path(input_path)
    if not inp.exists():
        raise FileNotFoundError(f"Input sprite not found: {inp}")

    raw_frames: List[Image.Image] = []
    durations: List[int] = []

    with Image.open(inp) as img:
        is_animated = getattr(img, "is_animated", False) and getattr(img, "n_frames", 1) > 1
        if is_animated:
            for frame in ImageSequence.Iterator(img):
                raw_frames.append(frame.convert("RGBA"))
                durations.append(int(frame.info.get("duration", 100) or 100))
        else:
            if cols > 1 or rows > 1:
                raw_frames = slice_sprite_sheet(img, cols=cols, rows=rows)
            else:
                raw_frames = [img.convert("RGBA")]
            default_ms = int(round(1000.0 / (fps or 8.0)))
            durations = [default_ms] * len(raw_frames)

    if fps is not None and fps > 0:
        frame_ms = max(20, int(round(1000.0 / fps)))
        durations = [frame_ms] * len(raw_frames)

    cleaned_frames = [
        remove_background(
            frame,
            tolerance=tolerance,
            soft_edge=soft_edge,
            explicit_bg=explicit_bg,
            defringe=defringe,
        )
        for frame in raw_frames
    ]

    fitted_frames = fit_frames_to_canvas(cleaned_frames, size=size, padding=6, align=align)

    # Optional: breathe life into a single static PNG by creating a gentle 4-frame bob
    if animate_static and len(fitted_frames) == 1:
        base = fitted_frames[0]
        bob_frames: List[Image.Image] = []
        for dy in (0, -2, -3, -2):
            c = Image.new("RGBA", size, (0, 0, 0, 0))
            c.alpha_composite(base, (0, dy))
            bob_frames.append(c)
        fitted_frames = bob_frames
        durations = [180] * len(bob_frames)

    return save_transparent_gif(fitted_frames, output_path, durations=durations)


# ---------------------------------------------------------------------------
# Cute Chibi Placeholder Sprite Generator (9 states x 2 characters)
# ---------------------------------------------------------------------------

CHARACTER_PALETTES = {
    "deku": {
        "hair": (22, 72, 54, 255),
        "hair_hi": (44, 130, 96, 255),
        "eye": (16, 185, 129, 255),
        "suit": (20, 118, 92, 255),
        "accent": (225, 68, 68, 255),
        "shoe": (208, 48, 56, 255),
        "skin": (255, 226, 204, 255),
        "blush": (255, 145, 155, 185),
        "outline": (24, 30, 38, 255),
        "aura": (52, 211, 153, 255),
        "freckles": True,
        "spiky": False,
    },
    "bakugo": {
        "hair": (245, 214, 132, 255),
        "hair_hi": (255, 238, 185, 255),
        "eye": (228, 50, 56, 255),
        "suit": (34, 38, 48, 255),
        "accent": (249, 115, 22, 255),
        "shoe": (42, 46, 56, 255),
        "skin": (255, 228, 206, 255),
        "blush": (255, 130, 120, 180),
        "outline": (26, 22, 28, 255),
        "aura": (251, 146, 60, 255),
        "freckles": False,
        "spiky": True,
    },
}


def _draw_star(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r_outer: float,
    r_inner: float,
    points: int,
    fill: ColorRGBA,
    outline: Optional[ColorRGBA] = None,
    rotation: float = 0.0,
) -> None:
    """Draw an N-point star or explosion burst polygon."""
    verts: List[Tuple[float, float]] = []
    for i in range(points * 2):
        angle = rotation + i * math.pi / points
        r = r_outer if i % 2 == 0 else r_inner
        verts.append((cx + math.cos(angle) * r, cy + math.sin(angle) * r))
    draw.polygon(verts, fill=fill, outline=outline)


def _draw_heart(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    size: float,
    fill: ColorRGBA,
    outline: Optional[ColorRGBA] = None,
) -> None:
    """Draw a cute smooth heart polygon."""
    pts: List[Tuple[float, float]] = []
    for i in range(28):
        t = (i / 28.0) * 2.0 * math.pi
        hx = 16.0 * (math.sin(t) ** 3)
        hy = -(13.0 * math.cos(t) - 5.0 * math.cos(2 * t) - 2.0 * math.cos(3 * t) - math.cos(4 * t))
        pts.append((cx + hx * (size / 16.0), cy + hy * (size / 16.0)))
    draw.polygon(pts, fill=fill, outline=outline)


def _render_chibi_frame(character: str, state: str, frame_idx: int, total_frames: int) -> Image.Image:
    """Render one supersampled 260x260 chibi frame and downscale cleanly to 130x130."""
    pal = CHARACTER_PALETTES[character]
    S = 260  # 2x supersampling for crisp outlines
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    phase = (frame_idx / total_frames) * 2.0 * math.pi
    outline = pal["outline"]
    lw = 5

    # Per-state vertical bounce & horizontal sway
    bob_y = math.sin(phase) * 4.0
    sway_x = 0.0
    head_tilt_y = 0.0

    if state == "happy":
        bob_y = -abs(math.sin(phase)) * 16.0
    elif state == "angry":
        sway_x = math.sin(phase * 3.0) * 5.0
        bob_y = abs(math.cos(phase * 2.0)) * 3.0
    elif state == "sleepy":
        bob_y = math.sin(phase) * 3.0
        head_tilt_y = math.sin(phase) * 5.0 + 4.0
    elif state == "sad":
        bob_y = 6.0 + math.sin(phase) * 2.0
    elif state == "jealous":
        sway_x = math.sin(phase * 2.0) * 2.5
    elif state == "eating":
        bob_y = math.sin(phase * 2.0) * 3.0
    elif state == "gaming":
        bob_y = math.sin(phase * 2.0) * 2.5
        sway_x = math.sin(phase) * 3.0
    elif state == "trolling":
        bob_y = -abs(math.sin(phase * 2.0)) * 8.0
        sway_x = math.sin(phase) * 4.0

    cx = S / 2.0 + sway_x
    base_y = 224.0 + bob_y

    # Soft ground contact shadow (stays anchored near bottom)
    shadow_r = 46 - bob_y * 0.45
    draw.ellipse(
        [S / 2.0 - shadow_r, 232, S / 2.0 + shadow_r, 248],
        fill=(15, 20, 28, 95),
    )

    # Background aura for jealous / angry / gaming
    if state == "jealous":
        for i in range(3):
            y_wave = 95 + i * 32 + math.sin(phase + i * 1.4) * 8
            draw.arc([cx - 96, y_wave - 16, cx - 64, y_wave + 16], 180, 360, fill=(147, 51, 234, 210), width=5)
            draw.arc([cx + 64, y_wave - 16, cx + 96, y_wave + 16], 180, 360, fill=(147, 51, 234, 210), width=5)

    # Shoes / Feet
    shoe_y = base_y - 12
    draw.rounded_rectangle([cx - 34, shoe_y, cx - 6, shoe_y + 20], radius=9, fill=pal["shoe"], outline=outline, width=lw)
    draw.rounded_rectangle([cx + 6, shoe_y, cx + 34, shoe_y + 20], radius=9, fill=pal["shoe"], outline=outline, width=lw)

    # Cute Chibi Body (Hero Suit)
    body_top = base_y - 68
    draw.rounded_rectangle(
        [cx - 38, body_top, cx + 38, base_y - 6],
        radius=20,
        fill=pal["suit"],
        outline=outline,
        width=lw,
    )

    # Hero Suit Accents
    if character == "deku":
        # Red hero belt & collar tie
        draw.rectangle([cx - 35, base_y - 26, cx + 35, base_y - 17], fill=pal["accent"])
        draw.polygon([(cx - 16, body_top + 2), (cx + 16, body_top + 2), (cx, body_top + 22)], fill=(235, 245, 240, 255), outline=outline)
    else:
        # Bakugo fiery orange X across chest
        draw.line([(cx - 24, body_top + 10), (cx + 24, base_y - 16)], fill=pal["accent"], width=9)
        draw.line([(cx + 24, body_top + 10), (cx - 24, base_y - 16)], fill=pal["accent"], width=9)

    # Arms (pose depends on state)
    arm_y = body_top + 14
    if state == "happy":
        # Arms raised cheering!
        draw.rounded_rectangle([cx - 58, arm_y - 24, cx - 32, arm_y + 10], radius=12, fill=pal["suit"], outline=outline, width=lw)
        draw.rounded_rectangle([cx + 32, arm_y - 24, cx + 58, arm_y + 10], radius=12, fill=pal["suit"], outline=outline, width=lw)
    elif state == "angry":
        # Clenched raised fists
        draw.rounded_rectangle([cx - 58, arm_y - 10, cx - 32, arm_y + 20], radius=12, fill=pal["accent"], outline=outline, width=lw)
        draw.rounded_rectangle([cx + 32, arm_y - 10, cx + 58, arm_y + 20], radius=12, fill=pal["accent"], outline=outline, width=lw)
    elif state in ("eating", "gaming"):
        # Arms forward holding prop
        draw.rounded_rectangle([cx - 50, arm_y + 4, cx - 22, arm_y + 28], radius=11, fill=pal["suit"], outline=outline, width=lw)
        draw.rounded_rectangle([cx + 22, arm_y + 4, cx + 50, arm_y + 28], radius=11, fill=pal["suit"], outline=outline, width=lw)
    else:
        # Relaxed arms
        arm_swing = math.sin(phase) * 3.0
        draw.rounded_rectangle([cx - 54, arm_y + arm_swing, cx - 32, arm_y + 30 + arm_swing], radius=11, fill=pal["suit"], outline=outline, width=lw)
        draw.rounded_rectangle([cx + 32, arm_y - arm_swing, cx + 54, arm_y + 30 - arm_swing], radius=11, fill=pal["suit"], outline=outline, width=lw)

    # Head center
    head_cy = base_y - 114 + head_tilt_y
    head_rx, head_ry = 58, 52

    # Back Hair Silhouette
    if pal["spiky"]:
        # Bakugo spiky explosive silhouette
        spikes = [
            (cx - 78, head_cy - 12),
            (cx - 64, head_cy - 34),
            (cx - 82, head_cy - 54),
            (cx - 46, head_cy - 54),
            (cx - 50, head_cy - 86),
            (cx - 16, head_cy - 64),
            (cx + 2, head_cy - 92),
            (cx + 22, head_cy - 64),
            (cx + 54, head_cy - 84),
            (cx + 48, head_cy - 52),
            (cx + 84, head_cy - 52),
            (cx + 66, head_cy - 30),
            (cx + 78, head_cy - 10),
            (cx + 54, head_cy + 14),
            (cx - 54, head_cy + 14),
        ]
        draw.polygon(spikes, fill=pal["hair"], outline=outline)
        draw.line(spikes + [spikes[0]], fill=outline, width=lw, joint="curve")
    else:
        # Deku fluffy rounded dark-green curls
        puffs = [
            (cx - 52, head_cy - 22, 34),
            (cx - 34, head_cy - 50, 36),
            (cx + 0, head_cy - 58, 38),
            (cx + 36, head_cy - 48, 36),
            (cx + 52, head_cy - 20, 34),
            (cx - 48, head_cy + 6, 26),
            (cx + 48, head_cy + 6, 26),
        ]
        for px_c, py_c, pr in puffs:
            draw.ellipse([px_c - pr, py_c - pr, px_c + pr, py_c + pr], fill=pal["hair"], outline=outline, width=lw)
        # Fill interior seamlessly
        for px_c, py_c, pr in puffs:
            r_in = pr - 3
            draw.ellipse([px_c - r_in, py_c - r_in, px_c + r_in, py_c + r_in], fill=pal["hair"])

    # Face Oval
    draw.ellipse(
        [cx - head_rx, head_cy - head_ry + 8, cx + head_rx, head_cy + head_ry + 4],
        fill=pal["skin"],
        outline=outline,
        width=lw,
    )

    # Front Bangs
    if pal["spiky"]:
        bangs = [
            (cx - 56, head_cy - 18),
            (cx - 38, head_cy - 46),
            (cx - 24, head_cy - 12),
            (cx - 8, head_cy - 48),
            (cx + 4, head_cy - 10),
            (cx + 22, head_cy - 48),
            (cx + 36, head_cy - 16),
            (cx + 56, head_cy - 20),
            (cx + 48, head_cy - 50),
            (cx - 48, head_cy - 50),
        ]
        draw.polygon(bangs, fill=pal["hair"], outline=outline)
        # Hair highlight streak
        draw.polygon(
            [(cx - 26, head_cy - 46), (cx - 10, head_cy - 48), (cx - 18, head_cy - 30)],
            fill=pal["hair_hi"],
        )
    else:
        bang_puffs = [
            (cx - 40, head_cy - 34, 22),
            (cx - 16, head_cy - 38, 22),
            (cx + 12, head_cy - 38, 22),
            (cx + 38, head_cy - 32, 22),
        ]
        for bx, by, br in bang_puffs:
            draw.ellipse([bx - br, by - br, bx + br, by + br], fill=pal["hair"], outline=outline, width=4)
        for bx, by, br in bang_puffs:
            draw.ellipse([bx - br + 3, by - br + 3, bx + br - 3, by + br - 3], fill=pal["hair"])
        # Cute emerald hair highlight tufts
        draw.arc([cx - 28, head_cy - 56, cx + 28, head_cy - 26], 200, 340, fill=pal["hair_hi"], width=6)

    # Cheek Blush & Freckles
    blush_y = head_cy + 16
    draw.ellipse([cx - 44, blush_y, cx - 22, blush_y + 13], fill=pal["blush"])
    draw.ellipse([cx + 22, blush_y, cx + 44, blush_y + 13], fill=pal["blush"])

    if pal["freckles"]:
        for side in (-1, 1):
            fx = cx + side * 32
            fy = blush_y + 6
            for dx, dy in ((-4, 0), (4, 0), (0, -3), (0, 3)):
                draw.ellipse([fx + dx - 1.5, fy + dy - 1.5, fx + dx + 1.5, fy + dy + 1.5], fill=(120, 74, 56, 200))

    # Eyes & Expressions
    eye_y = head_cy + 4
    lx, rx = cx - 22, cx + 22
    blinking = (state == "idle" and frame_idx == total_frames - 1)

    if state == "happy":
        # Joyful curved ^ ^ eyes
        draw.arc([lx - 13, eye_y - 10, lx + 13, eye_y + 12], 195, 345, fill=outline, width=6)
        draw.arc([rx - 13, eye_y - 10, rx + 13, eye_y + 12], 195, 345, fill=outline, width=6)
    elif state == "sleepy" or blinking:
        # Peaceful closed eyes
        draw.arc([lx - 12, eye_y - 4, lx + 12, eye_y + 10], 15, 165, fill=outline, width=5)
        draw.arc([rx - 12, eye_y - 4, rx + 12, eye_y + 10], 15, 165, fill=outline, width=5)
    else:
        # Big expressive anime eyes
        eye_shift_x = 5 if state == "jealous" else 0
        for ex in (lx, rx):
            draw.ellipse([ex - 12, eye_y - 13, ex + 12, eye_y + 13], fill=(255, 255, 255, 255), outline=outline, width=4)
            draw.ellipse(
                [ex - 7 + eye_shift_x, eye_y - 8, ex + 7 + eye_shift_x, eye_y + 8],
                fill=pal["eye"],
            )
            draw.ellipse(
                [ex - 3 + eye_shift_x, eye_y - 4, ex + 3 + eye_shift_x, eye_y + 4],
                fill=outline,
            )
            # Glossy anime catchlight
            draw.ellipse([ex - 6 + eye_shift_x, eye_y - 9, ex - 1 + eye_shift_x, eye_y - 4], fill=(255, 255, 255, 255))

        # Eyebrows / overlays per emotion
        if state == "angry":
            draw.line([(lx - 14, eye_y - 18), (lx + 12, eye_y - 8)], fill=outline, width=6)
            draw.line([(rx + 14, eye_y - 18), (rx - 12, eye_y - 8)], fill=outline, width=6)
        elif state == "sad":
            draw.line([(lx - 14, eye_y - 8), (lx + 10, eye_y - 18)], fill=outline, width=5)
            draw.line([(rx + 14, eye_y - 8), (rx - 10, eye_y - 18)], fill=outline, width=5)
            # Animated shimmering tears
            tear_offset = (frame_idx % 3) * 7
            for ex in (lx, rx):
                draw.ellipse([ex - 5, eye_y + 12 + tear_offset, ex + 5, eye_y + 25 + tear_offset], fill=(96, 185, 255, 235))
        elif state == "jealous":
            # Half-lidded glared brows
            draw.rectangle([lx - 13, eye_y - 15, lx + 13, eye_y - 6], fill=pal["skin"])
            draw.rectangle([rx - 13, eye_y - 15, rx + 13, eye_y - 6], fill=pal["skin"])
            draw.line([(lx - 14, eye_y - 6), (lx + 14, eye_y - 6)], fill=outline, width=5)
            draw.line([(rx - 14, eye_y - 6), (rx + 14, eye_y - 6)], fill=outline, width=5)
        elif state == "trolling":
            # Cool chaotic sunglasses sliding/glinting!
            draw.rounded_rectangle([lx - 16, eye_y - 12, lx + 16, eye_y + 10], radius=5, fill=(18, 20, 28, 245), outline=outline, width=4)
            draw.rounded_rectangle([rx - 16, eye_y - 12, rx + 16, eye_y + 10], radius=5, fill=(18, 20, 28, 245), outline=outline, width=4)
            draw.line([(lx + 14, eye_y - 3), (rx - 14, eye_y - 3)], fill=outline, width=5)
            # Animated white diagonal glint
            glint_x = (frame_idx % total_frames) * 5 - 10
            draw.line([(lx - 6 + glint_x, eye_y - 10), (lx - 12 + glint_x, eye_y + 8)], fill=(255, 255, 255, 230), width=4)
            draw.line([(rx - 6 + glint_x, eye_y - 10), (rx - 12 + glint_x, eye_y + 8)], fill=(255, 255, 255, 230), width=4)

    # Mouth per state
    mouth_y = head_cy + 28
    if state == "happy":
        draw.pieslice([cx - 14, mouth_y - 8, cx + 14, mouth_y + 16], 0, 180, fill=(225, 82, 95, 255), outline=outline, width=4)
    elif state == "angry":
        # Fierce shouting mouth
        draw.rounded_rectangle([cx - 14, mouth_y - 4, cx + 14, mouth_y + 14], radius=6, fill=(195, 45, 58, 255), outline=outline, width=4)
        draw.rectangle([cx - 10, mouth_y - 2, cx + 10, mouth_y + 3], fill=(255, 255, 255, 255))
    elif state == "sleepy":
        # Open tiny yawn + expanding sleep bubble
        draw.ellipse([cx - 6, mouth_y - 2, cx + 6, mouth_y + 10], fill=(215, 110, 120, 255), outline=outline, width=3)
        b_rad = 10 + math.sin(phase) * 5
        draw.ellipse(
            [cx + 8, mouth_y - b_rad, cx + 8 + b_rad * 2, mouth_y + b_rad],
            fill=(190, 235, 255, 195),
            outline=(110, 180, 230, 235),
            width=3,
        )
    elif state == "sad":
        draw.arc([cx - 11, mouth_y + 2, cx + 11, mouth_y + 16], 195, 345, fill=outline, width=4)
    elif state == "jealous":
        # Pouty zig-zag / puffed cheek frown
        draw.arc([cx - 10, mouth_y + 2, cx + 10, mouth_y + 14], 200, 340, fill=outline, width=5)
    elif state == "eating":
        # Munching mouth opens & closes
        if frame_idx % 2 == 0:
            draw.ellipse([cx - 10, mouth_y - 4, cx + 10, mouth_y + 12], fill=(225, 85, 95, 255), outline=outline, width=4)
        else:
            draw.arc([cx - 10, mouth_y - 2, cx + 10, mouth_y + 8], 10, 170, fill=outline, width=5)
    elif state == "trolling":
        # Smug cat-like :3 grin
        draw.arc([cx - 14, mouth_y - 4, cx + 2, mouth_y + 10], 10, 175, fill=outline, width=5)
        draw.arc([cx - 2, mouth_y - 4, cx + 14, mouth_y + 10], 5, 170, fill=outline, width=5)
    else:
        # Cute smile (confident smirk for Bakugo, sweet smile for Deku)
        if character == "bakugo":
            draw.line([(cx - 10, mouth_y + 4), (cx + 12, mouth_y - 1)], fill=outline, width=5)
        else:
            draw.arc([cx - 10, mouth_y - 4, cx + 10, mouth_y + 10], 15, 165, fill=outline, width=4)

    # State-specific Foreground Props & Floating VFX
    if state == "happy":
        spark_r = 11 + math.sin(phase * 2) * 3
        if character == "deku":
            _draw_heart(draw, cx - 72, head_cy - 54 + math.sin(phase) * 6, 11, (244, 114, 182, 245), outline)
            _draw_star(draw, cx + 74, head_cy - 48 - math.sin(phase) * 6, spark_r, spark_r * 0.45, 4, (250, 204, 21, 255), outline)
        else:
            _draw_star(draw, cx - 74, head_cy - 54 + math.sin(phase) * 6, spark_r, spark_r * 0.45, 5, (251, 146, 60, 255), outline)
            _draw_star(draw, cx + 74, head_cy - 46 - math.sin(phase) * 6, spark_r, spark_r * 0.45, 4, (253, 224, 71, 255), outline)

    elif state == "angry":
        # Pulsing anime anger vein mark on forehead
        vx, vy = cx + 44, head_cy - 42
        pulse = 1.0 + 0.18 * math.sin(phase * 3)
        s = 8 * pulse
        vein_col = (239, 68, 68, 255)
        draw.line([(vx - s, vy - 2), (vx - 2, vy - 2), (vx - 2, vy - s)], fill=vein_col, width=4)
        draw.line([(vx + s, vy - 2), (vx + 2, vy - 2), (vx + 2, vy - s)], fill=vein_col, width=4)
        draw.line([(vx - s, vy + 2), (vx - 2, vy + 2), (vx - 2, vy + s)], fill=vein_col, width=4)
        draw.line([(vx + s, vy + 2), (vx + 2, vy + 2), (vx + 2, vy + s)], fill=vein_col, width=4)
        # Mini comic explosion bursts!
        burst_r = 16 + (frame_idx % 2) * 5
        _draw_star(draw, cx - 76, head_cy - 26, burst_r, burst_r * 0.45, 7, (249, 115, 22, 255), outline, rotation=phase)
        _draw_star(draw, cx + 78, head_cy + 10, burst_r * 0.8, burst_r * 0.35, 6, (250, 204, 21, 255), outline, rotation=-phase)

    elif state == "sleepy":
        # Floating Zzz glyphs drifting upward
        for i in range(3):
            z_prog = ((frame_idx / total_frames) + i * 0.33) % 1.0
            zx = cx + 52 + i * 14
            zy = head_cy - 30 - z_prog * 50
            zs = 10 + i * 3
            col = (147, 197, 253, int(255 * (1.0 - z_prog * 0.55)))
            draw.line([(zx, zy), (zx + zs, zy), (zx, zy + zs), (zx + zs, zy + zs)], fill=col, width=4)

    elif state == "sad":
        # Tiny brooding raincloud above head
        cloud_y = head_cy - 80
        cloud_col = (100, 116, 139, 240)
        draw.ellipse([cx - 38, cloud_y - 12, cx - 8, cloud_y + 14], fill=cloud_col, outline=outline, width=3)
        draw.ellipse([cx - 20, cloud_y - 20, cx + 20, cloud_y + 14], fill=cloud_col, outline=outline, width=3)
        draw.ellipse([cx + 6, cloud_y - 12, cx + 38, cloud_y + 14], fill=cloud_col, outline=outline, width=3)
        # Falling raindrops
        drop_shift = (frame_idx % 3) * 8
        for dx in (-22, 0, 22):
            draw.line([(cx + dx, cloud_y + 16 + drop_shift), (cx + dx - 3, cloud_y + 26 + drop_shift)], fill=(96, 165, 250, 240), width=4)

    elif state == "eating":
        # Steaming rice/ramen bowl + moving chopsticks
        bowl_y = base_y - 44
        bowl_col = (220, 38, 38, 255) if character == "bakugo" else (16, 145, 105, 255)
        draw.pieslice([cx - 32, bowl_y - 14, cx + 32, bowl_y + 34], 0, 180, fill=bowl_col, outline=outline, width=lw)
        draw.ellipse([cx - 28, bowl_y + 2, cx + 28, bowl_y + 16], fill=(255, 248, 225, 255), outline=outline, width=3)
        # Chopsticks lifting bite
        lift = -10 if frame_idx % 2 == 0 else 0
        draw.line([(cx + 38, bowl_y - 6 + lift), (cx + 2, bowl_y + 6 + lift)], fill=(180, 120, 65, 255), width=5)
        draw.line([(cx + 40, bowl_y + 2 + lift), (cx + 4, bowl_y + 10 + lift)], fill=(180, 120, 65, 255), width=5)

    elif state == "gaming":
        # Mini game controller + glowing RGB screen aura
        ctrl_y = base_y - 42
        draw.rounded_rectangle([cx - 36, ctrl_y, cx + 36, ctrl_y + 26], radius=12, fill=(30, 41, 59, 255), outline=outline, width=lw)
        # D-pad
        draw.line([(cx - 24, ctrl_y + 13), (cx - 12, ctrl_y + 13)], fill=(203, 213, 225, 255), width=4)
        draw.line([(cx - 18, ctrl_y + 7), (cx - 18, ctrl_y + 19)], fill=(203, 213, 225, 255), width=4)
        # Animated glowing action buttons
        btn_a = (34, 211, 238, 255) if frame_idx % 2 == 0 else (244, 114, 182, 255)
        btn_b = (250, 204, 21, 255) if frame_idx % 2 == 0 else (74, 222, 128, 255)
        draw.ellipse([cx + 12, ctrl_y + 6, cx + 20, ctrl_y + 14], fill=btn_a)
        draw.ellipse([cx + 20, ctrl_y + 12, cx + 28, ctrl_y + 20], fill=btn_b)
        # Subtle cyan monitor glow reflection sparks
        _draw_star(draw, cx - 64, head_cy - 44, 9, 4, 4, (56, 189, 248, 230))
        _draw_star(draw, cx + 66, head_cy - 36, 7, 3, 4, (168, 85, 247, 230))

    elif state == "trolling":
        # Mischievous floating chaotic sparkles
        _draw_star(draw, cx - 72, head_cy - 48, 12, 5, 4, (250, 204, 21, 255), outline, rotation=phase)
        _draw_star(draw, cx + 74, head_cy - 42, 10, 4, 4, pal["aura"], outline, rotation=-phase)

    # Smooth LANCZOS downscale from 260x260 to 130x130
    return img.resize(SPRITE_SIZE, Image.Resampling.LANCZOS)


def generate_placeholder_gif(character: str, state: str, output_path: Path | str) -> Path:
    """Generate a cute looping placeholder transparent GIF for (character, state)."""
    if character not in CHARACTER_PALETTES:
        raise ValueError(f"Unknown character '{character}'. Expected one of {CHARACTERS}.")
    if state not in STATES:
        raise ValueError(f"Unknown state '{state}'. Expected one of {STATES}.")

    total_frames = 8
    frame_durations_ms = {
        "idle": 180,
        "happy": 95,
        "angry": 75,
        "sleepy": 210,
        "sad": 170,
        "jealous": 140,
        "eating": 135,
        "gaming": 90,
        "trolling": 95,
    }
    frames = [_render_chibi_frame(character, state, i, total_frames) for i in range(total_frames)]
    return save_transparent_gif(frames, output_path, durations=frame_durations_ms.get(state, 120))


def ensure_default_assets(assets_dir: Path | str, force: bool = False) -> List[Path]:
    """Ensure all 9 state GIFs exist for both deku and bakugo; generate any missing ones."""
    root = Path(assets_dir)
    created: List[Path] = []
    for char in CHARACTERS:
        char_dir = root / char
        char_dir.mkdir(parents=True, exist_ok=True)
        for state in STATES:
            gif_path = char_dir / f"{state}.gif"
            if force or not gif_path.exists() or gif_path.stat().st_size == 0:
                generate_placeholder_gif(char, state, gif_path)
                created.append(gif_path)
    return created


def _parse_rgb_hex(value: str) -> ColorRGB:
    """Parse '#RRGGBB' or 'R,G,B' into an RGB tuple."""
    text = value.strip().lstrip("#")
    if "," in text:
        parts = [int(p.strip()) for p in text.split(",")]
        if len(parts) != 3 or any(not (0 <= p <= 255) for p in parts):
            raise argparse.ArgumentTypeError(f"Invalid RGB color: {value}")
        return (parts[0], parts[1], parts[2])
    if len(text) == 6:
        try:
            return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"Invalid hex color: {value}") from exc
    raise argparse.ArgumentTypeError(f"Expected #RRGGBB or R,G,B color, got: {value}")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="HeroPet Sprite Sheet Slicer, Background Cleaner & Placeholder Generator",
    )
    parser.add_argument(
        "input",
        nargs="?",
        help="Input static PNG, sprite sheet PNG, or raw animated GIF",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Output .gif file path (e.g. assets/deku/happy.gif)",
    )
    parser.add_argument("--cols", type=int, default=1, help="Sprite sheet columns (default: 1)")
    parser.add_argument("--rows", type=int, default=1, help="Sprite sheet rows (default: 1)")
    parser.add_argument("--fps", type=float, default=None, help="Target animation FPS (default: 8 or source GIF timing)")
    parser.add_argument("--size", type=int, default=130, help="Output square canvas size in px (default: 130)")
    parser.add_argument(
        "--tolerance",
        type=float,
        default=34.0,
        help="Background color match tolerance 0-120 (default: 34.0)",
    )
    parser.add_argument(
        "--soft-edge",
        type=float,
        default=28.0,
        help="Anti-aliased edge feathering/de-fringe range (default: 28.0)",
    )
    parser.add_argument(
        "--bg-color",
        type=_parse_rgb_hex,
        default=None,
        help="Explicit background color (#RRGGBB or R,G,B) instead of auto-detecting corners/checkerboard",
    )
    parser.add_argument(
        "--no-defringe",
        action="store_true",
        help="Disable edge color decontamination / halo removal",
    )
    parser.add_argument(
        "--align",
        choices=("bottom", "center", "top"),
        default="bottom",
        help="Vertical alignment inside 130x130 canvas (default: bottom for Window Perch Mode)",
    )
    parser.add_argument(
        "--animate-static",
        action="store_true",
        help="Add a subtle 4-frame bobbing loop when converting a single static PNG",
    )
    parser.add_argument(
        "--generate-placeholders",
        action="store_true",
        help="Generate placeholder animated GIFs for all 9 states for both deku and bakugo",
    )
    parser.add_argument(
        "--assets-dir",
        default=str(Path(__file__).resolve().parent.parent / "assets"),
        help="Target assets directory for --generate-placeholders (default: ./assets)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing GIFs when running --generate-placeholders",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.generate_placeholders:
        created = ensure_default_assets(args.assets_dir, force=args.force)
        if created:
            print(f"[HeroPet] Generated {len(created)} placeholder sprite GIF(s) in {args.assets_dir}")
        else:
            print(f"[HeroPet] All 18 sprite GIFs already exist in {args.assets_dir} (use --force to overwrite)")
        return 0

    if not args.input:
        parser.print_help()
        return 1

    output = args.output or str(Path(args.input).with_suffix(".gif"))
    result = process_sprite_file(
        input_path=args.input,
        output_path=output,
        cols=args.cols,
        rows=args.rows,
        fps=args.fps,
        size=(args.size, args.size),
        tolerance=args.tolerance,
        soft_edge=args.soft_edge,
        explicit_bg=args.bg_color,
        defringe=not args.no_defringe,
        align=args.align,
        animate_static=args.animate_static,
    )
    print(f"[HeroPet] Saved crisp transparent sprite GIF -> {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

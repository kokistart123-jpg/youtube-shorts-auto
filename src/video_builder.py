"""Vertical YouTube Shorts video renderer using Pillow overlays + FFmpeg."""

from __future__ import annotations

import random
import re
import shutil
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from src.channels import ChannelTheme
from src.config import (
    ASSETS_DIR,
    BGM_DIR,
    VIDEO_FPS,
    VIDEO_HEIGHT,
    VIDEO_WIDTH,
    Settings,
    find_executable,
)
from src.media_fetcher import (
    fetch_background_media,
    fetch_subject_image,
    list_local_backgrounds,
)
from src.script_generator import ShortScript
from src.sfx import ensure_default_sfx
from src.tts import synthesize_speech

BGM_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".aac"}
AVATARS_DIR = ASSETS_DIR / "avatars"
AVATAR_EXTS = (".png", ".webp", ".jpg", ".jpeg")
CARD_W = 920
CARD_H = 560
CARD_X = (VIDEO_WIDTH - CARD_W) // 2
CARD_Y = 435
CARD_RADIUS = 34

KEYWORD_PATTERN = re.compile(
    r"(「[^」]+」|『[^』]+』|第\d+位|TOP\d+|ベスト\d+|ワースト\d+|\d+(?:\.\d+)?(?:%|％|倍|万人|億円|万円|円|km|cm|mm|m|秒|分|時間|日|年|選|個|つ|割|位))"
)


def _run_cmd(cmd: list[str], cwd: Path) -> str:
    result = subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"コマンド実行エラー:\n{' '.join(cmd)}\n--- stderr ---\n{result.stderr[-1500:]}"
        )
    return result.stdout.strip()


def get_audio_duration(ffprobe_bin: str, audio_path: Path) -> float:
    out = _run_cmd(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            audio_path.name,
        ],
        cwd=audio_path.parent,
    )
    return max(1.2, float(out))


def _wrap_japanese_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> list[str]:
    """Wrap Japanese text cleanly respecting explicit newlines and pixel width."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        if not paragraph:
            continue
        current = ""
        for ch in paragraph:
            test = current + ch
            bbox = draw.textbbox((0, 0), test, font=font)
            if (bbox[2] - bbox[0]) <= max_width or not current:
                current = test
            else:
                lines.append(current)
                current = ch
        if current:
            lines.append(current)
    return lines


def _prepare_card_mask(mask_path: Path) -> Path:
    """Create a 920x560 rounded-corner grayscale mask for FFmpeg alphamerge."""
    if not mask_path.exists():
        mask = Image.new("L", (CARD_W, CARD_H), 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.rounded_rectangle((0, 0, CARD_W - 1, CARD_H - 1), radius=CARD_RADIUS, fill=255)
        mask.save(mask_path, format="PNG")
    return mask_path


def _prepare_zoom_card_photo(subject_image_path: Path, out_path: Path) -> Path | None:
    """Prepare a slightly oversized (1.12x) subject image for smooth FFmpeg zoom animation."""
    zw = int(CARD_W * 1.12)
    zh = int(CARD_H * 1.12)
    try:
        with Image.open(subject_image_path) as raw_im:
            src = raw_im.convert("RGB")
            ratio = src.width / max(1, src.height)
            if 1.05 <= ratio <= 2.35:
                card_photo = ImageOps.fit(src, (zw, zh), method=Image.Resampling.LANCZOS)
            else:
                bg_fill = ImageOps.fit(src, (zw, zh), method=Image.Resampling.LANCZOS)
                bg_fill = bg_fill.filter(ImageFilter.GaussianBlur(radius=22))
                dim = Image.new("RGBA", (zw, zh), (0, 0, 0, 85))
                bg_fill = Image.alpha_composite(bg_fill.convert("RGBA"), dim)
                fg = ImageOps.contain(src, (zw - 28, zh - 28), method=Image.Resampling.LANCZOS)
                fx = (zw - fg.width) // 2
                fy = (zh - fg.height) // 2
                bg_fill.paste(fg, (fx, fy))
                card_photo = bg_fill.convert("RGB")
        card_photo.save(out_path, format="PNG")
        return out_path
    except Exception:
        return None


def _render_info_card_image(
    card_title: str,
    card_text: str,
    theme: ChannelTheme | None,
    font_path: str,
    out_path: Path,
) -> Path | None:
    """Render a sleek dark-mode AI prompt / comparison visual card (1.12x oversized for smooth zoom)."""
    t = theme or ChannelTheme()
    zw = int(CARD_W * 1.12)
    zh = int(CARD_H * 1.12)

    # Rich dark tech vertical gradient
    grad = Image.new("RGB", (1, zh))
    gpx = grad.load()
    for y in range(zh):
        r_ratio = y / max(1, zh - 1)
        r = int(14 + 16 * r_ratio)
        g = int(16 + 10 * r_ratio)
        b = int(38 + 26 * r_ratio)
        gpx[0, y] = (r, g, b)
    img = grad.resize((zw, zh), Image.Resampling.BILINEAR).convert("RGBA")
    draw = ImageDraw.Draw(img)

    # Top macOS / AI-Chat window header bar
    bar_h = 92
    draw.rectangle((0, 0, zw, bar_h), fill=(26, 22, 56, 245))
    draw.line([(0, bar_h), (zw, bar_h)], fill=t.highlight_border, width=3)

    # Three crisp header dots
    dot_colors = [(255, 95, 86, 255), (255, 189, 46, 255), (39, 201, 63, 255)]
    for i, col in enumerate(dot_colors):
        cx = 46 + i * 32
        cy = bar_h // 2
        draw.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), fill=col)

    header_title = card_title or "★ 保存必須のポイント ★"
    header_font = ImageFont.truetype(font_path, 34)
    hb = draw.textbbox((0, 0), header_title, font=header_font)
    hw = hb[2] - hb[0]
    hh = hb[3] - hb[1]
    draw.text(
        ((zw - hw) // 2 + 24, (bar_h - hh) // 2 - 4),
        header_title,
        font=header_font,
        fill=t.highlight_text,
    )

    # Inner dark prompt / quote box
    inner_x1, inner_y1 = 58, bar_h + 44
    inner_x2, inner_y2 = zw - 58, zh - 96
    draw.rounded_rectangle(
        (inner_x1, inner_y1, inner_x2, inner_y2),
        radius=24,
        fill=(10, 12, 26, 220),
        outline=(110, 160, 255, 150),
        width=3,
    )

    # Auto-fit body text size cleanly inside the inner box
    max_w = (inner_x2 - inner_x1) - 72
    max_h = (inner_y2 - inner_y1) - 56
    chosen_font = ImageFont.truetype(font_path, 42)
    lines: list[str] = []
    line_gap = 18
    for size in (46, 42, 38, 34, 30):
        fnt = ImageFont.truetype(font_path, size)
        cand_lines = _wrap_japanese_text(draw, card_text, fnt, max_width=max_w)
        total_h = 0
        for ln in cand_lines:
            bb = draw.textbbox((0, 0), ln, font=fnt)
            total_h += (bb[3] - bb[1]) + line_gap
        if total_h <= max_h or size == 30:
            chosen_font = fnt
            lines = cand_lines
            break

    # Center text vertically in inner box
    heights = []
    widths = []
    for ln in lines:
        bb = draw.textbbox((0, 0), ln, font=chosen_font)
        widths.append(bb[2] - bb[0])
        heights.append(bb[3] - bb[1])
    block_h = sum(heights) + line_gap * max(0, len(lines) - 1)
    ty = inner_y1 + max(24, (inner_y2 - inner_y1 - block_h) // 2)

    for idx_l, ln in enumerate(lines):
        lx = (zw - widths[idx_l]) // 2
        draw.text(
            (lx, ty),
            ln,
            font=chosen_font,
            fill=(255, 255, 255, 255),
            stroke_width=3,
            stroke_fill=(0, 0, 0, 255),
        )
        ty += heights[idx_l] + line_gap

    # Bottom footer hint pill
    footer_text = "★ あとで見返せるように保存推奨 ★"
    footer_font = ImageFont.truetype(font_path, 26)
    fb = draw.textbbox((0, 0), footer_text, font=footer_font)
    fw = fb[2] - fb[0]
    draw.text(
        ((zw - fw) // 2, zh - 62),
        footer_text,
        font=footer_font,
        fill=t.progress_color,
    )

    img.convert("RGB").save(out_path, format="PNG")
    return out_path


def _draw_subject_card_frame(
    canvas: Image.Image,
    subject_label: str,
    theme: ChannelTheme,
    font_path: str,
    static_photo_path: Path | None = None,
) -> None:
    """Draw drop shadow, optional static photo, crisp border, and label pill for the center card."""
    # Soft outer drop shadow (with transparent cutout inside card window)
    shadow_layer = Image.new("RGBA", (VIDEO_WIDTH, VIDEO_HEIGHT), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow_layer)
    sdraw.rounded_rectangle(
        (CARD_X + 8, CARD_Y + 14, CARD_X + CARD_W + 8, CARD_Y + CARD_H + 14),
        radius=CARD_RADIUS,
        fill=(0, 0, 0, 155),
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=18))
    # Clear inside the card window so animated photo underneath is never darkened
    cutout = Image.new("L", (VIDEO_WIDTH, VIDEO_HEIGHT), 255)
    cdraw_cut = ImageDraw.Draw(cutout)
    cdraw_cut.rounded_rectangle(
        (CARD_X, CARD_Y, CARD_X + CARD_W - 1, CARD_Y + CARD_H - 1),
        radius=CARD_RADIUS,
        fill=0,
    )
    r, g, b, a = shadow_layer.split()
    new_a = Image.composite(a, Image.new("L", (VIDEO_WIDTH, VIDEO_HEIGHT), 0), cutout)
    shadow_layer = Image.merge("RGBA", (r, g, b, new_a))
    canvas.alpha_composite(shadow_layer)

    # Optional static fallback (used for standalone PNG previews)
    if static_photo_path and static_photo_path.exists():
        try:
            with Image.open(static_photo_path) as raw_im:
                src = raw_im.convert("RGB")
                photo = ImageOps.fit(src, (CARD_W, CARD_H), method=Image.Resampling.LANCZOS)
            mask = Image.new("L", (CARD_W, CARD_H), 0)
            ImageDraw.Draw(mask).rounded_rectangle(
                (0, 0, CARD_W - 1, CARD_H - 1), radius=CARD_RADIUS, fill=255
            )
            photo_rgba = photo.convert("RGBA")
            photo_rgba.putalpha(mask)
            canvas.alpha_composite(photo_rgba, dest=(CARD_X, CARD_Y))
        except Exception:
            pass

    # Crisp border + subject name pill badge inside top-left of card
    cdraw = ImageDraw.Draw(canvas)
    cdraw.rounded_rectangle(
        (CARD_X, CARD_Y, CARD_X + CARD_W, CARD_Y + CARD_H),
        radius=CARD_RADIUS,
        outline=theme.highlight_border,
        width=5,
    )

    if subject_label:
        label_font = ImageFont.truetype(font_path, 32)
        lb = cdraw.textbbox((0, 0), subject_label, font=label_font)
        lw = lb[2] - lb[0]
        lh = lb[3] - lb[1]
        lx1 = CARD_X + 22
        ly1 = CARD_Y + 20
        lx2 = lx1 + lw + 36
        ly2 = ly1 + lh + 20
        cdraw.rounded_rectangle(
            (lx1, ly1, lx2, ly2),
            radius=18,
            fill=(10, 14, 24, 215),
            outline=(255, 255, 255, 200),
            width=2,
        )
        cdraw.text(
            (lx1 + 18, ly1 + 8),
            subject_label,
            font=label_font,
            fill=(255, 255, 255, 255),
        )


def render_overlay_png(
    out_path: Path,
    badge: str,
    title: str,
    caption: str,
    highlight: bool,
    scene_index: int,
    total_scenes: int,
    font_path: str,
    theme: ChannelTheme | None = None,
    has_subject_card: bool = False,
    subject_image_path: Path | None = None,
    subject_label: str = "",
) -> Path:
    """Render crisp transparent PNG with top title header, hook styling, optional card frame, and subtitle."""
    t = theme or ChannelTheme()
    is_hook = scene_index == 0
    show_card = has_subject_card or (subject_image_path is not None and subject_image_path.exists())

    img = Image.new("RGBA", (VIDEO_WIDTH, VIDEO_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Subtle top & bottom gradient bands to improve legibility
    for y in range(0, 420):
        alpha = int(145 * (1 - y / 420))
        draw.line([(0, y), (VIDEO_WIDTH, y)], fill=(5, 8, 18, alpha))
    for y in range(1050, VIDEO_HEIGHT):
        alpha = int(160 * ((y - 1050) / (VIDEO_HEIGHT - 1050)))
        draw.line([(0, y), (VIDEO_WIDTH, y)], fill=(5, 8, 18, alpha))

    badge_font = ImageFont.truetype(font_path, 36 if is_hook else 34)
    title_font = ImageFont.truetype(font_path, 54)
    caption_font = ImageFont.truetype(font_path, 72 if is_hook else 62)

    # 1. Top category badge (ultra-impact accent on opening 3-second hook!)
    badge_y = 145
    badge_text_str = f"★ {badge} ★" if is_hook and not badge.startswith("★") else badge
    bbox = draw.textbbox((0, 0), badge_text_str, font=badge_font)
    bw = bbox[2] - bbox[0]
    bh = bbox[3] - bbox[1]
    pad_x, pad_y = 34, 14
    bx1 = (VIDEO_WIDTH - (bw + pad_x * 2)) // 2
    by1 = badge_y
    bx2 = bx1 + bw + pad_x * 2
    by2 = by1 + bh + pad_y * 2
    draw.rounded_rectangle(
        (bx1, by1, bx2, by2),
        radius=28,
        fill=(235, 42, 64, 248) if is_hook else t.badge_bg,
        outline=(255, 232, 92, 245) if is_hook else (255, 255, 255, 220),
        width=4 if is_hook else 3,
    )
    draw.text(
        ((VIDEO_WIDTH - bw) // 2, by1 + pad_y - 4),
        badge_text_str,
        font=badge_font,
        fill=(255, 255, 255, 255) if is_hook else t.badge_text,
    )

    # 2. Persistent Top Hook Title (auto-shrink slightly to avoid ugly 1-3 char orphan wrap!)
    title_lines = _wrap_japanese_text(draw, title, title_font, max_width=VIDEO_WIDTH - 140)
    if len(title_lines) >= 2 and len(title_lines[-1]) <= 3:
        for try_size in (50, 46, 42):
            try_font = ImageFont.truetype(font_path, try_size)
            try_lines = _wrap_japanese_text(draw, title, try_font, max_width=VIDEO_WIDTH - 120)
            if len(try_lines) == 1 or len(try_lines[-1]) >= 4:
                title_font = try_font
                title_lines = try_lines
                break
    ty = by2 + 28
    for line in title_lines[:2]:
        tb = draw.textbbox((0, 0), line, font=title_font)
        tw = tb[2] - tb[0]
        tx = (VIDEO_WIDTH - tw) // 2
        draw.text(
            (tx, ty),
            line,
            font=title_font,
            fill=(255, 255, 255, 255),
            stroke_width=6,
            stroke_fill=(10, 14, 26, 255),
        )
        ty += (tb[3] - tb[1]) + 18

    # 3. Scene Progress Bar
    bar_w = 640
    bar_h = 10
    bar_x = (VIDEO_WIDTH - bar_w) // 2
    bar_y = ty + 14
    draw.rounded_rectangle(
        (bar_x, bar_y, bar_x + bar_w, bar_y + bar_h),
        radius=5,
        fill=(255, 255, 255, 65),
    )
    progress_w = int(bar_w * ((scene_index + 1) / max(1, total_scenes)))
    draw.rounded_rectangle(
        (bar_x, bar_y, bar_x + progress_w, bar_y + bar_h),
        radius=5,
        fill=t.progress_color,
    )

    # 3.5. Optional Subject Photo Card Frame in middle stage
    if show_card:
        _draw_subject_card_frame(
            canvas=img,
            subject_label=subject_label,
            theme=t,
            font_path=font_path,
            static_photo_path=None if has_subject_card else subject_image_path,
        )
        draw = ImageDraw.Draw(img)

    # 4. Main Subtitle Card (extra-bold center impact on Scene 0 hook, auto-fit longer lines cleanly!)
    max_cap_width = VIDEO_WIDTH - (150 if is_hook else 180)
    cap_lines = _wrap_japanese_text(draw, caption, caption_font, max_width=max_cap_width)
    if not is_hook and len(cap_lines) > 3:
        for try_sz in (54, 48, 44):
            try_f = ImageFont.truetype(font_path, try_sz)
            try_ls = _wrap_japanese_text(draw, caption, try_f, max_width=max_cap_width)
            caption_font = try_f
            cap_lines = try_ls
            if len(cap_lines) <= 3:
                break
    line_heights = []
    line_widths = []
    for line in cap_lines:
        cb = draw.textbbox((0, 0), line, font=caption_font)
        line_widths.append(cb[2] - cb[0])
        line_heights.append(cb[3] - cb[1])

    line_gap = 26 if is_hook else 22
    total_text_h = sum(line_heights) + line_gap * max(0, len(cap_lines) - 1)
    box_w = min(VIDEO_WIDTH - 90, max(line_widths, default=420) + (110 if is_hook else 90))
    box_h = total_text_h + (88 if is_hook else 70)
    box_x1 = (VIDEO_WIDTH - box_w) // 2
    # On opening 3s hook without a subject photo, position boldly near eye-level center!
    center_y = 980 if (is_hook and not show_card) else 1315
    box_y1 = center_y - box_h // 2
    box_x2 = box_x1 + box_w
    box_y2 = box_y1 + box_h

    if is_hook:
        # Vivid double-emphasis hook frame (red-orange outer glow + bright gold inner border)
        draw.rounded_rectangle(
            (box_x1 - 7, box_y1 - 7, box_x2 + 7, box_y2 + 7),
            radius=38,
            outline=(255, 58, 72, 235),
            width=6,
        )
        draw.rounded_rectangle(
            (box_x1, box_y1, box_x2, box_y2),
            radius=32,
            fill=(16, 10, 24, 225),
            outline=(255, 222, 64, 255),
            width=6,
        )
        text_color = (255, 238, 92, 255)
    else:
        border_color = t.highlight_border if highlight else (255, 255, 255, 170)
        draw.rounded_rectangle(
            (box_x1, box_y1, box_x2, box_y2),
            radius=32,
            fill=t.box_bg,
            outline=border_color,
            width=5 if highlight else 3,
        )
        text_color = t.highlight_text if highlight else (255, 255, 255, 255)

    cy = box_y1 + (40 if is_hook else 32)
    accent_color = (255, 118, 92, 255) if (is_hook or highlight) else (255, 224, 64, 255)
    stroke_w = 9 if is_hook else 7
    for idx_line, line in enumerate(cap_lines):
        lw = line_widths[idx_line]
        lh = line_heights[idx_line]
        cx = (VIDEO_WIDTH - lw) // 2
        _draw_highlighted_line(
            draw=draw,
            x=cx,
            y=cy,
            line=line,
            font=caption_font,
            base_color=text_color,
            accent_color=accent_color,
            stroke_width=stroke_w,
        )
        cy += lh + line_gap

    img.save(out_path, format="PNG")
    return out_path


def _draw_highlighted_line(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    line: str,
    font: ImageFont.FreeTypeFont,
    base_color: tuple[int, int, int, int],
    accent_color: tuple[int, int, int, int],
    stroke_width: int,
) -> None:
    """Draw a single caption line while auto-highlighting quoted terms and numeric stats."""
    parts = KEYWORD_PATTERN.split(line)
    if len(parts) <= 1:
        draw.text(
            (x, y),
            line,
            font=font,
            fill=base_color,
            stroke_width=stroke_width,
            stroke_fill=(0, 0, 0, 255),
        )
        return

    cur_x = x
    for seg in parts:
        if not seg:
            continue
        is_kw = bool(KEYWORD_PATTERN.fullmatch(seg))
        draw.text(
            (cur_x, y),
            seg,
            font=font,
            fill=accent_color if is_kw else base_color,
            stroke_width=stroke_width,
            stroke_fill=(0, 0, 0, 255),
        )
        seg_w = int(round(draw.textlength(seg, font=font)))
        cur_x += seg_w


def _split_caption_two_stages(narration: str, fallback_caption: str) -> tuple[str, str] | None:
    """Split a longer scene's narration cleanly into 2 complete halves without cutting off words."""
    clean = re.sub(r"\s+", "", (narration or "").strip())
    if len(clean) < 28:
        return None

    # Find best natural Japanese punctuation split near the middle (30%..72%)
    n = len(clean)
    best_pos = -1
    best_dist = n
    for idx_ch, ch in enumerate(clean):
        if ch in "。！？、":
            ratio = (idx_ch + 1) / n
            if 0.30 <= ratio <= 0.72:
                dist = abs(ratio - 0.5)
                if dist < best_dist:
                    best_dist = dist
                    best_pos = idx_ch + 1

    if best_pos == -1:
        # Fallback: try any particle boundary near middle so words aren't severed awkwardly
        mid = n // 2
        for offset in range(0, min(10, n // 4)):
            for pos in (mid + offset, mid - offset):
                if 8 <= pos <= n - 8 and clean[pos - 1] in "はがをにでともへやの":
                    best_pos = pos
                    break
            if best_pos != -1:
                break
        if best_pos == -1:
            best_pos = mid

    part1 = clean[:best_pos].rstrip("、")
    part2 = clean[best_pos:].lstrip("、")
    if len(part1) < 8 or len(part2) < 8:
        return None

    # Keep FULL text intact (overlay auto-fits up to 3 lines so words are never chopped off!)
    return part1, part2


def _prepare_avatar_overlay(
    channel_id: str | None, theme: ChannelTheme | None, work_dir: Path
) -> Path | None:
    """Locate & resize channel avatar wipe from assets/avatars/<channel_id>.png (if user placed one)."""
    if not AVATARS_DIR.exists():
        return None

    candidates: list[Path] = []
    if channel_id:
        for ext in AVATAR_EXTS:
            candidates.append(AVATARS_DIR / f"{channel_id}{ext}")
    for ext in AVATAR_EXTS:
        candidates.append(AVATARS_DIR / f"default{ext}")

    src_path = next((p for p in candidates if p.exists()), None)
    if not src_path:
        return None

    t = theme or ChannelTheme()
    out_path = work_dir / "avatar_wipe.png"
    try:
        with Image.open(src_path) as raw_im:
            rgba = raw_im.convert("RGBA")
            alpha_extrema = rgba.getchannel("A").getextrema()
            has_transparency = alpha_extrema[0] < 245

            if has_transparency:
                # Standing character PNG with transparent background: preserve alpha cleanly
                fitted = ImageOps.contain(rgba, (250, 270), method=Image.Resampling.LANCZOS)
                fitted.save(out_path, format="PNG")
            else:
                # Opaque square/portrait photo: render as a crisp circular wipe with theme border
                size = 216
                pad = 8
                canvas = Image.new("RGBA", (size + pad * 2, size + pad * 2), (0, 0, 0, 0))
                circle_photo = ImageOps.fit(rgba, (size, size), method=Image.Resampling.LANCZOS)
                mask = Image.new("L", (size, size), 0)
                ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
                circle_photo.putalpha(mask)
                canvas.alpha_composite(circle_photo, dest=(pad, pad))
                ImageDraw.Draw(canvas).ellipse(
                    (pad, pad, pad + size - 1, pad + size - 1),
                    outline=t.highlight_border,
                    width=6,
                )
                canvas.save(out_path, format="PNG")
        return out_path
    except Exception:
        return None


def _pick_bgm(channel_id: str | None = None) -> Path | None:
    """Pick a BGM for the channel, avoiding repeating the immediately previous track when possible."""
    import json
    from src.config import OUTPUT_DIR

    pool: list[Path] = []
    if channel_id:
        channel_bgm_dir = BGM_DIR / channel_id
        if channel_bgm_dir.exists():
            pool = [
                p
                for p in channel_bgm_dir.iterdir()
                if p.is_file() and p.suffix.lower() in BGM_EXTS
            ]

    if not pool and BGM_DIR.exists():
        pool = [p for p in BGM_DIR.iterdir() if p.is_file() and p.suffix.lower() in BGM_EXTS]
    if not pool and BGM_DIR.exists():
        pool = [p for p in BGM_DIR.rglob("*") if p.is_file() and p.suffix.lower() in BGM_EXTS]
    if not pool:
        return None

    tracker = OUTPUT_DIR / "_last_bgm.json"
    state: dict[str, str] = {}
    if tracker.exists():
        try:
            state = json.loads(tracker.read_text(encoding="utf-8"))
        except Exception:
            state = {}

    key = channel_id or "default"
    last_name = state.get(key)
    candidates = [p for p in pool if p.name != last_name] if len(pool) > 1 else pool
    chosen = random.choice(candidates or pool)

    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        state[key] = chosen.name
        tracker.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return chosen


def build_short_video(
    script: ShortScript,
    output_mp4: Path,
    work_dir: Path,
    settings: Settings,
    tts_override: str | None = None,
    theme: ChannelTheme | None = None,
    channel_id: str | None = None,
    target_duration_sec: int = 68,
) -> tuple[Path, str, float, list[str]]:
    """Build complete vertical Shorts/TikTok MP4. Returns (output_path, tts_engine_used, total_duration, image_credits)."""
    ffmpeg_bin = find_executable("ffmpeg")
    ffprobe_bin = find_executable("ffprobe")

    work_dir.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    # Prepare royalty-free SE & rounded card mask
    sfx_sources = ensure_default_sfx()
    sfx_local: dict[str, Path] = {}
    for k, src_p in sfx_sources.items():
        dst_p = work_dir / f"sfx_{k}.wav"
        shutil.copy2(src_p, dst_p)
        sfx_local[k] = dst_p
    card_mask_path = _prepare_card_mask(work_dir / "card_mask.png")
    avatar_path = _prepare_avatar_overlay(channel_id=channel_id, theme=theme, work_dir=work_dir)
    if avatar_path:
        print(f"  キャラ立ち絵ワイプを有効化: {channel_id or 'default'}")

    # Pass 1: Synthesize all scene audio first so we can ensure >= 61.8s when over-1-min mode is active
    print("  全シーンの音声を生成＆尺を計算中...")
    scene_audios: list[tuple[Path, float]] = []
    tts_engine_used = "unknown"
    for idx, scene in enumerate(script.scenes):
        audio_path, tts_engine_used = synthesize_speech(
            text=scene.narration,
            work_dir=work_dir,
            index=idx,
            settings=settings,
            engine_override=tts_override,
        )
        speech_dur = get_audio_duration(ffprobe_bin, audio_path)
        scene_audios.append((audio_path, speech_dur))

    base_pad = 0.28
    est_total = sum(d + base_pad for _, d in scene_audios)
    extra_pad_per_scene = 0.0
    final_extra_hold = 0.0
    if target_duration_sec >= 61 and est_total < 62.5:
        shortfall = 62.8 - est_total
        # Spread gently across scene pauses (max +0.65s/scene) + closing CTA hold
        extra_pad_per_scene = min(0.65, shortfall / max(1, len(scene_audios)))
        remaining = shortfall - extra_pad_per_scene * len(scene_audios)
        final_extra_hold = max(0.0, min(2.8, remaining))
        print(
            f"  [TikTok 1分超え調整] 合計尺が確実に61秒超えになるよう自然な間を調整しました (+{shortfall:.1f}秒)"
        )

    used_pexels_ids: set[int] = set()
    used_subject_urls: set[str] = set()
    local_backgrounds = list_local_backgrounds()
    scene_files: list[Path] = []
    image_credits: list[str] = []
    total_duration = 0.0

    for idx, scene in enumerate(script.scenes):
        print(f"  [{idx + 1}/{len(script.scenes)}] 映像・ズームカード・SE構築中...")
        audio_path, speech_dur = scene_audios[idx]
        is_last = idx == len(script.scenes) - 1
        pause_pad = base_pad + extra_pad_per_scene + (final_extra_hold if is_last else 0.0)
        scene_dur = speech_dur + pause_pad
        total_duration += scene_dur
        total_frames = max(1, int(round(scene_dur * VIDEO_FPS)))

        # Center visual card: either AI prompt/point info card OR distinct-angle real subject photo
        zoom_card_path: Path | None = None
        card_label = ""
        if scene.card_text:
            zoom_card_path = _render_info_card_image(
                card_title=scene.card_title,
                card_text=scene.card_text,
                theme=theme,
                font_path=settings.font_path,
                out_path=work_dir / f"card_{idx:02d}.png",
            )
            if zoom_card_path:
                print(f"    -> プロンプト/図解カード描画: {scene.card_title or 'ポイント'}")
        elif scene.visual_subject or scene.visual_subject_en:
            fetched_sub = fetch_subject_image(
                subject_ja=scene.visual_subject,
                subject_en=scene.visual_subject_en,
                scene_index=idx,
                work_dir=work_dir,
                settings=settings,
                used_image_urls=used_subject_urls,
            )
            if fetched_sub:
                raw_sub_path, credit = fetched_sub
                zoom_card_path = _prepare_zoom_card_photo(
                    raw_sub_path, work_dir / f"card_{idx:02d}.png"
                )
                if zoom_card_path:
                    card_label = scene.visual_subject
                    print(
                        f"    -> 実物写真（別アングル＆ズーム）: {scene.visual_subject or scene.visual_subject_en}"
                    )
                    if credit and credit not in image_credits:
                        image_credits.append(credit)

        bg_path, is_video = fetch_background_media(
            query=scene.search_query,
            scene_index=idx,
            work_dir=work_dir,
            settings=settings,
            used_pexels_ids=used_pexels_ids,
            local_pool=local_backgrounds,
        )

        # Build 1-stage or 2-stage synced subtitle overlays (2 stages on longer body scenes for snappy pacing)
        two_stage = (
            _split_caption_two_stages(scene.narration, scene.caption)
            if (idx > 0 and speech_dur >= 4.2)
            else None
        )
        overlay_a_path = work_dir / f"overlay_{idx:02d}_a.png"
        overlay_b_path: Path | None = None
        split_t = 0.0
        if two_stage:
            cap_a, cap_b = two_stage
            split_t = speech_dur * (len(cap_a) / max(1, len(cap_a) + len(cap_b)))
            render_overlay_png(
                out_path=overlay_a_path,
                badge=script.badge,
                title=script.title,
                caption=cap_a,
                highlight=scene.highlight,
                scene_index=idx,
                total_scenes=len(script.scenes),
                font_path=settings.font_path,
                theme=theme,
                has_subject_card=(zoom_card_path is not None),
                subject_label=card_label,
            )
            overlay_b_path = work_dir / f"overlay_{idx:02d}_b.png"
            render_overlay_png(
                out_path=overlay_b_path,
                badge=script.badge,
                title=script.title,
                caption=cap_b,
                highlight=scene.highlight,
                scene_index=idx,
                total_scenes=len(script.scenes),
                font_path=settings.font_path,
                theme=theme,
                has_subject_card=(zoom_card_path is not None),
                subject_label=card_label,
            )
        else:
            render_overlay_png(
                out_path=overlay_a_path,
                badge=script.badge,
                title=script.title,
                caption=scene.caption,
                highlight=scene.highlight,
                scene_index=idx,
                total_scenes=len(script.scenes),
                font_path=settings.font_path,
                theme=theme,
                has_subject_card=(zoom_card_path is not None),
                subject_label=card_label,
            )

        # Pick scene sound effect (SE)
        if idx == 0:
            se_file = sfx_local["hook"]
            se_vol = 0.42
        elif scene.highlight:
            se_file = sfx_local["highlight"]
            se_vol = 0.36
        else:
            se_file = sfx_local["whoosh"]
            se_vol = 0.30

        scene_out = work_dir / f"scene_{idx:02d}.mp4"
        dim_level = -0.18 if zoom_card_path else -0.08
        if is_video:
            bg_inputs = ["-stream_loop", "-1", "-i", bg_path.name]
            bg_filter = (
                f"[0:v]scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=increase,"
                f"crop={VIDEO_WIDTH}:{VIDEO_HEIGHT},"
                f"eq=brightness={dim_level:.2f}:saturation=1.04,"
                f"fps={VIDEO_FPS},format=rgba[bg]"
            )
        else:
            bg_inputs = ["-loop", "1", "-framerate", str(VIDEO_FPS), "-i", bg_path.name]
            bg_filter = (
                f"[0:v]scale={int(VIDEO_WIDTH * 1.1)}:{int(VIDEO_HEIGHT * 1.1)}:"
                f"force_original_aspect_ratio=increase,"
                f"crop={VIDEO_WIDTH}:{VIDEO_HEIGHT}:"
                f"x='(iw-{VIDEO_WIDTH})/2+24*sin(t*0.7+{idx})':"
                f"y='(ih-{VIDEO_HEIGHT})/2+24*cos(t*0.5+{idx})',"
                f"fps={VIDEO_FPS},format=rgba[bg]"
            )

        # Build FFmpeg inputs dynamically (0=bg, 1=overlay_a, 2=audio, 3=se, + optional card/mask/overlay_b/avatar)
        inputs = [*bg_inputs, "-i", overlay_a_path.name, "-i", audio_path.name, "-i", se_file.name]
        next_in = 4
        filter_parts = [bg_filter]
        cur_vid = "[bg]"

        if zoom_card_path:
            card_in = next_in
            mask_in = next_in + 1
            next_in += 2
            inputs.extend(
                [
                    "-i",
                    zoom_card_path.name,
                    "-loop",
                    "1",
                    "-framerate",
                    str(VIDEO_FPS),
                    "-i",
                    card_mask_path.name,
                ]
            )
            zoom_expr = f"1+0.09*(on/{total_frames})"
            filter_parts.append(
                f"[{card_in}:v]zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={total_frames}:s={CARD_W}x{CARD_H}:fps={VIDEO_FPS},format=rgba[card_zoom]"
            )
            filter_parts.append(f"[{mask_in}:v]format=gray[cmask]")
            filter_parts.append("[card_zoom][cmask]alphamerge[card_round]")
            filter_parts.append(f"{cur_vid}[card_round]overlay={CARD_X}:{CARD_Y}:shortest=0[bg_card]")
            cur_vid = "[bg_card]"

        if overlay_b_path:
            ov_b_in = next_in
            next_in += 1
            inputs.extend(["-i", overlay_b_path.name])
            filter_parts.append(
                f"{cur_vid}[1:v]overlay=0:0:shortest=0:enable='lt(t,{split_t:.3f})'[ov_stage1]"
            )
            filter_parts.append(
                f"[ov_stage1][{ov_b_in}:v]overlay=0:0:shortest=0:enable='gte(t,{split_t:.3f})'[with_ov]"
            )
            cur_vid = "[with_ov]"
        else:
            filter_parts.append(f"{cur_vid}[1:v]overlay=0:0:shortest=0[with_ov]")
            cur_vid = "[with_ov]"

        if avatar_path:
            av_in = next_in
            next_in += 1
            inputs.extend(["-i", avatar_path.name])
            # Gentle vertical talking bounce while speech is active (bottom-left safe area)
            filter_parts.append(
                f"{cur_vid}[{av_in}:v]overlay=x=36:y='if(lt(t,{speech_dur:.2f}),1485+9*sin(t*12),1485)':shortest=0[with_av]"
            )
            cur_vid = "[with_av]"

        filter_parts.append(f"{cur_vid}format=yuv420p[v]")
        filter_parts.append(
            f"[2:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100,aformat=channel_layouts=stereo,"
            f"apad=pad_dur={pause_pad:.2f}[voice_norm]"
        )
        filter_parts.append(
            f"[3:a]aresample=44100,aformat=channel_layouts=stereo,volume={se_vol:.2f}[se_audio]"
        )
        filter_parts.append(
            "[voice_norm][se_audio]amix=inputs=2:duration=first:dropout_transition=1:normalize=0[a]"
        )
        filter_complex = ";".join(filter_parts)

        cmd = [
            ffmpeg_bin,
            "-y",
            *inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-t",
            f"{scene_dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-r",
            str(VIDEO_FPS),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "44100",
            "-ac",
            "2",
            scene_out.name,
        ]
        _run_cmd(cmd, cwd=work_dir)
        scene_files.append(scene_out)

    # Concatenate all scenes cleanly
    print("  シーンを結合して最終書き出し中...")
    concat_file = work_dir / "concat.txt"
    concat_lines = [f"file '{sf.name}'" for sf in scene_files]
    concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    stitched = work_dir / "stitched.mp4"
    _run_cmd(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_file.name,
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            stitched.name,
        ],
        cwd=work_dir,
    )

    # Mix optional BGM with loudness normalization (-35 LUFS) + sidechain auto-ducking so voice is always crystal clear
    bgm_src = _pick_bgm(channel_id=channel_id)
    if bgm_src and settings.bgm_volume > 0:
        print(f"  BGM を音量最適化＆自動ダッキング合成中: {bgm_src.name}")
        bgm_local = work_dir / f"bgm{bgm_src.suffix.lower()}"
        shutil.copy2(bgm_src, bgm_local)
        fade_out_start = max(0.0, total_duration - 1.5)
        # Scale gently relative to default 0.12 so channel/env bgm_volume stays intuitive
        rel_gain = max(0.25, min(2.0, settings.bgm_volume / 0.12))
        mixed = work_dir / "final_mixed.mp4"
        _run_cmd(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                stitched.name,
                "-stream_loop",
                "-1",
                "-i",
                bgm_local.name,
                "-filter_complex",
                (
                    f"[0:a]aresample=44100,aformat=channel_layouts=stereo,asplit=2[voice_mix][voice_sc];"
                    f"[1:a]loudnorm=I=-35:TP=-2.0:LRA=11,aresample=44100,aformat=channel_layouts=stereo,"
                    f"highpass=f=120,volume={rel_gain:.3f},"
                    f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_start:.2f}:d=1.5[bgm_norm];"
                    f"[bgm_norm][voice_sc]sidechaincompress=threshold=0.03:ratio=4:attack=25:release=350:makeup=1[bgm_ducked];"
                    f"[voice_mix][bgm_ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
                ),
                "-map",
                "0:v",
                "-map",
                "[aout]",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                mixed.name,
            ],
            cwd=work_dir,
        )
        shutil.copy2(mixed, output_mp4)
    else:
        shutil.copy2(stitched, output_mp4)

    return output_mp4, tts_engine_used, total_duration, image_credits

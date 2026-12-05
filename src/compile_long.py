"""16:9 Widescreen Long-Form Compilation Video Builder (combines Shorts into a 5+ min YouTube video)."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from src.channels import ChannelProfile, ChannelTheme, list_channel_ids, load_channel_profile
from src.config import OUTPUT_DIR, VIDEO_FPS, find_executable, load_settings
from src.script_generator import ShortScript
from src.sfx import ensure_default_sfx
from src.youtube_uploader import upload_video

LONG_W = 1920
LONG_H = 1080
CENTER_W = 608  # 1080 * 9 / 16 rounded to even
CENTER_X = (LONG_W - CENTER_W) // 2
LONG_OUT_DIR = OUTPUT_DIR / "long_compilations"


def _run_cmd(cmd: list[str], cwd: Path) -> str:
    res = subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"FFmpegエラー:\n{res.stderr[-1200:]}")
    return res.stdout.strip()


def _probe_dur(ffprobe_bin: str, mp4: Path) -> float:
    out = _run_cmd(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(mp4),
        ],
        cwd=mp4.parent,
    )
    return float(out)


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for ch in para:
            test = cur + ch
            bb = draw.textbbox((0, 0), test, font=font)
            if (bb[2] - bb[0]) <= max_w or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = ch
        if cur:
            lines.append(cur)
    return lines


def _format_ts(sec: float) -> str:
    s = max(0, int(round(sec)))
    m, r = divmod(s, 60)
    return f"{m:02d}:{r:02d}"


def _render_chapter_card(
    out_path: Path,
    ep_num: int,
    total_eps: int,
    ep_title: str,
    channel_name: str,
    theme: ChannelTheme,
    font_path: str,
) -> Path:
    """Render a crisp 1920x1080 chapter transition card between compiled Shorts."""
    grad = Image.new("RGB", (1, LONG_H))
    px = grad.load()
    for y in range(LONG_H):
        r = y / max(1, LONG_H - 1)
        px[0, y] = (int(10 + 14 * r), int(14 + 16 * r), int(34 + 26 * r))
    img = grad.resize((LONG_W, LONG_H), Image.Resampling.BILINEAR).convert("RGBA")
    draw = ImageDraw.Draw(img)

    # Outer accent border
    draw.rounded_rectangle(
        (56, 56, LONG_W - 56, LONG_H - 56),
        radius=36,
        outline=theme.highlight_border,
        width=6,
    )

    ch_font = ImageFont.truetype(font_path, 38)
    badge_font = ImageFont.truetype(font_path, 48)
    title_font = ImageFont.truetype(font_path, 68)

    # Channel name at top
    cb = draw.textbbox((0, 0), channel_name, font=ch_font)
    draw.text(((LONG_W - (cb[2] - cb[0])) // 2, 130), channel_name, font=ch_font, fill=(210, 225, 255, 230))

    # Episode pill badge
    badge_txt = f"第 {ep_num} 話  /  全 {total_eps} 話"
    bb = draw.textbbox((0, 0), badge_txt, font=badge_font)
    bw, bh = bb[2] - bb[0], bb[3] - bb[1]
    bx1 = (LONG_W - (bw + 96)) // 2
    by1 = 275
    draw.rounded_rectangle(
        (bx1, by1, bx1 + bw + 96, by1 + bh + 40),
        radius=36,
        fill=theme.badge_bg,
        outline=(255, 255, 255, 220),
        width=4,
    )
    draw.text(((LONG_W - bw) // 2, by1 + 16), badge_txt, font=badge_font, fill=theme.badge_text)

    # Episode title centered
    clean_title = ep_title.replace("#Shorts", "").replace("#shorts", "").strip()
    lines = _wrap_text(draw, clean_title, title_font, max_w=LONG_W - 280)
    ty = 470
    for ln in lines[:3]:
        lb = draw.textbbox((0, 0), ln, font=title_font)
        lw, lh = lb[2] - lb[0], lb[3] - lb[1]
        draw.text(
            ((LONG_W - lw) // 2, ty),
            ln,
            font=title_font,
            fill=(255, 255, 255, 255),
            stroke_width=8,
            stroke_fill=(0, 0, 0, 255),
        )
        ty += lh + 26

    img.convert("RGB").save(out_path, format="PNG")
    return out_path


def _render_side_overlay(
    out_path: Path,
    ep_num: int,
    total_eps: int,
    ep_title: str,
    channel_name: str,
    theme: ChannelTheme,
    font_path: str,
) -> Path:
    """Render 1920x1080 side-panel overlay (transparent over centered vertical video)."""
    img = Image.new("RGBA", (LONG_W, LONG_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Clean vertical accent borders framing the centered 608x1080 vertical video
    draw.line([(CENTER_X - 3, 0), (CENTER_X - 3, LONG_H)], fill=theme.highlight_border, width=5)
    draw.line([(CENTER_X + CENTER_W + 3, 0), (CENTER_X + CENTER_W + 3, LONG_H)], fill=theme.highlight_border, width=5)

    # Left panel: Chapter indicator card
    left_w = CENTER_X - 80
    lx1, ly1 = 40, 340
    lx2, ly2 = lx1 + left_w, 690
    draw.rounded_rectangle(
        (lx1, ly1, lx2, ly2),
        radius=28,
        fill=(10, 14, 28, 195),
        outline=theme.highlight_border,
        width=4,
    )
    ep_font = ImageFont.truetype(font_path, 48)
    sub_font = ImageFont.truetype(font_path, 32)
    ep_txt = f"第 {ep_num} 話"
    eb = draw.textbbox((0, 0), ep_txt, font=ep_font)
    draw.text((lx1 + (left_w - (eb[2] - eb[0])) // 2, ly1 + 52), ep_txt, font=ep_font, fill=theme.highlight_text)

    of_txt = f"全 {total_eps} 話 まとめ"
    ob = draw.textbbox((0, 0), of_txt, font=sub_font)
    draw.text((lx1 + (left_w - (ob[2] - ob[0])) // 2, ly1 + 128), of_txt, font=sub_font, fill=(220, 232, 255, 230))

    ch_lines = _wrap_text(draw, channel_name, ImageFont.truetype(font_path, 28), max_w=left_w - 44)
    cy = ly1 + 205
    for ln in ch_lines[:3]:
        cb = draw.textbbox((0, 0), ln, font=ImageFont.truetype(font_path, 28))
        draw.text(
            (lx1 + (left_w - (cb[2] - cb[0])) // 2, cy),
            ln,
            font=ImageFont.truetype(font_path, 28),
            fill=(255, 255, 255, 235),
        )
        cy += (cb[3] - cb[1]) + 10

    # Right panel: Episode title card
    rx1 = CENTER_X + CENTER_W + 40
    right_w = LONG_W - rx1 - 40
    ry1, ry2 = 340, 690
    draw.rounded_rectangle(
        (rx1, ry1, rx1 + right_w, ry2),
        radius=28,
        fill=(10, 14, 28, 195),
        outline=(255, 255, 255, 160),
        width=3,
    )
    hdr = "★ 今回のテーマ ★"
    hf = ImageFont.truetype(font_path, 30)
    hb = draw.textbbox((0, 0), hdr, font=hf)
    draw.text((rx1 + (right_w - (hb[2] - hb[0])) // 2, ry1 + 38), hdr, font=hf, fill=theme.progress_color)

    clean_title = ep_title.replace("#Shorts", "").replace("#shorts", "").strip()
    tf = ImageFont.truetype(font_path, 34)
    tlines = _wrap_text(draw, clean_title, tf, max_w=right_w - 56)
    ty = ry1 + 108
    for ln in tlines[:5]:
        tb = draw.textbbox((0, 0), ln, font=tf)
        draw.text(
            (rx1 + (right_w - (tb[2] - tb[0])) // 2, ty),
            ln,
            font=tf,
            fill=(255, 255, 255, 255),
            stroke_width=4,
            stroke_fill=(0, 0, 0, 255),
        )
        ty += (tb[3] - tb[1]) + 14

    img.save(out_path, format="PNG")
    return out_path


def build_compilation(
    channel: ChannelProfile,
    mp4_list: list[Path],
    compilation_title: str,
    do_upload: bool = False,
) -> tuple[Path, Path]:
    """Compile multiple vertical Shorts into a single 1920x1080 widescreen YouTube long-form video."""
    settings = load_settings()
    ffmpeg_bin = find_executable("ffmpeg")
    ffprobe_bin = find_executable("ffprobe")
    sfx = ensure_default_sfx()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    work_dir = LONG_OUT_DIR / "_work" / f"{stamp}_{channel.id}"
    work_dir.mkdir(parents=True, exist_ok=True)
    LONG_OUT_DIR.mkdir(parents=True, exist_ok=True)

    se_local = work_dir / "chapter_se.wav"
    shutil.copy2(sfx["highlight"], se_local)

    chapter_card_dur = 2.2
    part_files: list[Path] = []
    chapters: list[tuple[float, str]] = []
    all_credits: list[str] = []
    cur_sec = 0.0
    total_eps = len(mp4_list)

    for i, src_mp4 in enumerate(mp4_list, 1):
        meta_p = src_mp4.with_suffix(".json")
        ep_title = src_mp4.stem
        if meta_p.exists():
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            ep_title = meta.get("youtube_title") or meta.get("title") or ep_title
            vv = meta.get("voicevox_credit")
            if vv and vv not in all_credits:
                all_credits.append(vv)
            for ic in meta.get("image_credits") or []:
                line = f"画像出典：{ic}"
                if line not in all_credits:
                    all_credits.append(line)

        clean_ep = ep_title.replace("#Shorts", "").replace("#shorts", "").strip()
        chapters.append((cur_sec, f"第{i}話 {clean_ep}"))
        print(f"  [{i}/{total_eps}] 変換中: {clean_ep[:38]}")

        # 1. Chapter title card clip (2.2s)
        card_png = _render_chapter_card(
            work_dir / f"chap_{i:02d}.png",
            ep_num=i,
            total_eps=total_eps,
            ep_title=clean_ep,
            channel_name=channel.name,
            theme=channel.theme,
            font_path=settings.font_path,
        )
        chap_mp4 = work_dir / f"part_{i:02d}_intro.mp4"
        _run_cmd(
            [
                ffmpeg_bin,
                "-y",
                "-loop",
                "1",
                "-framerate",
                str(VIDEO_FPS),
                "-i",
                card_png.name,
                "-i",
                se_local.name,
                "-filter_complex",
                f"[1:a]aresample=44100,aformat=channel_layouts=stereo,volume=0.45,apad=pad_dur={chapter_card_dur:.2f}[a]",
                "-map",
                "0:v",
                "-map",
                "[a]",
                "-t",
                f"{chapter_card_dur:.2f}",
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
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
                chap_mp4.name,
            ],
            cwd=work_dir,
        )
        part_files.append(chap_mp4)
        cur_sec += chapter_card_dur

        # 2. Convert vertical Short to sleek 1920x1080 widescreen with blurred bg + side panels
        local_src = work_dir / f"src_{i:02d}.mp4"
        shutil.copy2(src_mp4, local_src)
        side_png = _render_side_overlay(
            work_dir / f"side_{i:02d}.png",
            ep_num=i,
            total_eps=total_eps,
            ep_title=clean_ep,
            channel_name=channel.name,
            theme=channel.theme,
            font_path=settings.font_path,
        )
        ep_dur = _probe_dur(ffprobe_bin, local_src)
        ep_out = work_dir / f"part_{i:02d}_body.mp4"
        _run_cmd(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                local_src.name,
                "-i",
                side_png.name,
                "-filter_complex",
                (
                    f"[0:v]split=2[bgsrc][fgsrc];"
                    f"[bgsrc]scale={LONG_W}:{LONG_H}:force_original_aspect_ratio=increase,"
                    f"crop={LONG_W}:{LONG_H},gblur=sigma=26,eq=brightness=-0.26,fps={VIDEO_FPS},format=rgba[bg];"
                    f"[fgsrc]scale={CENTER_W}:{LONG_H}:force_original_aspect_ratio=decrease,"
                    f"fps={VIDEO_FPS},format=rgba[fg];"
                    f"[bg][fg]overlay={CENTER_X}:(H-h)/2[mid];"
                    f"[mid][1:v]overlay=0:0,format=yuv420p[v];"
                    f"[0:a]aresample=44100,aformat=channel_layouts=stereo[a]"
                ),
                "-map",
                "[v]",
                "-map",
                "[a]",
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
                ep_out.name,
            ],
            cwd=work_dir,
        )
        part_files.append(ep_out)
        cur_sec += ep_dur

    # Concatenate all chapters & episodes
    print("  全エピソードを結合して 16:9 長尺動画を書き出し中...")
    concat_txt = work_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.name}'" for p in part_files) + "\n", encoding="utf-8")

    out_mp4 = LONG_OUT_DIR / f"{stamp}_{channel.id}_long.mp4"
    _run_cmd(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_txt.name,
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ],
        cwd=work_dir,
    )
    shutil.rmtree(work_dir, ignore_errors=True)

    # Build YouTube Description with clickable Chapter Timestamps
    chap_lines = [f"{_format_ts(ts)} {label}" for ts, label in chapters]
    desc_parts = [
        f"【{channel.name}】の人気エピソード全{total_eps}本をまとめた総集編です！",
        "作業用・聞き流し・寝る前のエンタメにぜひお楽しみください。",
        "",
        "▼ 目次（チャプター）",
        *chap_lines,
        "",
        " ".join(f"#{t}" for t in channel.default_tags if t.lower() != "shorts") + " #まとめ #総集編",
    ]
    if all_credits:
        desc_parts.extend(["", *all_credits[:12]])
    description = "\n".join(desc_parts)

    out_txt = out_mp4.with_suffix(".txt")
    out_txt.write_text(f"タイトル:\n{compilation_title}\n\n概要欄:\n{description}\n", encoding="utf-8")

    print(f"\n長尺まとめ動画が完成しました！（長さ: {_format_ts(cur_sec)} / 1920x1080）")
    print(f"  動画保存先: {out_mp4}")
    print(f"  目次・概要: {out_txt}")

    if do_upload:
        print("\nYouTube へ非公開アップロード中（長尺 16:9）...")
        dummy_script = ShortScript(
            badge=channel.name,
            title=compilation_title,
            youtube_title=compilation_title,
            description=description,
            tags=[t for t in channel.default_tags if t.lower() != "shorts"] + ["総集編", "まとめ"],
            topic_summary=compilation_title,
            scenes=[],
        )
        res = upload_video(
            video_path=out_mp4,
            script=dummy_script,
            settings=settings,
            token_file=channel.token_file,
            upload_log_file=channel.upload_log_file,
            category_id_override=channel.category_id,
            channel_label=channel.name,
            is_short=False,
        )
        print(f"  アップロード完了！ YouTube Studio: {res['studio_url']}")

    return out_mp4, out_txt


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

    parser = argparse.ArgumentParser(description="16:9 長尺まとめ動画（総集編）自動生成ツール")
    parser.add_argument("--channel", type=str, default=None, help="チャンネルID (prefecture / creatures / aitech)")
    parser.add_argument("--latest", type=int, default=None, help="最新N本を自動選択して結合")
    parser.add_argument("--title", type=str, default=None, help="まとめ動画のタイトル")
    parser.add_argument("--upload", action="store_true", help="完成後にYouTubeへ非公開アップロード")
    args = parser.parse_args()

    print("=" * 56)
    print(" 16:9 長尺まとめ動画（総集編）自動生成ツール")
    print("=" * 56)

    cids = list_channel_ids()
    cid = args.channel
    if not cid:
        print("チャンネルを選んでください:")
        for i, c in enumerate(cids, 1):
            print(f"  [{i}] {c} ({load_channel_profile(c).name})")
        sel = input("> ").strip()
        if sel.isdigit() and 1 <= int(sel) <= len(cids):
            cid = cids[int(sel) - 1]
        elif sel in cids:
            cid = sel
        else:
            print("キャンセルしました。")
            return 0

    channel = load_channel_profile(cid)
    mp4s = sorted(channel.output_dir.glob("*.mp4"), reverse=True) if channel.output_dir.exists() else []
    if len(mp4s) < 2:
        print(f"{cid} の動画が2本未満のため、まとめ動画を作成できません。")
        return 1

    if args.latest:
        selected = list(reversed(mp4s[: args.latest]))
    else:
        print(f"\n{channel.name} の保存済み動画（新しい順）:")
        shown = mp4s[:20]
        for i, m in enumerate(shown, 1):
            mp = m.with_suffix(".json")
            t = json.loads(mp.read_text(encoding="utf-8")).get("youtube_title", m.name) if mp.exists() else m.name
            print(f"  [{i:2d}] {m.name} | {t[:42]}")
        raw = input("\n繋げたい番号をカンマ区切りで入力（例: 1,2,3,4,5 / 最新5本なら Enter）: ").strip()
        if not raw:
            selected = list(reversed(shown[:5]))
        else:
            picked = []
            for tok in raw.split(","):
                if tok.strip().isdigit():
                    idx = int(tok.strip()) - 1
                    if 0 <= idx < len(shown):
                        picked.append(shown[idx])
            selected = picked if len(picked) >= 2 else list(reversed(shown[:5]))

    default_title = f"【総集編】{channel.name} 人気エピソード{len(selected)}選まとめ！"
    comp_title = args.title
    if not comp_title and not args.latest:
        inp = input(f"\n動画タイトル（既定: {default_title} / そのままでOKなら Enter）:\n> ").strip()
        comp_title = inp or default_title
    else:
        comp_title = comp_title or default_title

    do_upload = args.upload
    if not args.latest and not args.upload:
        ans = input("\n完成後そのまま YouTube へ非公開アップロードしますか？ [y/N]: ").strip().lower()
        do_upload = ans in ("y", "yes", "はい")

    build_compilation(channel=channel, mp4_list=selected, compilation_title=comp_title, do_upload=do_upload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

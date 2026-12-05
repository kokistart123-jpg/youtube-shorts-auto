"""Storage cleanup & TikTok unposted video manager across all channels."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from src.channels import list_channel_ids, load_channel_profile
from src.config import OUTPUT_DIR, find_executable

TIKTOK_TRACKER_FILE = OUTPUT_DIR / "tiktok_posted.json"


def _load_tiktok_posted() -> set[str]:
    if not TIKTOK_TRACKER_FILE.exists():
        return set()
    try:
        return set(json.loads(TIKTOK_TRACKER_FILE.read_text(encoding="utf-8")))
    except Exception:
        return set()


def _save_tiktok_posted(posted: set[str]) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    TIKTOK_TRACKER_FILE.write_text(
        json.dumps(sorted(posted), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _load_uploaded_filenames(channel_dir: Path) -> set[str]:
    ul = channel_dir / "upload_history.json"
    if not ul.exists():
        return set()
    try:
        rows = json.loads(ul.read_text(encoding="utf-8"))
        return {Path(r.get("local_file", "")).name for r in rows if r.get("local_file")}
    except Exception:
        return set()


def _probe_duration(ffprobe_bin: str, mp4: Path) -> float:
    try:
        out = subprocess.check_output(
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
            text=True,
        ).strip()
        return float(out)
    except Exception:
        return 0.0


def print_summary() -> None:
    posted = _load_tiktok_posted()
    total_count = 0
    total_bytes = 0

    print("\n=== チャンネル別 ストレージ＆投稿状況サマリー ===")
    for cid in list_channel_ids():
        prof = load_channel_profile(cid)
        d = prof.output_dir
        mp4s = sorted(d.glob("*.mp4")) if d.exists() else []
        size_b = sum(p.stat().st_size for p in mp4s)
        yt_up = _load_uploaded_filenames(d)
        unposted_tt = [p for p in mp4s if f"{cid}/{p.name}" not in posted]
        total_count += len(mp4s)
        total_bytes += size_b
        print(
            f"  - {cid:11s}: 動画 {len(mp4s):3d}本 ({size_b / 1048576:6.1f} MB) | "
            f"YouTube済 {len(yt_up):3d} | TikTok未マーク {len(unposted_tt):3d}"
        )

    long_dir = OUTPUT_DIR / "long_compilations"
    if long_dir.exists():
        lmp4s = list(long_dir.glob("*.mp4"))
        lsize = sum(p.stat().st_size for p in lmp4s)
        total_bytes += lsize
        print(f"  - {'long(長尺)':11s}: 動画 {len(lmp4s):3d}本 ({lsize / 1048576:6.1f} MB)")

    print(f"  ----------------------------------------------------")
    print(f"  合計 MP4 容量: {total_bytes / 1048576:.1f} MB ({total_bytes / 1073741824:.2f} GB) / ショート {total_count}本")


def manage_tiktok_unposted(interactive: bool = True) -> None:
    ffprobe_bin = find_executable("ffprobe")
    posted = _load_tiktok_posted()
    unposted_items: list[tuple[str, Path, float, str]] = []

    for cid in list_channel_ids():
        d = load_channel_profile(cid).output_dir
        if not d.exists():
            continue
        for mp4 in sorted(d.glob("*.mp4"), reverse=True):
            key = f"{cid}/{mp4.name}"
            if key in posted:
                continue
            dur = _probe_duration(ffprobe_bin, mp4)
            meta_p = mp4.with_suffix(".json")
            title = ""
            if meta_p.exists():
                try:
                    title = json.loads(meta_p.read_text(encoding="utf-8")).get("youtube_title", "")
                except Exception:
                    pass
            unposted_items.append((key, mp4, dur, title))

    print(f"\n=== TikTok 未投稿（未マーク）動画一覧 ({len(unposted_items)}件) ===")
    if not unposted_items:
        print("  未投稿の動画はありません！")
        return

    display_list = unposted_items[:25]
    for i, (key, mp4, dur, title) in enumerate(display_list, 1):
        badge = "OK(1分+)" if dur >= 60.5 else "60秒未満"
        print(f"  [{i:2d}] [{badge}] {dur:5.1f}s | {key}")
        if title:
            print(f"       {title}")
    if len(unposted_items) > 25:
        print(f"  ...ほか {len(unposted_items) - 25} 件")

    if not interactive:
        return

    print("\nTikTok に投稿済みの番号をカンマ区切りで入力（例: 1,2,3 / 全部なら all / 戻るなら Enter）:")
    raw = input("> ").strip().lower()
    if not raw:
        return
    if raw == "all":
        for key, _, _, _ in unposted_items:
            posted.add(key)
        _save_tiktok_posted(posted)
        print(f"  -> {len(unposted_items)} 件をすべて TikTok 投稿済みとして記録しました！")
        return

    marked = 0
    for tok in raw.split(","):
        tok = tok.strip()
        if tok.isdigit():
            idx = int(tok) - 1
            if 0 <= idx < len(display_list):
                posted.add(display_list[idx][0])
                marked += 1
    if marked:
        _save_tiktok_posted(posted)
        print(f"  -> {marked} 件を TikTok 投稿済みとして記録しました！")


def cleanup_old_mp4s() -> None:
    print("\n=== 古い MP4 動画の安全なお掃除 ===")
    print("※YouTube アップロード済みの古い .mp4 のみを対象にし、台本履歴（.json）は絶対に消しません。")
    raw_days = input("何日以上前の MP4 を整理しますか？（既定: 14 / キャンセルは 0）: ").strip()
    if raw_days == "0":
        return
    days = int(raw_days) if raw_days.isdigit() else 14
    cutoff = datetime.now() - timedelta(days=days)

    targets: list[Path] = []
    for cid in list_channel_ids():
        d = load_channel_profile(cid).output_dir
        if not d.exists():
            continue
        yt_up = _load_uploaded_filenames(d)
        for mp4 in sorted(d.glob("*.mp4")):
            mtime = datetime.fromtimestamp(mp4.stat().st_mtime)
            if mtime < cutoff and mp4.name in yt_up:
                targets.append(mp4)

    if not targets:
        print(f"  {days}日以上前の YouTube アップロード済み MP4 は見つかりませんでした。")
        return

    total_mb = sum(p.stat().st_size for p in targets) / 1048576
    print(f"\n対象ファイル: {len(targets)} 本（合計 {total_mb:.1f} MB 解放可能）")
    for p in targets[:15]:
        print(f"  - {p.parent.name}/{p.name} ({p.stat().st_size / 1048576:.1f} MB)")
    if len(targets) > 15:
        print(f"  ...ほか {len(targets) - 15} 本")

    ans = input("\nこれらの .mp4 ファイルを削除しますか？（台本JSON・履歴は残ります）[y/N]: ").strip().lower()
    if ans not in ("y", "yes", "はい"):
        print("  キャンセルしました。")
        return

    freed = 0
    for p in targets:
        try:
            sz = p.stat().st_size
            p.unlink()
            freed += sz
        except Exception as exc:
            print(f"  [WARN] 削除失敗 ({p.name}): {exc}")
    print(f"  -> 完了！ {freed / 1048576:.1f} MB の空き容量を確保しました。")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

    parser = argparse.ArgumentParser(description="動画ストレージお掃除＆TikTok未投稿管理ツール")
    parser.add_argument("--status", action="store_true", help="サマリーと未投稿一覧のみ表示して終了")
    args = parser.parse_args()

    print("=" * 56)
    print(" 動画お掃除 ＆ TikTok 投稿チェックツール")
    print("=" * 56)

    if args.status:
        print_summary()
        manage_tiktok_unposted(interactive=False)
        return 0

    while True:
        print_summary()
        print("\nメニューを選んでください:")
        print("  [1] TikTok 未投稿一覧を表示 ＆ 投稿済みマーク")
        print("  [2] 古い MP4 動画を安全にお掃除（空き容量確保）")
        print("  [0] 終了")
        choice = input("> ").strip()
        if choice == "1":
            manage_tiktok_unposted(interactive=True)
        elif choice == "2":
            cleanup_old_mp4s()
        elif choice in ("0", "q", "exit", ""):
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

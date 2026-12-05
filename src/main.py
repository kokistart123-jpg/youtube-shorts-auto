"""Main CLI entry point for YouTube Shorts Auto Generator & Uploader."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from src.channels import (
    ChannelProfile,
    default_paths,
    list_channel_ids,
    load_channel_profile,
)
from src.config import load_settings
from src.script_generator import generate_script
from src.tts import get_voicevox_speaker_name
from src.video_builder import build_short_video
from src.youtube_uploader import upload_video


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="YouTube ショート動画 自動生成＆自動投稿システム"
    )
    parser.add_argument(
        "--channel",
        type=str,
        default=None,
        help="使用するチャンネル設定ID（channels/<id>.json 例: prefecture / everyday / psychology）",
    )
    parser.add_argument(
        "--list-channels",
        action="store_true",
        help="登録済みチャンネル設定の一覧を表示して終了",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="APIキー不要のサンプル台本でテスト動画を1本生成（アップロードは行いません）",
    )
    parser.add_argument(
        "--topic",
        type=str,
        default=None,
        help="雑学のジャンル・テーマを指定（例: --topic 'もし北海道がなかったら'）",
    )
    parser.add_argument(
        "--tts",
        choices=["auto", "voicevox", "edge"],
        default=None,
        help="音声合成エンジンを指定（既定: .env の TTS_ENGINE）",
    )
    parser.add_argument(
        "--no-upload",
        action="store_true",
        help="動画生成のみ行い、YouTube へのアップロードをスキップ",
    )
    parser.add_argument(
        "--privacy",
        choices=["private", "unlisted", "public"],
        default=None,
        help="YouTube の公開設定を上書き（既定: private）",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=None,
        help="目標の動画尺（秒）。61以上でTikTok 1分以上収益化＆YouTubeショート両対応（既定: 68秒）",
    )
    parser.add_argument(
        "--keep-work",
        action="store_true",
        help="生成途中の一時ファイル（音声・シーン別動画）を残す",
    )
    return parser.parse_args()


def _apply_channel_overrides(settings, channel: ChannelProfile):
    updates = {}
    if channel.voice.voicevox_speaker_id is not None:
        updates["voicevox_speaker_id"] = channel.voice.voicevox_speaker_id
    if channel.voice.voicevox_speed is not None:
        updates["voicevox_speed"] = channel.voice.voicevox_speed
    if channel.voice.edge_tts_voice:
        updates["edge_tts_voice"] = channel.voice.edge_tts_voice
    if channel.voice.edge_tts_rate:
        updates["edge_tts_rate"] = channel.voice.edge_tts_rate
    if channel.bgm_volume is not None:
        updates["bgm_volume"] = channel.bgm_volume
    return replace(settings, **updates) if updates else settings


def main() -> int:
    # Ensure UTF-8 and immediate line-buffered console output on Windows
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

    args = parse_args()

    if args.list_channels:
        ids = list_channel_ids()
        print("登録済みチャンネル:")
        for cid in ids:
            prof = load_channel_profile(cid)
            auth_status = "認証済み" if prof.token_file.exists() else "未認証"
            print(f"  - {cid:12s} : {prof.name} [{auth_status}]")
        return 0

    settings = load_settings()
    channel: ChannelProfile | None = None
    if args.channel:
        channel = load_channel_profile(args.channel)
        settings = _apply_channel_overrides(settings, channel)
        output_dir = channel.output_dir
        upload_log_file = channel.upload_log_file
        token_file = channel.token_file
    else:
        output_dir, _, upload_log_file, token_file = default_paths()

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    tag = "demo" if args.demo else (channel.id if channel else "short")
    work_dir = output_dir / "_work" / f"{timestamp}_{tag}"
    output_mp4 = output_dir / f"{timestamp}_{tag}.mp4"
    meta_json = output_dir / f"{timestamp}_{tag}.json"
    tiktok_txt = output_dir / f"{timestamp}_{tag}_tiktok.txt"

    target_duration = args.duration or (
        45 if args.demo else (channel.target_duration_sec if channel else 68)
    )

    print("=" * 56)
    print(" YouTube ショート ＆ TikTok 縦動画 自動生成システム")
    if channel:
        print(f" チャンネル: {channel.name} ({channel.id})")
    print(f" 目標尺    : 約{target_duration}秒 ({'YouTube+TikTok両対応' if target_duration >= 61 else 'ショート短尺'})")
    print("=" * 56)

    # 1. Script generation
    print("[1/3] 台本を生成しています...")
    script = generate_script(
        settings,
        topic=args.topic,
        demo=args.demo,
        channel=channel,
        target_duration_sec=target_duration,
    )
    print(f"  タイトル: {script.youtube_title}")
    print(f"  シーン数: {len(script.scenes)}")

    # Save generated script metadata alongside video
    output_dir.mkdir(parents=True, exist_ok=True)
    meta_json.write_text(
        json.dumps(
            {
                "channel": channel.id if channel else "default",
                "badge": script.badge,
                "title": script.title,
                "youtube_title": script.youtube_title,
                "description": script.description,
                "tags": script.tags,
                "topic_summary": script.topic_summary,
                "scenes": [s.__dict__ for s in script.scenes],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # 2. Video generation
    print("[2/3] 縦動画 (1080x1920) を生成しています...")
    try:
        video_path, tts_used, total_dur, image_credits = build_short_video(
            script=script,
            output_mp4=output_mp4,
            work_dir=work_dir,
            settings=settings,
            tts_override=args.tts,
            theme=channel.theme if channel else None,
            channel_id=channel.id if channel else None,
            target_duration_sec=target_duration,
        )
    finally:
        if not args.keep_work and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)

    print(f"  完了！ 音声: {tts_used} / 長さ: {total_dur:.1f}秒")
    print(f"  保存先: {video_path}")

    # Auto-append mandatory credits (VOICEVOX / Wikimedia Commons) to description
    extra_credits: list[str] = []
    voicevox_credit_line = ""
    if tts_used == "voicevox":
        speaker_name = get_voicevox_speaker_name(
            settings.voicevox_url, settings.voicevox_speaker_id
        )
        voicevox_credit_line = f"音声：VOICEVOX:{speaker_name}"
        if f"VOICEVOX:{speaker_name}" not in script.description:
            extra_credits.append(voicevox_credit_line)

    if image_credits:
        wiki_lines = [f"画像出典：{c}" for c in image_credits[:6]]
        extra_credits.extend(wiki_lines)

    if extra_credits:
        script.description = f"{script.description.rstrip()}\n\n" + "\n".join(extra_credits)
        print("  概要欄にクレジットを自動追記しました:")
        for line in extra_credits:
            print(f"    {line}")
        meta_json.write_text(
            json.dumps(
                {
                    "channel": channel.id if channel else "default",
                    "badge": script.badge,
                    "title": script.title,
                    "youtube_title": script.youtube_title,
                    "description": script.description,
                    "tags": script.tags,
                    "topic_summary": script.topic_summary,
                    "tts_engine": tts_used,
                    "voicevox_credit": voicevox_credit_line,
                    "image_credits": image_credits,
                    "scenes": [s.__dict__ for s in script.scenes],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    # Save ready-to-paste TikTok caption & hashtags file next to the MP4
    tiktok_title = script.youtube_title.replace("#Shorts", "").replace("#shorts", "").strip()
    tiktok_tags = [
        f"#{t.lstrip('#')}"
        for t in script.tags
        if t.strip().lower() not in ("shorts", "ショート動画", "youtubeショート")
    ][:6]
    tiktok_lines = [
        tiktok_title,
        "",
        " ".join(tiktok_tags),
    ]
    if extra_credits:
        tiktok_lines.extend(["", *extra_credits])
    tiktok_lines.extend(
        [
            "",
            "---",
            f"動画ファイル: {video_path.name} ({total_dur:.1f}秒 / {'TikTok 1分以上収益化OK' if total_dur >= 60.5 else '60秒未満'})",
            "投稿先 (PC): https://www.tiktok.com/tiktokstudio/upload",
            "※投稿画面で「AI生成コンテンツ」ラベルをONにして投稿してください。",
        ]
    )
    tiktok_txt.write_text("\n".join(tiktok_lines) + "\n", encoding="utf-8")
    print(f"  TikTokコピペ用メモ保存: {tiktok_txt}")

    # 3. YouTube Upload
    if args.demo or args.no_upload:
        print("[3/3] アップロードはスキップしました（テスト/生成のみモード）。")
        print(f"生成された動画を確認してください: {video_path}")
        return 0

    print("[3/3] YouTube へ自動アップロードしています...")
    result = upload_video(
        video_path=video_path,
        script=script,
        settings=settings,
        privacy_override=args.privacy,
        token_file=token_file,
        upload_log_file=upload_log_file,
        category_id_override=channel.category_id if channel else None,
        channel_label=channel.name if channel else None,
    )
    print("アップロード完了！")
    print(f"  YouTube Studio: {result['studio_url']}")
    print(f"  Shorts URL    : {result['watch_url']}")
    print(f"  公開設定      : {result['privacy_status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

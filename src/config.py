"""Configuration and tool/font path discovery."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

ASSETS_DIR = BASE_DIR / "assets"
BACKGROUNDS_DIR = ASSETS_DIR / "backgrounds"
BGM_DIR = ASSETS_DIR / "bgm"
FONTS_DIR = ASSETS_DIR / "fonts"
OUTPUT_DIR = BASE_DIR / "output"
HISTORY_FILE = OUTPUT_DIR / "history.json"
UPLOAD_LOG_FILE = OUTPUT_DIR / "upload_history.json"
CLIENT_SECRET_FILE = BASE_DIR / "client_secret.json"
TOKEN_FILE = BASE_DIR / "token.json"

VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
VIDEO_FPS = 30


def find_executable(name: str) -> str:
    """Locate ffmpeg/ffprobe via PATH or standard WinGet install locations."""
    found = shutil.which(name)
    if found:
        return found

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        local_root = Path(local_app_data)
        winget_link = local_root / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"
        if winget_link.exists():
            return str(winget_link)

        packages_dir = local_root / "Microsoft" / "WinGet" / "Packages"
        if packages_dir.exists():
            for match in packages_dir.glob(f"Gyan.FFmpeg*/**/bin/{name}.exe"):
                return str(match)

    raise FileNotFoundError(
        f"'{name}' が見つかりませんでした。FFmpeg が正しくインストールされているか確認してください。"
    )


def find_japanese_font(preferred: str = "") -> str:
    """Find a Japanese-capable bold font on Windows."""
    if preferred and Path(preferred).exists():
        return str(Path(preferred))

    if FONTS_DIR.exists():
        for ext in ("*.ttf", "*.otf", "*.ttc"):
            for font_file in sorted(FONTS_DIR.glob(ext)):
                return str(font_file)

    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = [
        "meiryob.ttc",
        "YuGothB.ttc",
        "BIZ-UDGothicB.ttc",
        "meiryo.ttc",
        "YuGothM.ttc",
        "msgothic.ttc",
    ]
    for filename in candidates:
        candidate = win_fonts / filename
        if candidate.exists():
            return str(candidate)

    raise FileNotFoundError(
        "日本語フォントが見つかりませんでした。.env の FONT_PATH にフォントファイルを指定してください。"
    )


@dataclass
class Settings:
    gemini_api_key: str
    gemini_model: str
    default_genres: list[str]
    tts_engine: str
    voicevox_url: str
    voicevox_speaker_id: int
    voicevox_speed: float
    edge_tts_voice: str
    edge_tts_rate: str
    pixabay_api_key: str
    pexels_api_key: str
    font_path: str
    bgm_volume: float
    youtube_privacy_status: str
    youtube_category_id: str
    youtube_synthetic_media: bool


def load_settings() -> Settings:
    raw_genres = os.getenv(
        "DEFAULT_GENRES",
        "宇宙の雑学,心理学の豆知識,歴史の意外な事実,生き物の不思議な生態,日常のちょっと役立つ雑学",
    )
    genres = [g.strip() for g in raw_genres.split(",") if g.strip()]

    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip(),
        default_genres=genres or ["雑学"],
        tts_engine=os.getenv("TTS_ENGINE", "auto").strip().lower(),
        voicevox_url=os.getenv("VOICEVOX_URL", "http://127.0.0.1:50021").strip().rstrip("/"),
        voicevox_speaker_id=int(os.getenv("VOICEVOX_SPEAKER_ID", "3")),
        voicevox_speed=float(os.getenv("VOICEVOX_SPEED", "1.15")),
        edge_tts_voice=os.getenv("EDGE_TTS_VOICE", "ja-JP-NanamiNeural").strip(),
        edge_tts_rate=os.getenv("EDGE_TTS_RATE", "+12%").strip(),
        pixabay_api_key=os.getenv("PIXABAY_API_KEY", "").strip(),
        pexels_api_key=os.getenv("PEXELS_API_KEY", "").strip(),
        font_path=find_japanese_font(os.getenv("FONT_PATH", "").strip()),
        bgm_volume=float(os.getenv("BGM_VOLUME", "0.12")),
        youtube_privacy_status=os.getenv("YOUTUBE_PRIVACY_STATUS", "private").strip().lower(),
        youtube_category_id=os.getenv("YOUTUBE_CATEGORY_ID", "27").strip(),
        youtube_synthetic_media=os.getenv("YOUTUBE_SYNTHETIC_MEDIA", "true").strip().lower() == "true",
    )

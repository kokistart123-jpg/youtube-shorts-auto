"""Multi-channel profile management for running distinct YouTube Shorts channels."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.config import BASE_DIR, OUTPUT_DIR, TOKEN_FILE, UPLOAD_LOG_FILE, HISTORY_FILE

CHANNELS_DIR = BASE_DIR / "channels"
TOKENS_DIR = BASE_DIR / "tokens"


@dataclass
class ChannelTheme:
    badge_bg: tuple[int, int, int, int] = (255, 196, 0, 240)
    badge_text: tuple[int, int, int, int] = (18, 22, 32, 255)
    progress_color: tuple[int, int, int, int] = (255, 204, 0, 245)
    highlight_border: tuple[int, int, int, int] = (255, 210, 48, 245)
    highlight_text: tuple[int, int, int, int] = (255, 232, 92, 255)
    box_bg: tuple[int, int, int, int] = (10, 14, 24, 195)


@dataclass
class ChannelVoice:
    voicevox_speaker_id: int | None = None
    voicevox_speed: float | None = None
    edge_tts_voice: str | None = None
    edge_tts_rate: str | None = None


@dataclass
class ChannelPillar:
    id: str
    name: str
    topic_template: str
    instructions: str
    cta_line: str = ""
    items: list[str] = field(default_factory=list)


@dataclass
class ChannelProfile:
    id: str
    name: str
    topics: list[str]
    custom_instructions: str
    cta_line: str
    default_tags: list[str]
    category_id: str = "27"
    bgm_volume: float | None = None
    target_duration_sec: int = 68
    rotation_items: list[str] = field(default_factory=list)
    pillars: list[ChannelPillar] = field(default_factory=list)
    voice: ChannelVoice = field(default_factory=ChannelVoice)
    theme: ChannelTheme = field(default_factory=ChannelTheme)

    @property
    def output_dir(self) -> Path:
        return OUTPUT_DIR / self.id

    @property
    def history_file(self) -> Path:
        return self.output_dir / "history.json"

    @property
    def upload_log_file(self) -> Path:
        return self.output_dir / "upload_history.json"

    @property
    def token_file(self) -> Path:
        TOKENS_DIR.mkdir(parents=True, exist_ok=True)
        return TOKENS_DIR / f"{self.id}.json"


def _rgba(val: list[int] | None, default: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    if not val or len(val) != 4:
        return default
    return (int(val[0]), int(val[1]), int(val[2]), int(val[3]))


def list_channel_ids() -> list[str]:
    if not CHANNELS_DIR.exists():
        return []
    return sorted(p.stem for p in CHANNELS_DIR.glob("*.json") if p.is_file())


def load_channel_profile(channel_id: str) -> ChannelProfile:
    path = CHANNELS_DIR / f"{channel_id}.json"
    if not path.exists():
        available = ", ".join(list_channel_ids()) or "（なし）"
        raise FileNotFoundError(
            f"チャンネル設定 '{channel_id}' が見つかりません: {path}\n利用可能なチャンネル: {available}"
        )

    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    v = data.get("voice") or {}
    t = data.get("theme") or {}
    default_theme = ChannelTheme()
    pillars = [
        ChannelPillar(
            id=str(p.get("id", f"pillar_{i}")),
            name=str(p.get("name", f"柱{i + 1}")),
            topic_template=str(p.get("topic_template", "{item}")),
            instructions=str(p.get("instructions", "")).strip(),
            cta_line=str(p.get("cta_line", "")).strip(),
            items=list(p.get("items") or []),
        )
        for i, p in enumerate(data.get("pillars") or [])
    ]

    return ChannelProfile(
        id=data.get("id", channel_id),
        name=data.get("name", channel_id),
        topics=list(data.get("topics") or []),
        custom_instructions=str(data.get("custom_instructions", "")).strip(),
        cta_line=str(data.get("cta_line", "面白いと思ったら高評価とチャンネル登録をお願いします！")).strip(),
        default_tags=list(data.get("default_tags") or ["雑学", "Shorts"]),
        category_id=str(data.get("category_id", "27")),
        bgm_volume=float(data["bgm_volume"]) if data.get("bgm_volume") is not None else None,
        target_duration_sec=int(data.get("target_duration_sec", 68)),
        rotation_items=list(data.get("rotation_items") or []),
        pillars=pillars,
        voice=ChannelVoice(
            voicevox_speaker_id=v.get("voicevox_speaker_id"),
            voicevox_speed=v.get("voicevox_speed"),
            edge_tts_voice=v.get("edge_tts_voice"),
            edge_tts_rate=v.get("edge_tts_rate"),
        ),
        theme=ChannelTheme(
            badge_bg=_rgba(t.get("badge_bg"), default_theme.badge_bg),
            badge_text=_rgba(t.get("badge_text"), default_theme.badge_text),
            progress_color=_rgba(t.get("progress_color"), default_theme.progress_color),
            highlight_border=_rgba(t.get("highlight_border"), default_theme.highlight_border),
            highlight_text=_rgba(t.get("highlight_text"), default_theme.highlight_text),
            box_bg=_rgba(t.get("box_bg"), default_theme.box_bg),
        ),
    )


def default_paths() -> tuple[Path, Path, Path, Path]:
    """Return (output_dir, history_file, upload_log_file, token_file) when no channel is specified."""
    return OUTPUT_DIR, HISTORY_FILE, UPLOAD_LOG_FILE, TOKEN_FILE

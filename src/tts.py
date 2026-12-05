"""Text-to-speech engine supporting VOICEVOX (local) and Edge TTS (free cloud)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import requests

from src.config import Settings

COMMON_VOICEVOX_SPEAKERS = {
    0: "四国めたん",
    2: "四国めたん",
    1: "ずんだもん",
    3: "ずんだもん",
    8: "春日部つむぎ",
    9: "波音リツ",
    10: "雨晴はう",
    11: "玄野武宏",
    12: "白上虎太郎",
    13: "青山龍星",
    14: "冥鳴ひまり",
    16: "九州そら",
    20: "もち子さん",
    21: "剣崎雌雄",
    23: "WhiteCUL",
    29: "No.7",
    42: "ちび式じい",
    43: "櫻歌ミコ",
    46: "小夜/SAYO",
    47: "ナースロボ＿タイプＴ",
    51: "聖騎士紅桜",
    52: "雀松朱司",
    53: "麒ヶ島宗麟",
    54: "春歌ナナ",
    55: "猫使アル",
    58: "猫使ビィ",
    61: "中国うさぎ",
}


def is_voicevox_available(base_url: str) -> bool:
    try:
        resp = requests.get(f"{base_url}/version", timeout=1.5)
        return resp.status_code == 200
    except Exception:
        return False


def get_voicevox_speaker_name(base_url: str, speaker_id: int) -> str:
    """Resolve VOICEVOX character name for mandatory credit attribution."""
    try:
        resp = requests.get(f"{base_url}/speakers", timeout=5)
        resp.raise_for_status()
        for speaker in resp.json():
            name = speaker.get("name", "")
            for style in speaker.get("styles", []):
                if style.get("id") == speaker_id and name:
                    return str(name)
    except Exception:
        pass
    return COMMON_VOICEVOX_SPEAKERS.get(speaker_id, "VOICEVOX")


def synthesize_voicevox(
    text: str,
    out_path: Path,
    base_url: str,
    speaker_id: int,
    speed: float,
) -> Path:
    query_resp = requests.post(
        f"{base_url}/audio_query",
        params={"text": text, "speaker": speaker_id},
        timeout=15,
    )
    query_resp.raise_for_status()
    query = query_resp.json()
    query["speedScale"] = speed
    query["prePhonemeLength"] = 0.05
    query["postPhonemeLength"] = 0.15

    synth_resp = requests.post(
        f"{base_url}/synthesis",
        params={"speaker": speaker_id},
        json=query,
        timeout=30,
    )
    synth_resp.raise_for_status()
    out_path.write_bytes(synth_resp.content)
    return out_path


async def _synthesize_edge_async(text: str, out_path: Path, voice: str, rate: str) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(str(out_path))


def synthesize_edge(text: str, out_path: Path, voice: str, rate: str) -> Path:
    try:
        asyncio.run(asyncio.wait_for(_synthesize_edge_async(text, out_path, voice, rate), timeout=30))
    except asyncio.TimeoutError as exc:
        raise TimeoutError(
            "Edge TTS への接続がタイムアウトしました。インターネット接続を確認するか、ローカルの VOICEVOX を使用してください。"
        ) from exc
    return out_path


def synthesize_speech(
    text: str,
    work_dir: Path,
    index: int,
    settings: Settings,
    engine_override: str | None = None,
) -> tuple[Path, str]:
    """Generate speech audio file for one scene. Returns (audio_path, engine_used)."""
    engine = (engine_override or settings.tts_engine).lower()

    if engine == "auto":
        if is_voicevox_available(settings.voicevox_url):
            engine = "voicevox"
        else:
            engine = "edge"

    if engine == "voicevox":
        if not is_voicevox_available(settings.voicevox_url):
            raise RuntimeError(
                f"VOICEVOX が起動していません ({settings.voicevox_url})。"
                "VOICEVOXアプリを起動するか、--tts edge を指定してください。"
            )
        out_path = work_dir / f"audio_{index:02d}.wav"
        synthesize_voicevox(
            text=text,
            out_path=out_path,
            base_url=settings.voicevox_url,
            speaker_id=settings.voicevox_speaker_id,
            speed=settings.voicevox_speed,
        )
        return out_path, "voicevox"

    if engine == "edge":
        out_path = work_dir / f"audio_{index:02d}.mp3"
        synthesize_edge(
            text=text,
            out_path=out_path,
            voice=settings.edge_tts_voice,
            rate=settings.edge_tts_rate,
        )
        return out_path, "edge"

    raise ValueError(f"未対応の TTS エンジンです: {engine} (auto / voicevox / edge)")

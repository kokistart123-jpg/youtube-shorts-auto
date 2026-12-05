"""Script and metadata generation using Gemini API (with offline demo fallback)."""

from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from src.channels import ChannelProfile
from src.config import HISTORY_FILE, OUTPUT_DIR, Settings


def list_gemini_flash_models(client, include_lite: bool = False) -> list[str]:
    """Return available Gemini Flash text models sorted newest-first."""
    exact_stable: list[tuple[tuple[int, int], str]] = []
    other_flash: list[tuple[tuple[int, int], str]] = []
    lite_flash: list[tuple[tuple[int, int], str]] = []
    excluded_tokens = ("tts", "image", "audio", "live", "embedding", "exp", "thinking")

    try:
        models = list(client.models.list())
    except Exception:
        return []

    for m in models:
        raw_name = getattr(m, "name", "") or ""
        short = raw_name.removeprefix("models/")
        if not short.startswith("gemini-") or "flash" not in short:
            continue
        if any(tok in short.lower() for tok in excluded_tokens):
            continue

        if "lite" in short.lower():
            if include_lite:
                m_lite = re.match(r"^gemini-(\d+)(?:\.(\d+))?-flash-lite", short)
                if m_lite:
                    ver = (int(m_lite.group(1)), int(m_lite.group(2) or 0))
                    lite_flash.append((ver, short))
            continue

        m_exact = re.match(r"^gemini-(\d+)(?:\.(\d+))?-flash$", short)
        if m_exact:
            ver = (int(m_exact.group(1)), int(m_exact.group(2) or 0))
            exact_stable.append((ver, short))
            continue

        m_other = re.match(r"^gemini-(\d+)(?:\.(\d+))?-flash", short)
        if m_other:
            ver = (int(m_other.group(1)), int(m_other.group(2) or 0))
            other_flash.append((ver, short))

    exact_stable.sort(key=lambda x: x[0], reverse=True)
    other_flash.sort(key=lambda x: x[0], reverse=True)
    lite_flash.sort(key=lambda x: x[0], reverse=True)

    seen: set[str] = set()
    ordered: list[str] = []
    for _, name in exact_stable + other_flash + lite_flash:
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


def find_latest_gemini_flash_model(client) -> str | None:
    candidates = list_gemini_flash_models(client)
    return candidates[0] if candidates else None


@dataclass
class Scene:
    narration: str
    caption: str
    search_query: str
    visual_subject: str = ""
    visual_subject_en: str = ""
    card_title: str = ""
    card_text: str = ""
    highlight: bool = False


@dataclass
class ShortScript:
    badge: str
    title: str
    youtube_title: str
    description: str
    tags: list[str]
    topic_summary: str
    scenes: list[Scene] = field(default_factory=list)


def load_history(history_file: Path = HISTORY_FILE) -> list[dict[str, Any]]:
    if not history_file.exists():
        return []
    try:
        return json.loads(history_file.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_history(entry: dict[str, Any], history_file: Path = HISTORY_FILE) -> None:
    history_file.parent.mkdir(parents=True, exist_ok=True)
    history = load_history(history_file)
    history.append(entry)
    # Keep last 200 items
    history = history[-200:]
    history_file.write_text(
        json.dumps(history, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def get_demo_script() -> ShortScript:
    """Built-in demo trivia script for testing without API keys."""
    return ShortScript(
        badge="知ってた？宇宙の雑学",
        title="宇宙空間は実は「無臭」じゃない！？",
        youtube_title="宇宙空間は実は「〇〇の匂い」がする！？ #Shorts #雑学",
        description=(
            "宇宙飛行士が船外活動から戻ったとき、宇宙服から不思議な匂いがすると証言しています。\n"
            "実はその正体は、星が一生を終えるときに生まれる物質に関係していました。\n\n"
            "#Shorts #雑学 #豆知識 #宇宙"
        ),
        tags=["雑学", "豆知識", "宇宙", "Shorts", "ショート動画"],
        topic_summary="宇宙空間の匂い（焼けたステーキや金属の匂い）",
        scenes=[
            Scene(
                narration="宇宙空間は真空だから無臭だと思っていませんか？実は、ある意外な匂いがすると言われています。",
                caption="宇宙空間は実は\n「ある意外な匂い」がする！？",
                search_query="outer space stars galaxy",
                highlight=True,
            ),
            Scene(
                narration="宇宙飛行士が船外活動から宇宙船に戻ると、宇宙服に独特の匂いがついているそうです。",
                caption="船外活動から戻った\n宇宙服に残る独特の匂い…",
                search_query="astronaut space helmet",
                visual_subject="宇宙服",
                visual_subject_en="Space suit",
            ),
            Scene(
                narration="その匂いはなんと、焼けたステーキや、溶接したばかりの金属のような香り。",
                caption="その正体はなんと\n「焼けたステーキ」や「金属」の匂い！",
                search_query="fire sparks glowing dark",
                visual_subject="ステーキ",
                visual_subject_en="Steak",
                highlight=True,
            ),
            Scene(
                narration="原因は、星が爆発するときに発生する物質が、船内の酸素と反応するためと考えられています。",
                caption="星の爆発で生まれる物質が\n酸素と反応するのが原因",
                search_query="nebula cosmos universe",
            ),
            Scene(
                narration="ちなみに天の川銀河の中心付近には、ラズベリーに似た香りの成分も漂っているそうですよ。",
                caption="銀河の中心付近には\nラズベリーの香り成分も！？",
                search_query="milky way night sky",
            ),
            Scene(
                narration="面白いと思ったら高評価とチャンネル登録をお願いします！",
                caption="面白かったら高評価＆\nチャンネル登録お願いします！",
                search_query="starry sky galaxy light",
                highlight=True,
            ),
        ],
    )


def generate_script(
    settings: Settings,
    topic: str | None = None,
    demo: bool = False,
    channel: ChannelProfile | None = None,
    target_duration_sec: int | None = None,
) -> ShortScript:
    """Generate a YouTube Shorts / TikTok vertical script via Gemini API."""
    if demo:
        return get_demo_script()

    if not settings.gemini_api_key:
        raise ValueError(
            "GEMINI_API_KEY が設定されていません。.env にキーを入力するか、--demo オプションでテスト実行してください。"
        )

    from google import genai
    from google.genai import types

    target_sec = target_duration_sec or (channel.target_duration_sec if channel else 68)
    is_over_one_min = target_sec >= 61
    scene_range = "10〜12 個" if is_over_one_min else "6〜7 個"
    dur_label = "65〜78秒程度（YouTubeショート＆TikTok 1分以上収益化の両対応）" if is_over_one_min else "35〜48秒程度"
    char_range = "42〜65 文字程度（全シーンのnarration合計が500〜650文字になること）" if is_over_one_min else "25〜52 文字程度"
    pacing_note = (
        "- 1分超え（65〜75秒）の尺でも視聴者が絶対に飽きないよう、引き延ばしや冗長な前置きは一切入れず、各シーンごとに新しい事実・意外な数字・具体例やシミュレーションをテンポよく畳みかけること。\n"
        "- 最初のシーン（1シーン目）は『最初の3秒』でスクロールの手を止める超強力なフック（22〜35文字程度の短い衝撃セリフ＋12〜22文字のインパクト大テロップ、highlight: true）にすること。"
        if is_over_one_min
        else "- 最初のシーン（1シーン目）は『最初の3秒』でスクロールの手を止める超強力なフック（highlight: true）から始めること。"
    )

    history_file = channel.history_file if channel else HISTORY_FILE
    history = load_history(history_file)
    recent_topics = [item.get("topic_summary", "") for item in history[-50:] if item.get("topic_summary")]
    recent_subjects: list[str] = []
    for item in history[-30:]:
        for subj in item.get("subjects") or []:
            if subj and subj not in recent_subjects:
                recent_subjects.append(subj)
    avoid_lines = [f"- {t}" for t in recent_topics]
    if recent_subjects:
        avoid_lines.append(f"- 過去に取り上げた主な対象・生き物・キーワード: {', '.join(recent_subjects[-35:])}")
    avoid_text = "\n".join(avoid_lines) if avoid_lines else "（まだありません）"

    chosen_rotation_item: str | None = None
    chosen_pillar_id: str | None = None
    pillar_extra_instructions = ""
    pillar_cta_line = ""

    if topic:
        chosen_genre = topic
    elif channel and channel.pillars:
        # Deterministic A -> B -> C -> D -> E rotation so similar formats never repeat back-to-back
        last_pillar_id = None
        for item in reversed(history):
            if item.get("pillar_id"):
                last_pillar_id = item.get("pillar_id")
                break
        pillar_ids = [p.id for p in channel.pillars]
        if last_pillar_id in pillar_ids:
            next_idx = (pillar_ids.index(last_pillar_id) + 1) % len(channel.pillars)
        else:
            next_idx = 0
        chosen_pillar = channel.pillars[next_idx]
        chosen_pillar_id = chosen_pillar.id
        pillar_extra_instructions = chosen_pillar.instructions
        pillar_cta_line = chosen_pillar.cta_line
        print(f"  柱ローテーション: {chosen_pillar.name} ({chosen_pillar.id})")

        if "{item}" in chosen_pillar.topic_template and chosen_pillar.items:
            used_items = {
                item.get("rotation_item")
                for item in history[-max(40, len(chosen_pillar.items) * 3):]
                if item.get("rotation_item")
            }
            remaining = [x for x in chosen_pillar.items if x not in used_items]
            pool = remaining if remaining else chosen_pillar.items
            chosen_rotation_item = random.choice(pool)
            chosen_genre = chosen_pillar.topic_template.format(item=chosen_rotation_item)
        else:
            chosen_genre = chosen_pillar.topic_template
    elif channel and channel.topics:
        template = random.choice(channel.topics)
        if "{item}" in template and channel.rotation_items:
            used_items = {
                item.get("rotation_item")
                for item in history[-len(channel.rotation_items):]
                if item.get("rotation_item")
            }
            remaining = [x for x in channel.rotation_items if x not in used_items]
            pool = remaining if remaining else channel.rotation_items
            chosen_rotation_item = random.choice(pool)
            chosen_genre = template.format(item=chosen_rotation_item)
        else:
            chosen_genre = template
    else:
        chosen_genre = random.choice(settings.default_genres)

    extra_parts: list[str] = []
    if channel and channel.custom_instructions:
        extra_parts.append(channel.custom_instructions)
    if pillar_extra_instructions:
        extra_parts.append(f"【今回の柱専用ルール】\n{pillar_extra_instructions}")
    extra_rules = (
        "\n【このチャンネル専用の制作ルール】\n" + "\n\n".join(extra_parts) + "\n"
        if extra_parts
        else ""
    )

    cta_line = (
        pillar_cta_line
        or (channel.cta_line if channel and channel.cta_line else "")
        or "面白いと思ったら高評価とチャンネル登録をお願いします！"
    )
    channel_heading = f"（チャンネル名：{channel.name}）" if channel else ""

    prompt = f"""
あなたは再生数が伸びるYouTubeショート＆TikTok縦動画専門の放送作家です{channel_heading}。
以下のテーマで、思わず最後まで見てしまう{dur_label}の縦動画台本を1本作成してください。

【ジャンル / テーマ】
{chosen_genre}

【過去に使用したネタ（これらと重複しないこと）】
{avoid_text}
{extra_rules}
【基本ルール】
{pacing_note}
- 事実や信頼できるデータに基づいた内容にすること（嘘やデマは禁止。もしもシミュレーション部分は「もし〜なら」と明確に分かる表現にすること）。
- シーン数は必ず {scene_range} にすること。
- 各シーンの narration（読み上げ文）は {char_range} でテンポよく自然な日本語にすること。
- 各シーンの caption（画面テロップ）はスマホ縦画面でパッと読める 14〜28 文字程度にし、見やすい位置で改行（\\n）を1回だけ入れること。
- 各シーンの search_query は、Pixabay等で背景の雰囲気動画を探すための簡潔な英語キーワード（2〜3語）にすること。
- 各シーンの visual_subject は、そのシーンで紹介している具体的な「生き物名」「都道府県・名所・名産品」「実在するモノ・技術名」の正確な日本語名（Wikipediaの記事タイトルになる短い名詞）を入れること（例: "ヒョウモンダコ", "岡山城", "瀬戸大橋", "北海道"）。導入や締め、または下の card_text を使うシーンでは空文字 "" にすること。
- 各シーンの visual_subject_en は、visual_subject の正確な英語名を入れること（例: "Blue-ringed octopus", "Okayama Castle", "Hokkaido"）。visual_subject が空なら空文字 "" にすること。
- 各シーンの card_title / card_text は、プロンプト例・ビフォーアフター比較・チェックリストなど「画面中央にテキスト図解カードとして大きく見せて保存させたい内容」があるシーンだけ入力すること（通常の写真シーンでは両方とも空文字 "" にすること）。card_text は改行(\\n)を使って2〜4行・簡潔にまとめること。
- 最後のシーンは「{cta_line}」のような自然な締めくくり・コメント誘導にすること。
- 必ず以下のJSON形式のみで出力すること。

{{
  "badge": "画面最上部の短いカテゴリ名（例: もし〇〇県がなかったら？）",
  "title": "動画上部に常時表示する短い見出し（18文字以内）",
  "youtube_title": "YouTube投稿用タイトル（45文字以内、末尾に #Shorts を含める）",
  "description": "YouTube概要欄（2〜4行の解説とハッシュタグ3〜5個）",
  "tags": ["雑学", "豆知識", "Shorts", "関連タグ1", "関連タグ2"],
  "topic_summary": "ネタの短い要約（重複チェック用・20文字程度）",
  "scenes": [
    {{
      "narration": "読み上げ用のセリフ",
      "caption": "画面表示用の\\n短いテロップ",
      "search_query": "english background keywords",
      "visual_subject": "紹介している具体的な生き物や県やモノの日本語名（なければ空文字）",
      "visual_subject_en": "Exact English name for Wikipedia image search (or empty)",
      "card_title": "図解・プロンプトカードの見出し（使わない場合は空文字）",
      "card_text": "図解・プロンプトカードの本文\\n2〜4行で簡潔に（使わない場合は空文字）",
      "highlight": true
    }}
  ]
}}
""".strip()

    client = genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(
            timeout=60000,
            retry_options=types.HttpRetryOptions(
                attempts=2,
                initial_delay=1.0,
                max_delay=3.0,
            ),
        ),
    )
    model_name = settings.gemini_model
    if model_name.lower() == "auto":
        discovered = find_latest_gemini_flash_model(client)
        if not discovered:
            raise RuntimeError("利用可能な Gemini Flash モデルを自動検出できませんでした。")
        model_name = discovered
        print(f"  [AUTO] 最新モデルを使用: {model_name}")

    print(f"  テーマ: {chosen_genre}")

    def _call_model(target_model: str):
        try:
            return client.models.generate_content(
                model=target_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.9,
                    thinking_config=types.ThinkingConfig(thinking_level="LOW"),
                ),
            )
        except Exception as inner_exc:
            # Fallback if a specific model doesn't support thinking_level
            if "thinking" in str(inner_exc).lower():
                return client.models.generate_content(
                    model=target_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.9,
                    ),
                )
            raise

    def _parse_script_json(raw: str) -> dict[str, Any]:
        txt = (raw or "").strip()
        if txt.startswith("```"):
            txt = txt.strip("`")
            if txt.startswith("json"):
                txt = txt[4:].strip()
        parsed = json.loads(txt)
        # Unwrap when Gemini returns a single-element list [ { ... } ]
        if isinstance(parsed, list):
            if parsed and isinstance(parsed[0], dict) and "scenes" in parsed[0]:
                parsed = parsed[0]
            elif parsed and all(isinstance(x, dict) and "narration" in x for x in parsed):
                parsed = {"title": chosen_genre[:18], "youtube_title": f"{chosen_genre[:36]} #Shorts", "description": chosen_genre, "scenes": parsed}
        if not isinstance(parsed, dict) or not isinstance(parsed.get("scenes"), list) or not parsed["scenes"]:
            raise ValueError(f"Gemini JSON 形式が不正でした: {type(parsed).__name__}")
        return parsed

    fallback_chain: list[str] = [model_name]
    data: dict[str, Any] | None = None
    last_exc: Exception | None = None
    fetched_fallbacks = False
    idx = 0

    while idx < len(fallback_chain) and idx < 6:
        current_model = fallback_chain[idx]
        print(f"  モデル: {current_model} へリクエスト中...")
        try:
            response = _call_model(current_model)
            data = _parse_script_json(response.text or "")
            break
        except (json.JSONDecodeError, ValueError) as parse_exc:
            last_exc = parse_exc
            print(f"  [INFO] '{current_model}' の出力形式が崩れたため再試行します ({parse_exc})...")
            try:
                response = _call_model(current_model)
                data = _parse_script_json(response.text or "")
                break
            except Exception as retry_exc:
                last_exc = retry_exc
                if not fetched_fallbacks:
                    fetched_fallbacks = True
                    extras = [
                        m
                        for m in list_gemini_flash_models(client, include_lite=True)
                        if m not in fallback_chain
                    ]
                    fallback_chain.extend(extras)
                idx += 1
        except Exception as exc:
            last_exc = exc
            err_str = str(exc)
            recoverable = any(
                k in err_str
                for k in (
                    "404",
                    "NOT_FOUND",
                    "no longer available",
                    "500",
                    "INTERNAL",
                    "502",
                    "503",
                    "UNAVAILABLE",
                    "504",
                    "DEADLINE_EXCEEDED",
                    "429",
                    "RESOURCE_EXHAUSTED",
                    "timed out",
                    "Timeout",
                )
            )
            if not recoverable:
                raise
            if not fetched_fallbacks:
                fetched_fallbacks = True
                extras = [
                    m
                    for m in list_gemini_flash_models(client, include_lite=True)
                    if m not in fallback_chain
                ]
                fallback_chain.extend(extras)
            idx += 1
            if idx < len(fallback_chain) and idx < 6:
                print(
                    f"  [INFO] '{current_model}' が混雑/利用不可のため、代替モデル '{fallback_chain[idx]}' に切り替えます..."
                )

    if data is None:
        raise last_exc or RuntimeError("利用可能なすべての Gemini モデルで台本生成に失敗しました。")

    scenes = [
        Scene(
            narration=str(s.get("narration", "")).strip(),
            caption=str(s.get("caption", s.get("narration", ""))).strip(),
            search_query=str(s.get("search_query", "abstract background") or "abstract background").strip(),
            visual_subject=str(s.get("visual_subject", "") or "").strip(),
            visual_subject_en=str(s.get("visual_subject_en", "") or "").strip(),
            card_title=str(s.get("card_title", "") or "").strip(),
            card_text=str(s.get("card_text", "") or "").strip(),
            highlight=bool(s.get("highlight", False)),
        )
        for s in data["scenes"]
        if isinstance(s, dict) and str(s.get("narration", "")).strip()
    ]

    merged_tags: list[str] = []
    for t in list(data.get("tags", [])) + (channel.default_tags if channel else ["雑学", "Shorts"]):
        ts = str(t).strip()
        if ts and ts not in merged_tags:
            merged_tags.append(ts)

    title_val = str(data.get("title", chosen_genre[:18]) or chosen_genre[:18]).strip()
    script = ShortScript(
        badge=str(data.get("badge", "知ってた？雑学") or "知ってた？雑学").strip(),
        title=title_val,
        youtube_title=str(data.get("youtube_title", f"{title_val} #Shorts") or f"{title_val} #Shorts").strip(),
        description=str(data.get("description", title_val) or title_val).strip(),
        tags=merged_tags,
        topic_summary=str(data.get("topic_summary", title_val) or title_val).strip(),
        scenes=scenes,
    )

    unique_subjects: list[str] = []
    for s in scenes:
        if s.visual_subject and s.visual_subject not in unique_subjects:
            unique_subjects.append(s.visual_subject)

    history_entry: dict[str, Any] = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "channel": channel.id if channel else "default",
        "genre": chosen_genre,
        "topic_summary": script.topic_summary,
        "youtube_title": script.youtube_title,
        "subjects": unique_subjects,
    }
    if chosen_rotation_item:
        history_entry["rotation_item"] = chosen_rotation_item
    if chosen_pillar_id:
        history_entry["pillar_id"] = chosen_pillar_id

    save_history(history_entry, history_file=history_file)
    return script

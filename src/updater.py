"""Interactive update checker and updater for Gemini models and Python dependencies."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from src.config import (
    BASE_DIR,
    CLIENT_SECRET_FILE,
    OUTPUT_DIR,
    TOKEN_FILE,
    find_executable,
    load_settings,
)
from src.script_generator import list_gemini_flash_models
from src.tts import get_voicevox_speaker_name, is_voicevox_available

ENV_FILE = BASE_DIR / ".env"
REQ_FILE = BASE_DIR / "requirements.txt"


def _ask_yes_no(prompt: str, default: bool = False) -> bool:
    suffix = " [Y/n]: " if default else " [y/N]: "
    try:
        ans = input(prompt + suffix).strip().lower()
    except EOFError:
        return False
    if not ans:
        return default
    return ans in ("y", "yes", "はい")


def _update_env_key(key: str, new_value: str) -> None:
    if not ENV_FILE.exists():
        ENV_FILE.write_text(f"{key}={new_value}\n", encoding="utf-8")
        return

    lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    replaced = False
    new_lines: list[str] = []
    for line in lines:
        if pattern.match(line):
            new_lines.append(f"{key}={new_value}")
            replaced = True
        else:
            new_lines.append(line)
    if not replaced:
        new_lines.append(f"{key}={new_value}")
    ENV_FILE.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def _parse_requirement_names() -> set[str]:
    names: set[str] = set()
    if not REQ_FILE.exists():
        return names
    for raw in REQ_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        pkg = re.split(r"[>=<!~\[; ]", line, maxsplit=1)[0].strip().lower()
        if pkg:
            names.add(pkg.replace("_", "-"))
    return names


def check_gemini_models(settings, check_only: bool) -> None:
    print("\n[1/3] Gemini AI モデルの最新状況を確認中...")
    if not settings.gemini_api_key:
        print("  GEMINI_API_KEY が未設定のためスキップしました。")
        return

    try:
        from google import genai

        client = genai.Client(api_key=settings.gemini_api_key)
        candidates = list_gemini_flash_models(client)
    except Exception as exc:
        print(f"  [WARN] Gemini API への接続に失敗しました: {exc}")
        return

    if not candidates:
        print("  利用可能な Flash モデル一覧を取得できませんでした。")
        return

    latest = candidates[0]
    current = settings.gemini_model
    print(f"  現在の設定 : {current}")
    print(f"  最新の推奨 : {latest}")
    if len(candidates) > 1:
        print(f"  利用可能一覧: {', '.join(candidates[:5])}")

    if current.lower() == "auto":
        print("  -> 自動最新追従 (auto) が有効です。")
        return

    if current == latest:
        print("  -> すでに最新の推奨モデルを使用しています！")
        return

    if current not in candidates:
        print(f"  [注意] 現在のモデル '{current}' は一覧に見つかりませんでした（廃止または名称変更の可能性）。")
    else:
        print(f"  [更新あり] より新しいモデル '{latest}' が利用可能です。")

    if not check_only and _ask_yes_no(f"  .env の GEMINI_MODEL を '{latest}' に更新しますか？"):
        _update_env_key("GEMINI_MODEL", latest)
        print(f"  -> .env を GEMINI_MODEL={latest} に更新しました！")


def check_python_packages(check_only: bool) -> None:
    print("\n[2/3] Python ライブラリの更新を確認中...")
    pip_exe = Path(sys.executable).parent / "pip.exe"
    if not pip_exe.exists():
        pip_cmd = [sys.executable, "-m", "pip"]
    else:
        pip_cmd = [str(pip_exe)]

    try:
        proc = subprocess.run(
            [*pip_cmd, "list", "--outdated", "--format=json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if proc.returncode != 0:
            print(f"  [WARN] 更新確認に失敗しました: {proc.stderr.strip()[:200]}")
            return
        outdated = json.loads(proc.stdout or "[]")
    except Exception as exc:
        print(f"  [WARN] ライブラリ確認でエラーが発生しました: {exc}")
        return

    req_names = _parse_requirement_names()
    relevant = [
        item
        for item in outdated
        if item.get("name", "").lower().replace("_", "-") in req_names
    ]

    if not relevant:
        print("  -> 主要ライブラリはすべて最新です！")
        return

    print("  以下のライブラリに新しいバージョンがあります:")
    for item in relevant:
        print(f"    - {item['name']}: {item['version']} -> {item['latest_version']}")

    if check_only:
        return

    if _ask_yes_no("  バックアップを取ったうえで最新バージョンへアップデートしますか？"):
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = OUTPUT_DIR / f"pip_freeze_backup_{stamp}.txt"
        freeze = subprocess.run([*pip_cmd, "freeze"], capture_output=True, text=True)
        if freeze.returncode == 0:
            backup_file.write_text(freeze.stdout, encoding="utf-8")
            print(f"  バックアップ保存: {backup_file}")

        print("  アップデートを実行中...")
        up = subprocess.run([*pip_cmd, "install", "--upgrade", "-r", str(REQ_FILE)])
        if up.returncode == 0:
            print("  -> ライブラリのアップデートが完了しました！")
            # Quick sanity import check
            verify = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import google.genai, edge_tts, PIL, googleapiclient; print('  動作確認: OK')",
                ]
            )
            if verify.returncode != 0:
                print(
                    f"  [警告] 動作確認でエラーが出ました。必要なら {backup_file} から復元できます。"
                )
        else:
            print("  [ERROR] アップデート中にエラーが発生しました。")


def check_environment(settings) -> None:
    print("\n[3/3] 周辺ツール・連携状態のチェック")
    try:
        ff = find_executable("ffmpeg")
        ver = subprocess.run(
            [ff, "-version"], capture_output=True, text=True, timeout=10
        ).stdout.splitlines()[0]
        print(f"  FFmpeg    : OK ({ver[:60]})")
    except Exception as exc:
        print(f"  FFmpeg    : NG ({exc})")

    if is_voicevox_available(settings.voicevox_url):
        name = get_voicevox_speaker_name(settings.voicevox_url, settings.voicevox_speaker_id)
        print(f"  VOICEVOX  : 起動中 (話者ID={settings.voicevox_speaker_id}: {name})")
    else:
        print(f"  VOICEVOX  : 停止中（現在は Edge TTS: {settings.edge_tts_voice} で動作）")

    print(f"  YouTube   : client_secret={'OK' if CLIENT_SECRET_FILE.exists() else '未配置'} / token={'認証済み' if TOKEN_FILE.exists() else '未認証'}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

    parser = argparse.ArgumentParser(description="YouTube ショート自動生成システム 確認付きアップデータ")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="更新の確認のみ行い、変更は適用しない",
    )
    args = parser.parse_args()

    print("=" * 56)
    print(" YouTube ショート自動生成システム アップデートチェック")
    print("=" * 56)

    settings = load_settings()
    check_gemini_models(settings, check_only=args.check_only)
    check_python_packages(check_only=args.check_only)
    check_environment(settings)

    print("\nチェック完了！")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

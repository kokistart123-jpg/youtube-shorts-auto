"""YouTube Data API v3 uploader with OAuth 2.0 token persistence."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from src.config import CLIENT_SECRET_FILE, OUTPUT_DIR, TOKEN_FILE, UPLOAD_LOG_FILE, Settings
from src.script_generator import ShortScript

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def _get_authenticated_service(
    token_file: Path = TOKEN_FILE,
    channel_label: str | None = None,
):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    if not CLIENT_SECRET_FILE.exists():
        raise FileNotFoundError(
            f"YouTube API の認証ファイルが見つかりません: {CLIENT_SECRET_FILE}\n"
            "README.md の手順に従って Google Cloud から client_secret.json を配置してください。"
        )

    creds = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

    if not creds or not creds.valid:
        refreshed = False
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                refreshed = True
            except Exception as exc:
                print(
                    f"[INFO] 認証トークンの期限が切れていたため再ログインします ({exc})"
                )
                creds = None
                try:
                    token_file.unlink(missing_ok=True)
                except Exception:
                    pass
        if not refreshed:
            label = channel_label or "既定チャンネル"
            print("\n" + "=" * 56)
            print(f"  ★ YouTube 認証：{label} のチャンネルを選んで許可してください！")
            print("=" * 56 + "\n")
            flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET_FILE), SCOPES)
            creds = flow.run_local_server(port=0)
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(creds.to_json(), encoding="utf-8")

    return build("youtube", "v3", credentials=creds)


def _append_upload_log(entry: dict[str, Any], upload_log_file: Path = UPLOAD_LOG_FILE) -> None:
    upload_log_file.parent.mkdir(parents=True, exist_ok=True)
    logs: list[dict[str, Any]] = []
    if upload_log_file.exists():
        try:
            logs = json.loads(upload_log_file.read_text(encoding="utf-8"))
        except Exception:
            logs = []
    logs.append(entry)
    upload_log_file.write_text(
        json.dumps(logs[-200:], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def upload_video(
    video_path: Path,
    script: ShortScript,
    settings: Settings,
    privacy_override: str | None = None,
    token_file: Path = TOKEN_FILE,
    upload_log_file: Path = UPLOAD_LOG_FILE,
    category_id_override: str | None = None,
    channel_label: str | None = None,
    is_short: bool = True,
) -> dict[str, str]:
    """Upload MP4 to YouTube and return video ID and URLs."""
    from googleapiclient.http import MediaFileUpload

    youtube = _get_authenticated_service(token_file=token_file, channel_label=channel_label)

    description = script.description
    if is_short and "#Shorts" not in description and "#shorts" not in description:
        description = f"{description}\n\n#Shorts"

    privacy_status = (privacy_override or settings.youtube_privacy_status or "private").lower()

    status_body: dict[str, Any] = {
        "privacyStatus": privacy_status,
        "selfDeclaredMadeForKids": False,
    }
    if settings.youtube_synthetic_media:
        status_body["containsSyntheticMedia"] = True

    body = {
        "snippet": {
            "title": script.youtube_title[:100],
            "description": description[:5000],
            "tags": script.tags[:20],
            "categoryId": category_id_override or settings.youtube_category_id,
            "defaultLanguage": "ja",
        },
        "status": status_body,
    }

    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        resumable=True,
        chunksize=4 * 1024 * 1024,
    )

    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    print(f"YouTube へアップロード中 ({privacy_status})...")
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"  進捗: {int(status.progress() * 100)}%")

    video_id = response["id"]
    result = {
        "video_id": video_id,
        "watch_url": f"https://www.youtube.com/shorts/{video_id}",
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
        "privacy_status": privacy_status,
        "title": script.youtube_title,
        "channel": channel_label or "default",
        "uploaded_at": datetime.now().isoformat(timespec="seconds"),
        "local_file": str(video_path),
    }
    _append_upload_log(result, upload_log_file=upload_log_file)
    return result

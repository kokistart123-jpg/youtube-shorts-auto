"""Background media acquisition: Pexels vertical video -> local assets -> generated backdrop."""

from __future__ import annotations

import hashlib
import random
import shutil
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFilter

from src.config import BACKGROUNDS_DIR, VIDEO_HEIGHT, VIDEO_WIDTH, Settings

VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
WIKI_HEADERS = {
    "User-Agent": "YouTubeShortsAutoGenerator/1.0 (https://github.com/local-creator; educational-shorts)"
}
SAFE_LICENSE_TOKENS = ("cc0", "public domain", "pd", "cc by", "cc-by", "gfdl")
BLOCKED_LICENSE_TOKENS = ("non-free", "fair use", "copyrighted", "nc", "nd", "all rights reserved")
BAD_FILENAME_TOKENS = (
    "flag_of_",
    "symbol_of_",
    "emblem_of_",
    "coat_of_arms",
    "portrait",
    "signature",
    "autograph",
    "stamp",
    "postage",
    "grave",
    "tomb",
    "bust_of",
    "statue_of",
    "locator",
    "blank_map",
    "logo",
    "icon",
    "diagram",
    "chart",
    "graph",
    "book_cover",
    "title_page",
)
PERSON_CATEGORY_TOKENS = (
    "people",
    "portraits",
    "men",
    "women",
    "zoologists",
    "biologists",
    "scientists",
    "politicians",
    "professors",
    "academics",
    "writers",
    "actors",
    "births",
    "deaths",
    "human faces",
    "persons",
)
HUMAN_SUBJECT_HINTS = ("龍馬", "信長", "秀吉", "家康", "人物", "博士", "選手", "大統領", "首相", "王")


def _is_human_subject(subject: str) -> bool:
    return any(h in (subject or "") for h in HUMAN_SUBJECT_HINTS)


def _is_commercial_safe_license(license_name: str) -> bool:
    low = (license_name or "").strip().lower()
    if not low:
        return False
    if any(b in low for b in BLOCKED_LICENSE_TOKENS):
        return False
    return any(ok in low for ok in SAFE_LICENSE_TOKENS)


def _strip_html(raw: str) -> str:
    import re
    return re.sub(r"<[^>]+>", "", raw or "").strip()


def _check_wikimedia_file_info(
    file_title: str, lang: str = "commons", reject_people: bool = True
) -> tuple[str, str] | None:
    """Verify file is a bitmap photo with commercial-safe license and relevant categories."""
    api_url = (
        "https://commons.wikimedia.org/w/api.php"
        if lang == "commons"
        else f"https://{lang}.wikipedia.org/w/api.php"
    )
    if not file_title.startswith("File:") and not file_title.startswith("ファイル:"):
        file_title = f"File:{file_title}"

    low_title = file_title.lower()
    if low_title.endswith(".svg") or any(b in low_title for b in BAD_FILENAME_TOKENS):
        return None

    try:
        resp = requests.get(
            api_url,
            headers=WIKI_HEADERS,
            params={
                "action": "query",
                "format": "json",
                "titles": file_title,
                "prop": "imageinfo",
                "iiprop": "url|mime|size|extmetadata",
                "iiurlwidth": 1080,
            },
            timeout=12,
        )
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
    except Exception:
        return None

    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = (info.get("mime") or "").lower()
        if mime not in ("image/jpeg", "image/png", "image/webp"):
            continue
        width = int(info.get("width") or 0)
        height = int(info.get("height") or 0)
        if width < 320 or height < 200:
            continue

        ext = info.get("extmetadata") or {}
        lic = _strip_html((ext.get("LicenseShortName") or {}).get("value", ""))
        if not _is_commercial_safe_license(lic):
            continue

        # Block irrelevant human portraits / discoverer biographies when subject is an animal/place/object
        if reject_people:
            cats = _strip_html((ext.get("Categories") or {}).get("value", "")).lower()
            desc = _strip_html((ext.get("ImageDescription") or {}).get("value", "")).lower()
            if any(tok in cats for tok in PERSON_CATEGORY_TOKENS) or "portrait of" in desc:
                continue

        img_url = info.get("thumburl") or info.get("url")
        if not img_url:
            continue

        artist = _strip_html((ext.get("Artist") or {}).get("value", ""))
        if len(artist) > 40:
            artist = artist[:40].rstrip() + "..."
        credit = f"Wikimedia Commons ({lic})" if not artist else f"{artist} / Wikimedia Commons ({lic})"
        return img_url, credit
    return None


def _search_wikipedia_page_photo(
    query: str, lang: str, used_urls: set[str] | None = None, reject_people: bool = True
) -> tuple[str, str] | None:
    """Find photos strictly from the EXACT matching Wikipedia article (main image + embedded gallery images)."""
    if not query:
        return None
    skip = used_urls or set()
    api_url = f"https://{lang}.wikipedia.org/w/api.php"

    # 1. Exact article match only (with redirects) - NEVER wander into unrelated search hits like discoverer biographies!
    try:
        resp = requests.get(
            api_url,
            headers=WIKI_HEADERS,
            params={
                "action": "query",
                "format": "json",
                "titles": query,
                "redirects": 1,
                "prop": "pageimages|images",
                "piprop": "name|thumbnail",
                "pithumbsize": 1080,
                "imlimit": 15,
            },
            timeout=12,
        )
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
    except Exception:
        return None

    for page in pages.values():
        if "missing" in page:
            continue

        # Priority A: the article's main pageimage
        candidate_files: list[str] = []
        if page.get("pageimage"):
            candidate_files.append(page["pageimage"])

        # Priority B: other bitmap photographs embedded directly inside this EXACT article (great for 2nd/3rd angles!)
        for im_entry in page.get("images") or []:
            im_title = im_entry.get("title", "")
            if im_title and im_title not in candidate_files:
                candidate_files.append(im_title)

        for fname in candidate_files:
            checked = _check_wikimedia_file_info(fname, lang="commons", reject_people=reject_people)
            if not checked:
                checked = _check_wikimedia_file_info(fname, lang=lang, reject_people=reject_people)
            if checked and checked[0] not in skip:
                return checked
    return None


def _search_commons_photo(
    query: str, used_urls: set[str] | None = None, reject_people: bool = True
) -> tuple[str, str] | None:
    """Search Wikimedia Commons bitmap photographs directly, skipping portraits & already-used URLs."""
    if not query:
        return None
    skip = used_urls or set()
    try:
        resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            headers=WIKI_HEADERS,
            params={
                "action": "query",
                "format": "json",
                "list": "search",
                "srnamespace": 6,
                "srsearch": f'"{query}" filetype:bitmap',
                "srlimit": 12,
            },
            timeout=12,
        )
        resp.raise_for_status()
        hits = resp.json().get("query", {}).get("search", [])
    except Exception:
        return None

    for hit in hits:
        title = hit.get("title", "")
        checked = _check_wikimedia_file_info(title, lang="commons", reject_people=reject_people)
        if checked and checked[0] not in skip:
            return checked
    return None


def _search_pixabay_subject_photo(
    query: str, api_key: str, used_urls: set[str] | None = None
) -> tuple[str, str] | None:
    """Fallback: search Pixabay landscape/square photo for a specific subject."""
    if not query or not api_key:
        return None
    skip = used_urls or set()
    try:
        resp = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": api_key,
                "q": query,
                "image_type": "photo",
                "per_page": 10,
                "safesearch": "true",
            },
            timeout=12,
        )
        resp.raise_for_status()
        hits = resp.json().get("hits", [])
    except Exception:
        return None

    for hit in hits:
        url = hit.get("largeImageURL") or hit.get("webformatURL")
        if url and url not in skip:
            return url, ""
    return None


def fetch_subject_image(
    subject_ja: str,
    subject_en: str,
    scene_index: int,
    work_dir: Path,
    settings: Settings,
    used_image_urls: set[str] | None = None,
) -> tuple[Path, str] | None:
    """Fetch an accurate commercial-safe photo (strictly matching subject, blocking unrelated portraits)."""
    if not subject_ja and not subject_en:
        return None

    skip = used_image_urls if used_image_urls is not None else set()
    reject_people = not _is_human_subject(subject_ja)
    found: tuple[str, str] | None = None

    # 1. Exact Japanese Wikipedia article (main image + embedded article images for alternate angles!)
    if subject_ja:
        found = _search_wikipedia_page_photo(subject_ja, lang="ja", used_urls=skip, reject_people=reject_people)
    # 2. Exact English Wikipedia article (huge coverage of deep-sea/wildlife species & gallery photos!)
    if not found and subject_en:
        found = _search_wikipedia_page_photo(subject_en, lang="en", used_urls=skip, reject_people=reject_people)
    # 3. Wikimedia Commons exact phrase bitmap photo search
    if not found and subject_en:
        found = _search_commons_photo(subject_en, used_urls=skip, reject_people=reject_people)
    if not found and subject_ja:
        found = _search_commons_photo(subject_ja, used_urls=skip, reject_people=reject_people)
    # 4. Pixabay photo fallback
    if not found and settings.pixabay_api_key and subject_en:
        found = _search_pixabay_subject_photo(subject_en, settings.pixabay_api_key, used_urls=skip)
    # 5. Final graceful reuse of exact article photo if rare species only has 1 verified photo
    if not found and skip:
        if subject_ja:
            found = _search_wikipedia_page_photo(subject_ja, lang="ja", used_urls=set(), reject_people=reject_people)
        if not found and subject_en:
            found = _search_wikipedia_page_photo(subject_en, lang="en", used_urls=set(), reject_people=reject_people)

    if not found:
        return None

    img_url, credit = found
    dest = work_dir / f"subject_{scene_index:02d}.jpg"
    try:
        with requests.get(img_url, headers=WIKI_HEADERS, stream=True, timeout=25) as resp:
            resp.raise_for_status()
            raw_path = work_dir / f"subject_{scene_index:02d}.raw"
            with raw_path.open("wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 64):
                    if chunk:
                        f.write(chunk)
        # Validate and normalize image via Pillow
        with Image.open(raw_path) as im:
            im.convert("RGB").save(dest, format="JPEG", quality=92)
        raw_path.unlink(missing_ok=True)
        skip.add(img_url)
        return dest, credit
    except Exception as exc:
        print(f"    [WARN] 実物画像の取得をスキップ ({subject_ja or subject_en}): {exc}")
        return None

# Stylish dark color palettes for fallback generated backgrounds
PALETTES = [
    ((14, 22, 48), (38, 18, 72), (82, 168, 255), (186, 85, 255)),
    ((12, 34, 46), (18, 62, 74), (56, 224, 198), (74, 144, 255)),
    ((34, 16, 44), (72, 22, 54), (255, 107, 139), (255, 195, 85)),
    ((16, 24, 38), (28, 48, 78), (94, 198, 255), (120, 115, 245)),
    ((22, 28, 22), (24, 58, 48), (92, 230, 152), (66, 179, 255)),
    ((36, 22, 18), (68, 34, 26), (255, 164, 72), (255, 92, 118)),
]


def _search_pixabay_media(query: str, api_key: str, used_ids: set[int]) -> tuple[str, bool] | None:
    """Search Pixabay for a free stock video (falls back to vertical photo). Returns (url, is_video)."""
    queries_to_try = [query]
    words = [w for w in query.split() if w]
    if len(words) > 2:
        queries_to_try.append(" ".join(words[-2:]))
        queries_to_try.append(" ".join(words[:2]))
    elif len(words) == 2:
        # Prefer the last word (usually the noun, e.g. 'octopus' instead of 'blue')
        queries_to_try.append(words[-1])

    # 1. Try Pixabay Videos API
    for q in queries_to_try:
        try:
            resp = requests.get(
                "https://pixabay.com/api/videos/",
                params={
                    "key": api_key,
                    "q": q,
                    "per_page": 10,
                    "safesearch": "true",
                },
                timeout=15,
            )
            resp.raise_for_status()
            hits = resp.json().get("hits", [])
        except Exception as exc:
            print(f"[WARN] Pixabay動画検索に失敗 ({q}): {exc}")
            return None

        if not hits:
            continue

        candidates = [h for h in hits if h.get("id") not in used_ids] or hits
        random.shuffle(candidates)
        for hit in candidates:
            videos = hit.get("videos", {})
            for tier in ("medium", "large", "small"):
                url = (videos.get(tier) or {}).get("url")
                if url:
                    used_ids.add(hit.get("id"))
                    return url, True

    # 2. Fallback to Pixabay Images API (vertical)
    for q in queries_to_try:
        try:
            resp = requests.get(
                "https://pixabay.com/api/",
                params={
                    "key": api_key,
                    "q": q,
                    "image_type": "photo",
                    "orientation": "vertical",
                    "per_page": 10,
                    "safesearch": "true",
                },
                timeout=15,
            )
            resp.raise_for_status()
            hits = resp.json().get("hits", [])
        except Exception as exc:
            print(f"[WARN] Pixabay画像検索に失敗 ({q}): {exc}")
            return None

        if not hits:
            continue

        candidates = [h for h in hits if h.get("id") not in used_ids] or hits
        random.shuffle(candidates)
        for hit in candidates:
            url = hit.get("largeImageURL") or hit.get("webformatURL")
            if url:
                used_ids.add(hit.get("id"))
                return url, False

    return None


def _search_pexels_video(query: str, api_key: str, used_ids: set[int]) -> str | None:
    headers = {"Authorization": api_key}
    params = {
        "query": query,
        "orientation": "portrait",
        "size": "medium",
        "per_page": 10,
    }
    try:
        resp = requests.get(
            "https://api.pexels.com/videos/search",
            headers=headers,
            params=params,
            timeout=15,
        )
        resp.raise_for_status()
        videos = resp.json().get("videos", [])
    except Exception as exc:
        print(f"[WARN] Pexels検索に失敗 ({query}): {exc}")
        return None

    # Prefer unused videos
    candidates = [v for v in videos if v.get("id") not in used_ids] or videos
    random.shuffle(candidates)

    for video in candidates:
        video_files = video.get("video_files", [])
        # Prefer HD portrait mp4 around 720-1080px wide
        mp4s = [
            vf
            for vf in video_files
            if vf.get("file_type") == "video/mp4" and vf.get("link")
        ]
        if not mp4s:
            continue
        mp4s.sort(key=lambda x: abs((x.get("width") or 0) - 1080))
        used_ids.add(video.get("id"))
        return mp4s[0]["link"]
    return None


def _download_file(url: str, dest: Path) -> Path:
    with requests.get(url, stream=True, timeout=45) as resp:
        resp.raise_for_status()
        with dest.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 64):
                if chunk:
                    f.write(chunk)
    return dest


def generate_stylish_backdrop(out_path: Path, scene_index: int, seed_text: str) -> Path:
    """Create a rich, high-contrast vertical gradient + glowing bokeh backdrop."""
    # Slightly larger than 1080x1920 so FFmpeg can apply smooth camera drift
    w = int(VIDEO_WIDTH * 1.12)
    h = int(VIDEO_HEIGHT * 1.12)

    palette = PALETTES[scene_index % len(PALETTES)]
    top_col, bot_col, glow1, glow2 = palette

    # Build vertical gradient quickly at 1px width then resize
    grad = Image.new("RGB", (1, h))
    grad_px = grad.load()
    for y in range(h):
        ratio = y / max(1, h - 1)
        r = int(top_col[0] * (1 - ratio) + bot_col[0] * ratio)
        g = int(top_col[1] * (1 - ratio) + bot_col[1] * ratio)
        b = int(top_col[2] * (1 - ratio) + bot_col[2] * ratio)
        grad_px[0, y] = (r, g, b)
    base = grad.resize((w, h), Image.Resampling.BILINEAR).convert("RGBA")

    # Add soft glowing orbs & subtle starlight dots
    seed = int(hashlib.md5(f"{scene_index}:{seed_text}".encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(seed)

    orb_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(orb_layer)
    for i in range(5):
        cx = rng.randint(int(w * 0.1), int(w * 0.9))
        cy = rng.randint(int(h * 0.12), int(h * 0.88))
        rad = rng.randint(220, 460)
        col = glow1 if i % 2 == 0 else glow2
        draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(*col, 55))

    orb_layer = orb_layer.filter(ImageFilter.GaussianBlur(radius=110))
    base = Image.alpha_composite(base, orb_layer)

    # Subtle bokeh / star particles
    sparkle_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(sparkle_layer)
    for _ in range(45):
        sx = rng.randint(20, w - 20)
        sy = rng.randint(20, h - 20)
        sr = rng.randint(2, 9)
        alpha = rng.randint(40, 140)
        sdraw.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(255, 255, 255, alpha))
    sparkle_layer = sparkle_layer.filter(ImageFilter.GaussianBlur(radius=1.5))
    base = Image.alpha_composite(base, sparkle_layer)

    base.convert("RGB").save(out_path, format="PNG")
    return out_path


def fetch_background_media(
    query: str,
    scene_index: int,
    work_dir: Path,
    settings: Settings,
    used_pexels_ids: set[int],
    local_pool: list[Path],
) -> tuple[Path, bool]:
    """Return (media_path_in_work_dir, is_video)."""
    # 1. Try Pixabay API if configured
    if settings.pixabay_api_key:
        found = _search_pixabay_media(query, settings.pixabay_api_key, used_pexels_ids)
        if found:
            media_url, is_vid = found
            ext = ".mp4" if is_vid else ".jpg"
            dest = work_dir / f"bg_{scene_index:02d}{ext}"
            try:
                _download_file(media_url, dest)
                return dest, is_vid
            except Exception as exc:
                print(f"[WARN] Pixabay素材のダウンロードに失敗: {exc}")

    # 2. Try Pexels API if configured
    if settings.pexels_api_key:
        video_url = _search_pexels_video(query, settings.pexels_api_key, used_pexels_ids)
        if video_url:
            dest = work_dir / f"bg_{scene_index:02d}.mp4"
            try:
                _download_file(video_url, dest)
                return dest, True
            except Exception as exc:
                print(f"[WARN] Pexels動画のダウンロードに失敗: {exc}")

    # 3. Try user-provided local assets in assets/backgrounds/
    if local_pool:
        chosen = local_pool[scene_index % len(local_pool)]
        ext = chosen.suffix.lower()
        dest = work_dir / f"bg_{scene_index:02d}{ext}"
        shutil.copy2(chosen, dest)
        return dest, (ext in VIDEO_EXTS)

    # 4. Fallback: generate sleek animated-ready backdrop image
    dest = work_dir / f"bg_{scene_index:02d}.png"
    generate_stylish_backdrop(dest, scene_index, query)
    return dest, False


def list_local_backgrounds() -> list[Path]:
    if not BACKGROUNDS_DIR.exists():
        return []
    files = [
        p
        for p in sorted(BACKGROUNDS_DIR.iterdir())
        if p.is_file() and p.suffix.lower() in (VIDEO_EXTS | IMAGE_EXTS)
    ]
    random.shuffle(files)
    return files

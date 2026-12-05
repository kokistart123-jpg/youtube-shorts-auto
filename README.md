# AI マルチチャンネル縦動画 自動生成＆投稿パイプライン

YouTube Shorts・TikTok 向けの縦型解説動画（`1080×1920` / 30fps）および 16:9 横長総集編（`1920×1080`）を、**企画・台本生成 → 音声合成 → 商用安全素材の収集 → 動画レンダリング → YouTube Data API v3 への非公開アップロード**まで一気通貫で自動化するローカル運用システムです。

単なる「AI による量産スクリプト」ではなく、**3 チャンネル・累計 78 本以上の実運用**を通じて発見した視聴者体験（UX）やシステム信頼性の課題を、**PDCA / HCD（人間中心設計）プロセスで継続改善**しながら設計・開発しました。

---

## 展開中の 3 チャンネル構成（マルチテナント設計）

チャンネルごとの世界観・ターゲット層・配色・音声キャラクター・企画ローテーションを JSON プロファイル（`channels/*.json`）として疎結合に分離し、同一パイプラインで複数ブランドを並行運用しています。

| <img src="assets/icons/icon_prefecture.png" width="96" alt="都道府県チャンネル" /> | <img src="assets/icons/icon_creatures.png" width="96" alt="生き物図鑑チャンネル" /> | <img src="assets/icons/icon_aitech.png" width="96" alt="AI・最新テック図鑑チャンネル" /> |
| :---: | :---: | :---: |
| **都道府県 × もしも × ランキング** | **生き物・深海・自然の最強＆もしも図鑑** | **1分でわかる AI・最新テック図鑑** |
| ID: `prefecture` | ID: `creatures` | ID: `aitech` |
| 47 都道府県ローテーション / ずんだもん / ゴールド×ネイビー | 44 種の生物ローテーション / 青山龍星 / エメラルド×ネイビー | 5 柱強制ローテーション（A→E） / 春日部つむぎ / パープル×シアン |

---

## 背景と課題意識（サービスデザイン視点）

ショート動画市場において AI 活用ツールは増えている一方、実運用では以下の課題が顕在化しています。

1. **視聴者体験（UX）の劣化**: ありきたりなトピックの重複、誤った関連画像の挿入、BGM に埋もれるナレーション、スマホ画面で途中で途切れる字幕。
2. **著作権・プラットフォーム規約リスク**: 商用利用不可な画像の混入、合成音声のクレジット表記漏れ、AI 生成コンテンツの開示漏れ。
3. **運用者の負担（DX）**: 毎日のテーマ考案・編集・複数 SNS（YouTube / TikTok）への転載・ストレージ整理にかかる反復コスト。

本システムでは、**「視聴者が最後までストレスなく楽しめる品質」「法令・規約を自動で守る安全設計」「運用者がワンクリックで継続できる体験」**の 3 軸を同時に満たすことを目標に設計しました。

---

## システムアーキテクチャ

```mermaid
flowchart LR
    A["企画・台本生成\n(Gemini API + 5柱ローテーション\n+ 重複排除履歴)"] --> B["音声合成\n(VOICEVOX Local API\n/ Edge TTS フォールバック)"]
    A --> C["素材・カード生成\n(Wikimedia 商用安全フィルタ\n/ ダークモード解説カード\n/ Pixabay 背景)"]
    B --> D["音声ミキシング\n(-14 LUFS 正規化\n+ BGM サイドチェインダッキング\n+ 独自生成 SE)"]
    C --> E["動画レンダリング\n(Pillow + FFmpeg\n1080x1920 / 2段階字幕\n/ Zoompan 演出)"]
    D --> E
    E --> F["YouTube Data API v3\n(OAuth 2.0 チャンネル別認証\n非公開アップ + クレジット自動付与)"]
    E --> G["TikTok 転載支援\n(62.5秒以上保証\n+ 概要欄テキスト自動出力)"]
    E --> H["16:9 総集編自動生成\n(1920x1080 サイドパネル\n+ チャプター目次生成)"]
```

---

## 実運用に基づく改善プロセス（HCD / PDCA ログ）

78 本以上の実動画生成・投稿・視聴レビューを通じて発見した課題と、設計・実装レベルの解決策です。

| 観点 | 発見した課題（実運用での気付き） | 設計・エンジニアリングによる解決策 |
| :--- | :--- | :--- |
| **視覚 UX（字幕・視認性）** | 長文テロップの末尾が途中で切れたり、上部タイトルが 1 文字だけ不自然に折り返されて視認性が低下した。 | 強制トリミングを廃止し、Pillow 側でフォントサイズ自動縮小＋文節バランス折り返しを実装。さらに音声尺の 48% 地点で 2 段階切替する同期字幕と、`「…」`・数値・順位のインライン色強調を導入。 |
| **視覚 UX（画像の文脈一致）** | 生物解説（例：`ミツクリザメ`）で Wikipedia 曖昧検索を使った結果、発見者の人物肖像画が表示される破綻が発生。 | 対象記事の完全一致 API 取得へ変更し、人物カテゴリ・肖像画ファイル名を自動除外するフィルタを実装。さらに記事内ギャラリーから複数アングル画像を取得し、同一画像の連続を防止。 |
| **聴覚 UX（音量バランス）** | 低音ボイスのナレーション（青山龍星など）が BGM の低域と干渉し、スマホスピーカーで聞き取りづらかった。 | FFmpeg で音声を `-14 LUFS`、BGM を `highpass=120Hz`＋`-35 LUFS` に統一した上で、`sidechaincompress` による自動ダッキングを実装。さらにチャンネル別に BGM 音量を微調整可能にした。 |
| **コンテンツ設計（飽き防止）** | AI に自由生成させると人気トピック（ChatGPT 基本技など）に偏り、チャンネル全体がマンネリ化した。 | `aitech` チャンネルに 5 つの企画柱（世界テック / スマホ神アプリ / AI プロンプト / もしも系 / IT 雑学・セキュリティ）を定義し、`A→B→C→D→E` の強制ローテーション＋過去履歴との重複排除を実装。 |
| **プラットフォーム戦略** | TikTok の収益化要件（1 分以上）と YouTube Shorts の両立には、尺が微妙に 60 秒未満になるケースが障壁になった。 | 10〜12 シーン（500〜650 文字）の台本設計に加え、実測尺が 62.5 秒未満の場合はエンディング余韻を自動補完し、1 回の生成で YouTube Shorts・TikTok の両要件を満たす設計にした。 |
| **システム信頼性（耐障害性）** | 夜間の Gemini API 混雑時に `503` / `504` / タイムアウトが発生したり、JSON 配列ラップ形式でパース失敗が起きた。 | タイムアウト・リトライ制御と、`gemini-3.8-flash` → `3.7` → `3.6` → `3.5` → `flash-lite` への自動モデルリレーを実装。JSON アンラップ＋自動再生成で無停止稼働を実現。 |
| **安全性・規約順守** | AI 生成動画の透明性確保、VOICEVOX 利用規約、Wikimedia ライセンス表記を手動管理するとヒューマンエラーが起きる。 | 非商用（NC/ND）画像を自動除外し、採用した話者名と画像出典を YouTube 概要欄・TikTok テキストへ自動追記。さらに YouTube API の `containsSyntheticMedia=true` を標準付与し、必ず `private`（非公開）で人間確認を挟む Human-in-the-Loop 設計を採用。 |

---

## 技術スタック

| カテゴリ | 採用技術・サービス |
| :--- | :--- |
| **言語・ランタイム** | Python 3.12（仮想環境 `.venv`） |
| **生成 AI（台本・構成）** | Google GenAI SDK（`google-genai` / Gemini Flash 系列・自動フォールバック対応） |
| **音声合成（TTS）** | VOICEVOX Local Engine API（`127.0.0.1:50021`） / Microsoft Edge TTS（`edge-tts`） |
| **画像処理・動画合成** | Pillow（`PIL`）、FFmpeg 9.1 / ffprobe（`loudnorm`, `sidechaincompress`, `zoompan`, `alphamerge`） |
| **外部データ・素材 API** | Wikimedia Commons / Wikipedia API（ライセンス自動検証）、Pixabay API、Pexels API |
| **投稿・認証** | YouTube Data API v3（`google-api-python-client`, OAuth 2.0 チャンネル別トークン管理） |
| **運用自動化** | Windows バッチランチャー、Windows タスクスケジューラ（月次アップデート点検） |

---

## ディレクトリ構成

```text
.
├── channels/                 # チャンネル別プロファイル設定（ジャンル・配色・話者・企画柱）
│   ├── prefecture.json
│   ├── creatures.json
│   └── aitech.json
├── src/
│   ├── main.py               # 統合 CLI エントリーポイント（生成・クレジット付与・投稿制御）
│   ├── channels.py           # マルチチャンネル設定ローダー・履歴管理
│   ├── script_generator.py   # Gemini API 台本生成・5柱ローテーション・自動モデルリレー
│   ├── tts.py                # VOICEVOX / Edge TTS 音声合成・話者クレジット自動取得
│   ├── media_fetcher.py      # Wikimedia 商用安全フィルタ・人物除外・Pixabay 背景取得
│   ├── sfx.py                # 著作権フリー効果音（WAV）のプログラム自動生成
│   ├── video_builder.py      # Pillow オーバーレイ描画・FFmpeg 合成・ダッキング処理
│   ├── youtube_uploader.py   # YouTube Data API v3 OAuth 2.0 アップローダー
│   ├── compile_long.py       # 縦動画 → 16:9 横長総集編（チャプター付き）自動結合ツール
│   ├── manager.py            # 容量確認・投稿済み MP4 安全クリーンアップ・TikTok 未投稿管理
│   ├── updater.py            # 最新 Gemini モデル・依存パッケージの対話式アップデート点検
│   └── config.py             # 環境変数・FFmpeg / 日本語フォント自動検出
├── assets/
│   ├── icons/                # チャンネル公式アイコン
│   ├── bgm/                  # チャンネル別 BGM 配置フォルダ（音声ファイル本体は .gitignore 除外）
│   ├── backgrounds/          # ローカル背景素材フォルダ（任意）
│   └── avatars/              # チャンネル別立ち絵ワイプフォルダ（任意）
├── run_*.bat                 # ワンクリック実行用ランチャー（単体・全チャンネル・デモ）
├── make_long_video.bat       # 16:9 総集編作成ランチャー
├── manage_videos.bat         # 動画管理・お掃除ランチャー
├── update_system.bat         # システム更新点検ランチャー
├── .env.example              # 環境変数テンプレート
└── requirements.txt          # Python 依存パッケージ
```

---

## セットアップ & クイックスタート

### 1. 環境構築（Windows）

```powershell
# Python 3.12 仮想環境の作成と依存インストール
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt

# FFmpeg のインストール（WinGet）
winget install --id Gyan.FFmpeg -e
```

### 2. API キー不要のデモ動画生成

```powershell
.\.venv\Scripts\python.exe -m src.main --demo
# または run_demo.bat をダブルクリック
```

### 3. 本番運用の設定

1. `.env.example` を `.env` にコピーし、`GEMINI_API_KEY`（必須）および `PIXABAY_API_KEY`（任意）を設定します。
2. VOICEVOX を使う場合は [VOICEVOX](https://voicevox.hiroshiba.jp/) を起動しておきます（未起動時は自動で Edge TTS へフォールバック）。
3. YouTube 自動アップロードを使う場合は、Google Cloud Console で YouTube Data API v3 のデスクトップ OAuth クライアントを作成し、`client_secret.json` をプロジェクト直下に配置します。

```powershell
# チャンネルを指定して生成＆非公開アップロード
.\.venv\Scripts\python.exe -m src.main --channel aitech

# テーマを指定してローカル生成のみ（アップロードなし）
.\.venv\Scripts\python.exe -m src.main --channel creatures --topic "ダイオウイカ" --no-upload

# 複数ショート動画から 16:9 横長総集編を作成
.\.venv\Scripts\python.exe -m src.compile_long --channel prefecture
```

---

## セキュリティ・プライバシー配慮

- API キー（`.env`）、Google OAuth クライアント・トークン（`client_secret.json`, `tokens/`）、生成済み動画（`output/`）、およびサードパーティ製 BGM（`*.mp3`, `*.wav`）はすべて `.gitignore` で除外し、リポジトリに一切含めない構成としています。
- YouTube への自動投稿はデフォルトで **`private`（非公開）** かつ **`containsSyntheticMedia=true`（AI 生成開示）** に設定し、公開前に必ず人間の目で品質と内容を確認できるワークフローとしています。

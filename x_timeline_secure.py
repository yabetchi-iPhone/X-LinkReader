#!/usr/bin/env python3
"""
x_timeline_secure.py
矢部っち作 x_thread_secure.py の拡張：Xユーザーの最新投稿一覧を取得する。
同じ設計（標準ライブラリのみ／ログイン・Cookieなし／入力検証／
タイムアウト・サイズ上限／エラー時に内部情報を漏らさない）を踏襲。

非公式のゲストGraphQL（UserOriginalsTimeline）を使用。
2026-12-26 実測で動作確認済み。queryId は X の更新で変わりうる。
個別アカウントの新着確認用であり、大量収集やポーリングには使わないこと。
"""
import argparse
import json
import re
import sys
from urllib.parse import quote

from x_thread_secure import get_guest_token, http_request, PUBLIC_WEB_BEARER

QUERY_ID = "JPHh5YxR8-2_Y5zRE0FHrQ"  # UserOriginalsTimeline（2026-12-26 実測）
SCREEN_NAME_RE = re.compile(r"[A-Za-z0-9_]{1,15}")

# UserOriginalsTimeline が要求する Relay フラグ（全て必須、False でよい）
RELAY_FLAGS = [
    "__relay_internal__pv__xclientsfeaturesappviewerisloggedinrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetcomponentssupplementaryframeenabledrelayprovider",
    "__relay_internal__pv__replydownvoteenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetcomponentspostctapostctafetchenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetcomponentsgrokanalyzepostrelayprovider",
    "__relay_internal__pv__xclientsfeaturestranslationgroktranslatedpostenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestranslationnoteautotranslationenabledrelayprovider",
    "__relay_internal__pv__brandpartnerlabelenabledrelayprovider",
    "__relay_internal__pv__brandpartnerreviewenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetcomponentsmediavideochaptersfetchenabledrelayprovider",
    "__relay_internal__pv__brandpartnertaggingenabledrelayprovider",
    "__relay_internal__pv__composerv2enabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetliveeventpostcontextliveeventpostcontextenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetsportspostcontextenabledrelayprovider",
    "__relay_internal__pv__timelineuserbioautotranslationrelayprovider",
]


def fetch_timeline(screen_name: str, guest_token: str, count: int = 20) -> dict:
    if not SCREEN_NAME_RE.fullmatch(screen_name):
        raise ValueError("無効なユーザー名です")
    variables = {
        "screenName": screen_name,
        "count": count,
        **{flag: False for flag in RELAY_FLAGS},
    }
    params = {
        "variables": json.dumps(variables, separators=(",", ":")),
        "features": json.dumps({}, separators=(",", ":")),
    }
    query_string = "&".join(f"{k}={quote(v)}" for k, v in params.items())
    url = f"https://x.com/i/api/graphql/{QUERY_ID}/UserOriginalsTimeline?{query_string}"
    headers = {
        "Authorization": f"Bearer {PUBLIC_WEB_BEARER}",
        "X-Guest-Token": guest_token,
        "Accept": "application/json",
    }
    data = http_request("GET", url, headers=headers)
    try:
        return json.loads(data.decode("utf-8"))
    except json.JSONDecodeError:
        raise RuntimeError("タイムラインデータの解析に失敗しました") from None


MEDIA_TYPES = {"photo", "video", "animated_gif"}


def extract_media(result: dict) -> list:
    """投稿JSONから添付メディア（画像・動画）のURLと代替テキストを拾う。

    旧形式（legacy.extended_entities.media）と新形式のどちらでも拾えるよう、
    投稿の中を再帰的に探して media_url_https 等を持つ辞書を集める。
    動画は最高ビットレートのmp4も添える。URLは https のものだけ通す。
    """
    media, seen = [], set()

    def best_mp4(node):
        variants = (node.get("video_info") or {}).get("variants") or []
        mp4s = [
            v for v in variants
            if isinstance(v, dict)
            and v.get("content_type") == "video/mp4"
            and str(v.get("url", "")).startswith("https://")
        ]
        if not mp4s:
            return None
        return max(mp4s, key=lambda v: v.get("bitrate") or 0)["url"]

    def walk(node):
        if isinstance(node, dict):
            url = (
                node.get("media_url_https")
                or node.get("preview_image_url")
                or node.get("image_url")
            )
            mtype = node.get("type")
            if (
                isinstance(url, str)
                and url.startswith("https://")
                and (mtype in MEDIA_TYPES or "media_url_https" in node)
                and url not in seen
            ):
                seen.add(url)
                entry = {"type": mtype or "photo", "url": url}
                alt = node.get("ext_alt_text") or node.get("alt_text")
                if alt:
                    entry["alt_text"] = alt
                mp4 = best_mp4(node)
                if mp4:
                    entry["video_url"] = mp4
                media.append(entry)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(result)
    return media


def extract_posts(data: dict) -> list:
    """タイムラインJSONから投稿ID・本文・日時・添付メディアを拾う（新しい順）。"""
    posts, seen = [], set()

    def walk(node):
        if isinstance(node, dict):
            tr = node.get("tweet_results")
            if isinstance(tr, dict) and tr.get("rest_id"):
                result = tr.get("result") or {}
                if result.get("__typename") in (
                    "TweetWithVisibilityResults",
                    "TweetPreviewDisplay",
                ):
                    result = result.get("tweet", result)
                details = result.get("details") or {}
                legacy = result.get("legacy") or {}
                note = (
                    (result.get("note_tweet") or {})
                    .get("note_tweet_results", {})
                    .get("result", {})
                )
                text = (
                    note.get("text")
                    or details.get("full_text")
                    or legacy.get("full_text")
                    or ""
                )
                if (text or extract_media(result)) and tr["rest_id"] not in seen:
                    seen.add(tr["rest_id"])
                    posts.append(
                        {
                            "id": tr["rest_id"],
                            "created_at_ms": details.get("created_at_ms"),
                            "text": text,
                            "media": extract_media(result),
                        }
                    )
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return sorted(posts, key=lambda p: int(p["id"]), reverse=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Xユーザーの最新投稿を取得します（非公式・個人利用向け）"
    )
    parser.add_argument("screen_name", help="例: Muse")
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args()

    try:
        token = get_guest_token()
        posts = extract_posts(
            fetch_timeline(args.screen_name.lstrip("@"), token, args.count)
        )
        print(json.dumps(posts, ensure_ascii=False, indent=2))
        return 0 if posts else 3
    except Exception as e:
        print(f"エラー: 取得に失敗しました ({type(e).__name__})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

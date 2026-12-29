#!/usr/bin/env python3
"""
x_thread_secure.py
X（Twitter）の公開投稿をブラウザ・ログイン・APIキーなしで取得するCLIツール。

非公式のゲストGraphQLを使用しています。
個別の投稿を読むためのものであり、大量収集やポーリングには使用しないでください。
Xの利用規約を遵守してください。予告なく動作しなくなる可能性があります。

セキュリティ対策:
- 入力は数字のみの投稿IDまたは正規のステータスURLに限定
- 全HTTPリクエストにタイムアウトを設定
- レスポンスサイズに上限を設定
- エラー時に内部情報を漏洩しない
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from urllib.parse import quote

# 設定
TIMEOUT = 20
MAX_RESPONSE_BYTES = 1_500_000  # 1.5MB
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# 公開されているX WebクライアントのBearerトークン（ユーザー認証情報ではない）
PUBLIC_WEB_BEARER = (
    "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs"
    "%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
)

# 現行のクエリID（変更される可能性あり）
QUERY_ID = "crh53lQpIWmyLnuFHbQZBA"  # TweetResultByRestId

# --thread 指定時に親投稿を遡る最大件数（無限ループ・過剰取得の防止）
MAX_PARENT_WALK = 10

STATUS_URL_RE = re.compile(
    r"https?://(?:www\.|mobile\.|m\.)?(?:x|twitter)\.com/[^/]+/status(?:es)?/(\d+)"
)

# Relayフラグ（現行のGraphQLで必須。省略すると422になる）
RELAY_FLAGS = [
    "__relay_internal__pv__xclientsfeaturesappviewerisloggedinrelayprovider",
    "__relay_internal__pv__replydownvoteenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetcomponentspostctapostctafetchenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetcomponentsgrokanalyzepostrelayprovider",
    "__relay_internal__pv__xclientsfeaturestranslationgroktranslatedpostenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestranslationnoteautotranslationenabledrelayprovider",
    "__relay_internal__pv__brandpartnerlabelenabledrelayprovider",
    "__relay_internal__pv__brandpartnerreviewenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetcomponentsmediavideochaptersfetchenabledrelayprovider",
    "__relay_internal__pv__composerv2enabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetliveeventpostcontextliveeventpostcontextenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetsportspostcontextenabledrelayprovider",
]


def validate_and_extract_id(target: str) -> str:
    """入力を検証し、投稿IDを抽出する。"""
    target = target.strip()
    if re.fullmatch(r"[0-9]{5,25}", target):
        return target
    m = STATUS_URL_RE.search(target)
    if m:
        return m.group(1)
    raise ValueError("無効な入力です。ステータスURLまたは投稿ID（数字）を指定してください。")


def http_request(method: str, url: str, headers: dict | None = None, data: bytes | None = None) -> bytes:
    """サイズ制限とタイムアウト付きのHTTPリクエスト。"""
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    req.add_header("User-Agent", USER_AGENT)
    if data is not None and "Content-Type" not in (headers or {}):
        req.add_header("Content-Type", "application/json")

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = b""
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                body += chunk
                if len(body) > MAX_RESPONSE_BYTES:
                    raise ValueError("レスポンスが大きすぎます")
            return body
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTPエラー: {e.code}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"ネットワークエラー: {e.reason}") from None


def get_guest_token() -> str:
    """ゲストトークンを取得する（POST必須）。"""
    url = "https://api.twitter.com/1.1/guest/activate.json"
    headers = {"Authorization": f"Bearer {PUBLIC_WEB_BEARER}"}
    data = http_request("POST", url, headers=headers, data=b"{}")
    try:
        result = json.loads(data.decode("utf-8"))
        token = result.get("guest_token")
        if not token or not isinstance(token, str):
            raise ValueError("ゲストトークンの取得に失敗しました")
        return token
    except (json.JSONDecodeError, KeyError):
        raise RuntimeError("ゲストトークンの解析に失敗しました") from None


def fetch_tweet(tweet_id: str, guest_token: str) -> dict:
    """TweetResultByRestIdで投稿を取得する。"""
    variables = {
        "restId": tweet_id,
        "withFocalTweet": False,
        **{flag: False for flag in RELAY_FLAGS},
    }
    features = {
        "rweb_tipjar_consumption_enabled": True,
        "responsive_web_graphql_exclude_directive_enabled": True,
        "verified_phone_label_enabled": False,
        "creator_subscriptions_tweet_preview_api_enabled": True,
        "responsive_web_graphql_timeline_navigation_enabled": True,
        "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
        "communities_web_enable_tweet_community_results_fetch": True,
        "c9s_tweet_anatomy_moderator_badge_enabled": True,
        "articles_preview_enabled": True,
        "responsive_web_edit_tweet_api_enabled": True,
        "graphql_is_translatable_rweb_tweet_is_translatable_enabled": True,
        "view_counts_everywhere_api_enabled": True,
        "longform_notetweets_consumption_enabled": True,
        "responsive_web_twitter_article_tweet_consumption_enabled": True,
        "tweet_awards_web_tipping_enabled": False,
        "creator_subscriptions_quote_tweet_preview_enabled": False,
        "freedom_of_speech_not_reach_fetch_enabled": True,
        "standardized_nudges_misinfo": True,
        "tweet_with_visibility_results_prefer_gql_limited_actions_policy_enabled": True,
        "rweb_video_timestamps_enabled": True,
        "longform_notetweets_rich_text_read_enabled": True,
        "longform_notetweets_inline_media_enabled": True,
        "responsive_web_enhance_cards_enabled": False,
    }

    params = {
        "variables": json.dumps(variables, separators=(",", ":")),
        "features": json.dumps(features, separators=(",", ":")),
    }
    query_string = "&".join(f"{k}={quote(v)}" for k, v in params.items())
    url = f"https://x.com/i/api/graphql/{QUERY_ID}/TweetResultByRestId?{query_string}"

    headers = {
        "Authorization": f"Bearer {PUBLIC_WEB_BEARER}",
        "X-Guest-Token": guest_token,
        "Accept": "application/json",
    }

    data = http_request("GET", url, headers=headers)
    try:
        return json.loads(data.decode("utf-8"))
    except json.JSONDecodeError:
        raise RuntimeError("投稿データの解析に失敗しました") from None


def unwrap_result(tweet_result: dict) -> dict:
    """TweetResultByRestId のレスポンスから投稿本体を取り出す。"""
    container = tweet_result.get("data", {}).get("tweet_result_by_rest_id", {})
    result = container.get("result", {}) or {}
    if result.get("__typename") == "TweetWithVisibilityResults":
        result = result.get("tweet", result)
    return result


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


def extract_text(tweet_result: dict) -> tuple[str, str, str]:
    """投稿からテキスト・作者・作成日時を抽出する。
    長文（note）の全文にも対応。
    """
    try:
        result = unwrap_result(tweet_result)

        legacy = result.get("legacy", {})
        core = result.get("core", {}).get("user_results", {}).get("result", {})
        user_legacy = core.get("legacy", {})

        # 通常テキスト（legacyに無い場合はdetails.full_text）
        details = result.get("details", {})
        text = (
            legacy.get("full_text")
            or legacy.get("text")
            or details.get("full_text")
            or ""
        )

        # 長文（note）の全文を優先
        note = (
            result.get("note_tweet", {})
            .get("note_tweet_results", {})
            .get("result", {})
            .get("text")
        )
        if note:
            text = note

        author = (
            user_legacy.get("screen_name")
            or core.get("core", {}).get("screen_name")
            or "unknown"
        )
        created_at = legacy.get("created_at") or ""
        if not created_at and isinstance(details.get("created_at_ms"), int):
            created_at = str(details["created_at_ms"])

        return text, author, created_at
    except (KeyError, TypeError, AttributeError):
        return "", "unknown", ""


def extract_post(tweet_result: dict, tweet_id: str) -> dict:
    """投稿1件を、親投稿ID（返信先）も含めた辞書に整形する。"""
    text, author, created_at = extract_text(tweet_result)
    result = unwrap_result(tweet_result)
    legacy = result.get("legacy", {}) if isinstance(result, dict) else {}
    parent_id = legacy.get("in_reply_to_status_id_str") or (
        result.get("reply_to_results", {}).get("rest_id")
        if isinstance(result, dict)
        else None
    )
    if not (isinstance(parent_id, str) and parent_id.isdigit()):
        parent_id = None
    return {
        "id": tweet_id,
        "author": author,
        "text": text,
        "created_at": created_at,
        "url": f"https://x.com/{author}/status/{tweet_id}",
        "media": extract_media(result),
        "in_reply_to_id": parent_id,
    }


def walk_thread(fetch_one, start_id: str, max_walk: int = MAX_PARENT_WALK):
    """開始投稿から親投稿を遡り、古い順のリストで返す。

    fetch_one(tweet_id) は TweetResultByRestId の生レスポンスを返す関数。
    戻り値は (posts, truncated)。truncated は遡りを途中で止めた理由
    （上限到達・循環・親の取得失敗）で、最後まで遡れたら None。
    親が削除・非公開でも、取得できた分は捨てずに返す。
    """
    posts, seen, truncated = [], set(), None
    current_id = start_id
    while current_id is not None:
        if current_id in seen:
            truncated = "循環を検出したため停止"
            break
        if len(posts) > max_walk:
            truncated = f"遡り上限（{max_walk}件）に到達"
            break
        seen.add(current_id)
        try:
            raw = fetch_one(current_id)
        except Exception:
            if not posts:
                raise
            truncated = "親投稿を取得できなかったため停止（削除・非公開の可能性）"
            break
        post = extract_post(raw, current_id)
        if not post["text"] and not post["media"]:
            if not posts:
                posts.append(post)
            else:
                truncated = "親投稿を取得できなかったため停止（削除・非公開の可能性）"
            break
        posts.append(post)
        current_id = post["in_reply_to_id"]
    posts.reverse()
    return posts, truncated


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Xの公開投稿を取得します（非公式・個人利用向け）"
    )
    parser.add_argument("target", help="ステータスURLまたは投稿ID")
    parser.add_argument("--json", action="store_true", help="JSON形式で出力")
    parser.add_argument(
        "--thread",
        action="store_true",
        help=f"返信先の親投稿を最大{MAX_PARENT_WALK}件まで遡って古い順に出力",
    )
    args = parser.parse_args()

    try:
        tweet_id = validate_and_extract_id(args.target)
    except ValueError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 2

    try:
        guest_token = get_guest_token()

        if args.thread:
            posts, truncated = walk_thread(
                lambda tid: fetch_tweet(tid, guest_token), tweet_id
            )
            if not posts or (not posts[-1]["text"] and not posts[-1]["media"]):
                print(
                    "エラー: 投稿を取得できませんでした（非公開・削除済み・制限の可能性）",
                    file=sys.stderr,
                )
                return 3
            if args.json:
                output = {"thread": posts, "truncated": truncated}
                print(json.dumps(output, ensure_ascii=False, indent=2))
            else:
                for i, post in enumerate(posts, 1):
                    print(f"[{i}/{len(posts)}] @{post['author']} / {post['id']}")
                    if post["created_at"]:
                        print(f"作成日時: {post['created_at']}")
                    print()
                    print(post["text"])
                    for item in post["media"]:
                        label = item.get("alt_text") or item["type"]
                        print(f"添付メディア: {label} {item['url']}")
                        if item.get("video_url"):
                            print(f"  動画: {item['video_url']}")
                    print()
                if truncated:
                    print(f"※ {truncated}", file=sys.stderr)
            return 0

        raw = fetch_tweet(tweet_id, guest_token)
        text, author, created_at = extract_text(raw)
        media = extract_media(unwrap_result(raw))

        if not text and not media:
            print(
                "エラー: 投稿を取得できませんでした（非公開・削除済み・制限の可能性）",
                file=sys.stderr,
            )
            return 3

        if args.json:
            output = {
                "id": tweet_id,
                "author": author,
                "text": text,
                "created_at": created_at,
                "url": f"https://x.com/{author}/status/{tweet_id}",
                "media": media,
            }
            print(json.dumps(output, ensure_ascii=False, indent=2))
        else:
            print(f"@{author} / {tweet_id}")
            if created_at:
                print(f"作成日時: {created_at}")
            print()
            print(text)
            for item in media:
                label = item.get("alt_text") or item["type"]
                print(f"添付メディア: {label} {item['url']}")
                if item.get("video_url"):
                    print(f"  動画: {item['video_url']}")

        return 0

    except Exception as e:
        print(f"エラー: 取得に失敗しました ({type(e).__name__})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

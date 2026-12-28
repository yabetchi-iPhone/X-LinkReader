# X-LinkReader

X（Twitter）の公開情報を、ブラウザ・ログイン・APIキーなしで取得するPython CLIツール集です。
X はクラウド側のブラウザを 403 で弾くので、AIエージェントによる自動巡回ができません。
現状、Museで動作確認が取れました。ChatGPTでは動作しませんでした。

非公式のゲストGraphQLを使用しています。
個別の投稿やアカウントの新着を確認するためのツールです。

## ツール一覧

| ファイル | 用途 |
|---------|------|
| `x_thread_secure.py` | 単一投稿の本文取得 |
| `x_timeline_secure.py` | ユーザーの最新投稿一覧取得 |

どちらも標準ライブラリのみで動作します。

## 使い方

### 単一投稿を読む

```bash
python3 x_thread_secure.py "https://x.com/user/status/1234567890123456789"
python3 x_thread_secure.py 1234567890123456789 --json
```

### ユーザーの最新投稿一覧を取得

```bash
python3 x_timeline_secure.py Muse
python3 x_timeline_secure.py @yabetchi_iPhone --count 10
```

タイムライン版は `x_thread_secure.py` をインポートするため、同じディレクトリに置いてください。

## 注意事項

・非公式のエンドポイントを使用しています。予告なく動作しなくなる可能性があります。
・大量収集や頻繁なポーリングには使用しないでください。
・Xの利用規約を遵守してください。

## セキュリティ

入力検証、タイムアウト、レスポンスサイズ制限、エラー時の情報漏洩防止を実装しています。

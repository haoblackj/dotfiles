#!/usr/bin/env bash
# Claude Code のセッションの gh と git push を GitHub App（penguinex-agent）の名義にする。
# gh も git の credential helper（!gh auth git-credential）も GH_TOKEN を最優先で使うので、
# Claude の Bash の環境に installation token を入れるだけで済み、gh や git は包まない。
#
#   session  SessionStart フックから呼ぶ。CLAUDE_ENV_FILE に認証の判定を追記する。
#            CLAUDE_ENV_FILE は Bash の実行のたびに読み直されるので（文書に記述が無く、#38 の実測による）、
#            1時間で切れる token も、長いセッションの途中で作り直される。
#   token    有効な token を標準出力へ出す。キャッシュが50分を過ぎていれば gh-token で作り直す。
#
# 発行失敗時は github.com の通常認証に戻さず、ローカルの作業は継続する。
# Claude Code の中でリーダーが ! で打つ gh と git にも GH_TOKEN が入る（グローバル CLAUDE.md に注意書き）。
# 設計と決定: haoblackj/dotfiles#38、アプリと鍵の保管: 別の非公開リポジトリの issue
set -u

APP_ID="${CLAUDE_GH_BOT_APP_ID:-4917610}"
INSTALLATION_ID="${CLAUDE_GH_BOT_INSTALLATION_ID:-161055606}"
KEY_AGE="${CLAUDE_GH_BOT_KEY:-$HOME/.local/share/claude-private/secrets/penguinex-agent/private-key.pem.age}"
AGE_IDENTITY="${CLAUDE_GH_BOT_AGE_IDENTITY:-$HOME/.config/chezmoi/key.txt}"
# installation token の寿命は1時間。余裕を見て50分で作り直す。
TOKEN_TTL=3000
# 共有の /tmp には落とさない（先回りのシンボリックリンクで書き込み先を横取りされうるため）
CACHE_DIR="${XDG_RUNTIME_DIR:-$HOME/.cache}/claude-gh-bot"

mint_token() {
    if [ -n "${CLAUDE_GH_BOT_MINT_CMD:-}" ]; then
        "$CLAUDE_GH_BOT_MINT_CMD"
        return
    fi
    command -v age >/dev/null 2>&1 || return 1
    # 秘密鍵の平文はディスクに書かず、プロセス置換で gh-token へ渡す
    gh token generate --app-id "$APP_ID" --installation-id "$INSTALLATION_ID" \
        --token-only --key <(age -d -i "$AGE_IDENTITY" "$KEY_AGE")
}

# 置き場が自分の持ち物の実ディレクトリであることを確かめてから使う
prepare_cache_dir() {
    (umask 077 && mkdir -p "$CACHE_DIR") 2>/dev/null || return 1
    [ -d "$CACHE_DIR" ] && [ ! -L "$CACHE_DIR" ] && [ -O "$CACHE_DIR" ] || return 1
    chmod 700 "$CACHE_DIR"
}

cmd_token() {
    local issuer token_file tmp token age
    [ -r "$KEY_AGE" ] && [ -r "$AGE_IDENTITY" ] || return 1
    # 発行先と設定が異なる場合は共有しない。旧版の共通ファイルは読まない。
    issuer=$(printf '%s\0' "$APP_ID" "$INSTALLATION_ID" "$KEY_AGE" "$AGE_IDENTITY" \
        "${CLAUDE_GH_BOT_MINT_CMD:-}" | sha256sum) || return 1
    [[ "$issuer" =~ ^[[:xdigit:]]{64} ]] || return 1
    token_file="$CACHE_DIR/token.${issuer:0:64}"
    prepare_cache_dir || return 1
    if [ -f "$token_file" ] && [ ! -L "$token_file" ] && [ -O "$token_file" ] &&
        [ "$(stat -c %a "$token_file")" = 600 ]; then
        age=$(( $(date +%s) - $(stat -c %Y "$token_file") ))
        token=$(cat "$token_file")
        if (( age >= 0 && age < TOKEN_TTL )) && [[ "$token" == ghs_?* && "$token" != *[[:space:]]* ]]; then
            printf '%s\n' "$token"
            return 0
        fi
    fi
    token=$(mint_token 2>/dev/null) || return 1
    [[ "$token" == ghs_?* && "$token" != *[[:space:]]* ]] || return 1
    tmp=$(umask 077 && mktemp "$CACHE_DIR/token.XXXXXX") || return 1
    printf '%s\n' "$token" > "$tmp" && mv -f "$tmp" "$token_file" || { rm -f "$tmp"; return 1; }
    printf '%s\n' "$token"
}

cmd_session() {
    [ -n "${CLAUDE_ENV_FILE:-}" ] || return 0
    local self
    self=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/$(basename -- "${BASH_SOURCE[0]}")
    # 成功時の受渡しは従来どおり。失敗したら gh の保存済み本人設定と
    # Git の次候補（ほかの helper や対話入力）をこの Bash で使わせない。
    {
        printf 'if _bot=$(%q token 2>/dev/null) && [[ $_bot == ghs_?* && $_bot != *[[:space:]]* ]]; then\n' "$self"
        cat <<'BASH'
    unset GITHUB_TOKEN
    export GH_TOKEN="$_bot"
else
    # 空文字では gh が保存済み資格を探す。明らかに無効な値で止める。
    unset GITHUB_TOKEN
    export GH_TOKEN=bot-auth-unavailable GH_PROMPT_DISABLED=1
    _n=${GIT_CONFIG_COUNT:-0}
    if [[ $_n =~ ^[0-9]+$ && ${#_n} -lt 10 ]]; then
        _n=$((10#$_n))
        export "GIT_CONFIG_KEY_$_n=credential.https://github.com.helper" "GIT_CONFIG_VALUE_$_n="
        _n=$((_n + 1))
        export "GIT_CONFIG_KEY_$_n=credential.https://github.com.helper" "GIT_CONFIG_VALUE_$_n=!echo quit=true; :"
        export GIT_CONFIG_COUNT=$((_n + 1))
    else
        export GIT_CONFIG_COUNT=invalid
    fi
    unset _n
fi
unset _bot
BASH
    } >> "$CLAUDE_ENV_FILE"
}

case "${1:-}" in
    session) cmd_session ;;
    token) cmd_token ;;
    *)
        echo "usage: $0 session|token" >&2
        exit 2
        ;;
esac

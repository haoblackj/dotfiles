#!/usr/bin/env bats
# gh-bot-token.sh のユニットテスト。本物の gh-token、age、GitHub は呼ばない。
set -u

setup() {
    SCRIPT="$BATS_TEST_DIRNAME/executable_gh-bot-token.sh"
    TMPDIR_TEST="$(mktemp -d)"
    export TMPDIR="$TMPDIR_TEST"
    export XDG_RUNTIME_DIR="$TMPDIR_TEST/run"
    mkdir -p "$XDG_RUNTIME_DIR"
    CACHE="$XDG_RUNTIME_DIR/claude-gh-bot"

    # 偽の token 発行。呼ばれた回数を数える。
    FAKE_BIN="$TMPDIR_TEST/fakebin"
    mkdir -p "$FAKE_BIN"
    cat > "$FAKE_BIN/mint" <<'EOS'
#!/bin/bash
echo x >> "$MINT_LOG"
[ "${FAKE_MINT_FAIL:-0}" = 1 ] && exit 1
printf 'ghs_fake%s\n' "$(wc -l < "$MINT_LOG")"
EOS
    chmod +x "$FAKE_BIN/mint"
    export CLAUDE_GH_BOT_MINT_CMD="$FAKE_BIN/mint"
    export MINT_LOG="$TMPDIR_TEST/mint.log"
    : > "$MINT_LOG"

    # 前提のファイル（鍵と age の identity）は、置き場の検査だけに使う
    export CLAUDE_GH_BOT_KEY="$TMPDIR_TEST/key.age" CLAUDE_GH_BOT_AGE_IDENTITY="$TMPDIR_TEST/key.txt"
    : > "$CLAUDE_GH_BOT_KEY"; : > "$CLAUDE_GH_BOT_AGE_IDENTITY"

    export CLAUDE_ENV_FILE="$TMPDIR_TEST/env.sh"
    : > "$CLAUDE_ENV_FILE"
    unset FAKE_MINT_FAIL GH_TOKEN
}

teardown() {
    rm -rf -- "$TMPDIR_TEST"
}

@test "session: 追記した行を source すると GH_TOKEN に bot の token が入る" {
    run "$SCRIPT" session
    run bash -c ". \"$CLAUDE_ENV_FILE\"; printf '%s' \"\${GH_TOKEN:-}\""
    [ "$output" = ghs_fake1 ]
}

@test "token: 50分を過ぎた token は作り直す" {
    run "$SCRIPT" token
    touch -d '-51 minutes' "$CACHE"/token.*
    run "$SCRIPT" token
    [ "$output" = ghs_fake2 ]
}

@test "token: 置き場は 700、token は 600" {
    run "$SCRIPT" token
    [ "$(stat -c %a "$CACHE")" = 700 ]
    [ "$(stat -c %a "$CACHE"/token.*)" = 600 ]
}

@test "token: 置き場がシンボリックリンクなら使わずに失敗する" {
    mkdir -p "$TMPDIR_TEST/elsewhere"
    ln -s "$TMPDIR_TEST/elsewhere" "$CACHE"
    run "$SCRIPT" token
    [ "$status" -ne 0 ]
    [ -z "$(ls -A "$TMPDIR_TEST/elsewhere")" ]
}

@test "token: XDG_RUNTIME_DIR が無ければ /tmp ではなくホームの下を使う" {
    unset XDG_RUNTIME_DIR
    export HOME="$TMPDIR_TEST/home"
    mkdir -p "$HOME"
    run "$SCRIPT" token
    [ "$output" = ghs_fake1 ]
    run "$SCRIPT" token
    [ "$output" = ghs_fake1 ]
    [ -d "$HOME/.cache/claude-gh-bot" ]
}

@test "session: 発行不能でも GitHub 以外の作業は続け、保存済み名義と別の資格を使わない" {
    export GH_TOKEN=other GITHUB_TOKEN=other FAKE_MINT_FAIL=1 GIT_CONFIG_COUNT=1
    export GIT_CONFIG_KEY_0=demo.keep GIT_CONFIG_VALUE_0=original
    run "$SCRIPT" session
    run bash -eu -c '
        . "$CLAUDE_ENV_FILE"
        [[ "$GH_TOKEN" == bot-auth-unavailable && -z "${GITHUB_TOKEN:-}" ]]
        [[ $(git config demo.keep) = original ]]
        git init -q "$TMPDIR/local"
        git -C "$TMPDIR/local" status --short
        git config --get-all credential.https://github.com.helper | tail -n 1
    '
    [ "$status" -eq 0 ]
    [[ $output == *quit=true* ]]
}

@test "session: 鍵が無くても登録し、別名義を使わない" {
    export CLAUDE_GH_BOT_KEY="$TMPDIR/absent" GH_TOKEN=other GITHUB_TOKEN=other
    run "$SCRIPT" session
    run bash -eu -c '. "$CLAUDE_ENV_FILE"; [[ "$GH_TOKEN" == bot-auth-unavailable && -z "${GITHUB_TOKEN:-}" ]]'
    [ "$status" -eq 0 ]
}

@test "token: 発行元の変更や鍵の不在で旧キャッシュを使わない" {
    run "$SCRIPT" token
    [ "$output" = ghs_fake1 ]
    export CLAUDE_GH_BOT_INSTALLATION_ID=2
    run "$SCRIPT" token
    [ "$output" = ghs_fake2 ]
    export CLAUDE_GH_BOT_KEY="$TMPDIR/absent"
    run "$SCRIPT" token
    [ "$status" -ne 0 ]
    [ -z "$output" ]
}

@test "token: 不正な発行応答を採用しない" {
    printf '#!/bin/sh\necho unexpected\n' > "$FAKE_BIN/mint"
    run "$SCRIPT" token
    [ "$status" -ne 0 ]
    [ -z "$output" ]
}

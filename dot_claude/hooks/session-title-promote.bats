#!/usr/bin/env bats
# 合成イベントと偽の claude だけを使う。フックの PATH には本物の claude を入れない。
set -u

setup() {
    SCRIPT="$BATS_TEST_DIRNAME/executable_session-title-promote.sh"
    export HOME="$BATS_TEST_TMPDIR/home" TMPDIR="$BATS_TEST_TMPDIR"
    export CLAUDE_CONFIG_DIR="$HOME/.claude"
    unset CLAUDE_TITLE_SHORTEN_CHILD CLAUDE_TITLE_SHORTEN_TIMEOUT
    for key in "${!ANTHROPIC_@}" "${!CLAUDE_CODE_USE_@}" "${!CLAUDE_CODE_OAUTH_@}" "${!CLAUDE_CODE_API_KEY@}"; do
        unset "$key"
    done
    export TRANSCRIPT="$CLAUDE_CONFIG_DIR/projects/demo/demo.jsonl"
    mkdir -p "$HOME/bin" "$(dirname "$TRANSCRIPT")"
    ln -s "$(command -v python3)" "$HOME/bin/python3"
    ln -s "$(command -v sleep)" "$HOME/bin/sleep"
    cat > "$HOME/bin/claude" <<'STUB'
#!/bin/bash
[[ "$CLAUDE_TITLE_SHORTEN_CHILD" == 1 && "$PWD" == / ]] || exit 1
printf '%s\n' "$@" > "$TMPDIR/args"
printf '%s\n' "$(< /dev/stdin)" >> "$TMPDIR/requests"
case "$FIXTURE" in
  race) echo '{"type":"custom-title","customTitle":"手動名"}' >> "$TRANSCRIPT" ;;
  replace) echo '{"type":"user"}' > "$TRANSCRIPT" ;;
  slow) sleep 2 ;;
  wait) until [[ -f "$TMPDIR/release" ]]; do sleep .02; done ;;
  error) exit 1 ;;
  invalid) echo 'not json'; exit ;;
  english) echo '{"structured_output":{"name":"Wrong language"}}'; exit ;;
  private) echo '{"structured_output":{"name":"個人の項目 https://t"}}'; exit ;;
  bad) echo '{"structured_output":{"name":"issue #91 の引き継ぎ"}}'; exit ;;
esac
echo '{"structured_output":{"name":"倉庫の在庫確認"}}'
STUB
    chmod +x "$HOME/bin/claude"
    : > "$TRANSCRIPT"
    LONG='専用の Ubuntu 推論サーバーの構築と性能測定'
    SID=demo
}

send_event() {
    local data
    data=$(jq -nc --arg sid "$SID" --arg t "$TRANSCRIPT" --arg e "$1" --arg a "${5:-}" \
        --arg s "${2:-startup}" --arg p "${3:-非公開の入力例}" --arg n "${4:-}" \
        '{session_id:$sid,hook_event_name:$e,transcript_path:$t,prompt:$p}
          + (if $e=="SessionStart" then {source:$s} else {} end)
          + (if $a=="" then {} else {agent_id:$a} end)
          + (if $n=="" then {} else {session_title:$n} end)')
    PATH="$HOME/bin" /bin/bash "$SCRIPT" <<< "$data"
}

quiet() {
    run send_event "$@"
    [ "$status" -eq 0 ]
    [ -z "$output" ]
}

ai() {
    jq -nc --arg t "$1" --arg sid "${2:-$SID}" \
        '{type:"ai-title",aiTitle:$t,sessionId:$sid}' >> "$TRANSCRIPT"
}

expect_title() {
    run send_event UserPromptSubmit
    [ "$status" -eq 0 ]
    jq -e '.hookSpecificOutput == {hookEventName:"UserPromptSubmit",sessionTitle:"倉庫の在庫確認"}' <<< "$output"
}

@test "初回は題なし。後の短い日本語を製品に任せ、以後も再要約しない" {
    quiet SessionStart
    quiet UserPromptSubmit
    ai "商品の棚卸し"
    quiet UserPromptSubmit
    ai "$LONG"
    quiet UserPromptSubmit
    [ ! -e "$TMPDIR/requests" ]
}

@test "短い漢字の題を再生成しない" {
    quiet SessionStart
    ai "日本語検索改善"
    quiet UserPromptSubmit
    [ ! -e "$TMPDIR/requests" ]
}

@test "同じ会話の最新の長い題だけを標準入力で1度渡す。入力本文と引数への露出なし" {
    quiet SessionStart
    echo '{"type":"user","message":{"content":"履歴の入力例"}}' >> "$TRANSCRIPT"
    ai "先頭の題"
    ai "$LONG"
    expect_title
    quiet UserPromptSubmit
    jq -se --arg title "$LONG" '. == [{title:$title}]' "$TMPDIR/requests"
    ! grep -Eq '履歴の入力例|非公開の入力例|Ubuntu|先頭の題' "$TMPDIR/args" || false
    grep -qxF -- 'haiku' "$TMPDIR/args"
    grep -qxF -- '--no-session-persistence' "$TMPDIR/args"
    grep -A1 -xF -- '--setting-sources' "$TMPDIR/args" | sed -n 2p | grep -qx ''
    grep -qxF -- '--json-schema' "$TMPDIR/args"
}

@test "短くても英語なら日本語に補う" {
    quiet SessionStart
    ai "Inventory check"
    expect_title
}

@test "起動確認がない場合、名前付きの起動、再開、分岐、圧縮、初期化では変えない" {
    ai "$LONG"
    quiet UserPromptSubmit
    quiet SessionStart startup x "手動名"
    quiet UserPromptSubmit
    for source in resume fork compact clear unknown; do
        quiet SessionStart
        quiet SessionStart "$source"
        quiet UserPromptSubmit
    done
    [ ! -e "$TMPDIR/requests" ]
}

@test "手動名、初期化直後の改名、改名コマンド、古い印を上書きしない" {
    ai "$LONG"
    mkdir "$TMPDIR/claude-session-titled"
    touch "$TMPDIR/claude-session-titled/demo.clear"
    quiet SessionStart clear
    quiet UserPromptSubmit x "/rename 手動名"
    quiet SessionStart
    quiet UserPromptSubmit x "/rename 手動名"
    quiet UserPromptSubmit
    quiet SessionStart
    quiet UserPromptSubmit x x "携帯での改名"
    quiet UserPromptSubmit
    quiet SessionStart
    echo '{"type":"custom-title","customTitle":"手動名"}' >> "$TRANSCRIPT"
    quiet UserPromptSubmit
    [ ! -e "$TMPDIR/requests" ]
}

@test "生成中の手動改名・履歴変更を検出したら出力しない" {
    for state in race replace; do
        : > "$TRANSCRIPT"
        quiet SessionStart
        ai "$LONG"
        FIXTURE="$state" quiet UserPromptSubmit
    done
    [ "$(wc -l < "$TMPDIR/requests")" -eq 2 ]
}

@test "生成中にもう一度入力しても補完は一回。再開や二重起動で結果を破棄" {
    for source in resume startup; do
        : > "$TMPDIR/requests"
        quiet SessionStart
        ai "$LONG"
        FIXTURE="wait" send_event UserPromptSubmit > "$TMPDIR/output" &
        local worker=$!
        for _ in {1..100}; do
            [[ -s "$TMPDIR/requests" ]] && break
            sleep .03
        done
        [ -s "$TMPDIR/requests" ]
        quiet UserPromptSubmit
        quiet SessionStart "$source"
        touch "$TMPDIR/release"
        wait "$worker"
        rm "$TMPDIR/release"
        quiet UserPromptSubmit
        [ ! -s "$TMPDIR/output" ]
        [ "$(wc -l < "$TMPDIR/requests")" -eq 1 ]
    done
}

@test "時間切れ・エラー・形や言語が不適切な答えは既存の題を残し再試行しない" {
    for state in error invalid english bad private slow; do
        quiet SessionStart
        ai "$LONG"
        FIXTURE="$state" CLAUDE_TITLE_SHORTEN_TIMEOUT=0.4 quiet UserPromptSubmit
        quiet UserPromptSubmit
    done
    [ "$(wc -l < "$TMPDIR/requests")" -eq 6 ]
}

@test "別会話、履歴の書きかけ、対象外パス、子の再入は補完しない" {
    quiet SessionStart
    ai "$LONG" other
    quiet UserPromptSubmit
    ai "$LONG"
    CLAUDE_TITLE_SHORTEN_CHILD=1 quiet UserPromptSubmit
    quiet UserPromptSubmit x x "" child
    cp "$TRANSCRIPT" "$TMPDIR/demo.jsonl"
    TRANSCRIPT="$TMPDIR/demo.jsonl" quiet UserPromptSubmit
    printf '{"type":"custom-title","customTitle":"' >> "$TRANSCRIPT"
    quiet UserPromptSubmit
    [ ! -e "$TMPDIR/requests" ]
}

@test "接続先・認証・モデルの上書き時は子を起動しない" {
    ai "$LONG"
    for key in ANTHROPIC_API_KEY ANTHROPIC_BASE_URL ANTHROPIC_AUTH_TOKEN ANTHROPIC_CUSTOM_HEADERS \
        ANTHROPIC_MODEL ANTHROPIC_DEFAULT_HAIKU_MODEL ANTHROPIC_SMALL_FAST_MODEL ANTHROPIC_PROFILE \
        ANTHROPIC_FEDERATION_RULE_ID CLAUDE_CODE_OAUTH_TOKEN CLAUDE_CODE_OAUTH_REFRESH_TOKEN \
        CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_FOUNDRY \
        CLAUDE_CODE_USE_VERTEX CLAUDE_CODE_USE_MANTLE CLAUDE_CODE_USE_ANTHROPIC_AWS \
        CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD; do
        quiet SessionStart
        export "$key=1"
        quiet UserPromptSubmit
        unset "$key"
        quiet UserPromptSubmit
        [ ! -e "$TMPDIR/requests" ]
    done
    quiet SessionStart
    CLAUDE_CODE_USE_POWERSHELL_TOOL=1 expect_title
}

@test "URLを含む題は再送しない" {
    quiet SessionStart
    ai 'https://example.invalid/fixture'
    quiet UserPromptSubmit
    [ ! -e "$TMPDIR/requests" ]
}

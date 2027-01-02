#!/usr/bin/env bats
# 反映先は使い捨て。実際の設定や認証情報は継承しない。

setup() {
    command -v chezmoi >/dev/null || skip "chezmoi が無い"
    ROOT="$BATS_TEST_TMPDIR/home"
    SRC="$ROOT/.local/share/chezmoi/dot_claude"
    DST="$ROOT/.claude"
    HOOK="$BATS_TEST_DIRNAME/executable_chezmoi-auto-apply.sh"
    mkdir -p "$SRC" "$DST"
    printf 'pending' > "$SRC/unrelated"
}

invoke_hook() {
    local msg
    msg=$(jq -nc --arg f "$1" '{tool_input:{file_path:$f}}')
    run env -i HOME="$ROOT" PATH="$PATH" LANG=C.UTF-8 bash "$HOOK" <<< "$msg"
    [ "$status" -eq 0 ]
    [ ! -e "$DST/unrelated" ]
}

held() {
    jq -e '.hookSpecificOutput.additionalContext | contains("保留")' <<< "$output"
}

@test "編集したテンプレートだけを自動反映し、空白を含む名前と実行権限を保つ" {
    local item="$SRC/executable_my tool.tmpl"
    printf '{{ print "first" }}' > "$item"
    invoke_hook "$item"
    [ -x "$DST/my tool" ]
    [ "$(cat "$DST/my tool")" = first ]
    printf 'second' > "$item"
    invoke_hook "$item"
    [ "$(cat "$DST/my tool")" = second ]
}

@test "必要な親だけ作り、既存の親の権限と同階層の未反映分を保つ" {
    chmod 700 "$DST"
    mkdir -p "$SRC/private_dir/sub"
    printf 'one' > "$SRC/private_dir/sub/one"
    printf 'two' > "$SRC/private_dir/sub/two"
    invoke_hook "$SRC/private_dir/sub/one"
    [ "$(cat "$DST/dir/sub/one")" = one ]
    [ ! -e "$DST/dir/sub/two" ]
    [ "$(stat -c %a "$DST")" = 700 ]
    [ "$(stat -c %a "$DST/dir")" = 700 ]
}

@test "symlink テンプレートはリンクを配り、直接編集したリンクには再登録を求めない" {
    printf 'local' > "$ROOT/settings"
    printf '%s' "$ROOT/settings" > "$SRC/symlink_settings.json.tmpl"
    invoke_hook "$SRC/symlink_settings.json.tmpl"
    [ "$(readlink "$DST/settings.json")" = "$ROOT/settings" ]
    invoke_hook "$DST/settings.json"
    [ -z "$output" ]
}

@test "初回の自動反映で既存の手元ファイルを上書きしない" {
    printf 'source' > "$SRC/item"
    printf 'local' > "$DST/item"
    invoke_hook "$SRC/item"
    held
    [ "$(cat "$DST/item")" = local ]
}

@test "直接編集には案内し、管理元も変化したら手元の変更を保全" {
    printf 'initial' > "$SRC/item"
    invoke_hook "$SRC/item"
    printf 'local' > "$DST/item"
    invoke_hook "$DST/item"
    jq -e '.hookSpecificOutput.additionalContext | contains("re-add")' <<< "$output"
    printf 'second' > "$SRC/item"
    invoke_hook "$SRC/item"
    held
    [ "$(cat "$DST/item")" = local ]
}

@test "反映先を消す空ファイルと不正なテンプレートは保留" {
    printf 'initial' > "$SRC/item.tmpl"
    invoke_hook "$SRC/item.tmpl"
    : > "$SRC/item.tmpl"
    invoke_hook "$SRC/item.tmpl"
    held
    printf '{{ invalidTemplateName }}' > "$SRC/item.tmpl"
    invoke_hook "$SRC/item.tmpl"
    held
    [ "$(cat "$DST/item")" = initial ]
}

@test "対象外のテストと管理外ファイルには反応しない" {
    printf '.claude/ignored.bats\n' > "$SRC/../.chezmoiignore"
    printf 'test' > "$SRC/ignored.bats"
    invoke_hook "$SRC/ignored.bats"
    [ -z "$output" ]
    [ ! -e "$DST/ignored.bats" ]
    printf 'unmanaged' > "$ROOT/note"
    invoke_hook "$ROOT/note"
    [ -z "$output" ]
}

@test "親のリンクを通って外部へ書かない" {
    mkdir "$ROOT/elsewhere" "$SRC/sub"
    ln -s "$ROOT/elsewhere" "$DST/sub"
    printf 'source' > "$SRC/sub/item"
    invoke_hook "$SRC/sub/item"
    held
    [ -L "$DST/sub" ]
    [ ! -e "$ROOT/elsewhere/item" ]
}

@test "他の場所を指す入力で広い反映を開始しない" {
    printf 'other' > "$SRC/../outside"
    invoke_hook "$SRC/../outside"
    [ ! -e "$ROOT/outside" ]
}

@test "反映先を別ファイルへのリンクに変更してもリンクと参照先を保護" {
    printf 'initial' > "$SRC/item"
    invoke_hook "$SRC/item"
    printf 'local' > "$ROOT/saved"
    ln -sf "$ROOT/saved" "$DST/item"
    printf 'second' > "$SRC/item"
    invoke_hook "$SRC/item"
    held
    [ "$(readlink "$DST/item")" = "$ROOT/saved" ]
    [ "$(cat "$ROOT/saved")" = local ]
}

@test "末尾の改行を落として別のファイルを反映しない" {
    printf 'one' > "$SRC/item"
    invoke_hook "$SRC/item"$'\n'
    [ ! -e "$DST/item" ]
}

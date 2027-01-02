#!/bin/bash
# PostToolUse: chezmoi のソースとターゲットのどちらを編集しても取り残しが出ないようにする。
#   (A) ソース側 dot_claude/ を編集 -> 変更した1件だけを自動反映
#   (B) 管理下のターゲットを直接編集 -> re-add が要ることをモデルに知らせる

input=$(cat)
file_path=$(printf '%s' "$input" | jq -r '.tool_input.file_path | strings | select(test("[[:cntrl:]]") | not)')
[ -z "$file_path" ] && exit 0
case "$file_path" in
  /*) ;;
  *) exit 0 ;;
esac

src="${CHEZMOI_SOURCE_DIR:-$HOME/.local/share/chezmoi}"
[ -d "$src" ] || exit 0

case "$file_path" in
  "$src"/dot_claude/*)
    hold() {
      jq -n '{hookSpecificOutput: {
        hookEventName: "PostToolUse",
        additionalContext: "自動反映を保留しました。編集したファイルと反映先の差分・適用結果を確認してください。ディレクトリ全体を反映しないでください。"
      }}'
      exit 0
    }
    # chezmoi が解釈した実際の配布先と差分を使う。除外ファイルの編集は無視する。
    [[ -f "$file_path" && "$(realpath -e -- "$file_path")" == "$file_path" ]] || hold
    opts=(--source "$src" --no-tty --refresh-externals=never)
    if ! change=$(chezmoi status "${opts[@]}" --source-path --recursive=false --path-style=absolute \
        --include=files,symlinks -- "$file_path" 2>/dev/null); then
      managed=$(chezmoi managed "${opts[@]}" --path-style=source-absolute -- "$HOME/.claude" 2>/dev/null) || hold
      grep -Fxq -- "$file_path" <<< "$managed" && hold
      exit 0
    fi
    [[ -n "$change" ]] || exit 0
    target=${change:3}
    [[ "$target" == "$HOME/.claude/"* && "$target" != *$'\n'* ]] || hold
    parent=${target%/*}
    [[ "$(realpath -m -- "$parent")" == "$parent" ]] || hold
    case "${change:0:3}" in
      ' A ') [[ ! -e "$target" && ! -L "$target" ]] || hold ;;
      ' M ')
        # --error-on-conflict だけでは、適用履歴のない既存ファイルを保護できない。
        [[ ! -d "$target" || -L "$target" ]] || hold
        prior=$(chezmoi state get "${opts[@]}" --bucket=entryState --key="$target" 2>/dev/null) || hold
        [[ -n "$prior" ]] || hold ;;
      *) hold ;;
    esac
    # --parent-dirs では既存の親の権限まで変更する。必要な新規ディレクトリだけ指定。
    targets=("$target")
    while [[ ! -e "$parent" ]]; do
      targets=("$parent" "${targets[@]}")
      parent=${parent%/*}
    done
    chezmoi apply "${opts[@]}" --recursive=false --include=files,symlinks,dirs --error-on-conflict \
      -- "${targets[@]}" >/dev/null 2>&1 || hold
    jq -n '{"suppressOutput": true}'
    exit 0
    ;;
  "$src"/*)
    exit 0
    ;;
esac

# symlink のターゲット（~/.claude/settings.json など）はソース内の実体を指しているので、
# 編集がそのままソースへ届く。re-add は要らない。
[ -L "$file_path" ] && exit 0

# (B) 管理対象かどうかは managed 一覧のキャッシュで判定する。
# chezmoi の起動は 0.3 秒かかるので、毎回の Edit で呼ばないよう 60 分キャッシュする。
cache="${XDG_CACHE_HOME:-$HOME/.cache}/chezmoi-managed-targets"
if [ ! -s "$cache" ] || [ -n "$(find "$cache" -mmin +60 2>/dev/null)" ]; then
  mkdir -p "$(dirname "$cache")"
  if chezmoi managed --path-style=absolute >"$cache.tmp" 2>/dev/null; then
    mv "$cache.tmp" "$cache"
  else
    rm -f "$cache.tmp"
    exit 0
  fi
fi
grep -qxF "$file_path" "$cache" || exit 0

srcfile=$(chezmoi source-path "$file_path" 2>/dev/null) || exit 0
jq -n --arg f "$file_path" --arg s "$srcfile" '{
  hookSpecificOutput: {
    hookEventName: "PostToolUse",
    additionalContext: ("編集した \($f) は chezmoi 管理下(source: \($s))。この変更はソース側に未反映で、次の chezmoi apply で失われる。`chezmoi re-add \($f)` でソースへ取り込み、chezmoi リポジトリ側でコミットすること。")
  }
}'

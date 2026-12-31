#!/usr/bin/env bash
# 専用同期への切替後にだけ置く。旧庫への自動追加、送信、移動、リンク作成はしない。
set -uo pipefail
[[ $0 == "$HOME/.claude/hooks/claude-private-sync.sh" ]] || exit 2
case ${1:-} in pull|push) ;; *) exit 2 ;; esac

event=$1
warn() {
  if [[ $event == pull ]]; then
    printf '[memory-sync] %s\n' "$1"
  else
    printf '[memory-sync] %s\n' "$1" >&2
  fi
}
# 今回の起動が前回の未送信や保留を隠さないよう、先に表示する。
if [[ $1 == pull ]]; then
  /usr/bin/python3 -B "$HOME/.local/lib/memory-sync/cycle.py" --status ||
    warn '同期状態の確認に失敗しました。'
fi
if ! /usr/bin/systemctl --user start --no-block memory-sync.service >/dev/null 2>&1; then
  warn '同期の起動を確認できません。次の起動・定期実行で再確認します。'
fi

# 旧庫は既存の私的技能の文書更新だけを自動反映する。
root="$HOME/.local/share/claude-private"
skills="$HOME/.claude/skills"
g() { git --no-optional-locks -C "$root" "$@"; }
clean() {
  local dirty
  dirty=$(g status --porcelain --untracked-files=normal) && [[ -z $dirty ]]
}
if [[ ! -d $root/.git || -L $root/.git || $(realpath -e "$root") != "$root" ||
      $(g rev-parse --absolute-git-dir) != "$root/.git" || $(g rev-parse --show-toplevel) != "$root" ||
      $(g symbolic-ref HEAD) != refs/heads/main ]]; then
  warn '旧庫の配置や枝を確認できません。旧庫の更新は保留しました。'
elif [[ $1 == pull ]]; then
  /usr/bin/python3 -BEs "$HOME/.local/lib/memory-sync/skill_update.py" >/dev/null 2>&1 ||
    warn '旧庫の取得または反映は保留中です。記憶や技能の差分と保存状態を確認してください。'
else
  clean || warn '旧庫に未確定の変更があります。旧庫への自動送信は行いません。'
  for path in "$skills"/*/; do
    [[ -d $path && ! -L ${path%/} && ! -e $path.git && ! -L $path.git ]] || continue
    name=${path%/}
    name=${name##*/}
    [[ $name == synced || $name == .* ]] && continue
    awk -v n="$name" '$1 == n {found=1} END {exit !found}' "$HOME/.claude/external-skills.txt" 2>/dev/null && continue
    warn '私的技能の実体を保持しています。旧庫へ自動移動しません。'
    break
  done
fi
exit 0

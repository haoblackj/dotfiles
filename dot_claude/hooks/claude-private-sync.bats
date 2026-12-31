#!/usr/bin/env bats
# 配置・配布用の入口だけ。GitHubの代わりに一時Gitを使い、同期要求を記録する。
setup() {
  export HOME="$BATS_TEST_TMPDIR/home" GIT_CONFIG_NOSYSTEM=1 GIT_ALLOW_PROTOCOL=file
  export GIT_CONFIG_GLOBAL=/dev/null
  root="$HOME/.local/share/claude-private"
  app="$HOME/.claude"
  lib="$HOME/.local/lib/memory-sync"
  hook="$app/hooks/claude-private-sync.sh"
  source_hook="$BATS_TEST_DIRNAME/executable_claude-private-sync.sh"
  [[ -f $source_hook ]] || source_hook="$BATS_TEST_DIRNAME/legacy.sh"
  mkdir -p "$app/hooks" "$app/projects/new/memory" "$app/skills/item" "$lib"
  git init -qb main "$root"
  echo saved > "$root/file"
  git -C "$root" add file
  git -C "$root" -c user.name=test -c user.email=test@example.invalid commit -qm before
  echo original > "$app/projects/new/memory/note.md"
  echo private > "$app/skills/item/SKILL.md"
  echo external > "$app/external-skills.txt"
  ln -s "$root/skills/broken" "$app/skills/broken"
  sed 's|/usr/bin/systemctl|"$HOME/request"|g' "$source_hook" > "$hook"
  ! grep -Fq '/usr/bin/systemctl' "$hook"
  cat > "$HOME/request" <<'FAKE'
#!/bin/bash
[[ $* == '--user start --no-block memory-sync.service' ]] || exit 2
echo start >> "$HOME/events"
[[ ! -e $HOME/offline ]]
FAKE
  chmod 700 "$HOME/request"
  echo 'print("status")' > "$lib/cycle.py"
  echo 'print("skill")' > "$lib/skill_update.py"
}

@test "開始・終了それぞれで一度同期を依頼し、既存の記憶と技能を直接動かさない" {
  run bash "$hook" pull
  [[ $status == 0 && $output == status ]]
  run bash "$hook" push
  [[ $status == 0 && $output == *実体を保持* ]]
  [[ $(cat "$HOME/events") == $'start\nstart' ]]
  [[ -L $app/skills/broken && ! -L $app/skills/item && ! -L $app/projects/new/memory ]]
  [[ $(cat "$app/skills/item/SKILL.md") == private && $(cat "$app/projects/new/memory/note.md") == original ]]
  [[ ! -e $root/memory && ! -e $root/skills ]]
}

@test "未確定のステージと伝言はそのまま残し、自動コミットしない" {
  echo pending > "$root/file"
  git -C "$root" add file
  echo record > "$root/.pending-commit-message.test"
  run bash "$hook" push
  [[ $status == 0 && $output == *未確定* ]]
  [[ $(git -C "$root" show HEAD:file) == saved && $(git -C "$root" show :file) == pending ]]
  [[ $(cat "$root/.pending-commit-message.test") == record ]]
}

@test "旧庫や同期の異常を表示し、別の処理は続行する" {
  touch "$HOME/offline"
  echo 'raise SystemExit(1)' > "$lib/skill_update.py"
  run bash "$hook" pull
  [[ $status == 0 && $output == *起動を確認できません* && $output == *旧庫の取得または反映は保留* ]]
  mv "$root" "$HOME/retained"
  run bash "$hook" pull
  [[ $status == 0 && $output == *旧庫の配置* && $(wc -l < "$HOME/events") == 2 ]]
}

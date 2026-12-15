# gh の書き込みを止めるフックが、手元の jsonl を読むだけの python を止める

## 見えたこと

手元のファイル（`~/.cache/claude-research/` の下の `cases.jsonl`、`judged.jsonl`、`blind_items.jsonl`）を読むだけの python を Bash のヒアドキュメントか `python3 -c` で打つと、`guard-gh-target-repo.py` が「書き込み先を確かめられないため止めました（<ファイル名> が GitHub API に触れます）」と言って止めた。
GitHub への書き込みは含まれていない。
同じ処理を Write で作ったスクリプトファイルから `python3 <ファイル>` で走らせると通った。
メインのセッションで 2 回、サブエージェントでも複数回起きた（issue 87 の調査中）。

## 見つけた場所

`~/.claude/hooks/guard-gh-target-repo.py`（PreToolUse の Bash）。

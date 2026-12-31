---
name: orca-session-ops
description: Orca で新しい Claude Code セッションを起動するとき、別セッションへ連絡や引き継ぎを送るとき、または Windows の orca.exe でプラグインを操作するときに読む。1 セッション 1 リポジトリ、モデルとエフォートの明示指定、SendMessage と --prompt の使い分けをまとめている。
---

# Orca でのセッション起動と引き継ぎ

グローバルの `CLAUDE.md` から分離した、ローカル WSL と Windows 環境固有の Orca 運用手順。基本操作は公式の `orca-cli` スキルに従う。

## ランタイムと環境

- Orca のデスクトップは Windows で動き、Claude Code は WSL 内の Orca ランタイムで動く。
- WSL 内の `orca` コマンドは WSL ランタイムへ接続する。プラグイン操作（`orca plugin ...`）は Windows の `orca.exe`（`%LOCALAPPDATA%\Programs\orca\resources\bin\orca.exe`）経由でのみ通る。

## 新規セッションの起動

- 1 セッション 1 リポジトリとする。セッションの題に issue 番号の接頭辞（`#34` など）を付けない。
- 作業を新しいセッションへ切り出すと決めたら、リーダーに開いてもらうのを待たず、自分で対象リポジトリの Orca ワークスペースに Claude Code を起動して引き継ぎ指示を渡す。リーダーが具体的な操作を指定したときはその指示に従う。
- 起動したセッションでフォルダ信頼確認が出たら、止まらずに「Yes, I trust this folder」を選ぶ。
- モデルとエフォートは、渡す仕事の中身から選んで `--model` と `--effort`（`orca agent launch` と `orca worktree create` の両方にある）で明示的に渡す。既定のまま起動しない。リーダーが「難題」と言っても最上位モデルと最大エフォートへ決め打ちせず、推論の深さと対話往復の遅さを見て配分し、選んだ理由を一言添える。

## 連絡と引き継ぎ（`SendMessage` と `--prompt` の使い分け）

- 別セッションへの連絡と引き継ぎ指示は `SendMessage` で送る（受信セッションの記録に送信元が残る）。
- `orca agent launch` と `orca worktree create` の `--prompt`、および端末へ文字を送る `orca terminal send` は、受信セッションの記録に端末からの入力として残りリーダーの入力と区別できなくなる。そこへ入れてよいのは次の 2 種に限る。
  1. スラッシュコマンド（`/loop <指示>` など）
  2. 自分で起動した検証用セッションでの実機検証
- 上記以外の引き継ぎ文面は、起動したセッションを `ListAgents` で見つけてから `SendMessage` で送る。

## 旧案件の扱い

- PRTS は休眠。分業時の登録確認、鍵の発行、再紐付けは行わない。未完の仕事は元の記録で引き継ぐ。

# 外部スキル book-to-skill との使い分けと運用ガイド

外部スキル `book-to-skill`（`virgiliojr94/book-to-skill`）は上流の更新頻度が高く、マルチホスト対応・セキュリティ検査・軽量な構造化に特化している。本スキルは `book-to-skill` をフォーク・改変せず、用途で使い分けることを前提とする。

## 1. 選択フローチャート

1. **図表・グラフ・数式・操作画面に本質情報があるか？**
   - はい → `book-to-expert-skill` を選ぶ（`book-to-skill` は `images_dropped` 警告のみで図版を読まない）。
2. **実証結果・理論・著者推奨・仮説・適用限界（反転条件）の厳密な区別が要るか？**
   - はい → `book-to-expert-skill` を選ぶ（`book-to-skill` は `Density over completeness` と `Practitioner voice` による圧縮を設計方針としている）。
3. **複数巻・長大・対話形式・後章で前章を修正する構成か？**
   - はい → `book-to-expert-skill` を選ぶ。
4. **上記に当てはまらず、一般的な文章主体の書籍を素早くツールキット化したいだけか？**
   - はい → 外部の `book-to-skill` を使う。

## 2. 外部の book-to-skill を使うときの安全運用ルール

軽量な書籍で `book-to-skill` を使う場合も、以下の4点を守ることで既知の落とし穴を避けられる。

1. **プロジェクト外の空ディレクトリで実行する**: 作業中プロジェクト（独自の `CLAUDE.md`・メモリ・ルールがあるディレクトリ）の中で生成すると、プロジェクト固有の事例や規則が生成スキルの `Worked Example` や `cheatsheet.md` へ混入しやすい。
2. **抽出メタデータの確認を飛ばさない**:
   - `images_dropped` の警告が出た場合、落ちた画像が装飾か情報担持図版かを判断し、重要図版があるなら `book-to-expert-skill` へ切り替える。
   - `chapters_detected` と `chapter_headings_sample` を確認し、本文の誤検出や `has_toc: False` になっていないか点検する。PDF のしおり検出を使うには Python 環境に `pypdf` が必要。
3. **語彙一致ゲート（`ground_check.py`）の限界を前提にする**: `ground_check.py` は語彙のページ内存在を見るだけで、否定・条件反転・未読範囲・確度誇張・日本語の個数不一致は素通りする。重要な記述は人間または別エージェントが原資料と照合する。
4. **作業ディレクトリ削除前に必要なら抽出物を退避する**: `book-to-skill` の完了手順は作業ディレクトリを削除するため、後から原典へ遡りたい場合は抽出テキストを別途残すか、原資料パスとページ参照を補う。

## 3. 外部ツールの再利用

`book-to-skill` が同梱する `tools/validate_skill.py` は、Claude Code・GitHub Copilot CLI・OpenCode 等の複数ホスト規約を検査できる独立スクリプトである。`book-to-expert-skill` で構築したスキルの最終形式チェックに外部コマンドとして呼び出して活用してよい（`book-to-skill` 本体の編集は不要）。

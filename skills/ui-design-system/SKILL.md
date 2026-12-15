---
name: ui-design-system
description: >-
  夜間低輝度・情報階層重視の個人標準 UI 設計システム（Horizon Dark 参考の暗面、細い差し色、統合パネル、画面用途別の縦/横構成、決定論的 Chromium チェッカー）を適用して Web アプリ・ダッシュボード・学習ツール・作業画面を設計・実装・検証するときに使う。
  「画面を作って」「ダッシュボードを設計して」「UI を組んで」「デザインを整えて」「縦置き常時表示」「作業画面を並べて」などの Web UI 設計・改修依頼で使用する。
  明示的な《明日方舟》PV/動画/ゲーム演出依頼（arknights-video-style）や文書HTMLレポート変換（visual-html-renderer）には使わない。
---

# ui-design-system（夜間低輝度・情報階層重視の UI 設計システム）

Web アプリ・ダッシュボード・学習画面・管理画面を設計・改修するときの個人標準スキル。
「見た目の装飾を増やす」のではなく、**不要な要素を削り、残った情報の優先順位を暗面の輝度差・サイズ階層・整列・細い差し色だけで見せる**。

詳細の背景・3 分類（共通原則／使い方別パターン／案件固有と仮説）は [references/PRINCIPLES.md](./references/PRINCIPLES.md) を参照する。

## 1. 実装前に決める 5 つの入力（用途側の契約）

1. **`mode`（画面の使い方で向きを決める。アプリ単位ではない）**
   - `glance`（視界の端で一瞥する常時表示 → **縦優先**・単一列）
   - `work`（編集・学習・詳細な管理監視 → **横優先**・主操作＋参照の 2 ペイン）
   - 同じアプリ内でも「常時表示の概要は `glance`」「腰を据えて操作する詳細画面は `work`」と使い分けてよい。
2. **`primary`（最初に読ませる主情報）**: HTML に `data-ui-role="primary"` を付与する。
3. **`regions`（モード別の主要領域）**:
   - `glance`: スクロールせず最初の表示領域に収める要素へ `data-ui-role="above-fold"` を付与する。
   - `work`: 主操作域へ `data-ui-role="work-primary"`、参照域へ `data-ui-role="work-reference"`、主操作ボタンへ `data-ui-role="primary-action"` を付与する。
4. **`viewports`（想定表示領域）**: 固定比率に閉じ込めず、ブラウザのタブ配置やウィンドウ幅ごとの実表示領域を `check.json` に宣言する。
5. **`accent`（任意の上書き）**: 暗面・低輝度の範囲内で、案件に合わせて `--ui-accent-primary` 等を上書きしてよい（Horizon Dark 配色を全画面に固定しない）。

## 2. 再利用する同梱資産

| ファイル | 役割 |
| --- | --- |
| `assets/tokens.json` / `assets/tokens.css` | 夜間低輝度ダーク面（`#101117` / `#171922`）・WCAG AA 4.5:1 以上の文字階調（純白 `#FFFFFF` 禁止）・細い差し色・ローカル書体トークン |
| `assets/primitives.css` | `.ui-shell--glance` / `.ui-shell--work`、1 枚の統合パネル（`.ui-panel` + `.ui-panel-row`）、20 分割メーター（`.ui-seg-meter`）、左辺差し色付き選択肢・ボタン、長文閲覧面 |
| `scripts/verify-ui.mjs` | ヘッドレス Chromium による決定論的チェッカー（全合格 `exit 0`、1 件でも違反 `exit 1`） |

新規案件では `assets/tokens.css` と `assets/primitives.css` を読み込む（またはプロジェクトへコピーして参照する）ことを基本とする。

## 3. 用途をまたいで守る原則

- **夜間低輝度・純白禁止**: 暗い地（相対輝度 `L <= 0.06`）を基調とし、広い純白面や純白 `#FFFFFF` 文字を使わない。全段で WCAG AA `4.5:1` 以上を確保する。
- **主情報の階層**: 最初に読む主情報に明確なサイズ差を持たせ、枠や説明ラベルの過剰装飾に頼らない。
- **数値軸の統一**: 比較する数値は `tabular-nums` を指定し、右揃え等で同じ垂直軸に揃える（親に `data-ui-axis-group`、数値に `data-ui-align="numeric-axis"`）。
- **統合パネル**: 同種項目を個別カードにバラさず、1 枚の面＋ 1px 区切り線で束ねる。
- **差し色の節制とフラット形状**: 差し色は細い構造線や低下・注意指標に留め（面積 8% 以下）、`backdrop-filter` ガラスや過度な丸角を使わない。
- **空欄埋め禁止**: 今使わない完了件数・未読バッジ・仮ウィジェットで余白を埋めない。

## 4. 決定論的検証（提示前に必ず実行）

画面の隣に `check.json`（`name`, `mode`, `html`, `viewports`, 必要に応じ `rules`）を用意し、チェッカーを実行して `exit 0` とスクリーンショット目視を確認する。LLM の感想は合否判定に使わない。

```bash
node ~/.claude/skills/ui-design-system/scripts/verify-ui.mjs <path/to/check.json> --shots-dir /tmp/ui-shots
```

- **自動で合否を出す項目**: `no_console_errors`, `no_horizontal_overflow`, `no_clipped_elements`, `dark_ground_luminance`, `no_glaring_pure_white_surface`, `no_glaring_pure_white_text`, `readable_contrast`, `accent_restraint`, `flat_matte_geometry`, `primary_visual_hierarchy`, `tabular_numerals_aligned`, `glance_primary_above_fold`（`glance` 時）, `work_side_by_side` / `work_primary_action_visible`（`work` 時）。
- **人間に残す判断**: 何を主情報・削除対象にするか、文言の妥当性、最終的な見た目の好み。

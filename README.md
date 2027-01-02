# haoblackj's Dot Files

[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/haoblackj/dotfiles)

WSL2（Ubuntu）の作業環境を chezmoi で再構築するためのリポジトリ。
WSL を初期化した直後にこの README だけ読めば同じ環境に戻せることを目的にしている。

## 管理しているもの

| 対象 | ソース | 備考 |
|---|---|---|
| シェル | `dot_zshrc.tmpl` / `zsh/` / `dot_bashrc` ほか | zi + powerlevel10k。プラグインは初回起動時に zi が clone する |
| git / gh | `dot_gitconfig.tmpl` / `dot_config/gh/` | github.com の認証は `gh auth git-credential`、それ以外は Windows 側 scoop の GCM |
| Claude Code | `dot_claude/` | settings / hooks / keybindings / CLAUDE.md / output-styles。境界は下記「Claude Code」 |
| Codex | `dot_codex/` | 委譲スクリプトと設定、Claude 側の正本と共有するスキルの symlink（下記「Codex と共有するスキル」） |
| CLI ツール類 | `run_once_NN_*.sh.tmpl` | 導入スクリプト。中身は下記「自動で入るもの」 |
| systemd user unit | `dot_config/systemd/user/` | Bitwarden SSH agent ブリッジ、herdr の umask override、休眠中の CodexBar サーバーと更新タイマーの定義 |
| その他 `~/.config` | `dot_config/{herdr,nvim,lazygit,rtk,ccstatusline,fontconfig}` | |
| Windows 側 | `dot_wslconfig.tmpl` / `dot_config/{komorebi,whkd,yasb,glazewm,scoop}` / `dot_glzr/` / `AppData/` / `*.bat.tmpl` | Windows ネイティブの chezmoi が配る。下記「Windows 側」 |
| Claude Code（クラウド） | `install-cloud.sh` | Claude Code on the web の Setup script から呼ぶ。下記「クラウドセッション」 |
| 非公開データ | 別途復元・照合 | 記憶は専用の作業コピー、私的スキルは既存の非公開庫。本文、端末設定や鍵は配らない |

`.chezmoiignore` が OS ごとに配布対象を振り分ける（Windows では Linux 用のファイルとスクリプト、それに Claude Code 関連の `~/.claude` と external 2 つを、Linux では Windows 用のファイルを除外）。

## 前提（chezmoi を動かす前に済ませること）

1. WSL2 に Ubuntu を入れる。Linux ユーザー名は任意（設定は `$HOME` で参照する）。
   Windows Terminal の `settings.json`（Windows 側 chezmoi が配る）だけは WSL 側のパス `/home/yagu001` を直書きしているので、名前を変えるならそこを合わせる。
2. WSL の interop を有効のままにしておく。
   `.chezmoi.toml.tmpl` が `powershell.exe` を呼んで Windows 側ユーザー名を取り、`.gitconfig` と `.profile` に埋め込む。
   `powershell.exe` が PATH に無い経路（SSH ログイン等）で `chezmoi init` すると、代わりに 1 回だけ対話で聞く。
3. 自宅 PC だけ: Windows 側に Bitwarden Desktop を入れ、設定で SSH agent を有効にしてログインとアンロックを済ませる。
   `npiperelay.exe` を `C:\Users\<Windowsユーザー名>\AppData\Local\Programs\npiperelay\npiperelay.exe` に置く。
   unit ファイル（`bitwarden-ssh-agent.service.tmpl`）は、`.chezmoi.toml.tmpl` が powershell で取った `.windowsUsername` からこのパスを埋めるので、Windows ユーザー名がマシンごとに違っても追従する。

`bitwarden-ssh-agent.service` が使う `socat` は `run_once_10` の基本 apt パッケージに含めてあるので手動導入は要らない。

Bitwarden 関連（この unit と `run_once_99` での起動、`run_once_80` の `bitwarden-cli`、`zsh/config.zsh` の `SSH_AUTH_SOCK`）は、`.chezmoi.toml.tmpl` の `isHome`（Windows 側の `USERDOMAIN` が `HIRO`。WSL では powershell で取る）が真のときだけ配って走らせる。職場機では `npiperelay.exe` 経由の agent がマルウェア検知に当たるため。`isHome` は `chezmoi init` のときに決まるので、この仕組みより前に init した機では `chezmoi init` を一度やり直してから apply する（既に動いている agent は `run_once_99` が止める）。

## 導入手順

### 1. chezmoi を入れて init する（apply はまだしない）

```sh
sh -c "$(curl -fsLS get.chezmoi.io)" -- -b "$HOME/.local/bin" init haoblackj
```

`--apply` を付けない理由は次の手順にある。

### 2. external を除いて apply する（run_once スクリプトが走る）

```sh
~/.local/bin/chezmoi apply --exclude=externals
```

sudo のパスワードは `run_once_10` の最初で 1 回だけ聞かれる。
`run_once_10` が `/etc/sudoers.d/00-chezmoi-bootstrap` に「このユーザーを NOPASSWD」のドロップインを置き、以降の run_once を無人化して、毎回の apply の末尾で走る `run_after_99_remove-bootstrap-sudo.sh` が消す。
WSL2 の sudo（sudo-rs）は認証をプロセスの壁を越えて共有せず、run_once の各本が別々の子プロセスなので、`sudo -v` とバックグラウンドの延命ループでは無人化できない（Ubuntu 26.04 / sudo-rs 0.2.13 で実測）。ドロップインだけが子プロセスに効く。
apply が途中で中断した場合はドロップインが残るが、次に完走した apply の末尾で消える。ブートストラップ自体をやめるなら手で消す。

```sh
sudo rm -f /etc/sudoers.d/00-chezmoi-bootstrap
```

公開設定だけでは非公開庫や端末固有の同期設定は復元されない。切替条件は [移行ガイド](docs/claude-code.md) を参照。
この clone は GitHub の認証情報を要求し、認証を担う `gh` は `run_once_80` で入り `run_once_85` でログインする。
認証が無いと clone に失敗し、chezmoi はそこで apply 全体を止める（この動作は実機で確認済み）。
そのため初回は external を外してスクリプトだけ先に走らせる。

途中で手を止める箇所は次の 2 つ。

- `sudo` のパスワード（`run_once_10` の冒頭で 1 回。上記のドロップインが以降を無人化する）
- `gh auth login -w`（`run_once_85`。ブラウザで device code を入力する）

`run_once_99` は `systemctl --user` を使う。
systemd が動いていない Ubuntu イメージではここで失敗するので、Windows 側から `wsl --shutdown` して入り直し、同じコマンドを再実行する（`run_onchange_12` が `systemd=true` の `/etc/wsl.conf` を配置済み）。
失敗した run_once スクリプトは記録に残らず次回の apply で再実行される（実機で確認済み）。

### 3. WSL を入れ直す

Windows 側で `wsl --shutdown` してから再度開く。
ログインシェルの zsh 化と docker グループ（どちらも `run_once_10` の `usermod`）は、再ログインしないと効かない。
DNS は `run_once_10` が `wsl-static-dns.sh` を即実行して公開リゾルバに固定するのでブートストラップ中から効く（恒久化は `wsl-static-dns.service` と `wsl.conf` の `generateResolvConf=false`）。
再起動後のシェルは zsh が brew を読むので `gh` が PATH に載る。次の external clone がこれを要るので、順序として再起動を先に置く。

### 4. external を含めて apply する

```sh
chezmoi apply
```

公開 external の book-to-skill を取得する。非公開庫の自動 clone / pull は停止。新規端末では本人の承認と退避・照合を経て別途準備する。

### 5. 確認

```sh
systemctl --user status bitwarden-ssh-agent
ssh-add -l
systemctl --user status memory-sync.timer  # 移行済みの WSL だけ
ls -la ~/.claude/projects/*/memory ~/.claude/skills
```

SSH 鍵の認識、記憶の送達、検索対象の確定を個別に確認する。タイマーの稼働だけで送達成功と扱わない。

`ssh-add -l` が空のときは Windows 側の Bitwarden がロックされているか、SSH agent の設定が無効になっている。

### 6. Claude Code のトランスクリプトが戻ったか確かめる

D ドライブへ退避してあるトランスクリプトは、手順 4 の `chezmoi apply` が自動で戻す。
戻ったことの確かめ方と、手で古い世代から戻す手順、トラブルシューティングは [docs/claude-transcripts-backup.md](docs/claude-transcripts-backup.md)。

## 自動で入るもの

一覧は各スクリプトが正で、ここには写さない。

| スクリプト | 中身 |
|---|---|
| `run_once_10_system-base` | ブートストラップ用 sudo ドロップイン、公開 DNS 固定（`wsl-static-dns.sh` を 1 回実行）、**apt のすべて**（wslu と docker のリポジトリ追加、基本パッケージ、zsh、GUI ライブラリ、brew と pyenv の前提、go、docker、earlyoom）、zsh 化、docker グループ、日本語ロケール |
| `run_once_11_system-upgrade` | `apt-get upgrade` |
| `run_onchange_12_system-files` | `/etc/wsl.conf` `/etc/default/keyboard` `/etc/fonts/local.conf` `wsl-static-dns.sh` `wsl-static-dns.service` `/etc/default/earlyoom`（ソースは `earlyoom.default`）をソースから `/etc` と `/usr/local/bin` へコピーし、earlyoom に設定を読み直させる。内容が変わると再実行 |
| `run_once_30_linuxbrew` | Homebrew |
| `run_once_40_python-env` | pyenv / pyenv-virtualenv（brew） |
| `run_once_50_node-env` | nvm |
| `run_once_60_languages` | deno |
| `run_once_70_editors-containers` | neovim（AppImage） |
| `run_once_80_cli-tools` | **brew の Brewfile。CLI ツールの一覧はここを見る**（claude-code は `cask "claude-code@latest"`） |
| `run_once_82_npm-global` | nvm の LTS と npm グローバル（ccstatusline は pin、yarn、commitizen） |
| `run_onchange_83_external-skills` | 外から取ってくるスキル（`dot_claude/external-skills.txt`。herdr の agent skill を含む）を入れる。宣言かスクリプトを変えたら再実行 |
| `run_once_84` / `86` | herdr のプラグイン、Claude Code 統合 |
| `run_once_85_gh-setup` | `gh auth login` と gh 拡張 |
| `run_onchange_after_90` | herdr の umask override を変えたら service を restart |
| `run_onchange_after_87_codexbar-serve` | 休眠中。`.chezmoiignore` で起動スクリプトを配布対象から外し、unit 更新時も自動的に有効化しない |
| `run_once_99_services` | `bitwarden-ssh-agent` の enable/start、`wsl-static-dns.service` と docker の enable |
| `run_after_99_remove-bootstrap-sudo` | 毎回の apply の末尾で、`run_once_10` の sudo ドロップインが残っていれば消す |

ツールを足すときは該当スクリプトに 1 行足す。
run_once は内容のハッシュが変わると再実行されるが、既導入分はスキップされる作りになっている（`.claude/rules/run_once.md`）。

## 手動作業として残るもの

- `aicommit2 setup`（API キーの登録）
- Windows 側の Bitwarden Desktop と npiperelay（前提 3）
- `bw login`（bitwarden-cli は入るが、使うときにログインする）
- Cloudflare Workers AI のトークン失効時の再発行（下記「Memory Recall」）
- `setup_vall_e_x.sh`（VALL-E X。必要なときだけ手で実行する）
- このリポジトリを編集するなら `pre-commit install`（`.pre-commit-config.yaml` が shellcheck を pre-commit で、pytest と bats を pre-push で回す）
- 下の「マシンごとのパス」を、使うマシンの設定ファイルに書く

### マシンごとのパス

Obsidian の保管庫と、Codex が信頼するプロジェクトのパスは、マシンごとに違い、非公開のリポジトリを指すこともあるので、リポジトリには書かない。
使うマシンの `~/.config/chezmoi/chezmoi.toml` の `[data]` に手で書く。
`chezmoi init` で設定を作り直しても、`.chezmoi.toml.tmpl` が書いてある値を引き継ぐ。

```toml
[data]
    obsidianWorkspaces = { "<保管庫の名前>" = "~/<保管庫のパス>" }
    codexTrustedProjects = ["/home/<ユーザー>/<プロジェクトのパス>"]
```

書かないマシンでは、obsidian.nvim を読み込まず、Codex の設定に信頼するプロジェクトを書かない。
型を間違えると（表の代わりに並びを書くなど）、apply はそのファイルで止まる。
テンプレートの試験は `local-paths.bats`。

この作りより前から使っているマシンでは、次の apply の前に移す。
書かずに apply すると、それまで配られていた保管庫と信頼するプロジェクトが黙って消える。

1. 配られている `~/.config/nvim/lua/plugins/obsidian.lua` と `~/.codex/exusiai.config.toml` から保管庫と信頼するプロジェクトのパスを読み取り、上の形で `[data]` に書く。
2. `chezmoi init` を流す（`.chezmoi.toml.tmpl` が変わったので、流すまで作り直しを促す知らせが出続ける）。
3. `chezmoi diff` で、2 ファイルの差が引用符の種類だけになっていることを確かめてから apply する。

obsidian.nvim を使わないマシンで lazy.nvim がロックファイルを書き直すと、`dot_config/nvim/lazy-lock.json` から obsidian.nvim の行が消えてソースとずれる。そのマシンでは `chezmoi diff` に出ても取り込まない。

## Windows 側

Windows ネイティブの chezmoi で同じソースを apply すると、`%USERPROFILE%\.wslconfig`、komorebi / whkd / zebar / yasb / glazewm の設定、Windows Terminal の `settings.json`、scoop の alias が着地する。
`run_onchange_after_50_komorebi-fetch-asc.bat.tmpl` が komorebi の application-specific configuration を取得し、`run_onchange_after_55_komorebi-zebar-autostart.bat.tmpl` がスタートアップに komorebi（自宅機のみ）とステータスバー（自宅機は導入済みの WPF バー、職場機は zebar）のショートカットを作る。
`.wslconfig` はホスト名が `HIRO-DESKTOP` で始まる機械でだけ `memory=48GB` を出す（経緯は `docs/superpowers/specs/2026-08-12-wslconfig-chezmoi-design.md`）。
`.wslconfig` は WSL2 の VM 起動時にしか読まれないので、変更後は `wsl --shutdown` が要る。

Windows 側の環境構築手順（scoop 本体や chezmoi の導入）は `haoblackj/_windows11-dotfiles` 側の README が持つ。

## Claude Code

### 公開と非公開の境界

`dot_claude/` に置くのは settings / hooks / keybindings / CLAUDE.md / rules / output-styles / agents だけ。
記憶と私的スキルは非公開のまま別々に扱う。[移行と復旧](docs/claude-code.md) を参照。
`book-to-skill` だけは公開スキルなので git external で upstream から直接 clone する。
外部のメンテナが作るほかの公開スキルは、下の「外から取ってくるスキル」の宣言で上流から入れ、claude-private に置かない。

#### 外から取ってくるスキル

上流のリポジトリや npm のパッケージから入れるスキルは、`dot_claude/external-skills.txt`（配置先は `~/.claude/external-skills.txt`）に 1 行ずつ「名前 取り方 取得元 [追加の値]」で宣言する（dotfiles#90、設計は `docs/superpowers/specs/2026-11-13-external-skills-design.md`）。
取り方は `skills`（GitHub の owner/repo から skills CLI で `claude-code` と `codex` へ入れる）、`herdr`（入っている本体の `herdr --skill` の出力を正本にする）、`rea`（npm の `rea-agents` の指定の版からスキルを写し、MCP の登録 `rea` を同じ版にする）の三つ。
実体は `~/.agents/skills/<名前>` に置き、`~/.claude/skills/<名前>` はそこへのリンクになる。

- `run_onchange_83_external-skills.sh.tmpl` が、宣言かスクリプトが変わった apply で `external-skills install` を走らせる。`~/.claude/skills/<名前>` に `~/.agents` 以外の物（実体のディレクトリや claude-private への生きたリンク）があれば触らずに失敗にするので、外してから apply し直す。
- 最新へ上げるときは `external-skills update` を打つ。プラグインの目録と、マーケットプレイスから入れた全プラグインも更新する（`--plugin-dir` や `~/.claude/skills/` から読むプラグインは対象外）。`rea` の版を上げたときは chezmoi のソースの宣言を書き換えるので、コミットする。
- 既存のリンクと宣言の重複は移行前に確認。同期フックによるリンク自動削除を当てにしない。
- Claude.ai から同期されるスキル（`~/.claude/skills/synced/`）は、`settings.json` の `syncClaudeAiSkills: false` で止めてある。同期フックは `synced` とドットで始まる名前（`.trash`）も取り込まない。

#### 公開の自作スキル

自作スキルは原則公開とし、リポジトリ直下の `skills/<名前>/SKILL.md` に置く（dotfiles#48）。
著作権に触れるものや私的な内容のものは claude-private に置く。

スキルごとに `dot_claude/skills/symlink_<名前>.tmpl` を置き、中身を次の1行にする。

```
{{ .chezmoi.sourceDir }}/skills/<名前>
```

`chezmoi apply` で `~/.claude/skills/<名前>` が本チェックアウトの `skills/<名前>` への symlink になる。
私的スキル・外部スキルと重ならない名前にする。既存の実体やリンクを上書きしない。

開発の流れ:

1. ワークツリーで `skills/<名前>/` と `dot_claude/skills/symlink_<名前>.tmpl` を書く。
2. `claude --plugin-dir <ワークツリーのルート>` の別セッションで試す。スキルは `<プラグイン名>:<名前>` で読まれ、本番の版とぶつからない。編集の後は `/reload-plugins`。
3. PR を出して main へマージする。
4. 本チェックアウトで `git pull` と `chezmoi apply`。起動中のセッションでは、新しい名前は `/reload-skills` で読まれ、既存のスキルの編集はそのまま効く。
5. 他のマシンは `chezmoi update`。

Mod（hooks module を持つプラグイン）も同じ形で置く。
`skills/<名前>/.claude-plugin/plugin.json` を持つディレクトリは、`~/.claude/skills/<名前>` から Claude Code が Mod として自動で読み込む（`SKILL.md` は要らない。`bg-progress` で確かめた）。
Mod のテストは `claude plugin test skills/<名前>`、読み込みの検査は `claude plugin validate skills/<名前>`。
別セッションで試すときは、手順 2 の `--plugin-dir` に `skills/<名前>` を渡す。

| Mod | 何をするか |
|---|---|
| `bg-progress` | Claude が背景の Bash で始めた長い処理（モデルのダウンロード、ローカル LLM の一括の推論）を道具 `mcp__bg-progress__watch` で登録すると、入力欄の上に一本一行で何％、速さ、JST の終了時刻を出す。測る場所の大きさ（`du -sb`）か行数（`wc -l`）を 4 秒おきに測り、全体に届いたら完了の通知を出して外す。全体の前に背景タスクが終わったら「止まった」と出して外し、1 分増えなければ「停滞中」と出す。設計は `docs/superpowers/specs/2026-11-02-bg-progress-band-design.md` |
| `japanese-guard` | 最終回答と、ツールを呼ぶ前の報告が英語か中国語なら、同じターンのうちに日本語で書き直させる。最終回答は `classic.Stop` で block し、ツールの前の報告は `tool.call` でツールを差し戻す（1 行の前置きは見逃し、1 ターンに 2 回まで）。デスクトップアプリの「次の一手」の箱（`wrap_up`）も見る。上流 `minorun365/claude-code-japanese-guard`（Apache-2.0）の Python の Stop hook を移植したもので、移した時点の上流のコミットを `skills/japanese-guard/UPSTREAM` に記録する。上流が進むと、週 1 回の workflow（`.github/workflows/japanese-guard-upstream.yml`）が Claude に移植させて PR を開き、リーダーにレビューを頼む。クラウドへも配る。設計は `docs/superpowers/specs/2026-11-02-japanese-guard-mod-design.md` |
| `issue-link` | セッションに出てきた GitHub の Issue を、モードの表示の右（画面ではステータスラインの行の右端）に `#73 タイトルの先頭十文字` のリンクで出す。拾うのは、プロンプトの Issue の URL と `#<番号>`、`gh issue create` の出力の URL、`gh issue <動詞> <番号>` と `gh api repos/<owner>/<repo>/issues/<番号>` のコマンド。プロンプトの裸の `#<番号>` は GitHub に問い合わせて Issue と分かったときだけ出し、PR は出さない。新しく出てきたものを左に三つまで。Herdr の中では Claude Code が端末をリンク非対応とみなして URL を文字で並べるので、`linked/claude/settings.json` の `env` で `FORCE_HYPERLINK=1` を渡している。この値は Bash の子プロセスにも渡るので、Mod は Bash の結果から OSC 8 の囲みを外してからモデルへ返す。設計は `docs/superpowers/specs/2026-11-02-issue-link-design.md` |

リポジトリ直下に、プラグインが自動で拾うディレクトリ（`agents/`、`commands/`、`hooks/`、`bin/`、`.mcp.json` など）を足すと、手順 2 で余計なものまで読まれる。
本チェックアウトを main 以外へ切り替えると、全セッションのスキルがそのブランチの版になる。

移行済み WSL では開始・終了時のフックとユーザータイマーが同じ同期サービスを呼ぶ。記憶は専用の作業コピーで再送する。旧庫への移動や一括追加は行わない。[移行と復旧](docs/claude-code.md) を参照。

#### Codex と共有するスキル

Codex にも使わせるスキルは、Codex 用の写しを持たず、Claude 側の正本への symlink を `dot_codex/skills/symlink_<名前>.tmpl` に置く。
claude-private のスキルなら、中身は次の1行にする（今は `report-skills`）。

```
{{ .chezmoi.homeDir }}/.local/share/claude-private/skills/<名前>
```

`chezmoi apply` で `~/.codex/skills/<名前>` がその symlink になる。
Codex 0.171.0 が symlink の先を読むことは、`codex debug prompt-input` に正本の description が載ることで確かめた。
`~/.codex/skills/<名前>` に実ディレクトリの写しが残っているマシンでは、非対話の `chezmoi apply` は確認せずに写しを symlink に置き換える（使い捨ての置き場で確かめた）。写しに手で直した中身があれば、apply の前に正本へ移す。
claude-private を clone していないマシンでは、symlink は先の無いまま張られる。
Windows では `.chezmoiignore` が `~/.codex` を対象外にし、クラウドの `install-cloud.sh` も `dot_codex/` を配らない。

### ソースとターゲットの往復

`dot_claude/` 配下を Claude Code の Write/Edit で編集すると、PostToolUse フック `chezmoi-auto-apply.sh` が編集したファイルだけを反映する。
配布先は chezmoi の `status --source-path` で調べる。必要な新規フォルダだけを作成し、既存の親の権限や、ほかのファイルの変更には触れない。
反映先も変わっている、既存ファイルの適用履歴がない、削除になる、反映に失敗した、といった場合は担当に保留を知らせる。担当が差分を照合し、対象だけを反映する。
逆に `~/.claude/` 側の管理ファイルを直接編集すると、同じ hook が `chezmoi re-add` を促す。

`~/.claude/settings.json` だけは例外で、ソースの `linked/claude/settings.json` への symlink として配る（chezmoi 公式ガイド「外部から書き換えられる設定ファイル」の型）。
Claude Code は `/config` やプラグイン導入のたびにこのファイルをキー順を変えて書き戻すため、通常ファイルとして管理すると実体の変更が無くても毎回ドリフトになっていた。
symlink なら Claude Code の書き込みがそのままソースへ届き、chezmoi の比較も re-add も要らない。
キー順の揺れは `.gitattributes` の clean filter（`jq -S`、定義は `dot_gitconfig.tmpl`）が index 側で吸収するので、コミットの差分には実体の変更だけが出る。
ソースの置き場所を動かすと symlink が切れるので、`chezmoi` のソースディレクトリは既定の `~/.local/share/chezmoi` から動かさない。

### StatusLine

`linked/claude/settings.json` の `statusLine.command` は `bash ~/.claude/hooks/statusline-context-window.sh`。
このラッパーが context window の使用率をマーカーファイルへ書いてから、入力 JSON をそのまま `ccstatusline` へ流す。
表示内容は `dot_config/ccstatusline/settings.json` と同ディレクトリのスクリプト群。
`ccstatusline` 自体は `run_once_82` で pin 導入しており、バージョンを上げるときは pin を書き換えると `chezmoi apply` で再導入される。

### Memory Recall

対象発言を Cloudflare Workers AI（`@cf/baai/bge-m3`）で埋め込み、確認済みの現行内容と照合する。類似度 0.55 以上の上位 3 件までを提示し、訂正前のキャッシュは候補から外す。
`MEMORY.md` の行数制限で索引に載らないメモリも想起させるのが目的。
常駐プロセスなし、Python 標準ライブラリのみ、失敗時は注入なしの exit 0 で縮退する。

- 認証情報は別途管理。公開設定に含めない。
- 埋め込みキャッシュ: 各 memory ディレクトリ直下の `.embeddings.json`（破損時は自動再生成）
- ログ: `~/.claude/logs/memory-recall.log`（5MB で truncate）
- テスト: `dot_claude/hooks/tests/test_memory_recall.py`
- 設計と較正手順: 別の非公開リポジトリの `docs/superpowers/specs/2026-07-18-memory-semantic-recall-design.md` と `docs/superpowers/plans/2026-07-19-memory-semantic-recall.md`

テストは合成文と代替応答で行う。候補ゼロには閾値未達、更新保留、障害がある。ログと同期状態で切り分ける。

### 作業記録（判断と進行状態の source of truth）

[案件の記録と交代](dot_agents/record-policy.md) に従い、対象の新規案件は Backlog.md、進行中の旧案件は元の記録だけを更新。WSL の CLI と各製品の入口は別途確認する。PRTS は休眠中。登録・再連携は行わない。旧一覧と更新催促は停止し、圧縮後だけ訂正・中止の確認を促す。
- テスト: `dot_claude/hooks/tests/test_work_record_context.py`

### 開発を任せるときの Superpowers（WSL）

ソフトウェア開発・不具合修正に限って [作者の公式版](https://github.com/obra/superpowers) を使う。設計・計画の点検、技術選択、単独か分業かは担当に任せる。本人の許可範囲は変えない。規則はこのリポジトリで配り、製品のインストールと更新は担当が環境ごとに行う。スキル本体はここへ複製しない。

- Claude Code は[作者の公式マーケット](https://github.com/obra/superpowers#superpowers-marketplace)の `superpowers@superpowers-marketplace` だけを有効にする。起動フックの追加は不要。登録元は `obra/superpowers-marketplace`。移行時は設定と旧版を退避し、`claude plugin marketplace update superpowers-marketplace` で一覧を更新する。旧登録が残る場合は `claude plugin uninstall --scope user --keep-data superpowers@claude-plugins-official` を先に実行し、`claude plugin install --scope user superpowers@superpowers-marketplace` で導入する。Anthropic のマーケット自体は残す。
  - 作者側の取得先は特定のコミットに固定されていない。[マーケット単位の自動更新](https://code.claude.com/docs/en/plugins/install#turn-auto-update-on-or-off-for-a-marketplace)は既定のオフを維持する。担当が更新時に隔離先で公開タグと実体を照合し、`claude plugin update superpowers@superpowers-marketplace` 後も版と取得コミット、起動フック、単独の有効登録を再確認する。切り戻す場合もデータを保持して登録を入れ替え、旧版を確認する。
- Antigravity は `agy plugin install https://github.com/obra/superpowers` で導入し、`agy plugin list` で版と有効状態を確認する。個人規則は personal-harness から届く。
- Codex はこの WSL に限定するため、作者のタグをそのままユーザーのスキルとして読む。既存登録・同名ファイル・リンクがないことを確認し、`git clone --depth 1 --branch v7.1.0 https://github.com/obra/superpowers.git "$HOME/.local/share/superpowers"` で取得する。各 Codex のホーム（標準は `~/.codex`、独立した `CODEX_HOME` があればそちらも）で `AGENTS.md` の適用を確認し、`skills/superpowers` から `~/.local/share/superpowers/skills` の絶対パスへシンボリックリンクを一つ張る。共用の `~/.agents/skills` や同名のプラグインに重ねない。再配布後も各ホームで `codex debug prompt-input` に委任規則と同じ版のスキルが一組だけ出ることをローカルで確認する。出力そのものは公開しない。

版を替える前に変更履歴と有効な配布内容を照合する。隔離先で日常の依頼と小変更が重くならず、開発で必要な手順が読めることを確認する。旧版と旧規則を退避し、問題が出た製品だけ旧状態へ戻す。ほかの端末、クラウドへの自動導入は行わない。


[週次の更新確認と GitHub 誤投稿防止の配布手順](docs/agent-checks.md)に従う。予約・端末固有の設定・信頼記録は同期しない。

### 担当の選択と無人予約

WSL の Claude Code は通常の完了通知を優先する。必要な場合だけ、許可の範囲で統括が外部の状態を一度確認する。
担当は作業内容と権限から選び、利用枠の低下だけで自動的に切り替えない。
不足が見込まれる場合は製品の表示と契約を確認する。追加料金や無料リセットを無断で使わない。

- `linked/claude/settings.json` の `env.CLAUDE_CODE_DISABLE_CRON=1` で[セッション内予約](https://code.claude.com/docs/en/scheduled-tasks)を休眠させる。固定反復、自己調整の `/loop`、一度きりの予約と既存予約の発火にも影響する。Orca 側の既存予約や完了通知は維持する。
- 予約作成・入力時の `loop-guard.sh` とツール成功・失敗時の `usage-route.sh` は未登録。旧フックと単体試験は残す。使用量表示は従来どおり `statusline-context-window.sh` から ccstatusline と残量一覧に渡る。
- CodexBar の常駐と15分ごとの版確認は休眠。パッケージ、unit、更新処理の本体を保管する。`.chezmoiignore` は `87_codexbar-serve.sh` の実行を除外する。既に稼働中のサービスはこれだけでは止まらない。

別の端末で切り替える前にも、既存予約・再開時に戻る予約と CodexBar の他の利用先を確認する。
復帰時は新規予約を保留して、変更前の常駐・更新設定、フック登録と規則を組で戻す。利用枠の値と保護が有効なことを確かめてから予約を再開し、取消済みの予定を復活させない。

**Codex へ渡す。**
`dot_codex/executable_codex-delegate.sh`（配置先 `~/.codex/codex-delegate.sh`）が Codex への唯一の入口。

```zsh
~/.codex/codex-delegate.sh --repo <ワークツリー> -o <報告の書き出し先> <ブリーフのファイル>
# -m でモデル（既定 gpt-6.1-sol）、-e で effort（既定 medium）、--print-command で起動コマンドを出すだけ
```

ラッパーは次の3本をこの順に連結し、`-c developer_instructions=` で渡す。後ろほど優先される。

1. `~/.codex/delegation-contract.md`（ソースは `dot_codex/delegation-contract.md`）: 全リポジトリ共通の約束。範囲を変えない、詰まったら回避せず止まって報告する、完了を宣言しない、コミットしない、キャッシュとログを作業ディレクトリの外へ書かない、報告の形
2. リポジトリの `AGENTS.md`（無くてよい）
3. リポジトリの `AGENTS.delegate.md`（無くてよい。委譲のときだけ効かせたい規約）

起動には `--ignore-user-config` と `-c project_doc_max_bytes=0` を必ず付ける。
前者は対話用の Codex の設定（`~/.codex/config.toml` など）を混ぜないため、後者は Codex 自身に AGENTS.md を読ませず二重に入るのを防ぐため。
ブリーフは stdin で渡す。
契約が無いと止まるので、契約を消したり名前を変えたりしたら、ラッパーの `CONTRACT` も合わせる。

Codex は最終メッセージを、状態（`DONE` / `DONE_WITH_CONCERNS` / `BLOCKED` / `NEEDS_CONTEXT`）と、変更したファイル、実行した検査、仕様との食い違い、確かめていないことの4つの見出しで返す。
`-o` で書き出したこの報告は判定の材料で、完了の根拠にはしない。
Codex のサンドボックスはソケットを使うテストを止めることがあり、ワークツリーの `.git` へ書けないので、全件テストとコミットは Claude が持つ。

動作確認:

```zsh
~/.codex/codex-delegate-selfcheck.sh                 # ラッパーの判定（契約が無いと止まる、連結の順など）
~/.codex/codex-delegate.sh --print-command <brief>   # 実際に渡る指示の中身を見る
```

#### 対話の継続と子のモデル選択

通常の対話では会話の使用率が40%・60%を越えた時の定型通知を止めた。使用量の表示は残す。
移る時機は本人が決める。引継ぎには既存の案件の正本を使い、訂正・中止、判断の変更、未完了を保存し、再開時に照合する。提案や要約から承認を補わない。

子の起動時に model 欄が空という理由だけで拒否しない。通常は製品・役割の確認済みの設定に任せる。
指定や費用制約がある場合、大量の並列作業や高負荷の設定の引継ぎは、モデルと推論強度の実効値を確認する。
別セッションの起動や自動再開を新しい承認として扱わない。

`chat-context-guard.sh` と `guard-agent-model-unspecified.sh` は未登録のまま本体と試験を保全する。
再配布時は `dot_claude/hooks/settings-wiring.bats` で休眠したフックの未登録と予約停止・表示の設定を、`chezmoiignore.bats` で常駐の自動起動が戻らないことを確認する。

#### Orca が手元に書く設定

Orca は、`~/.claude/settings.json` に Claude Code のフック（`~/.orca/agent-hooks/` を呼ぶ物。エージェントの状態を Orca へ知らせる）を、`~/.claude/keybindings.json` に `ctrl+alt+g`（Orca のチャット画面）を書く。
ソースに無いと `chezmoi apply` で消えるので、`linked/claude/settings.json` と `dot_claude/keybindings.json` に取り込んである。手で直さず、Orca を上げて書き換わったら取り込み直す。
`env` の `CLAUDE_CODE_ENABLE_TODO_TOOLS` は残す。長時間の処理や並行作業で Claude Code のタスクを使い、同じ目的の各手順に同じ短い `metadata.goal` を付ける。ツールの呼出回数や手順数を条件にしない。
次の作業のカードは希望時だけ。必要な判断、待機の理由、失敗や復旧の案内は会話で伝える。任意のカードは応答末尾の `next` フェンスに label、prompt、reason のある JSON 配列を1行で書く。Orca の Milestone と端末の Mod は残す。
起動時の指示も本人版 Milestone（wsl-host）で合わせる。旧会話には以前の指示が残り得る。個別設定や Remote Control を使っている会話を一括で再起動しない。

### クラウドセッション（Claude Code on the web）

クラウドのコンテナは手元の `~/.claude` を読まない（公式: https://code.claude.com/docs/en/cloud-environments#what-carries-over-from-your-setup ）。
そこで、クラウド環境の Setup script（セッションのタイトルバーの環境メニュー → Edit → Setup script）で `install-cloud.sh` を走らせ、環境に依存しない部分だけを `~/.claude` へ写す。

```sh
curl -fsSL https://raw.githubusercontent.com/haoblackj/dotfiles/main/install-cloud.sh | bash
```

Setup script はリポジトリではなく環境ごとの設定なので、どのリポジトリのセッションでも、この環境を選べば効く。
クラウドでは専用の配布スクリプトを使い、端末固有のリンクや非公開庫を配らない。

| 対象 | クラウドへ | 理由 |
|---|---|---|
| `dot_claude/CLAUDE.md` / `agents/` / `rules/` / `output-styles/` | 配る | 環境に依存しない。WSL 前提の記述は、クラウド専用の `cloud-rules/cloud-session.md` で読み替える |
| `cloud-rules/cloud-session.md` | 配る（クラウドだけ） | `install-cloud.sh` が `~/.claude/rules/cloud-session.md` へ配置。ローカルの chezmoi は `.chezmoiignore` で除外する |
| settings.json の `outputStyle` / `language` / `spinnerVerbs` | 配る | 既存の `~/.claude/settings.json` があればキー単位でマージ |
| settings.json の `effortLevel` | 配らない（手元でも持たない） | ユーザー設定の最上位の `effortLevel` は Opus 5.5 以降のモデルで無視される（公式の settings reference）。モデルの既定値（Opus 5.5 / Sonnet 5.5 は `medium`）に任せる |
| `.chezmoiexternal.toml` のうち `.claude/` 配下の git-repo external（`book-to-skill`） | 配る | 公開リポジトリなので認証なしで clone できる |
| `dot_claude/external-skills.txt` の取り方が `skills` で追加の値が `cloud` の行（`yomiyasu`） | 配る | GitHub の owner/repo の既定のブランチの最新を浅く clone し、`skills/<名前>/`（無ければ `.agents/skills/<名前>/`）を `~/.claude/skills/<名前>/` へ写す。クラウドには skills CLI の記録が要らないので写しで足りる |
| リポジトリ直下の `skills/<名前>/`（公開の自作スキル） | 配る | 実体を `~/.claude/skills/<名前>/` へ写す。`SKILL.md` を持たないディレクトリは写さない。写したスキルがクラウドのセッションのスキル一覧に出ることは、`research-design` で確かめた（dotfiles#48） |
| リポジトリ直下の `skills/bg-progress/`（Mod） | 配らない | `SKILL.md` を持たないので `install-cloud.sh` が写さない。クラウドでは背景で長いダウンロードや推論を回すことがほぼ無く、帯を出す入力欄も手元の端末とは違う |
| リポジトリ直下の `skills/issue-link/`（Mod） | 配らない | `SKILL.md` を持たないので `install-cloud.sh` が写さない。クラウドの画面は Herdr の端末ではなく、`FORCE_HYPERLINK` の前提も違う |
| memory / 機密スキル（claude-private） | 配らない | 認証が要る。公開/非公開の境界を広げない。memory はパス名が手元と違い（`-home-user-<repo>`）、そもそも対応しない |
| リポジトリ直下の `skills/japanese-guard/`（Mod） | 配る | `install-cloud.sh` の `CLOUD_MODS` に挙げてあるので、`SKILL.md` が無くても `~/.claude/skills/japanese-guard/` へ写す。クラウドのコンテナで Mod が読み込まれ、`classic.Stop` の block が効くことは確かめた（dotfiles#79）。ただし、起動の直後は hooks module の段階公開の切り替えを受け取るまで読み込まれず、それより先に始まった最初のターンは守られない |
| hooks / statusLine / keybindings | 配らない | herdr・chezmoi・rtk・Cloudflare のトークンなど手元の道具に依存する。Web にはステータスラインもキーバインドも無い。`CLOUD_HOOK_COMMANDS`（クラウドへも配る Stop hook）はいま空 |
| `permissions` | 配らない | `deny` の `rm` を持ち込むと、`trash-put` の無いクラウドで削除の手段が無くなる。`defaultMode` はセッション側で決まる |
| プラグイン（`enabledPlugins`） | 配らない | クラウドは settings 経由のプラグインを入れない（公式）。codex は CLI 自体が無い |

#### install-cloud.sh のメンテナンス

- `dot_claude/` に何かを足したら、クラウドへ配るかをこの表で決める。配るなら `install-cloud.sh` の `COPY_ITEMS`（ディレクトリやファイル）か `SETTINGS_KEYS`（settings のキー）に足し、この表と `install-cloud.bats` を合わせる。
- `COPY_ITEMS` はそのまま写すので、chezmoi の属性つきの名前（`executable_` / `dot_` / `*.tmpl` など）は入れられない。混ざるとスクリプトが警告を出す。
- `dot_claude/CLAUDE.md` に手元専用の道具（chezmoi / herdr / codex / memory など）を前提にした節を足したら、`cloud-rules/cloud-session.md` にも読み替えを足す。
- `.chezmoiexternal.toml` で `.claude/` 配下に足した `type = "git-repo"` の external と、`.claude/hooks/` 配下に足した `type = "file"` の external は自動で配られる（`archive` とそれ以外の `file` は飛ばし、`clone.args` などのオプションは読まない）。
- クラウドへも配る hook を足すときは、本体を `.claude/hooks/` 配下の file external にし、command を `install-cloud.sh` の `CLOUD_HOOK_COMMANDS` に足す（今は `hooks.Stop` だけを扱う）。非公開のものを `.claude/` 配下の external にしない（認証なしの clone が失敗するうえ、境界を越える）。
- クラウドへも配りたい第三者の公開スキルは、`dot_claude/external-skills.txt` の `skills` の行の末尾に `cloud` を付ける。clone の失敗や `SKILL.md` が見つからないときは、既存のものを残して飛ばす。
- `skills/` に足したスキルは、`install-cloud.sh` が自動で写す。非公開のスキルを `skills/` に置かない（公開リポジトリなので境界を越える）。
- `skills/` に足した Mod（`SKILL.md` が無く `.claude-plugin/plugin.json` があるもの）は写さない。クラウドへも配るなら `install-cloud.sh` の `CLOUD_MODS` に名前を足し、この表と `install-cloud.bats` を合わせる。
- 反映の遅れ: Setup script の結果はスナップショットとしてキャッシュされ、作り直されるのは約 7 日ごとか Setup script を書き換えたとき。dotfiles の変更をすぐ届けたいときは、Setup script のコメント（例: `# rev 2026-09-30`）を書き換える。
- 取得に失敗しても exit 0 で抜ける（環境のセットアップ全体を落とさない）。効いていないと感じたら、セッションの Setup script のログに出る `[install-cloud]` の行を見る。
- 手元で走らせると chezmoi 管理の `~/.claude` を上書きしうるので、`~/.claude/settings.json` が symlink、chezmoi のソースがある、chezmoi が PATH にある、のどれかなら何もせず exit 1 で抜ける。
- テスト: `bats install-cloud.bats`（pre-push の bats に含まれる）。ブランチを試すときは、raw URL のブランチ名と `DOTFILES_REF` の両方を合わせ、変数は `bash` の側に渡す（`DOTFILES_REF=x curl ...` と書くと curl にしか渡らず、main が配られる）。

  ```sh
  curl -fsSL https://raw.githubusercontent.com/haoblackj/dotfiles/<branch>/install-cloud.sh | DOTFILES_REF=<branch> bash
  ```

## herdr

`run_once_80`（本体）、`run_onchange_83_external-skills`（agent skill。本体の `herdr --skill` の出力を書く）、`run_once_84`（プラグイン: reviewr、herdr-plus、command-palette、equalize-splits、file-viewer、hunk、ローカルの open-project）、`run_once_86`（Claude Code 統合 hook）で自動導入される。
キーバインドは `dot_config/herdr/config.toml` の `[[keys.command]]`（`prefix+a` でコマンドパレット、`prefix+s` / `prefix+d` で分割して Claude Code 起動など）。

ローカルの `open-github`（`prefix+g` でブランチ名の Issue と PR を開く）は撤去し、Mod の `issue-link` に置き換えた。
ファイルは `.chezmoiremove` で消えるが、Herdr に link した登録は残るので、入れていたマシンでは一度 `herdr plugin unlink local.open-github` を打つ。

チートシート:

- 恒久コピー: [`docs/herdr-cheatsheet.html`](docs/herdr-cheatsheet.html)（ブラウザで直接開ける単体 HTML）
- ライブ版（検索 UI 付き）: https://claude.ai/code/artifact/d13eca3b-71cc-40e5-a62b-1b897aa6c4c9（claude.ai Artifact。長期保持を保証する公式記述は未確認）

## このリポジトリを直すとき

- ホーム側を編集したら `chezmoi re-add <file>` でソースへ取り込み、ソース側を編集したら `chezmoi apply` で配る。zsh 起動時にドリフト検知が走り、どちらが要るかを案内する。
- run_once スクリプトの書き方は `.claude/rules/run_once.md`。
- hook の単体テストは bats（`dot_claude/hooks/*.bats`）、`memory_recall.py` は pytest。`pre-commit install` 後は shellcheck が pre-commit、テストが pre-push で回る。
- 作業中に見つけた無関係なバグは `ideas/bugs/` に書き置く（ホームへは配らない）。

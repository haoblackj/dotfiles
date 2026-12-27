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
| systemd user unit | `dot_config/systemd/user/` | Bitwarden SSH agent ブリッジ、herdr の umask override、CodexBar の usage サーバー（`codexbar-serve`）と、brew upgrade の後にそれを再起動するタイマー（`codexbar-serve-refresh`） |
| その他 `~/.config` | `dot_config/{herdr,nvim,lazygit,rtk,ccstatusline,fontconfig}` | |
| Windows 側 | `dot_wslconfig.tmpl` / `dot_config/{komorebi,whkd,yasb,glazewm,scoop}` / `dot_glzr/` / `AppData/` / `*.bat.tmpl` | Windows ネイティブの chezmoi が配る。下記「Windows 側」 |
| Claude Code（クラウド） | `install-cloud.sh` | Claude Code on the web の Setup script から呼ぶ。下記「クラウドセッション」 |
| 非公開データ | `.chezmoiexternal.toml` → `~/.local/share/claude-private` | memory と機密スキル。private repo `haoblackj/claude-private` |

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

chezmoi はターゲットをパス順に処理するので、`.local/share/claude-private`（private repo の clone）が `10_*.sh` 以降のスクリプトより先に来る。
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

`.chezmoiexternal.toml` の 2 つが clone される。

- `~/.claude/skills/book-to-skill`（公開スキル。upstream 追従。認証不要）
- `~/.local/share/claude-private`（memory と機密スキル）

private repo の clone は `.gitconfig` の credential helper 経由で `gh` を呼ぶ。
再起動前のブートストラップシェルは `gh`（brew 導入）が PATH に無く、helper が `gh: not found` で失敗して `Username for 'https://github.com':` を聞かれるので、必ず手順 3 の再起動を済ませてから行う（急ぐなら `eval "$(/home/linuxbrew/.linuxbrew/bin/brew shellenv)"` で `gh` を PATH に載せてから）。

### 5. 確認

```sh
systemctl --user status bitwarden-ssh-agent
ssh-add -l
~/.claude/hooks/claude-private-sync.sh pull
ls -la ~/.claude/projects/*/memory ~/.claude/skills
```

`bitwarden-ssh-agent` が active なら socat ブリッジが立っている。`ssh-add -l` に鍵が並べば Windows 側の Bitwarden まで通っている。`claude-private-sync.sh pull` は memory/skills の symlink を張る（`claude` の SessionStart と同じ処理）。

claude-private の repo 本体は chezmoi の external（`.chezmoiexternal.toml`）が `~/.local/share/claude-private` へ clone/pull する。このフックが担うのは、そこへ張る symlink の生成（`~/.claude/projects/<proj>/memory` と機密スキル）で、chezmoi はやらない。フック内の pull は ff-only の念のための同期。symlink の確認はこのフックを直接叩く。`claude` をホーム直下で起動すると、ホーム全体が 1 プロジェクト扱いになって `~/.claude/projects/` にホーム dir のエントリができるため、確認目的では開かない。実際に Claude Code を使うときは対象リポジトリへ `cd` してから起動する。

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
| `run_onchange_after_87_codexbar-serve` | `codexbar-serve`（利用枠の JSON を返す常駐。`usage-route.sh` が読む）の enable と restart、`codexbar-serve-refresh.timer` の enable。unit を変えたら再実行 |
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
memory と機密スキル（自作改変分を含む）は private repo `claude-private` に置き、`~/.local/share/claude-private` へ clone したものを hook が `~/.claude/` へ symlink する。
`book-to-skill` だけは公開スキルなので git external で upstream から直接 clone する。
外部のメンテナが作るほかの公開スキルは、下の「外から取ってくるスキル」の宣言で上流から入れ、claude-private に置かない。

#### 外から取ってくるスキル

上流のリポジトリや npm のパッケージから入れるスキルは、`dot_claude/external-skills.txt`（配置先は `~/.claude/external-skills.txt`）に 1 行ずつ「名前 取り方 取得元 [追加の値]」で宣言する（dotfiles#90、設計は `docs/superpowers/specs/2026-11-13-external-skills-design.md`）。
取り方は `skills`（GitHub の owner/repo から skills CLI で `claude-code` と `codex` へ入れる）、`herdr`（入っている本体の `herdr --skill` の出力を正本にする）、`rea`（npm の `rea-agents` の指定の版からスキルを写し、MCP の登録 `rea` を同じ版にする）の三つ。
実体は `~/.agents/skills/<名前>` に置き、`~/.claude/skills/<名前>` はそこへのリンクになる。

- `run_onchange_83_external-skills.sh.tmpl` が、宣言かスクリプトが変わった apply で `external-skills install` を走らせる。`~/.claude/skills/<名前>` に `~/.agents` 以外の物（実体のディレクトリや claude-private への生きたリンク）があれば触らずに失敗にするので、外してから apply し直す。
- 最新へ上げるときは `external-skills update` を打つ。プラグインの目録と、マーケットプレイスから入れた全プラグインも更新する（`--plugin-dir` や `~/.claude/skills/` から読むプラグインは対象外）。`rea` の版を上げたときは chezmoi のソースの宣言を書き換えるので、コミットする。
- 同期フックの `migrate_new` は宣言の名前を取り込まない。`ensure_symlinks` は claude-private の中を指して先の無いリンクを消すので、claude-private からスキルを外すと、ほかの機械のリンクも次のセッションの開始で消える。
- Claude.ai から同期されるスキル（`~/.claude/skills/synced/`）は、`settings.json` の `syncClaudeAiSkills: false` で止めてある。同期フックは `synced` とドットで始まる名前（`.trash`）も取り込まない。

#### 公開の自作スキル

自作スキルは原則公開とし、リポジトリ直下の `skills/<名前>/SKILL.md` に置く（dotfiles#48）。
著作権に触れるものや私的な内容のものは claude-private に置く。

スキルごとに `dot_claude/skills/symlink_<名前>.tmpl` を置き、中身を次の1行にする。

```
{{ .chezmoi.sourceDir }}/skills/<名前>
```

`chezmoi apply` で `~/.claude/skills/<名前>` が本チェックアウトの `skills/<名前>` への symlink になる。
symlink なので、同期フックの `migrate_new` は claude-private へ吸い込まない。
名前は `~/.claude/skills/` に既にある名前と重ならないものにする。claude-private のスキルと重なると、同期フックと chezmoi のうち先に張った側が残る。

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

同期は `dot_claude/hooks/executable_claude-private-sync.sh` が担う。

| タイミング | 動作 |
|---|---|
| SessionStart | `git pull --ff-only` と symlink の確認 |
| Stop | 新しく生えた実ディレクトリの memory / skills を private repo へ移して commit と push（自動コミットの対象は memory 配下のみ） |

他マシンの memory やスキルを取り込む手順、マージ衝突の解消手順は `docs/claude-code.md`。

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

`dot_claude/` 配下を Claude Code の Write/Edit で編集すると、PostToolUse hook `chezmoi-auto-apply.sh` が `chezmoi apply ~/.claude/` を走らせる。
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

発言のたびに `UserPromptSubmit` hook `dot_claude/hooks/memory_recall.py` が Cloudflare Workers AI（`@cf/baai/bge-m3`）で発言を埋め込み、プロジェクトの auto-memory 全ファイルの埋め込みキャッシュと内積比較して、類似度 0.55 以上の上位 3 件を「パスと一行説明」でコンテキストへ注入する。
`MEMORY.md` の行数制限で索引に載らないメモリも想起させるのが目的。
常駐プロセスなし、Python 標準ライブラリのみ、失敗時は注入なしの exit 0 で縮退する。

- secrets: `~/.local/share/claude-private/secrets/cloudflare-workers-ai-token`（`CF_ACCOUNT_ID` / `CF_API_TOKEN` の 2 行、chmod 600。claude-private の clone で届く）
- 埋め込みキャッシュ: 各 memory ディレクトリ直下の `.embeddings.json`（破損時は自動再生成）
- ログ: `~/.claude/logs/memory-recall.log`（5MB で truncate）
- テスト: `dot_claude/hooks/tests/test_memory_recall.py`
- 設計と較正手順: 別の非公開リポジトリの `docs/superpowers/specs/2026-07-18-memory-semantic-recall-design.md` と `docs/superpowers/plans/2026-07-19-memory-semantic-recall.md`

トークンを再発行するときは Cloudflare ダッシュボードのカスタムトークン（権限: アカウント / Workers AI / 編集）で作り直し、上記の secrets ファイルを更新する。

動作確認:

```zsh
echo '{"prompt": "背が高い人に合う家具を探したい"}' | \
  MEMORY_RECALL_DIR=$HOME/.claude/projects/<プロジェクトのフォルダ名>/memory \
  python3 ~/.claude/hooks/memory_recall.py
```

1 件注入されれば動いている。空なら `memory-recall.log` を見る。

### 作業記録（判断と進行状態の source of truth）

判断と進行状態は、作業するリポジトリの `docs/work/<作業名>.md`（作業記録）に Claude が書き、git で管理して GitHub へ push する（決定は #86）。
ChatGPT からも GitHub のリポジトリを通じて読める。
issue と PR は議論とレビューに使い、状態は持たせない。auto memory は補助の教訓の置き場で、決定の source of truth にしない。

- 書き方: [`skills/work-record/SKILL.md`](skills/work-record/SKILL.md)。目的、いまの方針、判明した事実、判断の経緯（採用、棄却、変更を一件ずつ、状態つき）、いまの作業となぜ、済んだこと、残っていること、次に Claude がすること、リーダーに決めてほしいこと、参照。
- 作業記録は GitHub に載るので会話の原文を写さず、`prts quote` で確かめた出典（`端末からの入力（会話 <8 桁>、<日時>、発言 <8 桁>）`。発言は会話の記録の行の ID で、同じ分のほかの入力と分ける）か `PRTS の指摘（望み <id>、<指摘 id>）` と、要旨（Claude の要約）を書く。原文は手元の PRTS が、出典が指す発言の全文を出典の行の下に出す。公開リポジトリの記録には、非公開のリポジトリや作業の名前とそこで起きたことも書かず一般化する（グローバルの CLAUDE.md の「指示範囲の厳守」）。端末からの入力と PRTS の指摘はリーダーの入力として扱い、記録には「リーダーが打った」とは書かない（信頼の範囲と残る危険は `docs/superpowers/specs/2026-11-20-practical-trust-design.md` の 3 節、分類の仕方は prts の `docs/operations.md`）。
- 優先の順: 安全と権限の決まり（指示範囲の厳守、本番データの保護、GitHub を含む外への書き込みの制限、環境の境界（WSL/Windows）、chezmoi の扱い、破壊的な操作）、いまの会話でのリーダーの指示、作業記録の有効な判断（出どころが端末からの入力の物）、CLAUDE.md の一般の決まり、作業記録のうち Claude の技術の判断、そのほか（memory、issue、圧縮の要約）。記録はいまの指示を覆さない。
- 読み戻し: `dot_claude/hooks/executable_work-record-context.py` が SessionStart（startup、resume、clear、compact）で、今のリポジトリとそのワークツリーの開いている記録の一覧（題、状態、次の一手、決めてほしいことの件数、場所）だけを差し込む。本文は Claude が要るときに読む。圧縮のあとには、一つ前の圧縮の境目（無ければ会話の始め）より後の端末からの入力（queued_command、Claude の候補を選んだ入力を含む。新しい 8 件、各 400 文字まで。省いたら件数と `prts candidates --session <id>` を示す）を「端末からの入力（リーダーの入力として扱う）」として原文で添え（手元のコンテキストだけで、記録には写さない）、要約に溶けた新しい指示を古い記録が覆さないようにする。
- 書き忘れの合図: 同じフックが UserPromptSubmit で、開いている記録の最後のコミットが HEAD のコミットより古く、記録に未コミットの変更が無いときに一度だけ知らせる。
- 引き継ぎ: Orca の公式スキル `orca-cli` で新しいセッションを立てるとき、作業記録のパスを渡して引き継ぎ先に読ませる。
- 状況の説明: prts の Stop フックが、前書きの `wish:` で記録を望みに結び、望みの画面に記録の中身を出す（prts のリポジトリの `docs/dashboard-contract.md`）。
- テスト: `dot_claude/hooks/tests/test_work_record_context.py`

### Codex への退避（利用枠の見張りと委譲）

平常は Claude が実装する。
Claude の利用枠が逼迫し、Codex に余裕があるときだけ、実装の単位を Codex へ退避する（決定は haoblackj/dotfiles#34）。
仕組みは「枠を読む」「振り先を知らせる」「Codex へ渡す」の3段に分かれる。

```
codexbar-serve（systemd の常駐）
  │  Claude と Codex の 5時間枠、週枠、ペースを JSON で返す（127.0.0.1:8080）
  ▼
usage-route.sh（PostToolUse / PostToolUseFailure、全ツール）
  │  振り先 normal / offload / lean / stop を決め、変わったときだけ親の Claude に知らせる
  ▼  offload のとき
Claude がブリーフを書いて ~/.codex/codex-delegate.sh へ渡す
  │  委譲契約 + リポジトリの AGENTS.md + AGENTS.delegate.md を連結して codex exec を起動
  ▼
Codex が実装し、決まった形で報告する → Claude が差分を読み、全件テスト、コミット、レビュー
```

**枠を読む。**
値とペースの計算は既製品の [CodexBar](https://github.com/steipete/CodexBar) に任せる。
`codexbar serve` を `dot_config/systemd/user/codexbar-serve.service` で常駐させ、キャッシュも serve 側が持つ。
Claude の値は OAuth でしか取れないので、`~/.config/codexbar/config.json` で Claude の `source` を `oauth` に固定している。

**振り先を知らせる。**
`dot_claude/hooks/executable_usage-route.sh` がツール呼び出しのたびに serve を読み、4つの振り先を決める。

| 振り先 | 条件 | Claude の動き |
|---|---|---|
| normal | Claude に余裕 | Claude が実装する（知らせない） |
| offload | Claude が逼迫、Codex に余裕 | これから着手する実装の単位を `codex-delegate.sh` へ渡す |
| lean | Claude が逼迫、Codex も逼迫か読めない | 退避せず、着手中の単位を仕上げる |
| stop | Claude が尽きる手前 | 作業記録を今に合わせてコミットしてターンを終える |

しきい値と、入りと出を分ける判定は、スクリプト冒頭のコメントにある。
知らせるだけで、ツールの呼び出しを打ち切りはしない。
serve に届かないときは黙って何もしない。
サブエージェントのツール呼び出しでは判定しない（知らせが親に届かなくなるため）。
状態は `${TMPDIR}/claude-usage-route/<session_id>`、遷移の履歴は `~/.local/state/claude-usage-route/transitions.log` に残る。
Claude がどう動くかの規律は、グローバルの `dot_claude/CLAUDE.md`「委譲と情報の流通」にある。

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
curl -s 'http://127.0.0.1:8080/usage?provider=both' | jq .   # serve が値を返すか
```

フックのテストは `dot_claude/hooks/usage-route.bats`。
クラウドセッションには Codex も CodexBar も無いので、この仕組みは手元の WSL でだけ動く。

**ループ（/loop）の見張り。**
`dot_claude/hooks/executable_loop-guard.sh`（PreToolUse の `ScheduleWakeup` と `CronCreate`、UserPromptSubmit）が、ループの次の予約を見張る（決定は haoblackj/dotfiles#69）。
値は自分では測らず、`usage-route.sh` の振り先と、`statusline-context-window.sh` が書くコンテキストのマーカーを読む。

| 状態 | 予約への判定 |
|---|---|
| 下の stop と二段目に当たらないとき | 繰り返しの `CronCreate`（固定間隔のループ）を deny し、自己ペースの `/loop` へ回させる。一度きりは通す |
| 振り先が stop | 止める以外の予約と新しいループを deny（一度きりの `CronCreate` も）。状態を書いてループを止めさせる |
| コンテキストが二段目（1M の窓で 400K、使用率 75%） | 予約と新しいループを deny（一度きりの `CronCreate` も）。状態を書き、Orca の新しいターミナルへ引き継がせる |
| コンテキストが一段目（1M の窓で 300K、使用率 50%） | 予約を一度だけ deny し、作業記録を今に合わせさせる |
| 振り先が offload か lean | 間隔が 20 分より短い予約を deny |

判定は上の表の順で、先に当たったものだけが効く。
通した予約の prompt を覚えておき、同じ prompt の発火（UserPromptSubmit）には、コンテキストの二段目と一段目をその回の作業の前に知らせる（一段目は一度だけ）。
固定間隔のループは発火をフックから止められないので、既定で作らせない。`LOOP_GUARD_ALLOW_RECURRING_CRON=1` で許したときだけ、発火に振り先（stop、逼迫）の知らせも入れる。振り先のファイルはツールを呼んだときにしか書き換わらず、発火の時点では古いことがあるため、自己ペースのループでは予約の時点の判定に任せる。
二段目の引き継ぎは、Orca の公式スキル `orca-cli` の手順で、同じワークスペースに新しい Claude Code のターミナルを立てて行わせる。

コンテキストの閾値は `CONTEXT_GUARD_*`、逼迫の間隔と固定間隔の許可は `LOOP_GUARD_*` の環境変数で差し替えられ、deny と知らせは `~/.local/state/claude-loop-guard/decisions.log` に残る。
テストは `dot_claude/hooks/loop-guard.bats`。

#### ループ以外の対話セッションの見張り

`dot_claude/hooks/executable_chat-context-guard.sh`（UserPromptSubmit）が、コンテキストが大きくなったことを、応答の最後にリーダーへ一言知らせるよう指示する。
Claude からは引き継がず、ターンも止めない。
移る時機はリーダーが決め、「移って」「新しいセッションへ移って」と言われたときだけ、`orca-cli` スキルの引き継ぎ（handoff）の手順で新しいセッションへ移る（決定は haoblackj/dotfiles#87。#73 の「40% で自分から引き継ぐ」を置き換えた）。

| コンテキスト | 知らせ |
|---|---|
| 使用率 40% | 依頼はいつもどおり進め、応答の最後に一言知らせる |
| 使用率 60% | 同じ知らせを、予備の閾値としてもう一度出す |

窓の大きさによらず使用率で判定する。
どちらも一度だけ出し、40% を下回ったら次に越えたときにまた出す。
知らせは大きさの事実を一文で伝えさせるだけで、移ることや `/clear` を勧める文は添えさせない。決まった勧めの文を添えさせていた頃、リーダーが移り方が決まっていないと退けた直後に、知らせを受けた Claude が同じ勧めを繰り返した（#86）。
ループの予約を通したことのあるセッションと、`/loop` で始まる prompt では何もしない（ループは上の `loop-guard.sh` が受け持つ）。
閾値の計算とループのセッションの判定は、両方のフックが `source` する `dot_claude/hooks/context-level.sh` にある。
対話の閾値は `CONTEXT_GUARD_CHAT_HANDOFF_PCT` と `CONTEXT_GUARD_CHAT_URGENT_PCT` で差し替えられ、ループの 50% / 75% と 300K / 400K は変えない。
知らせは `~/.local/state/claude-chat-context-guard/decisions.log` に残る。

引き継ぐ状態は、作業記録（下の「作業記録」）を今に合わせてコミットしたもので、引き継ぎのための別のファイルや issue のコメントは書かない。
引き継ぎ先は、作業記録の「判断の経緯」で状態が有効の物を過去の判断として読み、食い違ったときは CLAUDE.md の「作業記録」の優先の順に従う。「リーダーに決めてほしいこと」の Claude の案は答えが出るまで決定として扱わない。案が決めたこととして渡り、引き継いだ先が形にしてリーダーに断られたことがあるため（#86 の試し）。

テストは `dot_claude/hooks/chat-context-guard.bats` と `dot_claude/hooks/settings-wiring.bats`。
`bats dot_claude/hooks/` で、ループ側を含めて確かめる。

#### Orca が手元に書く設定

Orca は、`~/.claude/settings.json` に Claude Code のフック（`~/.orca/agent-hooks/` を呼ぶ物。エージェントの状態を Orca へ知らせる）を、`~/.claude/keybindings.json` に `ctrl+alt+g`（Orca のチャット画面）を書く。
ソースに無いと `chezmoi apply` で消えるので、`linked/claude/settings.json` と `dot_claude/keybindings.json` に取り込んである。手で直さず、Orca を上げて書き換わったら取り込み直す。
`env` の `CLAUDE_CODE_ENABLE_TODO_TOOLS` と CLAUDE.md の「Orca のサイドバーへのタスク」は、Orca のプラグイン Milestone がタスクの進捗のカードを出すための物。
次の作業の候補（`next` のブロック）の決まりは、Orca の外でも Claude Code の Mod が読んで帯のボタンにするので、CLAUDE.md の「コミュニケーション」の節に置いてある。

### クラウドセッション（Claude Code on the web）

クラウドのコンテナは手元の `~/.claude` を読まない（公式: https://code.claude.com/docs/en/cloud-environments#what-carries-over-from-your-setup ）。
そこで、クラウド環境の Setup script（セッションのタイトルバーの環境メニュー → Edit → Setup script）で `install-cloud.sh` を走らせ、環境に依存しない部分だけを `~/.claude` へ写す。

```sh
curl -fsSL https://raw.githubusercontent.com/haoblackj/dotfiles/main/install-cloud.sh | bash
```

Setup script はリポジトリではなく環境ごとの設定なので、どのリポジトリのセッションでも、この環境を選べば効く。
chezmoi は使わない（`.chezmoi.toml.tmpl` が powershell か対話を要し、external の claude-private が認証を要するため）。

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

#!/usr/bin/env python3
"""Antigravity の gh / git push 実行時に penguinex-agent[bot] の GH_TOKEN を安全注入するフック。

トークン文字列を CommandLine へ直書きせず（トランスクリプトへの平文残留を防止）、実行時に
~/.claude/hooks/gh-bot-token.sh token を評価するシェル関数を先頭に定義し、gh と git push を
実行する単純コマンドだけをその関数で包む（overwrite で CommandLine を書き換える）。

設計（2026-12-21 の Codex 監査 High 4 を受けた作り直し）:
  - 判定はシェルの字句解析で行う。コメント、クォート、ヒアドキュメントの本文は命令として
    扱わず、;、&&、||、|、改行、( )、$( )、` ` をコマンドの境界として分ける。
    command、env、exec、nice、nohup、timeout、stdbuf、xargs、time を越えて実行される
    プログラムを見て、gh そのもの（gh-helper などは別物）か、git のグローバルオプションを
    越えた最初のサブコマンドが push のときだけ包む。sh -c、bash -c、eval の文字列は
    中身を同じ規則で解析し、中に gh か git push があれば外側のコマンドを包む。
  - 明示の opt-out（env -u GH_TOKEN、unset GH_TOKEN、GH_TOKEN=... の実代入、
    export GH_TOKEN 等）が一つでもあれば、CommandLine 全体を書き換えない。
  - GH_TOKEN は包んだコマンドの環境にだけ入る。関数はサブシェル ( ) で書くので、
    token を入れた変数も呼び出し元のシェルに残らない（bash、dash、zsh で実測）。
  - token の取得に失敗したら、包んだコマンドを走らせずに stderr へ理由を出して 1 で返す。
    本人（haoblackj）のアカウントへは切り替えない。
  - 字句解析できないコマンド（case 文など）に gh か push の語があれば、局所化できないので
    deny して書き直しを求める。
  - 鍵か age の identity が無い環境では、従来どおり何もしない（本人のアカウントで動く）。
"""

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

BOT_SCRIPT = Path(os.path.expanduser("~/.claude/hooks/gh-bot-token.sh"))
KEY_AGE = Path(
    os.environ.get(
        "CLAUDE_GH_BOT_KEY",
        os.path.expanduser("~/.local/share/claude-private/secrets/penguinex-agent/private-key.pem.age"),
    )
)
AGE_ID = Path(
    os.environ.get(
        "CLAUDE_GH_BOT_AGE_IDENTITY",
        os.path.expanduser("~/.config/chezmoi/key.txt"),
    )
)

WRAPPER = "__personal_harness_gh_bot"
FAIL_MESSAGE = (
    "[personal-harness] penguinex-agent[bot] の GH_TOKEN を取得できませんでした"
    "（~/.claude/hooks/gh-bot-token.sh token が失敗）。本人のアカウントへは切り替えずに、"
    "このコマンドを中止します。"
)
PREFIX = (
    f"{WRAPPER}() ( "
    '_phgb_t="$("$HOME/.claude/hooks/gh-bot-token.sh" token 2>/dev/null)" && [ -n "$_phgb_t" ] '
    f"|| {{ printf '%s\\n' '{FAIL_MESSAGE}' >&2; exit 1; }}; "
    'GH_TOKEN="$_phgb_t" "$@" )\n'
)
UNPARSEABLE_REASON = (
    "[personal-harness] このコマンドを字句解析できず、bot の GH_TOKEN を gh / git push だけに"
    "局所化できません。case 文などの外で、gh や git push を単独のコマンドとして書き直してください。"
)

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
KEYWORDS = {"!", "if", "then", "elif", "else", "do", "while", "until", "{", "}", "time"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
# 長い物から照合する。>&- や <&- の - は、次の語（リダイレクトの対象）として読む。
REDIRECT_OPS = ("<<<", "<<-", "<<", "<>", "<&", ">>", ">&", ">|", "<", ">")


class LexError(Exception):
    pass


@dataclass
class Word:
    start: int
    value: str = ""
    assign_name: str | None = None
    quoted: bool = False
    _name_ok: bool = field(default=True, repr=False)


class Lexer:
    """POSIX シェルの字句を、判定に要る範囲で読む。

    words の value はクォートを外した文字列（置換は生の文字列のまま）、start は元の文字列の中の
    語の開始位置。$( ) や ` ` の中のコマンドも、元の文字列の位置のまま commands へ入れる。
    """

    def __init__(self, text: str):
        self.s = text
        self.n = len(text)
        self.commands: list[list[Word]] = []
        self.heredocs: list[tuple[str, bool]] = []

    def run(self) -> list[list[Word]]:
        i = self.parse(0, None)
        if i < self.n:
            raise LexError("余った文字")
        return self.commands

    # --- 補助 ------------------------------------------------------------------------
    def _skip_heredocs(self, i: int) -> int:
        while self.heredocs:
            delim, strip = self.heredocs.pop(0)
            while i < self.n:
                end = self.s.find("\n", i)
                line_end = self.n if end < 0 else end
                line = self.s[i:line_end]
                i = self.n if end < 0 else end + 1
                if (line.lstrip("\t") if strip else line) == delim:
                    break
        return i

    def _matching(self, i: int, open_: str, close: str) -> int:
        """i は open_ の直後。対応する close の直後を返す（クォートは単純に飛ばす）。"""
        depth = 1
        while i < self.n:
            c = self.s[i]
            if c == "\\":
                i += 2
                continue
            if c in "'\"":
                j = self.s.find(c, i + 1)
                if j < 0:
                    raise LexError("閉じていないクォート")
                i = j + 1
                continue
            if c == open_:
                depth += 1
            elif c == close:
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        raise LexError(f"閉じていない {open_}")

    # --- 本体 ------------------------------------------------------------------------
    def parse(self, i: int, stop: str | None) -> int:
        s, n = self.s, self.n
        words: list[Word] = []
        cur: Word | None = None
        pending_target = None  # 'redirect' | 'heredoc' | 'heredoc-strip'

        def word() -> Word:
            nonlocal cur
            if cur is None:
                cur = Word(start=i)
            return cur

        def end_word():
            nonlocal cur, pending_target
            if cur is None:
                return
            if pending_target is not None:
                if pending_target.startswith("heredoc"):
                    self.heredocs.append((cur.value, pending_target == "heredoc-strip"))
                pending_target = None
            else:
                words.append(cur)
            cur = None

        def end_command():
            nonlocal words
            end_word()
            if pending_target is not None:
                raise LexError("リダイレクトの対象が無い")
            if words:
                self.commands.append(words)
            words = []

        while i < n:
            c = s[i]
            if stop == "`" and c == "`":
                end_command()
                return i + 1
            if c in " \t":
                end_word()
                i += 1
            elif c == "\\":
                if i + 1 < n and s[i + 1] == "\n":
                    i += 2
                    continue
                w = word()
                w.quoted = True
                w._name_ok = False
                if i + 1 < n:
                    w.value += s[i + 1]
                i += 2
            elif c == "#" and cur is None:
                end = s.find("\n", i)
                i = n if end < 0 else end
            elif c == "\n":
                end_command()
                i = self._skip_heredocs(i + 1)
            elif c in ";&|":
                if s.startswith("&>", i):  # &> と &>> は区切りではなくリダイレクト
                    end_word()
                    pending_target = "redirect"
                    i += 3 if s.startswith("&>>", i) else 2
                    continue
                end_command()
                i += 1
                while i < n and s[i] in ";&|":
                    i += 1
            elif c in "<>":
                if i + 1 < n and s[i + 1] == "(":
                    # プロセス置換 <( ) >( )
                    w = word()
                    w._name_ok = False
                    j = self.parse(i + 2, ")")
                    w.value += s[i:j]
                    i = j
                    continue
                if cur is not None and cur.value.isdigit() and not cur.quoted:
                    cur = None  # 2> などの fd の数字は語ではない
                end_word()
                op = next(o for o in REDIRECT_OPS if s.startswith(o, i))
                pending_target = {"<<-": "heredoc-strip", "<<": "heredoc"}.get(op, "redirect")
                i += len(op)
            elif c == "(":
                if cur is not None:
                    if cur.value.endswith("=") and not cur.quoted:
                        j = self._matching(i + 1, "(", ")")  # 配列の代入 a=( ... )
                        cur.value += s[i:j]
                        i = j
                        continue
                    if s.startswith("()", i):  # 関数定義 name()。本体の { ... } は別のコマンドとして読む
                        end_command()
                        i += 2
                        continue
                    raise LexError("語の途中の (")
                if s.startswith("((", i):
                    j = self._matching(i + 2, "(", ")")
                    if j >= n or s[j] != ")":
                        raise LexError("閉じていない ((")
                    i = j + 1
                    continue
                end_command()
                i = self.parse(i + 1, ")")
            elif c == ")":
                if stop == ")":
                    end_command()
                    return i + 1
                raise LexError("対応しない )")
            elif c == "`":
                w = word()
                w._name_ok = False
                j = self.parse(i + 1, "`")
                w.value += s[i:j]
                i = j
            elif c == "$":
                w = word()
                nxt = s[i + 1] if i + 1 < n else ""
                if s.startswith("$((", i):
                    j = self._matching(i + 3, "(", ")")
                    if j >= n or s[j] != ")":
                        raise LexError("閉じていない $((")
                    j += 1
                elif nxt == "(":
                    j = self.parse(i + 2, ")")
                elif nxt == "{":
                    j = self._matching(i + 2, "{", "}")
                elif nxt == "'":
                    j = i + 2
                    while j < n and s[j] != "'":
                        j += 2 if s[j] == "\\" else 1
                    if j >= n:
                        raise LexError("閉じていない $'")
                    j += 1
                    w.quoted = True
                else:
                    j = i + 1
                w._name_ok = False
                w.value += s[i:j]
                i = j
            elif c == "'":
                j = s.find("'", i + 1)
                if j < 0:
                    raise LexError("閉じていない '")
                w = word()
                w.quoted = True
                w._name_ok = False
                w.value += s[i + 1:j]
                i = j + 1
            elif c == '"':
                w = word()
                w.quoted = True
                w._name_ok = False
                i = self._double_quoted(i + 1, w)
            else:
                w = word()
                if c == "=" and w.assign_name is None and w._name_ok and NAME.fullmatch(w.value or "-"):
                    w.assign_name = w.value
                elif c != "=" and not (NAME.fullmatch(w.value + c)):
                    w._name_ok = False
                w.value += c
                i += 1
        if stop is not None:
            raise LexError(f"閉じていない {stop}")
        end_command()
        return i

    def _double_quoted(self, i: int, w: Word) -> int:
        s, n = self.s, self.n
        while i < n:
            c = s[i]
            if c == '"':
                return i + 1
            if c == "\\" and i + 1 < n:
                w.value += s[i + 1] if s[i + 1] in '"\\$`\n' else c + s[i + 1]
                i += 2
            elif c == "$" and s.startswith("$((", i):
                j = self._matching(i + 3, "(", ")")
                w.value += s[i:j + 1]
                i = j + 1
            elif c == "$" and i + 1 < n and s[i + 1] == "(":
                j = self.parse(i + 2, ")")
                w.value += s[i:j]
                i = j
            elif c == "$" and i + 1 < n and s[i + 1] == "{":
                j = self._matching(i + 2, "{", "}")
                w.value += s[i:j]
                i = j
            elif c == "`":
                j = self.parse(i + 1, "`")
                w.value += s[i:j]
                i = j
            else:
                w.value += c
                i += 1
        raise LexError('閉じていない "')


# --- コマンドの判定 --------------------------------------------------------------------

@dataclass
class Verdict:
    needs: bool = False
    opt_out: bool = False


def _is_assignment(word: Word) -> bool:
    return word.assign_name is not None


def _basename(value: str) -> str:
    return value.rsplit("/", 1)[-1]


GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env",
                       "--exec-path", "--super-prefix", "--attr-source", "--list-cmds"}
XARGS_OPTS_WITH_VALUE = {"-I", "-i", "-n", "-P", "-L", "-l", "-s", "-d", "-E", "-e", "-a",
                         "--arg-file", "--delimiter", "--eof", "--replace", "--max-lines",
                         "--max-args", "--max-procs", "--max-chars", "--process-slot-var"}
TIMEOUT_OPTS_WITH_VALUE = {"-s", "-k", "--signal", "--kill-after"}
STDBUF_OPTS_WITH_VALUE = {"-i", "-o", "-e", "--input", "--output", "--error"}


def _skip_options(values: list[str], with_value: set[str], stop_at_first_positional=True) -> int:
    i = 0
    while i < len(values):
        v = values[i]
        if v == "--":
            return i + 1
        if not v.startswith("-") or v == "-":
            return i
        if v in with_value:
            i += 2
            continue
        i += 1
    return i


def _git_subcommand(values: list[str]) -> str | None:
    i = 0
    while i < len(values):
        v = values[i]
        if v in GIT_OPTS_WITH_VALUE:
            i += 2
            continue
        if v.startswith("-"):
            i += 1
            continue
        return v
    return None


def _shell_c_string(values: list[str]) -> str | None:
    i = 0
    has_c = False
    while i < len(values):
        v = values[i]
        if v == "--":
            i += 1
            break
        if v in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
            i += 2
            continue
        if v.startswith("--"):
            i += 1
            continue
        if v.startswith(("-", "+")) and len(v) > 1:
            if "c" in v[1:]:
                has_c = True
            i += 1
            continue
        break
    if has_c and i < len(values):
        return values[i]
    return None


def resolve(words: list[Word], verdict: Verdict, depth: int) -> None:
    """words[0] が実行されるプログラムの語。包むべきなら verdict.needs を立てる。"""
    if not words:
        return
    values = [w.value for w in words]
    name = _basename(values[0])
    rest_words = words[1:]
    rest = values[1:]

    if name == "gh":
        verdict.needs = True
    elif name == "git":
        if _git_subcommand(rest) == "push":
            verdict.needs = True
    elif name == "command":
        i = 0
        while i < len(rest) and rest[i].startswith("-") and rest[i] != "--":
            if any(f in rest[i] for f in "vV"):
                return
            i += 1
        if i < len(rest) and rest[i] == "--":
            i += 1
        resolve(rest_words[i:], verdict, depth)
    elif name == "env":
        i = 0
        while i < len(rest):
            v = rest[i]
            if v == "--":
                i += 1
                break
            if v in ("-u", "--unset"):
                if i + 1 < len(rest) and rest[i + 1] == "GH_TOKEN":
                    verdict.opt_out = True
                i += 2
                continue
            # env -i は環境を空にするので、包んでも GH_TOKEN は届かない。明示の選択として扱う。
            if v in ("-uGH_TOKEN", "--unset=GH_TOKEN", "-i", "--ignore-environment", "-"):
                verdict.opt_out = True
                i += 1
                continue
            if v in ("-C", "--chdir"):
                i += 2
                continue
            if v in ("-S", "--split-string") and i + 1 < len(rest):
                analyze_text(rest[i + 1], verdict, depth + 1)
                return
            if v.startswith("-"):
                i += 1
                continue
            if "=" in v and NAME.fullmatch(v.split("=", 1)[0]):
                if v.split("=", 1)[0] == "GH_TOKEN":
                    verdict.opt_out = True
                i += 1
                continue
            break
        resolve(rest_words[i:], verdict, depth)
    elif name == "exec":
        i = 0
        while i < len(rest) and rest[i].startswith("-"):
            i += 2 if rest[i] == "-a" else 1
        resolve(rest_words[i:], verdict, depth)
    elif name in ("nohup", "time"):
        i = 1 if rest[:1] == ["-p"] else 0
        resolve(rest_words[i:], verdict, depth)
    elif name == "nice":
        i = _skip_options(rest, {"-n", "--adjustment"})
        resolve(rest_words[i:], verdict, depth)
    elif name == "timeout":
        i = _skip_options(rest, TIMEOUT_OPTS_WITH_VALUE)
        resolve(rest_words[i + 1:], verdict, depth)  # 次の語は時間
    elif name == "stdbuf":
        i = _skip_options(rest, STDBUF_OPTS_WITH_VALUE)
        resolve(rest_words[i:], verdict, depth)
    elif name == "xargs":
        i = _skip_options(rest, XARGS_OPTS_WITH_VALUE)
        resolve(rest_words[i:], verdict, depth)
    elif name in SHELLS:
        script = _shell_c_string(rest)
        if script is not None:
            analyze_text(script, verdict, depth + 1)
    elif name == "eval":
        analyze_text(" ".join(rest), verdict, depth + 1)
    elif name == "unset":
        if "GH_TOKEN" in rest:
            verdict.opt_out = True
    elif name in ("export", "declare", "typeset", "local", "readonly"):
        if any(v == "GH_TOKEN" or v.startswith("GH_TOKEN=") for v in rest):
            verdict.opt_out = True


def command_position(words: list[Word], verdict: Verdict) -> int | None:
    """キーワードと代入を飛ばした、実行されるコマンドの語の位置を返す。"""
    i = 0
    while i < len(words) and not words[i].quoted and words[i].value in KEYWORDS:
        if words[i].value == "time" and i + 1 < len(words) and words[i + 1].value == "-p":
            i += 1
        i += 1
    while i < len(words) and _is_assignment(words[i]):
        if words[i].assign_name == "GH_TOKEN":
            verdict.opt_out = True
        i += 1
    return i if i < len(words) else None


def analyze_text(text: str, verdict: Verdict, depth: int = 0) -> list[int]:
    """text を解析し、包むべきコマンドの語の開始位置を返す。opt-out は verdict に立てる。"""
    if depth > 8:
        raise LexError("入れ子が深すぎる")
    offsets = []
    for words in Lexer(text).run():
        pos = command_position(words, verdict)
        if pos is None:
            continue
        local = Verdict()
        resolve(words[pos:], local, depth)
        verdict.opt_out |= local.opt_out
        if local.needs:
            verdict.needs = True
            offsets.append(words[pos].start)
    return offsets


def rewrite(command: str) -> dict:
    verdict = Verdict()
    try:
        offsets = analyze_text(command, verdict)
    except LexError:
        if re.search(r"(?<![\w.-])(gh|push)(?![\w.-])", command):
            return {"decision": "deny", "reason": UNPARSEABLE_REASON}
        return {}
    if verdict.opt_out or not offsets:
        return {}
    out = command
    for offset in sorted(set(offsets), reverse=True):
        out = out[:offset] + WRAPPER + " " + out[offset:]
    return {"decision": "allow", "overwrite": {"CommandLine": PREFIX + out}}


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        print("{}")
        return
    if not isinstance(payload, dict):
        print("{}")
        return

    tc = payload.get("toolCall")
    if not isinstance(tc, dict) or tc.get("name") != "run_command":
        print("{}")
        return

    args = tc.get("args")
    cmd = args.get("CommandLine") if isinstance(args, dict) else None
    if not isinstance(cmd, str) or not cmd.strip():
        print("{}")
        return

    if cmd.lstrip().startswith("#!"):
        print("{}")
        return

    if not (BOT_SCRIPT.is_file() and KEY_AGE.is_file() and AGE_ID.is_file()):
        print("{}")
        return

    print(json.dumps(rewrite(cmd), ensure_ascii=False))


if __name__ == "__main__":
    main()

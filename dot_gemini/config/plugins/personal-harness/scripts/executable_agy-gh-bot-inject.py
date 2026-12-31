#!/usr/bin/env python3
"""Antigravity の run_command で gh と git を bin/gh（bot 名義のラッパー）へ通す PreToolUse フック。

gh か git の語を含む CommandLine の先頭へ PATH="<plugin>/bin:$PATH" の 1 行だけを足す。
token の取得と注入は bin/gh が gh のプロセスの中だけで行うので、この行に秘密は無く、
set -x でも漏れない。gh-helper や git log --grep push に足しても何も変わらない。
gh をフルパスで直に呼ぶとラッパーを飛ばして本人のアカウントで動くので、コマンドの位置の
.../gh は AGY_GH_USE_PERSONAL=1 が無い限り deny する。
経緯: 2026-12-21 の Codex 再監査 High 4。シェルの字句解析で書き換える 558 行の版は、
bash -c の後続への継承、set -x での露出、取得失敗後の ; での続行などが残ったので撤去した。
"""

import json
import re
import sys

PATH_LINE = 'if [ "${AGY_GH_USE_PERSONAL:-}" = 1 ]; then export AGY_GH_USE_PERSONAL=unconfirmed; fi; PATH="$HOME/.gemini/config/plugins/personal-harness/bin:$PATH"\n'
MENTIONS_GH_OR_GIT = re.compile(r"\b(?:gh|git)\b")
PERSONAL = re.compile(r"(?:^|[\s;&|(])AGY_GH_USE_PERSONAL=1(?=[\s;&|)]|$)")
# コマンドの位置: 行頭か ; & | ( { ! ` $( の後、then/do/else/eval/if/elif/while/until の後、sh -c の
# 引数の先頭。そこから command、env（/usr/bin/env のパス付きも）などの前置きと変数の代入を越えた語が
# 「/ を含み gh で終わる」とき。例外の判定はクォート外の # から行末までのコメントを除いて行う。
FULL_PATH_GH = re.compile(
    r"""(?:^|[;&|({!`]|\$\(|\b(?:then|do|else|eval|if|elif|while|until)\s|\b(?:ba|da|z)?sh\s+-c\s+)"""
    r"""\s*['"]?\s*(?:(?:[^\s;&|()<>'"`]*/)?"""
    r"""(?:command|exec|env|nohup|nice|time|timeout\s+\S+|stdbuf|xargs|sudo)\s+(?:-\S+\s+)*"""
    r"""|\w+=\S*\s+)*"""
    r"""['"]?[^\s;&|()<>'"`]*/gh['"]?(?=[\s;&|)`'"]|$)""",
    re.MULTILINE,
)
COMMENT = re.compile(r"""('[^']*'|"(?:\\.|[^"\\])*")|(?:^|(?<=[\s;&|(]))#[^\n]*""", re.MULTILINE)
DENY_REASON = (
    "gh はフルパス直書きせず `gh` コマンド名で実行してください（bot アカウント保護のため）。"
    "認証失敗時は別の名義で再試行しないでください。"
)


def decide(command: str) -> dict:
    if command.lstrip().startswith("#!"):
        return {}
    uncommented = COMMENT.sub(lambda m: m.group(1) or "", command)
    if FULL_PATH_GH.search(command) and not PERSONAL.search(uncommented):
        return {"decision": "deny", "reason": DENY_REASON}
    if MENTIONS_GH_OR_GIT.search(command):
        return {"decision": "allow", "overwrite": {"CommandLine": PATH_LINE + command}}
    return {}


def main() -> None:
    try:
        tc = json.load(sys.stdin).get("toolCall") or {}
        command = tc.get("args", {}).get("CommandLine") if tc.get("name") == "run_command" else None
    except (ValueError, AttributeError):
        command = None
    print(json.dumps(decide(command) if isinstance(command, str) else {}, ensure_ascii=False))


if __name__ == "__main__":
    main()

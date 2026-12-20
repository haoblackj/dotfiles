#!/usr/bin/env python3
"""Antigravity の gh / git push 実行時に penguinex-agent[bot] の GH_TOKEN を安全注入するフック。

トークン文字列を CommandLine へ直書きせず（トランスクリプトへの平文残留を防止）、
実行時に ~/.claude/hooks/gh-bot-token.sh token を評価するシェル前置行だけを overwrite で付与する。
"""

import json
import os
import re
import sys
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

# コマンド境界での gh または git ... push を検出
NEEDS_GH_RE = re.compile(
    r"(?:^|[;&|(\n])\s*(?:[A-Za-z_][A-Za-z0-9_]*=[^\s;&|]*\s+)*(?:gh\b|git\b[^;&|\n]*\bpush\b)"
)
OPT_OUT_RE = re.compile(r"\b(?:env\s+-u\s+GH_TOKEN|unset\s+GH_TOKEN|GH_TOKEN=)")

PREFIX = (
    '_gh_bot_t="$("$HOME/.claude/hooks/gh-bot-token.sh" token 2>/dev/null)" '
    '&& [ -n "$_gh_bot_t" ] && export GH_TOKEN="$_gh_bot_t"; unset _gh_bot_t\n'
)


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        print("{}")
        return

    tc = payload.get("toolCall") or {}
    if tc.get("name") != "run_command":
        print("{}")
        return

    args = tc.get("args") or {}
    cmd = args.get("CommandLine")
    if not isinstance(cmd, str) or not cmd.strip():
        print("{}")
        return

    if cmd.lstrip().startswith("#!"):
        print("{}")
        return

    if not (BOT_SCRIPT.is_file() and KEY_AGE.is_file() and AGE_ID.is_file()):
        print("{}")
        return

    if OPT_OUT_RE.search(cmd) or not NEEDS_GH_RE.search(cmd):
        print("{}")
        return

    print(
        json.dumps(
            {
                "decision": "allow",
                "overwrite": {
                    "CommandLine": PREFIX + cmd,
                },
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()

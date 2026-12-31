"""登録された削除・Git・画像の検査専用。PreToolUse の JSON をそのまま検査し、許可は発行しない。"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys


# 入力と子の標準出力・標準エラーは診断へ転記しない。
POLICY = {
    "git": (".claude/hooks/guard-destructive-git.sh",
            "破壊的な Git 操作です。変更を残せる手順を確認してください。"),
    "trash": (".claude/hooks/route-deletes-to-trash.sh",
              "削除を止めました。退避には trash-put を使ってください。"),
    "image": (".local/share/claude-private/hooks/guard-image-read.py",
              "対象の入出力画像は開けません。必要なら本人から直接提示してもらってください。"),
}


def reject(kind, reason):
    print(f"{kind} 検査不能。{reason}", file=sys.stderr)
    raise SystemExit(2)


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def invalid(_):
    raise ValueError


def string(value):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError
    value.encode("utf-8")
    return value


def validate(raw, kind):
    if len(raw) > 1048576:
        raise ValueError
    event = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
    if event["hook_event_name"] != "PreToolUse" or not isinstance(event["tool_input"], dict):
        raise ValueError
    cwd = Path(string(event["cwd"]))
    if not cwd.is_absolute() or not cwd.is_dir():
        raise ValueError
    name = string(event["tool_name"])
    args = event["tool_input"]
    if kind != "image":
        if name != "Bash":
            raise ValueError
        return string(args["command"])
    elif name == "Read":
        string(args["file_path"])
    elif not re.fullmatch(r"mcp__comfyui__[A-Za-z0-9_.-]+", name):
        raise ValueError


def check(kind):
    relative, message = POLICY[kind]
    try:
        raw = sys.stdin.buffer.read(1048577)
        command = validate(raw, kind)
        if kind != "image":
            raw = command.encode("utf-8") + b"\0"
    except (LookupError, ValueError, TypeError, RecursionError, OSError):
        reject(kind, "単一の入力、対象の型と作業先を確認してください。")

    home = os.environ["HOME"]
    path = Path(home) / relative
    if not path.is_absolute() or not path.is_file():
        reject(kind, "検査ファイルが見つかりません。")
    runner = ["/usr/bin/python3", "-I", "-B"] if kind == "image" else ["/usr/bin/bash"]
    env = {"HOME": home, "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin", "CLAUDE_RECEIPT": kind}
    if "CLAUDE_PROJECT_DIR" in os.environ:
        env["CLAUDE_PROJECT_DIR"] = os.environ["CLAUDE_PROJECT_DIR"]
    try:
        child = subprocess.run([*runner, path], input=raw, capture_output=True,
                               timeout=5, env=env)
    except subprocess.TimeoutExpired:
        reject(kind, "検査が時間内に終わりませんでした。")
    except OSError:
        reject(kind, "検査を起動できませんでした。")
    if child.returncode or child.stderr:
        reject(kind, "検査が異常終了したか、診断を出しました。")
    if child.stdout == f"{kind} clear\n".encode():
        return True
    if child.stdout != f"{kind} deny\n".encode():
        reject(kind, "検査の完了を確認できません。版と出力を確認してください。")
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": message}}, ensure_ascii=False))
    return False

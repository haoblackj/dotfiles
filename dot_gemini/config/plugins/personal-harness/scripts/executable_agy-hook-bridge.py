#!/usr/bin/env python3
"""Antigravity PreToolUse の入出力を既存 Claude Code フックへ橋渡しする薄いアダプタ。

既存の ~/.claude/hooks/* を無改変のまま共有し、判定ロジックの二重管理を防ぐ。
Antigravity のユーザー定義 PreToolUse は非 0 終了や不正 JSON で fail-open になるため、
--fail-closed 指定時はあらゆる異常時に exit 0 + {"decision":"deny"} を返す。
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def emit(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(0)


def fail_or_allow(fail_closed: bool, reason: str) -> None:
    if fail_closed:
        emit({"decision": "deny", "reason": reason})
    emit({})


def translate_input(agy_payload: dict) -> dict:
    tc = agy_payload.get("toolCall") or {}
    name = str(tc.get("name") or "")
    args = tc.get("args") or {}
    if not isinstance(args, dict):
        args = {}

    cwd = args.get("Cwd") or agy_payload.get("cwd") or os.getcwd()
    session_id = agy_payload.get("conversationId") or ""

    if name == "run_command":
        claude_tool = "Bash"
        claude_input = {"command": str(args.get("CommandLine") or "")}
    elif name == "read_file":
        claude_tool = "Read"
        claude_input = {"file_path": str(args.get("Path") or "")}
    else:
        claude_tool = name
        claude_input = args

    return {
        "session_id": session_id,
        "cwd": cwd,
        "hook_event_name": "PreToolUse",
        "tool_name": claude_tool,
        "tool_input": claude_input,
    }


def build_command(target: Path) -> list[str]:
    suffix = target.suffix.lower()
    if suffix == ".py":
        return [sys.executable, str(target)]
    if suffix == ".sh":
        return ["bash", str(target)]
    return [str(target)]


def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--fail-closed", action="store_true")
    parser.add_argument("--allow-if-missing", action="store_true")
    parser.add_argument("--timeout", type=int, default=25)
    parser.add_argument("target")
    opts, _ = parser.parse_known_args()

    target = Path(os.path.expanduser(opts.target))
    if not target.is_file():
        if opts.allow_if_missing:
            emit({})
        fail_or_allow(opts.fail_closed, f"[personal-harness] フックが見つかりません: {target}")

    try:
        agy_payload = json.load(sys.stdin)
        if not isinstance(agy_payload, dict):
            raise ValueError("stdin payload is not a JSON object")
    except Exception as exc:
        fail_or_allow(opts.fail_closed, f"[personal-harness] 入力 JSON の解析に失敗しました: {exc}")

    claude_payload = translate_input(agy_payload)
    cmd = build_command(target)

    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(claude_payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=opts.timeout,
        )
    except Exception as exc:
        fail_or_allow(opts.fail_closed, f"[personal-harness] フック実行エラー ({target.name}): {exc}")

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()[:300]
        fail_or_allow(
            opts.fail_closed,
            f"[personal-harness] フックが異常終了しました ({target.name}, exit={proc.returncode}): {detail}",
        )

    out = proc.stdout.strip()
    if not out:
        emit({})

    try:
        resp = json.loads(out)
    except Exception as exc:
        fail_or_allow(opts.fail_closed, f"[personal-harness] フック出力の JSON 解析に失敗 ({target.name}): {exc}")

    hso = resp.get("hookSpecificOutput") if isinstance(resp, dict) else None
    if isinstance(hso, dict):
        dec = hso.get("permissionDecision")
        reason = hso.get("permissionDecisionReason") or ""
    elif isinstance(resp, dict):
        dec = resp.get("decision")
        reason = resp.get("reason") or ""
    else:
        dec = None
        reason = ""

    if dec in ("deny", "block"):
        emit({"decision": "deny", "reason": str(reason or f"Blocked by {target.name}")})
    if dec in ("ask", "force_ask"):
        emit({"decision": dec, "reason": str(reason)})

    emit({})


if __name__ == "__main__":
    main()

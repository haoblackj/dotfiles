#!/usr/bin/env python3
"""Antigravity PreToolUse の入出力を既存 Claude Code フックへ橋渡しする薄いアダプタ。

既存の ~/.claude/hooks/* を無改変のまま共有し、判定ロジックの二重管理を防ぐ。
Antigravity のユーザー定義 PreToolUse は非 0 終了、タイムアウト、不正 JSON、未知の decision で
fail-open になる（agy 1.6.1 の組み込み文書「Error Handling」）。そのため --fail-closed 指定時は、
入力の不正、toolCall の欠落、MCP のサーバ名とツール名の解析不能、フックの非 0 終了、
タイムアウト、不正 JSON、未知の decision のすべてで exit 0 + {"decision":"deny"} を返す。

MCP の名前（2026-12-21 の Codex 監査 High 1）:
  Antigravity は MCP の呼び出しを call_mcp_tool（引数 ServerName / ToolName / Arguments。
  agy 1.6.1 の CallMcpToolConverter の JSON スキーマで確認）か mcp_<server>_<tool> で出す。
  手順の種類から作る名前（CORTEX_STEP_TYPE_MCP_TOOL → mcp_tool）で来る場合にも備える。
  どれも Claude Code の mcp__<server>__<tool> と引数の dict へ揃えてから既存のガードへ渡す。
  mcp_<server>_<tool> は最初の _ でサーバ名を切る。サーバ名に _ を含むと残りがツール名側へ
  寄るが、guard-gh-target-repo.py は名前全体で github を、末尾で書き込みの語を探すので、
  書き込みの判定は落ちない。
  作った名前は全体を小文字へ揃える。既存のガードは小文字の名前で判定し（guard-image-read.py は
  tool.startswith("mcp__comfyui__")）、mcp_ComfyUI_get_image や ServerName "ComfyUI" が
  素通りしていた（2026-12-21 の Codex 再監査 High 1）。

args の null（同 High 3）:
  --fail-closed のときは toolCall.args の null と欠落を deny にする。空の dict へ倒すと
  read_file の Path や call_mcp_tool の ServerName が空になり、ガードが何も見ずに通すため。
"""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

# 外側の hooks.json の timeout（10 秒）より十分短くする。外側が先に切れると fail-open になるため
# （2026-12-21 の Codex 監査 High 2。以前の既定 25 秒は外側 10 秒を超えていた）。
DEFAULT_TIMEOUT = 7

KNOWN_DECISIONS = {None, "", "allow", "deny", "block", "ask", "force_ask"}
MCP_PASSTHROUGH = re.compile(r"^mcp__[^_].*__.+$")
MCP_SINGLE = re.compile(r"^mcp_([^_]+)_(.+)$")
MCP_CALL_NAMES = {"call_mcp_tool", "mcp_tool"}


class BridgeError(Exception):
    """fail-closed のときに deny へ倒す異常。"""


def emit(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(0)


def fail_or_allow(fail_closed: bool, reason: str) -> None:
    if fail_closed:
        emit({"decision": "deny", "reason": reason})
    emit({})


def _first(args: dict, *keys):
    for key in keys:
        if key in args:
            return args[key]
    return None


def _mcp_arguments(raw) -> dict:
    if raw is None:
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError as exc:
            raise BridgeError(f"MCP の Arguments が JSON ではありません: {exc}") from None
    if not isinstance(raw, dict):
        raise BridgeError("MCP の Arguments がオブジェクトではありません")
    return raw


def translate_mcp(name: str, args: dict) -> tuple[str, dict] | None:
    """MCP の呼び出しなら (mcp__<server>__<tool>, 引数) を返す。MCP でなければ None。"""
    if name in MCP_CALL_NAMES:
        server = _first(args, "ServerName", "serverName", "server_name", "server")
        tool = _first(args, "ToolName", "toolName", "tool_name", "tool")
        if not (isinstance(server, str) and server.strip() and isinstance(tool, str) and tool.strip()):
            raise BridgeError(f"{name} のサーバ名とツール名を解析できません")
        arguments = _mcp_arguments(_first(args, "Arguments", "arguments", "args"))
        return f"mcp__{server.strip()}__{tool.strip()}".lower(), arguments
    if MCP_PASSTHROUGH.match(name):
        return name.lower(), args
    if name.startswith("mcp_"):
        m = MCP_SINGLE.match(name)
        if not m:
            raise BridgeError(f"MCP のツール名 {name} からサーバ名とツール名を解析できません")
        return f"mcp__{m.group(1)}__{m.group(2)}".lower(), args
    return None


def translate_input(agy_payload: dict, fail_closed: bool) -> dict:
    tc = agy_payload.get("toolCall")
    if not isinstance(tc, dict):
        raise BridgeError("toolCall が無いかオブジェクトではありません")
    name = tc.get("name")
    if not isinstance(name, str) or not name.strip():
        raise BridgeError("toolCall.name が空か文字列ではありません")
    args = tc.get("args")
    if args is None:
        # 空の dict へ倒すと Path も ServerName も空になり、ガードが何も見ずに通す
        # （2026-12-21 の Codex 再監査 High 3）。fail-open の呼び方だけ従来どおり空で続ける。
        if fail_closed:
            raise BridgeError("toolCall.args が null か欠けています")
        args = {}
    if not isinstance(args, dict):
        raise BridgeError("toolCall.args がオブジェクトではありません")

    cwd = args.get("Cwd") or agy_payload.get("cwd") or os.getcwd()
    session_id = agy_payload.get("conversationId") or ""

    if name == "run_command":
        claude_tool = "Bash"
        claude_input = {"command": str(args.get("CommandLine") or "")}
    elif name == "read_file":
        claude_tool = "Read"
        claude_input = {"file_path": str(args.get("Path") or "")}
    else:
        mcp = translate_mcp(name, args)
        claude_tool, claude_input = mcp if mcp else (name, args)

    return {
        "session_id": session_id,
        "cwd": str(cwd),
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


def run_hook(cmd: list[str], stdin_text: str, timeout: int) -> subprocess.CompletedProcess:
    # 新しいプロセスグループで起動し、タイムアウト時はグループごと止める。
    # subprocess.run の kill は子だけを止め、パイプを握った孫の終わりを待ち続けるため使わない。
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(stdin_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.communicate(timeout=1)
        except Exception:
            pass
        raise BridgeError(f"フックがタイムアウトしました（{timeout} 秒）") from None
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def interpret(resp) -> tuple[object, str]:
    if not isinstance(resp, dict):
        raise BridgeError("フック出力がオブジェクトではありません")
    if "hookSpecificOutput" in resp:
        hso = resp["hookSpecificOutput"]
        if not isinstance(hso, dict):
            raise BridgeError("hookSpecificOutput がオブジェクトではありません")
        dec = hso.get("permissionDecision")
        reason = hso.get("permissionDecisionReason") or ""
    else:
        dec = resp.get("decision")
        reason = resp.get("reason") or ""
    if dec is not None and not isinstance(dec, str):
        raise BridgeError(f"decision が文字列ではありません: {dec!r}")
    if dec not in KNOWN_DECISIONS:
        raise BridgeError(f"未知の decision です: {dec!r}")
    return dec, str(reason)


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise BridgeError("入力のキーが重複しています")
    return obj


def bridge(opts) -> None:
    # 入力の検証は対象の存在の確認より先に行う。--allow-if-missing でも壊れた入力や args の null を
    # {} で通さないため（2026-12-21 の Codex 第 2 回再監査）。
    try:
        agy_payload = json.loads(sys.stdin.read(), object_pairs_hook=unique if opts.checked else None)
    except ValueError as exc:
        raise BridgeError(f"入力 JSON の解析に失敗しました: {exc}") from None
    if not isinstance(agy_payload, dict):
        raise BridgeError("入力 JSON がオブジェクトではありません")
    claude_payload = translate_input(agy_payload, opts.fail_closed)

    if opts.checked:
        name = claude_payload["tool_name"]
        if opts.checked == "image" and name.startswith("mcp__") and not name.startswith("mcp__comfyui__"):
            emit({})  # 関係のない MCP は画像の検査対象外
        if opts.checked in ("trash", "git") and name != "Bash":
            raise BridgeError("対象が違います")
        if opts.checked == "image":
            cwd = agy_payload.get("cwd")
            if not isinstance(cwd, str) or not os.path.isabs(cwd) or not Path(cwd).is_dir():
                raise BridgeError("画像の作業先が未確認です")
            claude_payload["cwd"] = cwd
        field = {"Bash": "CommandLine", "Read": "Path"}.get(name)
        if field and not isinstance(agy_payload["toolCall"]["args"].get(field), str):
            raise BridgeError("入力の型が不正です")

    target = Path(os.path.expanduser(opts.target))
    if not target.is_file():
        if opts.allow_if_missing and not opts.checked:
            emit({})
        raise BridgeError(f"フックが見つかりません: {target}")

    if opts.checked:
        # Claude 用と同じ検査を同じ入口で実行。成功は通常判定へ返すだけ。
        cmd = ["/usr/bin/python3", "-I", "-B", "-c",
               'import runpy,sys,pathlib; p=runpy.run_path(sys.argv[1]); k=sys.argv[2]; '
               'result=None if pathlib.Path.home()/p["POLICY"][k][0] != pathlib.Path(sys.argv[3]) '
               'else p["check"](k); print("checked") if result is True else sys.exit(2)',
               str(Path.home() / ".claude/hooks/pretool.py"), opts.checked, str(target)]
    else:
        cmd = build_command(target)
    proc = run_hook(cmd, json.dumps(claude_payload, ensure_ascii=False), opts.timeout)

    if opts.checked:
        if proc.returncode == 0 and not proc.stderr and proc.stdout == "checked\n":
            emit({})
        raise BridgeError("検査が許容した応答ではありません")

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()[:300]
        raise BridgeError(f"フックが異常終了しました ({target.name}, exit={proc.returncode}): {detail}")

    out = proc.stdout.strip()
    if not out:
        emit({})
    try:
        resp = json.loads(out)
    except ValueError as exc:
        raise BridgeError(f"フック出力の JSON 解析に失敗 ({target.name}): {exc}") from None

    dec, reason = interpret(resp)
    if dec in ("deny", "block"):
        emit({"decision": "deny", "reason": reason or f"Blocked by {target.name}"})
    if dec in ("ask", "force_ask"):
        emit({"decision": dec, "reason": reason})
    emit({})


def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--fail-closed", action="store_true")
    parser.add_argument("--checked", choices=("trash", "git", "image"))
    parser.add_argument("--allow-if-missing", action="store_true")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("target")
    try:
        opts, _ = parser.parse_known_args()
    except SystemExit:
        # 引数の誤りでも非 0 終了で fail-open にしない。--fail-closed の有無は argv から読む。
        fail_or_allow("--fail-closed" in sys.argv, "[personal-harness] ブリッジの引数が不正です")
        return

    try:
        bridge(opts)
    except SystemExit:
        raise
    except BridgeError as exc:
        if opts.checked:
            emit({"decision": "deny", "reason": "対象の検査が完了しませんでした。登録と検査本体を確認してください。"})
        fail_or_allow(opts.fail_closed, f"[personal-harness] {exc}")
    except Exception as exc:  # 想定外の例外でも非 0 終了で fail-open にしない
        if opts.checked:
            emit({"decision": "deny", "reason": "検査を開始できませんでした。"})
        fail_or_allow(opts.fail_closed, f"[personal-harness] ブリッジ内部エラー: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()

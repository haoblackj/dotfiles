"""agy-hook-bridge.py の単体テスト。

本物のガードの代わりに一時ディレクトリへ置いた偽のフックを呼ばせ、Antigravity の入力の
変換と、--fail-closed の異常時の応答（exit 0 と decision deny）を確かめる。
本物のガードを使う試験は、MCP の名前の正規化が既存のガードへ届くことの確認に限る。

経緯: 2026-12-21 の Codex の独立監査（High 1〜3）。matcher が call_mcp_tool と
mcp_<server>_<tool> を逃す、外側の timeout が内側より短い、toolCall の型の不正や未知の
decision で fail-open になる、の 3 件。
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def _script(name):
    # chezmoi のソース側（executable_ 付き）とターゲット側のどちらで走らせても同じ物を指す。
    for candidate in (PLUGIN_DIR / "scripts" / name, PLUGIN_DIR / "scripts" / f"executable_{name}"):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(name)


BRIDGE = _script("agy-hook-bridge.py")
HOOKS_JSON = PLUGIN_DIR / "hooks.json"
GH_GUARD = Path.home() / ".claude" / "hooks" / "guard-gh-target-repo.py"
IMAGE_GUARD = Path.home() / ".local" / "share" / "claude-private" / "hooks" / "guard-image-read.py"


def payload(name, args=None, **extra):
    tc = {"id": "toolu_01", "name": name}
    if args is not None:
        tc["args"] = args
    return {"toolCall": tc, "conversationId": "c1", "cwd": "/w", **extra}


class BridgeBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.captured = self.dir / "captured.json"

    def tearDown(self):
        self.tmp.cleanup()

    def fake_hook(self, body):
        """stdin を captured.json へ書き、body を実行する偽のフックを作る。"""
        path = self.dir / "fake_hook.py"
        path.write_text(
            "import json, sys, time\n"
            "data = sys.stdin.read()\n"
            f"open({str(self.captured)!r}, 'w').write(data)\n"
            + textwrap.dedent(body),
            encoding="utf-8",
        )
        return path

    def run_bridge(self, stdin, *opts, target=None, timeout=20):
        if not isinstance(stdin, str):
            stdin = json.dumps(stdin, ensure_ascii=False)
        cmd = [sys.executable, str(BRIDGE), *opts, str(target)]
        proc = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout)
        out = proc.stdout.strip()
        return proc.returncode, (json.loads(out) if out else None), proc.stderr

    def captured_input(self):
        return json.loads(self.captured.read_text(encoding="utf-8"))


class McpNameNormalizationTest(BridgeBase):
    """High 1: call_mcp_tool と mcp_<server>_<tool> を mcp__<server>__<tool> へ揃える。"""

    def setUp(self):
        super().setUp()
        self.hook = self.fake_hook("print('{}')\n")

    def test_call_mcp_tool_pascal_case_args(self):
        rc, out, _ = self.run_bridge(
            payload("call_mcp_tool", {"ServerName": "github", "ToolName": "create_issue",
                                      "Arguments": {"owner": "x", "repo": "y"}}),
            "--fail-closed", target=self.hook)
        self.assertEqual((rc, out), (0, {}))
        got = self.captured_input()
        self.assertEqual(got["tool_name"], "mcp__github__create_issue")
        self.assertEqual(got["tool_input"], {"owner": "x", "repo": "y"})

    def test_call_mcp_tool_camel_case_args_and_json_string_arguments(self):
        rc, out, _ = self.run_bridge(
            payload("call_mcp_tool", {"serverName": "comfyui", "toolName": "get_image",
                                      "arguments": json.dumps({"id": 3})}),
            "--fail-closed", target=self.hook)
        self.assertEqual((rc, out), (0, {}))
        got = self.captured_input()
        self.assertEqual(got["tool_name"], "mcp__comfyui__get_image")
        self.assertEqual(got["tool_input"], {"id": 3})

    def test_call_mcp_tool_without_arguments_gives_empty_input(self):
        self.run_bridge(payload("call_mcp_tool", {"ServerName": "github", "ToolName": "get_me"}),
                        "--fail-closed", target=self.hook)
        self.assertEqual(self.captured_input()["tool_input"], {})

    def test_mcp_tool_step_name_with_server_args(self):
        # 手順の種類から作った名前（CORTEX_STEP_TYPE_MCP_TOOL → mcp_tool）で来ても同じに扱う。
        self.run_bridge(payload("mcp_tool", {"ServerName": "github", "ToolName": "merge_pull_request",
                                             "Arguments": {}}),
                        "--fail-closed", target=self.hook)
        self.assertEqual(self.captured_input()["tool_name"], "mcp__github__merge_pull_request")

    def test_single_underscore_mcp_name(self):
        rc, out, _ = self.run_bridge(payload("mcp_github_create_issue", {"owner": "x"}),
                                     "--fail-closed", target=self.hook)
        self.assertEqual((rc, out), (0, {}))
        got = self.captured_input()
        self.assertEqual(got["tool_name"], "mcp__github__create_issue")
        self.assertEqual(got["tool_input"], {"owner": "x"})

    def test_claude_style_mcp_name_passes_through(self):
        self.run_bridge(payload("mcp__github__create_issue", {"owner": "x"}),
                        "--fail-closed", target=self.hook)
        got = self.captured_input()
        self.assertEqual(got["tool_name"], "mcp__github__create_issue")
        self.assertEqual(got["tool_input"], {"owner": "x"})

    def test_run_command_and_read_file_still_translate(self):
        self.run_bridge(payload("run_command", {"CommandLine": "gh pr list", "Cwd": "/r"}),
                        "--fail-closed", target=self.hook)
        got = self.captured_input()
        self.assertEqual((got["tool_name"], got["tool_input"], got["cwd"]),
                         ("Bash", {"command": "gh pr list"}, "/r"))
        self.run_bridge(payload("read_file", {"Path": "/a.png"}), "--fail-closed", target=self.hook)
        got = self.captured_input()
        self.assertEqual((got["tool_name"], got["tool_input"]), ("Read", {"file_path": "/a.png"}))

    def test_unparseable_call_mcp_tool_denies_when_fail_closed(self):
        cases = [
            {"ToolName": "create_issue"},
            {"ServerName": "github"},
            {"ServerName": "", "ToolName": "x"},
            {"ServerName": 3, "ToolName": "x"},
            {"ServerName": "github", "ToolName": "x", "Arguments": "not json"},
            {"ServerName": "github", "ToolName": "x", "Arguments": [1, 2]},
        ]
        for args in cases:
            with self.subTest(args=args):
                rc, out, _ = self.run_bridge(payload("call_mcp_tool", args), "--fail-closed",
                                             target=self.hook)
                self.assertEqual(rc, 0)
                self.assertEqual(out["decision"], "deny")
                self.assertTrue(out["reason"])

    def test_server_and_tool_names_are_lowercased(self):
        # 2026-12-21 の Codex 再監査 High 1: 既存のガードは小文字の名前で判定する
        # （guard-image-read.py は tool.startswith("mcp__comfyui__")）。
        cases = [
            (payload("mcp_ComfyUI_get_image", {"id": 1}), "mcp__comfyui__get_image"),
            (payload("mcp_ComfyUI_Get_Image", {}), "mcp__comfyui__get_image"),
            (payload("call_mcp_tool", {"ServerName": "ComfyUI", "ToolName": "get_image",
                                       "Arguments": {}}), "mcp__comfyui__get_image"),
            (payload("call_mcp_tool", {"ServerName": " GitHub ", "ToolName": "Create_Issue"}),
             "mcp__github__create_issue"),
            (payload("mcp__ComfyUI__get_image", {}), "mcp__comfyui__get_image"),
        ]
        for p, expected in cases:
            with self.subTest(name=p["toolCall"]["name"]):
                rc, out, _ = self.run_bridge(p, "--fail-closed", target=self.hook)
                self.assertEqual((rc, out), (0, {}))
                self.assertEqual(self.captured_input()["tool_name"], expected)

    def test_unparseable_single_underscore_names_deny(self):
        for name in ("mcp_", "mcp_github", "mcp_tool"):
            with self.subTest(name=name):
                rc, out, _ = self.run_bridge(payload(name, {}), "--fail-closed", target=self.hook)
                self.assertEqual((rc, out["decision"]), (0, "deny"))


class RealGuardIntegrationTest(BridgeBase):
    """正規化した名前が既存の guard-gh-target-repo.py の判定へ届くこと。"""

    def setUp(self):
        super().setUp()
        if not GH_GUARD.is_file():
            self.skipTest("guard-gh-target-repo.py が無い環境")

    def run_guard(self, p):
        env_owners = os.environ.get("GH_WRITE_OWNERS")
        os.environ["GH_WRITE_OWNERS"] = "haoblackj"
        try:
            return self.run_bridge(p, "--fail-closed", target=GH_GUARD)
        finally:
            if env_owners is None:
                os.environ.pop("GH_WRITE_OWNERS", None)
            else:
                os.environ["GH_WRITE_OWNERS"] = env_owners

    def test_call_mcp_tool_foreign_write_is_denied(self):
        rc, out, _ = self.run_guard(payload("call_mcp_tool", {
            "ServerName": "github", "ToolName": "create_issue",
            "Arguments": {"owner": "someone-else", "repo": "r", "title": "t"}}))
        self.assertEqual((rc, out["decision"]), (0, "deny"))

    def test_single_underscore_foreign_write_is_denied(self):
        rc, out, _ = self.run_guard(payload("mcp_github_add_issue_comment",
                                            {"owner": "someone-else", "repo": "r", "body": "b"}))
        self.assertEqual((rc, out["decision"]), (0, "deny"))

    def test_own_read_is_allowed(self):
        rc, out, _ = self.run_guard(payload("call_mcp_tool", {
            "ServerName": "github", "ToolName": "get_issue",
            "Arguments": {"owner": "haoblackj", "repo": "r", "issue_number": 1}}))
        self.assertEqual((rc, out), (0, {}))


class RealImageGuardIntegrationTest(BridgeBase):
    """大文字の混じるサーバ名でも、画像ガードが働くリポジトリの cwd では本物の guard-image-read.py が止めること。

    ガードが働くリポジトリの名前は非公開なので、ここには書かずにガードの CBR 定数から読む。
    """

    def setUp(self):
        super().setUp()
        if not IMAGE_GUARD.is_file():
            self.skipTest("guard-image-read.py が無い環境")
        m = re.search(r'^CBR\s*=\s*"([^"]+)"', IMAGE_GUARD.read_text(encoding="utf-8"), re.MULTILINE)
        self.assertIsNotNone(m, "guard-image-read.py の CBR 定数を読めない")
        self.guarded_cwd = str(Path.home() / "repo" / m.group(1))

    def test_mixed_case_get_image_is_denied_in_guarded_repo(self):
        cwd = self.guarded_cwd
        cases = [
            payload("mcp_ComfyUI_get_image", {"id": 1}, cwd=cwd),
            payload("call_mcp_tool", {"ServerName": "ComfyUI", "ToolName": "get_image",
                                      "Arguments": {"id": 1}}, cwd=cwd),
            payload("mcp_comfyui_get_image", {"id": 1}, cwd=cwd),
        ]
        for p in cases:
            with self.subTest(name=p["toolCall"]["name"]):
                rc, out, err = self.run_bridge(p, "--fail-closed", "--allow-if-missing", target=IMAGE_GUARD)
                self.assertEqual(rc, 0, err)
                self.assertEqual(out.get("decision"), "deny", out)

    def test_get_image_outside_guarded_repo_is_allowed(self):
        p = payload("mcp_ComfyUI_get_image", {"id": 1}, cwd="/home/someone/other-repo")
        rc, out, _ = self.run_bridge(p, "--fail-closed", target=IMAGE_GUARD)
        self.assertEqual((rc, out), (0, {}))


class FailClosedTest(BridgeBase):
    """High 3: --fail-closed のときは、どの異常でも exit 0 と decision deny を返す。"""

    def assert_denied(self, stdin, hook_body="print('{}')\n", *extra):
        hook = self.fake_hook(hook_body)
        rc, out, err = self.run_bridge(stdin, "--fail-closed", *extra, target=hook)
        self.assertEqual(rc, 0, err)
        self.assertIsNotNone(out, err)
        self.assertEqual(out.get("decision"), "deny", out)
        self.assertTrue(out.get("reason"))
        return out

    def test_tool_call_not_dict(self):
        self.assert_denied({"toolCall": "run_command"})
        self.assert_denied({"toolCall": ["run_command"]})

    def test_tool_call_missing(self):
        self.assert_denied({"conversationId": "c1"})

    def test_tool_name_invalid(self):
        self.assert_denied({"toolCall": {"args": {}}})
        self.assert_denied({"toolCall": {"name": "", "args": {}}})
        self.assert_denied({"toolCall": {"name": 5, "args": {}}})

    def test_args_not_dict(self):
        self.assert_denied({"toolCall": {"name": "run_command", "args": "ls"}})

    def test_args_null_or_missing_denies(self):
        # 2026-12-21 の Codex 再監査 High 3: args が null のとき空の dict へ倒すと、
        # read_file の Path も call_mcp_tool の ServerName も空になり、ガードが何も見ずに通していた。
        for name in ("read_file", "run_command", "call_mcp_tool"):
            with self.subTest(name=name, case="null"):
                self.assert_denied({"toolCall": {"name": name, "args": None}, "cwd": "/w"})
            with self.subTest(name=name, case="missing"):
                self.assert_denied({"toolCall": {"name": name}, "cwd": "/w"})

    def test_args_null_reaches_no_hook(self):
        # deny は変換の段で決まり、フックは起動されない。
        hook = self.fake_hook("print('{}')\n")
        rc, out, _ = self.run_bridge({"toolCall": {"name": "read_file", "args": None}},
                                     "--fail-closed", target=hook)
        self.assertEqual((rc, out["decision"]), (0, "deny"))
        self.assertFalse(self.captured.exists())

    def test_args_null_allowed_without_fail_closed(self):
        # --fail-closed を付けない呼び方（route-deletes-to-trash.sh）は従来どおり通す。
        hook = self.fake_hook("print('{}')\n")
        rc, out, _ = self.run_bridge({"toolCall": {"name": "run_command", "args": None}}, target=hook)
        self.assertEqual((rc, out), (0, {}))

    def test_stdin_not_json_or_not_object(self):
        self.assert_denied("not json")
        self.assert_denied("[1, 2]")

    def test_target_nonzero_exit(self):
        self.assert_denied(payload("run_command", {"CommandLine": "ls"}), "sys.exit(3)\n")

    def test_target_timeout(self):
        out = self.assert_denied(payload("run_command", {"CommandLine": "ls"}),
                                 "time.sleep(30)\n", "--timeout", "1")
        self.assertIn("タイムアウト", out["reason"])

    def test_target_timeout_kills_grandchild_holding_pipe(self):
        # 孫プロセスが stdout を握ったままでも、--timeout の後に戻ること。
        body = ("import subprocess\n"
                "subprocess.Popen(['sleep', '30'])\n"
                "time.sleep(30)\n")
        hook = self.fake_hook(body)
        rc, out, _ = self.run_bridge(payload("run_command", {"CommandLine": "ls"}),
                                     "--fail-closed", "--timeout", "1", target=hook, timeout=10)
        self.assertEqual((rc, out["decision"]), (0, "deny"))

    def test_target_invalid_json(self):
        self.assert_denied(payload("run_command", {"CommandLine": "ls"}), "print('not json')\n")

    def test_target_json_not_object(self):
        self.assert_denied(payload("run_command", {"CommandLine": "ls"}), "print('[1]')\n")

    def test_unknown_decision_values(self):
        for body in (
            "print(json.dumps({'decision': 'approve'}))\n",
            "print(json.dumps({'decision': 1}))\n",
            "print(json.dumps({'hookSpecificOutput': {'permissionDecision': 'yes'}}))\n",
            "print(json.dumps({'hookSpecificOutput': 'deny'}))\n",
        ):
            with self.subTest(body=body):
                self.assert_denied(payload("run_command", {"CommandLine": "ls"}), body)

    def test_missing_target_denies_unless_allow_if_missing(self):
        missing = self.dir / "nope.py"
        rc, out, _ = self.run_bridge(payload("run_command", {}), "--fail-closed", target=missing)
        self.assertEqual((rc, out["decision"]), (0, "deny"))
        rc, out, _ = self.run_bridge(payload("run_command", {}), "--fail-closed",
                                     "--allow-if-missing", target=missing)
        self.assertEqual((rc, out), (0, {}))

    def test_missing_target_still_validates_input(self):
        # 2026-12-21 の Codex 第 2 回再監査: 対象が無いときも入力を先に検証する。
        # 以前は存在の確認が先で、壊れた入力でも --allow-if-missing の {} が返っていた。
        missing = self.dir / "nope.py"
        for stdin in ({"toolCall": {"name": "read_file", "args": None}}, "not json"):
            with self.subTest(stdin=stdin):
                rc, out, _ = self.run_bridge(stdin, "--fail-closed", "--allow-if-missing", target=missing)
                self.assertEqual((rc, out["decision"]), (0, "deny"))
        rc, out, _ = self.run_bridge(payload("read_file", {"Path": "/w/a.png"}), "--fail-closed",
                                     "--allow-if-missing", target=missing)
        self.assertEqual((rc, out), (0, {}))


class DecisionMappingTest(BridgeBase):
    def decide(self, body, *opts):
        hook = self.fake_hook(body)
        return self.run_bridge(payload("run_command", {"CommandLine": "ls"}), *opts, target=hook)

    def test_known_decisions(self):
        cases = {
            "print(json.dumps({'decision': 'block', 'reason': 'r'}))\n": {"decision": "deny", "reason": "r"},
            "print(json.dumps({'hookSpecificOutput': {'permissionDecision': 'deny', 'permissionDecisionReason': 'r'}}))\n":
                {"decision": "deny", "reason": "r"},
            "print(json.dumps({'hookSpecificOutput': {'permissionDecision': 'ask', 'permissionDecisionReason': 'q'}}))\n":
                {"decision": "ask", "reason": "q"},
            "print(json.dumps({'decision': 'force_ask'}))\n": {"decision": "force_ask", "reason": ""},
            "print(json.dumps({'decision': 'allow'}))\n": {},
            "print(json.dumps({'decision': ''}))\n": {},
            "print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse'}}))\n": {},
            "print('{}')\n": {},
            "pass\n": {},
        }
        for body, expected in cases.items():
            with self.subTest(body=body):
                rc, out, _ = self.decide(body, "--fail-closed")
                self.assertEqual((rc, out), (0, expected))

    def test_fail_open_mode_allows_on_errors(self):
        # --fail-closed を付けない route-deletes-to-trash.sh の呼び方は、異常時に通す（従来どおり）。
        for body in ("sys.exit(2)\n", "print('x')\n", "print(json.dumps({'decision': 'what'}))\n"):
            with self.subTest(body=body):
                rc, out, _ = self.decide(body)
                self.assertEqual((rc, out), (0, {}))
        hook = self.fake_hook("print('{}')\n")
        rc, out, _ = self.run_bridge({"toolCall": "x"}, target=hook)
        self.assertEqual((rc, out), (0, {}))


class HooksJsonTest(unittest.TestCase):
    """High 1 と High 2: hooks.json の matcher と timeout。"""

    @classmethod
    def setUpClass(cls):
        cls.config = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
        cls.groups = cls.config["personal-safety"]["PreToolUse"]

    def bridge_handlers(self):
        for group in self.groups:
            for handler in group["hooks"]:
                if "agy-hook-bridge.py" in handler["command"]:
                    yield group["matcher"], handler

    def test_inner_timeout_is_shorter_than_outer(self):
        import re
        handlers = list(self.bridge_handlers())
        self.assertTrue(handlers)
        for matcher, handler in handlers:
            with self.subTest(command=handler["command"]):
                m = re.search(r"--timeout\s+(\d+)", handler["command"])
                self.assertIsNotNone(m, "内側の --timeout を明示する")
                outer = handler.get("timeout", 30)
                self.assertLessEqual(int(m.group(1)) + 3, outer)

    def test_default_timeout_is_safe(self):
        text = BRIDGE.read_text(encoding="utf-8")
        import re
        m = re.search(r"^DEFAULT_TIMEOUT\s*=\s*(\d+)", text, re.MULTILINE)
        self.assertIsNotNone(m)
        self.assertLessEqual(int(m.group(1)), 7)

    def matching_commands(self, tool_name):
        import re
        hits = []
        for group in self.groups:
            if re.fullmatch(group["matcher"], tool_name):
                hits.extend(h["command"] for h in group["hooks"])
        return hits

    def test_matchers_cover_antigravity_mcp_names(self):
        gh_guard = "guard-gh-target-repo.py"
        image_guard = "guard-image-read.py"
        cases = {
            "call_mcp_tool": {gh_guard, image_guard},
            "mcp_tool": {gh_guard, image_guard},
            "mcp_github_create_issue": {gh_guard},
            "mcp__github__create_issue": {gh_guard},
            "mcp_comfyui_get_image": {image_guard},
            "mcp__comfyui__get_image": {image_guard},
            "read_file": {image_guard},
        }
        for tool, expected in cases.items():
            with self.subTest(tool=tool):
                commands = " ".join(self.matching_commands(tool))
                for guard in expected:
                    self.assertIn(guard, commands)

    def test_run_command_group_unchanged_in_shape(self):
        commands = self.matching_commands("run_command")
        self.assertTrue(any("dcg" in c for c in commands))
        self.assertTrue(any("agy-gh-bot-inject.py" in c for c in commands))


if __name__ == "__main__":
    unittest.main()

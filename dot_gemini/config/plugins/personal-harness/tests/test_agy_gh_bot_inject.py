"""agy-gh-bot-inject.py の単体テスト。

書き換えた CommandLine を実際に bash（と dash、zsh があればそれも）で走らせ、偽の gh、git、
probe が受け取った GH_TOKEN を記録して確かめる。本物の鍵と gh-bot-token.sh は使わない
（HOME を一時ディレクトリへ向け、偽の gh-bot-token.sh を置く）。

経緯: 2026-12-21 の Codex の独立監査（High 4）。正規表現の判定が gh-helper、
git log --grep push、コメント内の GH_TOKEN= を誤認し、command gh version を逃していた。
先頭の export で同じ CommandLine の後続のコマンドへ bot の token が漏れ、token の取得に
失敗すると本人のアカウントで黙って続いていた。
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def _script(name):
    for candidate in (PLUGIN_DIR / "scripts" / name, PLUGIN_DIR / "scripts" / f"executable_{name}"):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(name)


INJECT = _script("agy-gh-bot-inject.py")
TOKEN = "BOT-TOKEN-FAKE"

FAKE_RECORDER = """#!/bin/sh
printf '%s|%s|%s\\n' "$(basename "$0")" "$*" "${GH_TOKEN-<unset>}" >> "$RECORD"
"""


class InjectBase(unittest.TestCase):
    shells = ["bash"]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        hooks = self.home / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        self.token_script = hooks / "gh-bot-token.sh"
        self.set_token_script(ok=True)
        self.key = Path(self.tmp.name) / "key.age"
        self.ident = Path(self.tmp.name) / "key.txt"
        self.key.write_text("k")
        self.ident.write_text("i")
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()
        for name in ("gh", "git", "probe", "gh-helper"):
            p = self.bin / name
            p.write_text(FAKE_RECORDER)
            p.chmod(0o755)
        self.record = Path(self.tmp.name) / "record.txt"

    def tearDown(self):
        self.tmp.cleanup()

    def set_token_script(self, ok):
        body = f"#!/bin/sh\n[ \"$1\" = token ] && echo {TOKEN}\n" if ok else "#!/bin/sh\nexit 1\n"
        self.token_script.write_text(body)
        self.token_script.chmod(0o755)

    def hook_env(self):
        env = {k: v for k, v in os.environ.items() if k != "GH_TOKEN"}
        env.update(HOME=str(self.home), CLAUDE_GH_BOT_KEY=str(self.key),
                   CLAUDE_GH_BOT_AGE_IDENTITY=str(self.ident))
        return env

    def run_hook(self, command, name="run_command"):
        stdin = json.dumps({"toolCall": {"id": "t", "name": name, "args": {"CommandLine": command}}})
        proc = subprocess.run([sys.executable, str(INJECT)], input=stdin, capture_output=True,
                              text=True, env=self.hook_env(), timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def rewritten(self, command):
        out = self.run_hook(command)
        if "overwrite" in out:
            self.assertEqual(out.get("decision"), "allow")
            return out["overwrite"]["CommandLine"]
        return None

    def execute(self, command_line, shell="bash"):
        if self.record.exists():
            self.record.unlink()
        env = self.hook_env()
        env.update(PATH=f"{self.bin}:{os.environ['PATH']}", RECORD=str(self.record))
        proc = subprocess.run([shell, "-c", command_line], capture_output=True, text=True,
                              env=env, timeout=20, cwd=self.tmp.name)
        lines = self.record.read_text().splitlines() if self.record.exists() else []
        return proc, [tuple(line.split("|")) for line in lines]

    def tokens_seen(self, command, shell="bash"):
        """書き換え後のコマンドを走らせ、(プログラム, 引数, GH_TOKEN) の一覧を返す。"""
        line = self.rewritten(command)
        proc, calls = self.execute(line if line is not None else command, shell)
        return line, proc, calls


class DetectionTest(InjectBase):
    def assert_injected(self, command, expected_calls):
        line, proc, calls = self.tokens_seen(command)
        self.assertIsNotNone(line, f"注入されなかった: {command}")
        self.assertNotIn(TOKEN, line, "生の token を CommandLine へ書かない")
        self.assertEqual(calls, expected_calls, proc.stderr)

    def assert_untouched(self, command):
        self.assertIsNone(self.rewritten(command), command)

    def test_plain_gh(self):
        self.assert_injected("gh pr list", [("gh", "pr list", TOKEN)])

    def test_command_wrapper(self):
        self.assert_injected("command gh version", [("gh", "version", TOKEN)])

    def test_env_and_timeout_wrappers(self):
        self.assert_injected("env FOO=1 gh api /user", [("gh", "api /user", TOKEN)])
        self.assert_injected("timeout 5 gh auth status", [("gh", "auth status", TOKEN)])

    def test_assignment_prefix_kept(self):
        self.assert_injected("FOO=1 gh repo view", [("gh", "repo view", TOKEN)])

    def test_absolute_path_and_quoted_name(self):
        line = self.rewritten(f"{self.bin}/gh pr view")
        self.assertIsNotNone(line)
        self.assert_injected('"gh" issue list', [("gh", "issue list", TOKEN)])

    def test_git_push_with_global_options(self):
        self.assert_injected("git -C . -c core.x=y push origin main",
                             [("git", "-C . -c core.x=y push origin main", TOKEN)])
        self.assert_injected("git --no-pager push", [("git", "--no-pager push", TOKEN)])

    def test_gh_helper_is_not_gh(self):
        self.assert_untouched("gh-helper run")

    def test_git_log_grep_push_is_not_push(self):
        self.assert_untouched("git log --grep push")
        self.assert_untouched("git commit -m 'push later'")

    def test_word_gh_as_argument_is_not_command(self):
        self.assert_untouched("echo gh pr list")
        self.assert_untouched("grep -r 'gh ' .")

    def test_comment_and_heredoc_are_ignored(self):
        self.assert_untouched("ls # gh pr list")
        self.assert_untouched("cat <<'EOF'\ngh pr list\ngit push\nEOF\n")

    def test_comment_does_not_opt_out(self):
        self.assert_injected("gh version # GH_TOKEN=", [("gh", "version", TOKEN)])

    def test_quoted_assignment_text_does_not_opt_out(self):
        self.assert_injected("echo 'GH_TOKEN=x'; gh pr list", [("gh", "pr list", TOKEN)])

    def test_command_boundaries(self):
        self.assert_injected("cd . && gh pr list || true", [("gh", "pr list", TOKEN)])
        self.assert_injected("(gh pr list)", [("gh", "pr list", TOKEN)])
        self.assert_injected("if gh pr list; then probe ok; fi",
                             [("gh", "pr list", TOKEN), ("probe", "ok", "<unset>")])
        self.assert_injected("echo $(gh api /user)", [("gh", "api /user", TOKEN)])
        self.assert_injected('echo "`gh api /x`"', [("gh", "api /x", TOKEN)])

    def test_function_body(self):
        self.assert_injected("f() { gh pr list; }; f", [("gh", "pr list", TOKEN)])

    def test_redirections_and_heredoc_input(self):
        # パイプの両側は並行に走り、記録の順番は揺れるので集合で比べる。
        line, proc, calls = self.tokens_seen("gh api /x 2>&1 | probe tail")
        self.assertEqual(set(calls), {("gh", "api /x", TOKEN), ("probe", "tail", "<unset>")})
        self.assert_injected("gh api --input - <<EOF\n{}\nEOF\nprobe next",
                             [("gh", "api --input -", TOKEN), ("probe", "next", "<unset>")])

    def test_shell_c_string(self):
        self.assert_injected("bash -c 'gh pr list'", [("gh", "pr list", TOKEN)])

    def test_xargs(self):
        self.assert_injected("printf 'a\\n' | xargs gh issue view", [("gh", "issue view a", TOKEN)])


class OptOutTest(InjectBase):
    def assert_untouched(self, command):
        self.assertIsNone(self.rewritten(command), command)

    def test_explicit_opt_outs(self):
        for command in (
            "env -u GH_TOKEN gh pr list",
            "env --unset=GH_TOKEN gh pr list",
            "unset GH_TOKEN; gh pr list",
            "GH_TOKEN=abc gh pr list",
            "export GH_TOKEN=abc; gh pr list",
            "env GH_TOKEN=abc gh pr list",
            "env -i gh pr list",
            "bash -c 'unset GH_TOKEN; gh pr list'",
        ):
            with self.subTest(command=command):
                self.assert_untouched(command)


class ScopeTest(InjectBase):
    """後続の無関係なコマンドへ GH_TOKEN を漏らさない。"""

    def test_token_only_reaches_gh(self):
        for shell in ("bash", "dash", "zsh"):
            if not shutil.which(shell):
                continue
            with self.subTest(shell=shell):
                line, proc, calls = self.tokens_seen("probe before; gh pr list; probe after", shell)
                self.assertEqual(calls, [("probe", "before", "<unset>"), ("gh", "pr list", TOKEN),
                                         ("probe", "after", "<unset>")], proc.stderr)

    def test_pipeline_neighbour_does_not_see_token(self):
        line, proc, calls = self.tokens_seen("gh pr list | probe pipe")
        self.assertEqual(set(calls), {("probe", "pipe", "<unset>"), ("gh", "pr list", TOKEN)})

    def test_token_variable_not_left_in_shell(self):
        line = self.rewritten("gh pr list; probe $_phgb_t")
        proc, calls = self.execute(line)
        self.assertIn(("probe", "", "<unset>"), calls)


class TokenFailureTest(InjectBase):
    def test_failure_stops_gh_with_message(self):
        self.set_token_script(ok=False)
        line, proc, calls = self.tokens_seen("gh pr create --fill && probe after")
        self.assertEqual(calls, [], "gh も後続の && も走らない")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("penguinex-agent", proc.stderr)
        self.assertIn("本人", proc.stderr)

    def test_failure_does_not_fall_back_in_sequence(self):
        self.set_token_script(ok=False)
        line, proc, calls = self.tokens_seen("gh pr list; probe after")
        self.assertNotIn("gh", [c[0] for c in calls])
        self.assertIn(("probe", "after", "<unset>"), calls)


class EnvironmentTest(InjectBase):
    def test_no_keys_means_no_injection(self):
        self.key.unlink()
        self.assertEqual(self.run_hook("gh pr list"), {})

    def test_other_tools_and_bad_input(self):
        self.assertEqual(self.run_hook("gh pr list", name="read_file"), {})
        proc = subprocess.run([sys.executable, str(INJECT)], input="not json", capture_output=True,
                              text=True, env=self.hook_env(), timeout=20)
        self.assertEqual((proc.returncode, json.loads(proc.stdout)), (0, {}))

    def test_shebang_script_untouched(self):
        self.assertEqual(self.run_hook("#!/bin/sh\ngh pr list\n"), {})

    def test_unparseable_with_gh_is_denied(self):
        out = self.run_hook("case x in x) gh pr list ;; esac")
        self.assertEqual(out.get("decision"), "deny")
        self.assertTrue(out.get("reason"))
        out = self.run_hook("echo 'unterminated")
        self.assertEqual(out, {})


if __name__ == "__main__":
    unittest.main()

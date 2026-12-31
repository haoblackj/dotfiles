"""bin/gh（bot 名義のラッパー）と agy-gh-bot-inject.py のテスト。

ラッパーは実プロセスで走らせる。一時ディレクトリの HOME に偽の gh-bot-token.sh を置き、
PATH には引数と受け取った GH_TOKEN を記録する偽の gh と probe を置く。
最後の LiveBotTokenTest だけは本物の ~/.claude/hooks/gh-bot-token.sh と鍵で GitHub へ問い合わせる
（鍵が無い環境では飛ばす）。

経緯: 2026-12-21 の Codex 再監査 High 4。CommandLine をシェルの字句解析で書き換える 558 行の版は、
bash -c の後続のコマンドへの継承、set -x での露出、取得失敗後の ; での続行、局所代入での全体の
除外、鍵が無いときの本人のアカウントへの素通しが残った。PATH の 1 行と bin/gh へ置き換えた。
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def _plugin_file(folder, name):
    # chezmoi のソース側（executable_ 付き）とターゲット側のどちらで走らせても同じ物を指す。
    for candidate in (PLUGIN_DIR / folder / name, PLUGIN_DIR / folder / f"executable_{name}"):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(name)


INJECT = _plugin_file("scripts", "agy-gh-bot-inject.py")
WRAPPER = _plugin_file("bin", "gh")
TOKEN = "ghs_fixture_bot"
PATH_LINE = 'if [ "${AGY_GH_USE_PERSONAL:-}" = 1 ]; then export AGY_GH_USE_PERSONAL=unconfirmed; fi; PATH="$HOME/.gemini/config/plugins/personal-harness/bin:$PATH"\n'
REAL_TOKEN_SCRIPT = Path.home() / ".claude" / "hooks" / "gh-bot-token.sh"
REAL_KEY = Path(os.environ.get(
    "CLAUDE_GH_BOT_KEY",
    Path.home() / ".local/share/claude-private/secrets/penguinex-agent/private-key.pem.age"))

FAKE_RECORDER = """#!/bin/sh
printf '%s|%s|%s\\n' "$(basename "$0")" "$*" "${GH_TOKEN-<unset>}" >> "$RECORD"
if [ "$1 $2" = "auth git-credential" ]; then
    cat >/dev/null
    printf 'username=x-access-token\\npassword=%s\\n' "${GH_TOKEN-}"
fi
"""


def run_group(cmd, env, timeout, cwd):
    """プロセスグループで走らせ、timeout でグループごと止めて失敗にする。

    ラッパーが自分を exec し続ける退行では、subprocess.run の timeout は bash だけを止め、
    パイプを握った孫が回り続けてテストが返らなかった（2026-12-21 に壊したラッパーで実測）。
    """
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env=env, cwd=cwd, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise AssertionError(f"{timeout} 秒で終わらない（再帰の疑い）: {cmd[-1]!r}") from None
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def install_wrapper(bin_dir: Path) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = bin_dir / "gh"
    shutil.copyfile(WRAPPER, target)
    target.chmod(0o755)
    return target


class WrapperBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.plugin_bin = self.home / ".gemini/config/plugins/personal-harness/bin"
        self.wrapper = install_wrapper(self.plugin_bin)
        self.record = root / "record.txt"
        self.token_calls = root / "token-calls.txt"
        self.hooks = self.home / ".claude" / "hooks"
        self.hooks.mkdir(parents=True)
        self.token_script = self.hooks / "gh-bot-token.sh"
        self.set_token_script("ok")
        self.fake_bin = root / "fakebin"
        self.fake_bin.mkdir()
        for name in ("gh", "probe", "gh-helper"):
            p = self.fake_bin / name
            p.write_text(FAKE_RECORDER)
            p.chmod(0o755)
        self.base_path = f"{self.fake_bin}:/usr/bin:/bin"

    def tearDown(self):
        self.tmp.cleanup()

    def set_token_script(self, mode):
        bodies = {
            "ok": f"echo {TOKEN}",
            "fail": "exit 1",
            "empty": "exit 0",
        }
        self.token_script.write_text(
            "#!/bin/sh\n" f'echo "$1" >> "{self.token_calls}"\n' + bodies[mode] + "\n")
        self.token_script.chmod(0o755)

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("GH_TOKEN", "GITHUB_TOKEN", "AGY_GH_USE_PERSONAL", "SHELLOPTS", "BASH_ENV", "ENV")}
        env.update(HOME=str(self.home), PATH=self.base_path, RECORD=str(self.record),
                   XDG_RUNTIME_DIR=str(Path(self.tmp.name) / "run"))
        env.update(extra)
        return env

    def run_shell(self, script, shell="bash", timeout=10, **env):
        """PATH の 1 行を先頭に足したスクリプトを走らせ、(proc, 記録した呼び出し) を返す。"""
        proc = run_group([shell, "-c", PATH_LINE + script], self.env(**env), timeout, self.tmp.name)
        lines = self.record.read_text().splitlines() if self.record.exists() else []
        return proc, [tuple(line.split("|")) for line in lines]

    def token_script_called(self):
        return self.token_calls.exists()


class WrapperScopeTest(WrapperBase):
    """token は本物の gh の環境にだけ入り、外へ出ない。"""

    def test_gh_gets_bot_token(self):
        proc, calls = self.run_shell("gh pr list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls, [("gh", "pr list", TOKEN)])

    def test_following_commands_do_not_see_token(self):
        for script in ("gh pr list; probe", "gh pr list && probe", "gh pr list | probe",
                       "probe; gh pr list; probe"):
            with self.subTest(script=script):
                self.record.unlink(missing_ok=True)
                proc, calls = self.run_shell(script)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                for prog, _, token in calls:
                    self.assertEqual(token, TOKEN if prog == "gh" else "<unset>", calls)

    def test_bash_c_env_after_gh_has_no_token(self):
        proc, calls = self.run_shell("bash -c 'gh api /user; env'")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls, [("gh", "api /user", TOKEN)])
        self.assertNotIn(TOKEN, proc.stdout)
        self.assertFalse(re.search(r"^GH_TOKEN=", proc.stdout, re.MULTILINE))

    def test_set_x_in_caller_does_not_print_token(self):
        for script in ("set -x; gh pr list; probe", "bash -x -c 'gh pr list'"):
            with self.subTest(script=script):
                proc, _ = self.run_shell(script)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("gh pr list", proc.stderr)
                self.assertNotIn(TOKEN, proc.stderr + proc.stdout)

    def test_other_shells(self):
        for shell in ("sh", "dash", "zsh"):
            if not shutil.which(shell):
                continue
            with self.subTest(shell=shell):
                self.record.unlink(missing_ok=True)
                proc, calls = self.run_shell("gh pr list; probe", shell=shell)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(calls, [("gh", "pr list", TOKEN), ("probe", "", "<unset>")])

    def test_gh_helper_untouched(self):
        proc, calls = self.run_shell("gh-helper x")
        self.assertEqual(calls, [("gh-helper", "x", "<unset>")])
        self.assertFalse(self.token_script_called())


class WrapperFailureTest(WrapperBase):
    """token を取れないときは本人のアカウントで走らせずに非 0 で止まる。"""

    def assert_stopped(self, proc, calls):
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("[personal-harness]", proc.stderr)
        self.assertNotIn(("gh", "pr create", "<unset>"), calls)
        self.assertFalse([c for c in calls if c[1] == "pr create"], calls)

    def test_token_script_fails(self):
        self.set_token_script("fail")
        self.assert_stopped(*self.run_shell("gh pr create"))

    def test_token_script_prints_nothing(self):
        self.set_token_script("empty")
        self.assert_stopped(*self.run_shell("gh pr create"))

    def test_token_script_missing(self):
        self.token_script.unlink()
        self.assert_stopped(*self.run_shell("gh pr create"))

    def test_key_missing_with_real_token_script(self):
        # 本物の gh-bot-token.sh を一時の HOME へ写し、鍵とキャッシュの無い状態で走らせる。
        if not REAL_TOKEN_SCRIPT.is_file():
            self.skipTest("gh-bot-token.sh が無い環境")
        shutil.copyfile(REAL_TOKEN_SCRIPT, self.token_script)
        self.token_script.chmod(0o755)
        age = shutil.which("age")
        if age:
            self.base_path = f"{self.fake_bin}:{Path(age).parent}:/usr/bin:/bin"
        proc, calls = self.run_shell(
            "gh pr create", CLAUDE_GH_BOT_KEY=str(Path(self.tmp.name) / "no-key.age"),
            CLAUDE_GH_BOT_AGE_IDENTITY=str(Path(self.tmp.name) / "no-id.txt"))
        self.assert_stopped(proc, calls)

    def test_failure_stops_and_semicolon_continues_without_token(self):
        # 取得に失敗した gh は止まり、; の後ろのコマンドは token 無しのまま走る（本人へ倒さない）。
        self.set_token_script("fail")
        proc, calls = self.run_shell("gh pr create; probe")
        self.assertEqual(calls, [("probe", "", "<unset>")])


class WrapperBypassTest(WrapperBase):
    def test_personal_opt_in(self):
        proc, calls = self.run_shell("AGY_GH_USE_PERSONAL=1 gh auth status")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls, [("gh", "auth status", "<unset>")])
        self.assertFalse(self.token_script_called())

    def test_other_token_stops(self):
        for var in ("GH_TOKEN", "GITHUB_TOKEN"):
            proc, calls = self.run_shell("gh api /user", **{var: "given"})
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(calls)
            self.assertTrue(self.token_script_called())

    def test_failed_helper_stops_git(self):
        self.set_token_script("fail")
        proc, calls = self.run_shell("gh auth git-credential get")
        self.assertEqual(proc.stdout, "quit=true\n\n")
        self.assertEqual(proc.returncode, 0)
        self.assertFalse(calls)

    def test_empty_or_wrong_git_reply_stops(self):
        for body in ("exit 1", "exit 0", "echo username=user; echo password=other", f"echo password={TOKEN}"):
            (self.fake_bin / "gh").write_text("#!/bin/sh\n" + body + "\n")
            proc, _ = self.run_shell("gh auth git-credential get")
            self.assertEqual(proc.stdout, "quit=true\n\n")
            self.assertEqual(proc.returncode, 0)

    def test_no_recursion_with_duplicate_and_symlinked_wrapper_dirs(self):
        link_dir = Path(self.tmp.name) / "linkbin"
        link_dir.mkdir()
        (link_dir / "gh").symlink_to(self.wrapper)
        self.base_path = f"{link_dir}:{self.plugin_bin}:{self.fake_bin}:/usr/bin:/bin"
        proc, calls = self.run_shell("gh pr list", timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls, [("gh", "pr list", TOKEN)])

    def test_no_ping_pong_between_distinct_wrapper_copies(self):
        # 実体の違う 2 つのラッパーが PATH に並ぶと、PATH から自分だけ除いて相手を exec し合い、
        # 終わらなかった（2026-12-21、フックの PATH の下で LiveBotTokenTest が 60 秒で止まった）。
        dir1 = install_wrapper(Path(self.tmp.name) / "dir1").parent
        dir2 = install_wrapper(Path(self.tmp.name) / "dir2").parent
        self.base_path = f"{dir1}:{dir2}:{self.fake_bin}:/usr/bin:/bin"
        for extra in ({}, {"GH_TOKEN": "given"}, {"AGY_GH_USE_PERSONAL": "1"}):
            with self.subTest(env=extra):
                self.record.unlink(missing_ok=True)
                self.token_calls.unlink(missing_ok=True)
                proc, calls = self.run_shell("gh pr list", timeout=10, **extra)
                if extra:
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertFalse(calls)
                    continue
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(calls, [("gh", "pr list", TOKEN)])
                token_calls = (self.token_calls.read_text().splitlines()
                               if self.token_calls.exists() else [])
                self.assertEqual(len(token_calls), 3, token_calls)

    def test_no_real_gh_exits_instead_of_looping(self):
        self.base_path = f"{self.plugin_bin}:/usr/bin:/bin"
        for extra in ({}, {"GH_TOKEN": "given"}):
            with self.subTest(env=extra):
                proc, _ = self.run_shell("gh pr list", timeout=10, **extra)
                self.assertEqual(proc.returncode, 127, proc.stderr)
                self.assertIn("本物の gh", proc.stderr)


class GitCredentialHelperTest(WrapperBase):
    """git push の認証（credential helper の !gh auth git-credential）もラッパーを通る。"""

    def test_credential_fill_uses_wrapper(self):
        gitconfig = Path(self.tmp.name) / "gitconfig"
        gitconfig.write_text('[credential "https://github.com"]\n\thelper =\n'
                             "\thelper = !gh auth git-credential\n")
        proc, calls = self.run_shell(
            "printf 'protocol=https\\nhost=github.com\\n\\n' | git credential fill",
            GIT_CONFIG_GLOBAL=str(gitconfig), GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls, [("gh", "auth git-credential get", TOKEN)])
        self.assertIn(f"password={TOKEN}", proc.stdout)


class InjectTest(unittest.TestCase):
    def decide(self, command, name="run_command"):
        stdin = json.dumps({"toolCall": {"id": "t", "name": name, "args": {"CommandLine": command}}})
        return self.run_inject(stdin)

    def run_inject(self, stdin):
        proc = subprocess.run([sys.executable, str(INJECT)], input=stdin, capture_output=True,
                              text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_full_path_gh_is_denied(self):
        for command in (
            "/home/linuxbrew/.linuxbrew/bin/gh pr list",
            "/usr/bin/gh api /user",
            "./gh version",
            "cd /r && /usr/bin/gh pr create",
            "ls; /usr/bin/gh pr list",
            "echo x | /usr/bin/gh api -",
            "command /usr/bin/gh pr list",
            "env FOO=1 /usr/bin/gh pr list",
            "FOO=1 /usr/bin/gh pr list",
            "timeout 5 /usr/bin/gh pr list",
            '"/usr/bin/gh" pr list',
            "x=$(/usr/bin/gh pr list)",
            "(/usr/bin/gh pr list)",
            "bash -c '/usr/bin/gh pr list'",
            "ls\n/usr/bin/gh pr list",
            "if true; then /usr/bin/gh pr list; fi",
            # 2026-12-21 の Codex 第 2 回再監査: if 等の直後、パス付きの前置き、コメント内の例外語。
            "if /usr/bin/gh pr list; then :; fi",
            "while /usr/bin/gh pr list; do :; done",
            "/usr/bin/env /usr/bin/gh pr list",
            "/usr/bin/timeout 5 /usr/bin/gh pr list",
            "/usr/bin/gh pr list # AGY_GH_USE_PERSONAL=1",
            "/usr/bin/gh pr list\n# AGY_GH_USE_PERSONAL=1",
        ):
            with self.subTest(command=command):
                out = self.decide(command)
                self.assertEqual(out.get("decision"), "deny", out)
                self.assertIn("別の名義で再試行しない", out["reason"])

    def test_not_denied(self):
        for command in ("/path/to/gh-helper run", "echo /usr/bin/gh", "ls -la /usr/bin/gh",
                        "cat ~/.config/gh/hosts.yml", "which gh", "git -C /r/gh status",
                        "AGY_GH_USE_PERSONAL=1 /usr/bin/gh auth status",
                        "AGY_GH_USE_PERSONAL=1 /usr/bin/gh auth status # 本人で確認",
                        "echo '#'; AGY_GH_USE_PERSONAL=1 /usr/bin/gh auth status"):
            with self.subTest(command=command):
                self.assertNotEqual(self.decide(command).get("decision"), "deny")

    def test_path_line_is_prepended(self):
        for command in ("gh pr list", "git push origin HEAD", "gh-helper x",
                        "git log --grep push", "cd /r && gh pr create --fill"):
            with self.subTest(command=command):
                out = self.decide(command)
                self.assertEqual(out, {"decision": "allow",
                                       "overwrite": {"CommandLine": PATH_LINE + command}})

    def test_unrelated_commands_untouched(self):
        for command in ("ls -la", "echo hi", "#!/bin/bash\ngh pr list", "  #!/bin/sh\ngit push"):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), {})

    def test_other_tools_and_bad_input_untouched(self):
        self.assertEqual(self.decide("gh pr list", name="read_file"), {})
        for stdin in ("not json", "[1]", '{"toolCall": "x"}', '{"toolCall": {"name": "run_command"}}',
                      '{"toolCall": {"name": "run_command", "args": null}}',
                      '{"toolCall": {"name": "run_command", "args": {"CommandLine": 3}}}'):
            with self.subTest(stdin=stdin):
                self.assertEqual(self.run_inject(stdin), {})

    def test_hook_output_contains_no_secret(self):
        out = json.dumps(self.decide("gh pr list"))
        self.assertNotIn("GH_TOKEN", out)
        self.assertNotIn("gh-bot-token", out)

    def test_inject_is_small(self):
        # 558 行の字句解析へ戻さない（2026-12-21 の再監査 High 4 の設計判断）。
        self.assertLessEqual(len(INJECT.read_text(encoding="utf-8").splitlines()), 60)


@unittest.skipUnless(REAL_TOKEN_SCRIPT.is_file() and REAL_KEY.is_file(), "bot の鍵が無い環境")
class LiveBotTokenTest(unittest.TestCase):
    """本物の gh-bot-token.sh で GitHub へ問い合わせ、token が後続のコマンドに残らないこと。"""

    def test_installation_repositories_and_no_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            wrapper_dir = Path(tmp) / "bin"
            install_wrapper(wrapper_dir)
            env = {k: v for k, v in os.environ.items()
                   if k not in ("GH_TOKEN", "GITHUB_TOKEN", "AGY_GH_USE_PERSONAL", "SHELLOPTS", "BASH_ENV")}
            wrapped = dict(env, PATH=f"{wrapper_dir}:{env['PATH']}")
            # /installation/repositories は installation token でしか呼べない（本人の token は 403）。
            proc = run_group(
                ["bash", "-c", "set -x; gh api /installation/repositories --jq .total_count; env"],
                wrapped, 60, tmp)
            # 失敗の文面へ token を出さない（2026-12-21 の Codex 第 2 回再監査）。assertNotIn や
            # 行のリストを渡す assertFalse は、失敗したとき比べた文字列をそのままトレースバックへ書く。
            self.assertEqual(proc.returncode, 0, re.sub(r"gh[a-z]_\w+", "<redacted>", proc.stderr[-500:]))
            first, *rest = proc.stdout.splitlines()
            self.assertGreater(int(first), 0)
            self.assertFalse(any(line.startswith("GH_TOKEN=") for line in rest), "GH_TOKEN leaked to env")
            real_token = subprocess.run([str(REAL_TOKEN_SCRIPT), "token"], capture_output=True,
                                        text=True, env=env, timeout=60).stdout.strip()
            self.assertTrue(real_token, "real bot token is empty")
            self.assertFalse(real_token in (proc.stdout + proc.stderr), "real bot token leaked to output")


if __name__ == "__main__":
    unittest.main()

"""登録されたコマンドに合成入力を与える。実ホームの検査や画像は使わない。"""
import json
import os
from pathlib import Path
import shutil
import subprocess


HOOKS = Path(__file__).resolve().parents[1]
SETTINGS = HOOKS.parents[1] / "linked/claude/settings.json"


def test_pretool_receipts(tmp_path):
    dest = tmp_path / ".claude/hooks"
    dest.mkdir(parents=True)
    shutil.copyfile(HOOKS / "pretool.py", dest / "pretool.py")
    groups = json.loads(SETTINGS.read_text())["hooks"]["PreToolUse"]
    hooks = {h["command"].split()[-1]: h for row in groups for h in row["hooks"]
             if "/pretool.py" in h.get("command", "")}
    assert set(hooks) == {"trash", "git", "image"}
    for kind, hook in hooks.items():
        assert hook["onFailure"] == "block"
        read = kind == "image"
        payload = json.dumps(dict(hook_event_name="PreToolUse", cwd=str(tmp_path),
                                  tool_name="Read" if read else "Bash",
                                  tool_input={"file_path": "demo"} if read else {"command": "git status"}))

        def run():
            return subprocess.run(["/bin/sh", "-c", hook["command"]], input=payload,
                                  text=True, capture_output=True, timeout=10, cwd=tmp_path,
                                  env={"HOME": str(tmp_path), "PATH": os.defpath})

        if read:
            script = tmp_path / ".local/share/claude-private/hooks/guard-image-read.py"
            script.parent.mkdir(parents=True)
            script.write_text('print("image clear")')
        else:
            name = "route-deletes-to-trash.sh" if kind == "trash" else "executable_guard-destructive-git.sh"
            script = dest / name.removeprefix("executable_")
            shutil.copyfile(HOOKS / name, script)
        result = run()
        assert result.returncode == 0 and result.stdout == ""
        script.write_text("")
        assert run().returncode == 2
        script.unlink()
        assert run().returncode == 2


def test_shell_protection(tmp_path):
    """Neither product needs a Claude session. All commands are hook inputs only."""
    root = HOOKS.parents[1]
    plugin = Path("dot_gemini/config/plugins/personal-harness")
    target = tmp_path / ".gemini/config/plugins/personal-harness"
    (target / "scripts").mkdir(parents=True)
    bridge = "agy-hook-bridge.py"
    shutil.copyfile(root / plugin / "scripts" / ("executable_" + bridge), target / "scripts" / bridge)
    dest = tmp_path / ".claude/hooks"
    dest.mkdir(parents=True)
    for name in ("pretool.py", "route-deletes-to-trash.sh", "executable_guard-destructive-git.sh"):
        shutil.copyfile(HOOKS / name, dest / name.removeprefix("executable_"))
    rows = json.loads((root / plugin / "hooks.json").read_text())["personal-safety"]["PreToolUse"]
    agy = [h["command"] for row in rows if row["matcher"] == "run_command"
           for h in row["hooks"] if "--checked git " in h["command"]]
    assert len(agy) == 1
    codex = json.loads((root / "docs/codex-shell-pretooluse.json").read_text())
    assert codex["matcher"] == "^Bash$" and len(codex["hooks"]) == 2

    def run(cmd, antigravity=False):
        if antigravity:
            data = dict(cwd=str(tmp_path), toolCall=dict(name="run_command", args=dict(CommandLine=cmd)))
        else:
            data = dict(hook_event_name="PreToolUse", tool_name="Bash",
                        tool_input=dict(command=cmd), cwd=str(tmp_path))
        commands = agy if antigravity else [h["command"] for h in codex["hooks"]]
        blocked = False
        for script in commands:
            p = subprocess.run(["/bin/sh", "-c", script], cwd=tmp_path, input=json.dumps(data),
                               capture_output=True, text=True, timeout=10,
                               env={"HOME": str(tmp_path), "PATH": os.defpath})
            if antigravity:
                assert p.returncode == 0
                result = json.loads(p.stdout)
                assert result == {} or result.get("decision") == "deny"
                blocked |= result.get("decision") == "deny"
            else:
                assert p.returncode in (0, 2)
                blocked |= p.returncode == 2
        return blocked

    for product in (True, False):
        for cmd in ("git status", "git clean -nfd", "git branch -d merged",
                    "git push origin feature", "echo 'git reset --hard'", "trash-put note"):
            assert not run(cmd, product)
        for cmd in ("git push --force-with-lease", "git -C . push --force-with-lease=main",
                    "git reset --hard", "git clean -fd", "git branch -D feature", 42):
            assert run(cmd, product)
    for cmd in ("rm note", "find out -delete", "shred note"):
        assert run(cmd)
    for name in ("guard-destructive-git.sh", "pretool.py", "route-deletes-to-trash.sh"):
        file = dest / name
        old = file.read_bytes()
        for action in (lambda: file.write_bytes(b""), file.unlink):
            action()
            assert run("git status")
            if name != "route-deletes-to-trash.sh":
                assert run("git status", True)
        file.write_bytes(old)

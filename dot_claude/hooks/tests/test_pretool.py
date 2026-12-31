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

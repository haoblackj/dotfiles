"""work-record-context.py の単体テスト。一時の git リポジトリで確かめ、本物のリポジトリは使わない。"""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

HOOK_PATH = Path(__file__).resolve().parent.parent / "executable_work-record-context.py"
spec = importlib.util.spec_from_file_location("work_record_context", HOOK_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

RECORD = """---
title: 状態の持ち方
status: {status}
---

## 次に Claude がすること
- PRTS を本番へ入れる

## リーダーに決めてほしいこと
{ask}
"""


def git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, env=env)


def invoke(mode, payload):
    out = io.StringIO()
    with patch("sys.argv", ["x", mode]), patch("sys.stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(out):
        mod.main()
    text = out.getvalue().strip()
    return json.loads(text)["hookSpecificOutput"]["additionalContext"] if text else ""


def run(mode, payload):
    """旧処理の復元用試験。登録された実行入口は下のDispatchTestで別に検査。"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        {"session": mod.session, "prompt": mod.prompt}[mode](payload)
    text = out.getvalue().strip()
    return json.loads(text)["hookSpecificOutput"]["additionalContext"] if text else ""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "init")
        (self.root / "docs" / "work").mkdir(parents=True)
        self.env = patch.dict(os.environ, {"TMPDIR": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def write(self, name="a.md", status="active", ask="- 公開してよいか"):
        p = self.root / "docs" / "work" / name
        p.write_text(RECORD.format(status=status, ask=ask), encoding="utf-8")
        return p


class DispatchTest(Base):
    def test_silent_even_with_stale_record_and_no_backlog_yet(self):
        self.write()
        for mixed in (False, True):
            if mixed:
                folder = self.root / "backlog"
                folder.mkdir()
                (folder / "config.yml").write_text("project_name: Test")
            with patch.object(mod, "git") as git_call, patch.object(mod, "records") as records, patch.object(mod, "state_file") as state:
                for mode, source in [("session", s) for s in ("startup", "resume", "clear", "unknown")] + [("prompt", "compact")]:
                    self.assertEqual(invoke(mode, {"cwd": str(self.root), "source": source}), "")
                for call in (git_call, records, state):
                    call.assert_not_called()

    def test_compact_preserves_cancellations_without_mandatory_lookup(self):
        sid = "a1b2c3d4-0000-4000-8000-000000000001"
        value = {"cwd": str(self.root), "source": "compact", "session_id": sid}
        expected = invoke("session", value)
        self.assertIn("未記録の訂正・中止", expected)
        self.assertIn("通常は案件の記録で続ける", expected)
        self.assertIn("後の訂正・撤回", expected)
        self.assertNotIn("prts", expected.lower())
        self.assertNotIn(sid, expected)
        self.assertIn("関連する実行・送信・引用だけ保留", expected)
        self.write()
        (self.root / "backlog").mkdir()
        path = self.root / "backlog" / "config.yml"
        path.write_text("project_name: unrelated")
        with patch.object(mod, "git") as called, patch.object(mod, "records") as records:
            self.assertEqual(invoke("session", dict(value, transcript_path=str(path))), expected)
            called.assert_not_called()
            records.assert_not_called()
        self.assertNotIn("状態の持ち方", expected)
        self.assertNotIn("unrelated", expected)
        self.assertNotIn("--session", invoke("session", dict(value, session_id="bad; value")))
        self.assertEqual(expected, invoke("session", dict(value, session_id=None)))


class SessionTest(Base):
    def test_lists_open_records_without_body(self):
        p = self.write()
        self.write("done.md", status="done")
        text = run("session", {"cwd": str(self.root), "source": "startup"})
        self.assertIn("状態の持ち方", text)
        self.assertIn(str(p), text)
        self.assertIn("次の一手: PRTS を本番へ入れる", text)
        self.assertIn("リーダーに決めてほしいこと 1 件", text)
        self.assertNotIn("done.md", text)
        self.assertNotIn("圧縮の前", text)

    def test_compact_asks_to_write_back(self):
        self.write()
        text = run("session", {"cwd": str(self.root), "source": "compact"})
        self.assertIn("圧縮の前に決まったこと", text)

    def test_startup_states_priority_order(self):
        self.write()
        text = run("session", {"cwd": str(self.root), "source": "startup"})
        order = ["安全と権限の決まり", "いまの会話でのリーダーの指示", "作業記録の有効な判断（出どころが端末からの入力か PRTS の指摘の物。リーダーの判断として扱う）",
                 "CLAUDE.md の一般の決まり", "作業記録のうち Claude の技術の判断"]
        positions = [text.index(o) for o in order]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("記録の判断に従う", text)
        self.assertNotIn("リーダーが決めた", text)

    def test_ignores_files_without_front_matter(self):
        self.write()
        (self.root / "docs" / "work" / "README.md").write_text("# 作業記録の置き場\n\n説明だけの文書\n", encoding="utf-8")
        text = run("session", {"cwd": str(self.root), "source": "startup"})
        self.assertIn("状態の持ち方", text)
        self.assertNotIn("README", text)

    def test_no_output_when_only_files_without_front_matter(self):
        (self.root / "docs" / "work" / "README.md").write_text("# 作業記録の置き場\n", encoding="utf-8")
        self.assertEqual(run("session", {"cwd": str(self.root), "source": "startup"}), "")

    def transcript(self, entries):
        path = Path(self.tmp.name) / "t.jsonl"
        with path.open("w", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n")
        return str(path)

    @staticmethod
    def said(text, at="2026-11-20T01:00:00.000Z", **extra):
        base = {"type": "user", "timestamp": at, "message": {"role": "user", "content": text},
                "origin": {"kind": "human"}, "promptSource": "typed"}
        return {**base, **extra}

    @staticmethod
    def queued(text, kind="human", at="2026-11-20T01:00:00.000Z"):
        return {"type": "attachment", "timestamp": at,
                "attachment": {"type": "queued_command", "prompt": text, "origin": {"kind": kind}, "humanTurn": True}}

    @staticmethod
    def boundary(at="2026-11-20T01:00:00.000Z"):
        return {"type": "system", "subtype": "compact_boundary", "content": "Conversation compacted", "timestamp": at}

    def compact(self, entries, session_id="sid-1"):
        path = self.transcript(entries)
        return run("session", {"cwd": str(self.root), "source": "compact", "transcript_path": path,
                               "session_id": session_id})

    @staticmethod
    def inputs_block(text):
        return text[text.index("端末からの入力"):]

    def test_compact_quotes_inputs_after_the_previous_boundary(self):
        self.write()
        text = self.compact([
            self.said("一つ前の圧縮より前の指示"),
            self.boundary(),
            self.said("やっぱり公開はしない"),
            self.said("前のセッションからの引き継ぎ。続ける"),
            self.said("いいよ", promptSource="suggestion_accepted"),
            self.said("The plugin sent a message", origin={"kind": "plugin"}),
            self.said("<system-reminder>x</system-reminder>"),
            self.said([{"type": "text", "text": "この画像の通りに直して"}, {"type": "image", "source": {}}]),
            self.queued("待ち行列の指示"),
            self.queued("peer の連絡", kind="peer"),
            self.boundary(),
        ])
        for present in ("「やっぱり公開はしない」", "「いいよ」", "この画像の通りに直して", "「待ち行列の指示」"):
            self.assertIn(present, text)
        for absent in ("一つ前の圧縮より前の指示", "前のセッションからの引き継ぎ", "The plugin", "system-reminder", "peer の連絡"):
            self.assertNotIn(absent, text)

    def test_single_boundary_reads_from_the_start(self):
        self.write()
        text = self.compact([self.said("最初の指示"), self.boundary()])
        self.assertIn("「最初の指示」", text)

    def test_injected_inputs_are_treated_as_leader_input_without_claiming_who_typed(self):
        self.write()
        text = self.compact([self.said("公開はしない"), self.boundary()])
        block = self.inputs_block(text)
        self.assertIn("端末からの入力（リーダーの入力として扱う", block)
        self.assertIn("記録には原文を写さず、要旨と出典（prts quote で確かめる）を書く", block)
        self.assertNotIn("リーダーが打った", block)
        self.assertNotIn("記録の判断に従う", text)

    def test_priority_names_terminal_and_prts_decisions_as_leader_decisions(self):
        self.write()
        text = run("session", {"cwd": str(self.root), "source": "startup"})
        self.assertIn("作業記録の有効な判断（出どころが端末からの入力か PRTS の指摘の物。リーダーの判断として扱う）", text)

    def test_queued_attachment_and_a_queued_user_line_with_the_same_text_are_both_injected(self):
        # 途中で取り込まれた入力は待ち行列から外れ（queue-operation の remove、absorbed_mid_turn）、user の行にならない。
        # 同じ文の user の行は別々に送った入力なので、本文が同じでも両方を差し込む
        self.write()
        queued = self.queued("途中で打った指示")
        queued["uuid"], queued["attachment"]["source_uuid"] = "q-1", "c-1"
        text = self.compact([
            queued,
            self.said("途中で打った指示", promptSource="queued", uuid="u-1"),
            self.boundary(),
        ])
        self.assertEqual(text.count("「途中で打った指示」"), 2)

    def test_the_same_input_line_written_twice_is_injected_once(self):
        # 一つにするのは、記録の項目（user の行は uuid、添付は source_uuid）が同じ行だけ
        self.write()
        a = self.queued("添付の指示")
        a["uuid"], a["attachment"]["source_uuid"] = "q-1", "c-1"
        b = self.queued("添付の指示")
        b["uuid"], b["attachment"]["source_uuid"] = "q-2", "c-1"
        line = self.said("同じ行の指示", uuid="u-1")
        text = self.compact([a, b, line, line, self.said("同じ行の指示", uuid="u-2", at="2026-11-20T01:05:00.000Z"),
                             self.boundary()])
        self.assertEqual(text.count("「添付の指示」"), 1)
        self.assertEqual(text.count("「同じ行の指示」"), 2)

    def test_same_text_without_uuid_is_injected_each_time(self):
        # 項目の無い行は、同じ入力の二重の行か別々の入力かを区別できないので、まとめない
        self.write()
        text = self.compact([
            self.said("あとで同じ文をもう一度打った", at="2026-11-20T01:05:00.000Z"),
            self.said("あとで同じ文をもう一度打った", at="2026-11-20T01:09:00.000Z"),
            self.boundary(),
        ])
        self.assertEqual(text.count("「あとで同じ文をもう一度打った」"), 2)

    def test_a_line_seen_before_the_previous_boundary_is_still_injected_after_it(self):
        # 一つにするのは区間の中だけ。境目より前に同じ項目の行があっても、差し込む区間の行は落とさない
        self.write()
        line = self.said("境目をまたいだ指示", uuid="u-1")
        text = self.compact([line, self.boundary(), line, self.boundary()])
        self.assertEqual(text.count("「境目をまたいだ指示」"), 1)

    def test_same_short_text_typed_later_is_not_paired_with_an_old_queued_attachment(self):
        self.write()
        text = self.compact([
            self.queued("続けて", at="2026-11-20T01:00:00.000Z"),
            self.said("別の指示", at="2026-11-20T01:01:00.000Z"),
            self.said("続けて", promptSource="queued", at="2026-11-20T01:30:00.000Z"),
            self.boundary(),
        ])
        self.assertEqual(text.count("「続けて」"), 2)

    def test_compact_keeps_latest_eight_and_counts_the_rest(self):
        self.write()
        text = self.compact([self.said(f"指示{i}") for i in range(1, 11)] + [self.boundary()], session_id="abc-123")
        self.assertNotIn("「指示2」", text)
        self.assertIn("「指示3」", text)
        self.assertIn("「指示10」", text)
        self.assertIn("ほか 2 件", text)
        self.assertIn("prts candidates --session abc-123", text)

    def test_other_worktree_record_mtime_does_not_hide_inputs(self):
        self.write()
        wt = Path(self.tmp.name) / "wt"
        git(self.root, "worktree", "add", "-q", "-b", "feat", str(wt))
        (wt / "docs" / "work").mkdir(parents=True, exist_ok=True)
        other = wt / "docs" / "work" / "w.md"
        other.write_text(RECORD.format(status="active", ask="なし"), encoding="utf-8")
        future = time.time() + 86400
        os.utime(other, (future, future))
        text = self.compact([self.said("公開はしない", at="2026-01-01T00:00:00.000Z"), self.boundary()])
        self.assertIn("「公開はしない」", text)

    def test_record_touched_after_input_does_not_hide_it(self):
        p = self.write()
        future = time.time() + 86400
        os.utime(p, (future, future))
        text = self.compact([self.said("公開はしない", at="2026-01-01T00:00:00.000Z"), self.boundary()])
        self.assertIn("「公開はしない」", text)

    def test_reads_crlf_front_matter(self):
        p = self.root / "docs" / "work" / "crlf.md"
        p.write_bytes(RECORD.format(status="done", ask="なし").replace("\n", "\r\n").encode("utf-8"))
        self.write("open.md", status="waiting")
        text = run("session", {"cwd": str(self.root), "source": "startup"})
        self.assertNotIn("crlf.md", text)
        self.assertIn("open.md", text)
        self.assertEqual(mod.front("---\r\ntitle: 題\r\nstatus: done\r\n---\r\n本文")["status"], "done")

    def test_inputs_since_boundary_returns_omitted_count(self):
        path = self.transcript([self.said(f"指示{i}") for i in range(12)])
        got, omitted = mod.inputs_since_boundary(path)
        self.assertEqual(len(got), 8)
        self.assertEqual(omitted, 4)

    def test_startup_does_not_quote_inputs(self):
        self.write()
        path = self.transcript([self.said("あとの指示", "2099-01-01T00:00:00.000Z")])
        text = run("session", {"cwd": str(self.root), "source": "startup", "transcript_path": path})
        self.assertNotIn("あとの指示", text)

    def test_silent_without_records_or_repo(self):
        self.assertEqual(run("session", {"cwd": str(self.root), "source": "startup"}), "")
        self.assertEqual(run("session", {"cwd": self.tmp.name, "source": "startup"}), "")

    def test_none_pending(self):
        self.write(ask="- なし")
        text = run("session", {"cwd": str(self.root), "source": "startup"})
        self.assertNotIn("決めてほしいこと", text.split("\n")[1])

    def test_other_worktree_records_are_listed(self):
        wt = Path(self.tmp.name) / "wt"
        git(self.root, "worktree", "add", "-q", "-b", "feat", str(wt))
        (wt / "docs" / "work").mkdir(parents=True, exist_ok=True)
        (wt / "docs" / "work" / "w.md").write_text(RECORD.format(status="waiting", ask="なし"), encoding="utf-8")
        text = run("session", {"cwd": str(self.root), "source": "startup"})
        self.assertIn("（別のワークツリー）", text)

    def test_broken_input_is_silent(self):
        out = io.StringIO()
        with patch("sys.argv", ["x", "session"]), patch("sys.stdin", io.StringIO("not json")), contextlib.redirect_stdout(out):
            mod.main()
        self.assertEqual(out.getvalue(), "")


class PromptTest(Base):
    def commit(self, *paths, msg="work", when=None):
        env = {}
        if when is not None:
            env = {"GIT_AUTHOR_DATE": f"@{when} +0000", "GIT_COMMITTER_DATE": f"@{when} +0000"}
        with patch.dict(os.environ, env):
            git(self.root, "add", *paths)
            git(self.root, "commit", "-q", "-m", msg)

    def test_reminds_once_when_record_commit_older_than_head(self):
        self.write()
        self.commit("docs/work/a.md", when=1_800_000_000)
        (self.root / "x.txt").write_text("x")
        self.commit("x.txt", when=1_800_000_100)
        text = run("prompt", {"cwd": str(self.root)})
        self.assertIn("作業記録（状態の持ち方）", text)
        self.assertEqual(run("prompt", {"cwd": str(self.root)}), "")

    def test_file_without_front_matter_is_not_nagged(self):
        (self.root / "docs" / "work" / "README.md").write_text("# 作業記録の置き場\n", encoding="utf-8")
        self.commit("docs/work/README.md", when=1_800_000_000)
        (self.root / "x.txt").write_text("x")
        self.commit("x.txt", when=1_800_000_100)
        self.assertEqual(run("prompt", {"cwd": str(self.root)}), "")

    def test_quiet_when_record_committed_with_code(self):
        p = self.write()
        old = time.time() - 3600
        os.utime(p, (old, old))
        (self.root / "x.txt").write_text("x")
        self.commit("docs/work/a.md", "x.txt")
        self.assertEqual(run("prompt", {"cwd": str(self.root)}), "")

    def test_quiet_when_record_has_uncommitted_changes(self):
        p = self.write()
        self.commit("docs/work/a.md", when=1_800_000_000)
        (self.root / "x.txt").write_text("x")
        self.commit("x.txt", when=1_800_000_100)
        p.write_text(p.read_text(encoding="utf-8") + "\n- 追記\n", encoding="utf-8")
        self.assertEqual(run("prompt", {"cwd": str(self.root)}), "")

    def test_quiet_when_record_is_untracked(self):
        self.write()
        self.assertEqual(run("prompt", {"cwd": str(self.root)}), "")

    def test_waiting_record_is_not_nagged(self):
        self.write(status="waiting")
        self.commit("docs/work/a.md", when=1_800_000_000)
        (self.root / "x.txt").write_text("x")
        self.commit("x.txt", when=1_800_000_100)
        self.assertEqual(run("prompt", {"cwd": str(self.root)}), "")

    def test_neutral_next_heading_is_extracted(self):
        d = self.root / "docs" / "work"
        d.mkdir(parents=True, exist_ok=True)
        (d / "neutral.md").write_text(
            "---\ntitle: 中立見出し\nstatus: active\n---\n\n## 次にすること\n- 次の一手を確認\n\n## リーダーに決めてほしいこと\n- なし\n",
            encoding="utf-8",
        )
        out = run("session", {"cwd": str(self.root), "source": "startup"})
        self.assertIn("中立見出し", out)
        self.assertIn("次の一手を確認", out)

    # 新旧の見出しが混在する記録では、順序に依らず新見出しだけを使う（prts の record.parse と同じ）。
    # 経緯: 2026-12-21 の Codex 監査 Medium 5。prts は両方の本文を連結していた。
    MIXED = "---\ntitle: 混在\nstatus: active\n---\n\n{first}\n\n{second}\n\n## リーダーに決めてほしいこと\n- なし\n"
    NEW = "## 次にすること\n- 新見出しの一手"
    OLD = "## 次に Claude がすること\n- 旧見出しの一手"

    def write_mixed(self, first, second):
        d = self.root / "docs" / "work"
        d.mkdir(parents=True, exist_ok=True)
        p = d / "mixed.md"
        p.write_text(self.MIXED.format(first=first, second=second), encoding="utf-8")
        return p

    def test_mixed_headings_prefer_new_in_either_order(self):
        for first, second in ((self.NEW, self.OLD), (self.OLD, self.NEW)):
            with self.subTest(first=first.splitlines()[0]):
                p = self.write_mixed(first, second)
                [rec] = [r for r in mod.records(str(self.root)) if r["path"] == str(p)]
                self.assertEqual(rec["next"], "新見出しの一手")

    def test_empty_new_heading_does_not_fall_back_to_old(self):
        p = self.write_mixed("## 次にすること\n", self.OLD)
        [rec] = [r for r in mod.records(str(self.root)) if r["path"] == str(p)]
        self.assertEqual(rec["next"], "")

    def test_old_heading_alone_is_still_read(self):
        p = self.write_mixed(self.OLD, "## 残っていること\n- なし")
        [rec] = [r for r in mod.records(str(self.root)) if r["path"] == str(p)]
        self.assertEqual(rec["next"], "旧見出しの一手")


if __name__ == "__main__":
    unittest.main()

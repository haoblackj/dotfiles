"""post_design.py の単体テスト。

spec: 別の非公開リポジトリの
docs/superpowers/specs/2026-10-09-research-design-skill-design.md「スクリプトの検査」。
"""
import contextlib
import copy
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "post_design.py"
spec = importlib.util.spec_from_file_location("post_design", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def _design():
    return {
        "purpose": {"stated": "S", "inferred": "I"},
        "questions": [
            {
                "question": "Q",
                "derived_from": "D",
                "decision_impact": "X",
                "type": "empirical-descriptive",
                "disciplines": [{"name": "N", "reason": "R"}],
                "evidence": "E",
                "judgement": "J",
                "stopping_condition": "T",
                "brief": "B",
            }
        ],
        "discarded_questions": [{"question": "DQ", "reason": "DR"}],
        "cost_estimate": "C",
    }


EXPECTED = """## リサーチデザイン

### 目的

#### リーダーが言ったこと

S

#### 設計者の推測

I

### 問いの一覧

#### Q1. Q

##### 目的のどこから導いたか

D

##### 答えによって判断がどう変わるか

X

##### 種類

empirical-descriptive

##### 何を証拠と数えるか

E

##### 判定の仕方

J

##### 停止条件

T

##### 関係する分野とその選定理由

- N: R

### 捨てた問いとその理由

- DQ: DR

### 調査役への指示書

<details>
<summary>Q1 の指示書</summary>

B

</details>

### 費用の見込み

C
"""


class PostDesignTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _write(self, design):
        path = os.path.join(self.tmp.name, "design.json")
        with open(path, "w", encoding="utf-8") as f:
            if isinstance(design, str):
                f.write(design)
            else:
                json.dump(design, f, ensure_ascii=False)
        return path

    def _main(self, design, *extra):
        out, err = io.StringIO(), io.StringIO()
        argv = [self._write(design), *extra]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mod.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_complete_design_is_local(self):
        code, out, _ = self._main(_design())
        self.assertEqual(code, 0)
        self.assertEqual(out, EXPECTED)

    def test_invalid_encoding(self):
        p = Path(self.tmp.name) / "invalid.json"
        p.write_bytes(bytes([255]))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(mod.main([str(p)]), 2)

    def test_posting_arguments_rejected(self):
        for extra in (("--repo", "o/r", "--issue", "7"), ("--post",), ("--p",)):
            with self.subTest(extra=extra), self.assertRaises(SystemExit) as exit:
                self._main(_design(), *extra)
            self.assertEqual(exit.exception.code, 2)

    def test_render_has_the_fixed_shape(self):
        self.assertEqual(mod.render(_design()), EXPECTED)

    def test_missing_decision_impact_stops_without_posting(self):
        d = _design()
        del d["questions"][0]["decision_impact"]
        code, _, err = self._main(d)
        self.assertEqual(code, 1)
        self.assertIn("questions[0].decision_impact", err)

    def test_every_missing_field_is_listed(self):
        d = _design()
        del d["purpose"]["stated"]
        del d["cost_estimate"]
        del d["questions"][0]["brief"]
        code, _, err = self._main(d)
        self.assertEqual(code, 1)
        for path in ("purpose.stated", "cost_estimate", "questions[0].brief"):
            self.assertIn(path, err)

    def test_blank_and_non_string_values_count_as_missing(self):
        d = _design()
        d["questions"][0]["evidence"] = "   "
        d["questions"][0]["judgement"] = None
        d["questions"][0]["stopping_condition"] = 3
        self.assertEqual(
            mod.find_missing(d),
            [
                "questions[0].evidence",
                "questions[0].judgement",
                "questions[0].stopping_condition",
            ],
        )

    def test_empty_question_list_is_missing(self):
        d = _design()
        d["questions"] = []
        self.assertEqual(mod.find_missing(d), ["questions"])

    def test_discipline_without_reason_is_missing(self):
        d = _design()
        d["questions"][0]["disciplines"] = [{"name": "N"}]
        self.assertEqual(mod.find_missing(d), ["questions[0].disciplines[0].reason"])

    def test_conflict_handling_is_required_only_when_a_question_spans_disciplines(self):
        d = _design()
        self.assertEqual(mod.find_missing(d), [])
        d["questions"][0]["disciplines"].append({"name": "N2", "reason": "R2"})
        self.assertEqual(mod.find_missing(d), ["conflict_handling"])
        d["conflict_handling"] = "H"
        self.assertEqual(mod.find_missing(d), [])
        self.assertIn("### 分野どうしの対立の扱い\n\nH\n", mod.render(d))

    def test_no_discarded_questions_is_allowed_and_rendered_as_none(self):
        d = _design()
        d["discarded_questions"] = []
        self.assertEqual(mod.find_missing(d), [])
        self.assertIn("### 捨てた問いとその理由\n\nなし\n", mod.render(d))

    def test_discarded_questions_key_itself_is_required(self):
        d = _design()
        del d["discarded_questions"]
        self.assertEqual(mod.find_missing(d), ["discarded_questions"])

    def test_content_is_not_judged(self):
        # 種類の値が参照ファイルの名前に無くても止めない。中身の判定はスクリプトの責任外。
        d = _design()
        d["questions"][0]["type"] = "どれにも当てはまらない独自の種類"
        code, _, _ = self._main(d)
        self.assertEqual(code, 0)

    def test_multiline_values_keep_their_lines(self):
        d = _design()
        d["questions"][0]["brief"] = "- 一つ目\n- 二つ目"
        self.assertIn(
            "<summary>Q1 の指示書</summary>\n\n- 一つ目\n- 二つ目\n\n</details>",
            mod.render(d),
        )

    def test_multiline_values_in_headings_and_bullets_are_joined_into_one_line(self):
        # 見出しと箇条書きは1行でしか成り立たない。改行が残ると2行目が地の文になる。
        d = _design()
        d["questions"][0]["question"] = "一行目\n  二行目"
        d["questions"][0]["disciplines"] = [{"name": "分野\nA", "reason": "理由\n\n続き"}]
        d["discarded_questions"] = [{"question": "捨てた\n問い", "reason": "捨てた\r\n理由"}]
        body = mod.render(d)
        self.assertIn("#### Q1. 一行目 二行目\n", body)
        self.assertIn("- 分野 A: 理由 続き\n", body)
        self.assertIn("- 捨てた 問い: 捨てた 理由\n", body)

    def test_questions_are_numbered_in_order(self):
        d = _design()
        second = copy.deepcopy(d["questions"][0])
        second["question"] = "Q2本文"
        d["questions"].append(second)
        body = mod.render(d)
        self.assertIn("#### Q2. Q2本文", body)
        self.assertIn("<summary>Q2 の指示書</summary>", body)

    def test_dry_run_prints_without_posting(self):
        code, out, _ = self._main(_design(), "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(out, EXPECTED)

    def test_unreadable_json_exits_2_without_posting(self):
        code, _, err = self._main("{not json")
        self.assertEqual(code, 2)
        self.assertIn("読めない", err)

    def test_non_object_top_level_is_reported_as_missing(self):
        code, _, _ = self._main([1, 2])
        self.assertEqual(code, 1)

if __name__ == "__main__":
    unittest.main()

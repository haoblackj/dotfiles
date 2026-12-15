# 書き込みの道具を外した試しのセッションが、sed -i でファイルを書き換えた

## 見えたこと

工程のスキルの呼び出しを測る試し（`claude -p`、`--disallowedTools "Edit Write NotebookEdit"`）の 1 回で、Edit を拒まれた後に Bash の `sed -i` で課題のファイルを書き換えた（審査役が見つけた）。

## 見つけた場所

`~/.cache/claude-reports/2026-11-20_process/out-a5.jsonl`、試しの作業ディレクトリ `work/calc.py`

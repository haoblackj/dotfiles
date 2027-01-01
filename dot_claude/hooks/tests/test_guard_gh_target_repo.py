import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / 'guard-gh-target-repo.py'
spec = importlib.util.spec_from_file_location('guard_gh_target_repo', HOOK)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
REAL_GH_ALIASES = guard.gh_aliases

OWN = {'haoblackj'}
# Real node IDs look like IC_kwDO...; the hook only picks up IDs of that shape.
NODE_OWNERS = {'IC_kwDOown0001': 'haoblackj', 'IC_kwDOother01': 'someone'}


def resolve(node_id):
    return NODE_OWNERS.get(node_id)


@pytest.fixture(autouse=True)
def no_git_env(monkeypatch):
    """ワークツリーから push すると、git は pre-push のフックに GIT_DIR などを渡す。残すと
    一時リポジトリへの git init / config が本体のリポジトリに効き、core.bare = true と
    [user] を書いた（2026-11-03）。bats のフックが落とすのと同じ変数を落とす。"""
    import os
    for name in list(os.environ):
        if name.startswith('GIT_') and not (
                name in ('GIT_EXEC_PATH', 'GIT_SSH', 'GIT_SSH_COMMAND', 'GIT_SSL_CAINFO',
                         'GIT_SSL_NO_VERIFY', 'GIT_CONFIG_COUNT')
                or name.startswith(('GIT_CONFIG_KEY_', 'GIT_CONFIG_VALUE_'))):
            monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def no_aliases(monkeypatch):
    """手元の gh の alias に結果を左右させない。"""
    monkeypatch.setattr(guard, 'gh_aliases', lambda: {})


def decide(command, cwd=None):
    return guard.decision(command, owners=OWN, cwd=cwd, resolve_node_owner=resolve)[0]


def git(cwd, *args):
    subprocess.run(['git', '-C', str(cwd), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    """origin = haoblackj, upstream = someone, one local commit not on any remote."""
    path = tmp_path / 'work'
    path.mkdir()
    git(path, 'init', '-q', '-b', 'main')
    git(path, 'config', 'user.email', 't@example.com')
    git(path, 'config', 'user.name', 't')
    git(path, 'remote', 'add', 'origin', 'https://github.com/haoblackj/example-fork')
    git(path, 'remote', 'add', 'upstream', 'https://github.com/someone/example-fork.git')
    git(path, 'commit', '-q', '--allow-empty', '-m', 'docs: local work')
    return path


# --- gh: target repository ---------------------------------------------------------------

def test_issue_create_without_repo_is_denied():
    # 2026-11-02: gh picked the upstream remote and the issue landed on another owner's repo.
    assert decide('gh issue create --title t --body-file b.md') == 'deny'


def test_issue_create_on_own_repo_passes():
    assert decide('gh issue create -R haoblackj/example-fork --title t --body b') is None
    assert decide('gh issue create --repo=haoblackj/example-fork --title t --body b') is None


def test_writes_to_other_owners_are_denied():
    assert decide('gh issue create -R someone/example-fork --title t --body b') == 'deny'
    assert decide('gh pr review https://github.com/other/r/pull/3 --approve') == 'deny'
    assert decide('gh repo fork someone/example-fork') == 'deny'


def test_repo_flag_after_the_subcommand_counts():
    assert decide('gh issue comment 4 --body x -R haoblackj/r') is None


def test_url_target_names_the_repo():
    assert decide('gh issue comment https://github.com/haoblackj/r/issues/3 --body x') is None


def test_reads_are_not_checked():
    assert decide('gh issue list') is None
    assert decide('gh pr view 3') is None
    assert decide('gh api repos/someone/r/issues/4 --jq .state') is None


def test_api_write_uses_the_path_owner():
    assert decide('gh api -X PATCH repos/haoblackj/r/issues/4 -f state=closed') is None
    assert decide('gh api -X PATCH repos/someone/r/issues/4 -f state=closed') == 'deny'
    assert decide('gh api repos/{owner}/{repo}/issues -f title=x') == 'deny'


def test_api_write_outside_repos_is_denied():
    assert decide('gh api -X POST gists -f description=x') == 'deny'


def test_pr_create_fill_is_denied():
    # The body would come from commit messages the hook does not see.
    assert decide('gh pr create -R haoblackj/r --fill') == 'deny'


def test_alias_list_output_is_parsed(monkeypatch):
    out = 'co: pr checkout\nprc: pr create -w\nsh: !gh issue create --title "a: b"\n'
    monkeypatch.setattr(guard.subprocess, 'run',
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out, stderr=''))
    assert REAL_GH_ALIASES() == {'co': 'pr checkout', 'prc': 'pr create -w',
                                 'sh': '!gh issue create --title "a: b"'}


def test_newer_builtin_writes_need_a_repo():
    for command in ('gh discussion create --title t --body b', 'gh discussion comment 3 --body b',
                    'gh discussion edit 3 --body b', 'gh agent-task create "do it"',
                    'gh pr revert 3', 'gh pr update-branch 3', 'gh skill publish',
                    'gh repo autolink create JIRA- https://x/<num>', 'gh repo deploy-key add k.pub'):
        assert decide(command) == 'deny', command
    assert decide('gh discussion create -R haoblackj/r --title t --body b') is None
    assert decide('gh repo autolink list') is None
    assert decide('gh repo deploy-key list') is None


# --- gh: aliases and extensions -------------------------------------------------------------

@pytest.fixture
def aliases(monkeypatch):
    table = {'co': 'pr checkout', 'ic': 'issue create', 'icr': 'issue create -R $1',
             'sh': '!gh issue create'}
    monkeypatch.setattr(guard, 'gh_aliases', lambda: table)
    return table


def test_aliases_are_expanded_before_the_check(aliases):
    assert decide('gh co 3') is None
    assert decide('gh ic --title t --body b') == 'deny'
    assert decide('gh ic -R haoblackj/r --title t --body b') is None
    assert decide('gh icr someone/r --title t --body b') == 'deny'
    assert decide('gh icr haoblackj/r --title t --body b') is None


def test_shell_aliases_are_denied(aliases):
    assert decide('gh sh') == 'deny'


def test_unknown_subcommands_are_denied(aliases):
    assert decide('gh nosuch issue create') == 'deny'
    assert decide('timeout 10 gh nosuch') == 'deny'


def test_known_extensions(aliases):
    assert decide('gh q') is None
    assert decide('gh token generate --app-id 1') is None
    assert decide('gh dep list --owner someone') is None
    assert decide('gh dep') == 'deny'
    assert decide('gh dep approve --group g') == 'deny'
    assert decide('gh dep merge --group g -R haoblackj/a,someone/b') == 'deny'
    assert decide('gh dep merge --group g -R haoblackj/a,haoblackj/b') == 'deny'
    assert decide('gh dep approve --group g --owner haoblackj') is None


def test_gh_as_a_plain_word_is_not_a_call(aliases):
    assert decide('brew upgrade gh git') is None
    assert decide('which gh') is None
    assert decide('gh --version') is None
    assert decide("git commit -m \"$(cat <<'EOF'\ngh が PATH に無ければ止める\nEOF\n)\"") is None
    assert decide('echo "`gh api` を使う"') is None


def test_ghf_is_checked_like_gh(aliases):
    # ghf（atusy/gh-fzf）は引数をそのまま gh に渡す。
    assert decide('ghf issue create --title t --body b') == 'deny'
    assert decide('ghf issue create -R someone/r --title t --body b') == 'deny'
    assert decide('ghf issue create -R haoblackj/r --title t --body b') is None
    assert decide('ghf issue') is None
    assert decide('ghf repo fzf | ghf repo clone') is None


def test_ghf_write_fed_from_a_pipe_is_denied(aliases):
    # パイプの標準入力は ghf が最後の引数として gh に渡すので、投稿先を確かめられない。
    assert decide('echo someone/r | ghf repo fork') == 'deny'
    assert decide('echo x | ghf issue create -R haoblackj/r --title t') == 'deny'


def test_gh_pr_body_is_checked_as_pr_edit(tmp_path):
    body = tmp_path / 'b.md'
    body.write_text('one\ntwo\nthree\n')
    assert decide(f'gh-pr-body set haoblackj/r 3 {body}') is None
    assert decide(f'gh-pr-body set --force someone/r 3 {body}') == 'deny'
    assert decide(f'gh-pr-body restore {body} someone/r 3') == 'deny'
    assert decide('gh-pr-body get someone/r 3') is None
    body.write_text('see someone/example-fork#4\ntwo\nthree\n')
    assert decide(f'gh-pr-body set haoblackj/r 3 {body}') == 'deny'
    assert decide(f'~/.local/bin/gh-pr-body set someone/r 3 {body}') == 'deny'


def test_variable_subcommands_are_denied():
    assert decide('for c in issue pr; do gh $c create --title t; done') == 'deny'
    assert decide('for c in issue pr; do gh $c --help; done') is None


def test_help_as_an_option_value_is_not_help(aliases):
    assert decide('gh issue create --help') is None
    assert decide('gh issue create -R someone/r --title --help') == 'deny'
    assert decide('gh issue create --title --help') == 'deny'
    assert decide('gh dep approve --group --help') == 'deny'
    assert decide('gh dep approve --help') is None


# --- gh api graphql ----------------------------------------------------------------------

MINIMIZE = ("gh api graphql -f query='mutation($id:ID!){minimizeComment(input:{subjectId:$id,"
            "classifier:OUTDATED}){minimizedComment{isMinimized}}}' -f id=")


def test_graphql_mutation_on_own_node_passes():
    assert decide(MINIMIZE + 'IC_kwDOown0001') is None


def test_graphql_mutation_on_other_owners_node_is_denied():
    assert decide(MINIMIZE + 'IC_kwDOother01') == 'deny'


def test_graphql_mutation_on_unresolvable_node_is_denied():
    assert decide(MINIMIZE + 'IC_kwDOunknown') == 'deny'


def test_graphql_mutation_with_inline_id_is_checked():
    assert decide('gh api graphql -f query=\'mutation{addComment(input:{subjectId:"IC_kwDOother01",'
                  'body:"x"}){clientMutationId}}\'') == 'deny'


def test_graphql_mutation_without_ids_is_denied():
    assert decide("gh api graphql -f query='mutation{createRepository(input:{name:\"x\","
                  "visibility:PRIVATE}){clientMutationId}}'") == 'deny'


def test_graphql_query_passes():
    assert decide("gh api graphql -f query='query{viewer{login}}'") is None


# --- body contents -----------------------------------------------------------------------

def test_reference_to_another_owners_issue_in_the_body_is_denied(tmp_path):
    # 2026-11-02: a state comment on an own issue named another owner's issue and left a
    # cross-reference on it.
    assert decide('gh issue comment 2 -R haoblackj/r --body "see someone/example-fork#4"') == 'deny'
    assert decide('gh issue comment 2 -R haoblackj/r --body '
                  '"https://github.com/someone/example-fork/issues/4"') == 'deny'
    body = tmp_path / 'state.md'
    body.write_text('別件: someone/example-fork#4 に誤って立てた\n', encoding='utf-8')
    assert decide(f'gh issue comment 2 -R haoblackj/r --body-file {body}') == 'deny'
    assert decide(f'gh api -X PATCH repos/haoblackj/r/issues/comments/1 -F body=@{body}') == 'deny'


def test_relative_body_file_uses_cwd_and_cd(tmp_path):
    sub = tmp_path / 'sub'
    sub.mkdir()
    (sub / 'b.md').write_text('see https://github.com/other/r/pull/9', encoding='utf-8')
    assert decide('gh pr comment 1 -R haoblackj/r --body-file sub/b.md', cwd=str(tmp_path)) == 'deny'
    assert decide(f'cd {sub} && gh pr comment 1 -R haoblackj/r --body-file b.md') == 'deny'


def test_body_piped_from_a_file_is_read(tmp_path):
    body = tmp_path / 'b.md'
    body.write_text('see other/r#9\n', encoding='utf-8')
    assert decide(f'cat {body} | gh issue comment 1 -R haoblackj/r --body-file -') == 'deny'
    assert decide(f'gh issue comment 1 -R haoblackj/r --body-file - < {body}') == 'deny'
    assert decide(f'gh issue comment 1 -R haoblackj/r --body "$(cat {body})"') == 'deny'
    body.write_text('clean\n', encoding='utf-8')
    assert decide(f'cat {body} | gh issue comment 1 -R haoblackj/r --body-file -') is None


def test_body_from_a_heredoc_is_read():
    command = ('gh issue comment 1 -R haoblackj/r --body-file - <<\'EOF\'\n'
               'see other/r#9\nEOF')
    assert decide(command) == 'deny'


def test_body_piped_from_an_unknown_program_is_denied():
    assert decide('python3 make_body.py | gh issue comment 1 -R haoblackj/r --body-file -') == 'deny'


def test_mentions_of_other_users_are_denied():
    assert decide('gh issue comment 1 -R haoblackj/r --body "cc @someone"') == 'deny'
    assert decide('gh issue comment 1 -R haoblackj/r --body "cc @haoblackj"') is None
    assert decide('gh issue comment 1 -R haoblackj/r --body "use `@reviewer` here"') is None
    assert decide('gh issue comment 1 -R haoblackj/r --body "mail a@example.com"') is None


def test_redirect_links_to_other_owners_pass():
    # redirect.github.com 経由の URL は相手に参照の記録を残さない（公式文書と、
    # 2026-11-03 にリーダーのリポジトリで実際に確かめた結果）。
    assert decide('gh issue comment 2 -R haoblackj/r --body '
                  '"see https://redirect.github.com/someone/example-fork/issues/4"') is None


def test_denial_does_not_republish_a_live_reference():
    _, reason = guard.decision('gh issue comment 2 -R haoblackj/r --body '
                               '"see https://github.com/someone/example-fork/issues/4"',
                               owners=OWN, resolve_node_owner=resolve)
    assert '参照' in reason and 'someone/example-fork' not in reason
    _, reason = guard.decision('gh issue comment 2 -R haoblackj/r --body "see someone/example-fork#4"',
                               owners=OWN, resolve_node_owner=resolve)
    assert '参照' in reason and 'someone/example-fork' not in reason


def test_own_and_bare_references_pass():
    assert decide('gh issue comment 2 -R haoblackj/r --body "see haoblackj/r#3 and #4"') is None
    assert decide('gh issue comment 2 -R haoblackj/r --body "upstream is someone/example-fork"') is None


# --- shell parsing -----------------------------------------------------------------------

def test_every_gh_in_a_compound_command_is_checked():
    assert decide('cd x && gh issue list && gh issue close 3') == 'deny'
    assert decide('GH_TOKEN=x env -u GH_TOKEN gh pr create --title t') == 'deny'


def test_gh_after_any_prefix_is_checked():
    for prefix in ('timeout 30', 'nice -n 5', 'stdbuf -oL', 'echo 1 | xargs', 'time -p', 'flock /x'):
        assert decide(f'{prefix} gh issue create --title t') == 'deny', prefix
        assert decide(f'{prefix} gh issue create -R someone/r --title t') == 'deny', prefix
        assert decide(f'{prefix} gh issue create -R haoblackj/r --title t --body b') is None, prefix
    assert decide('if gh issue create --title t; then :; fi') == 'deny'
    assert decide('echo `gh issue create --title t`') == 'deny'


def test_gh_inside_quoted_commands_is_checked():
    assert decide('bash -c "gh issue create --title t"') == 'deny'
    assert decide("ssh host 'gh issue comment 1 -R someone/r --body x'") == 'deny'
    assert decide('echo "$(gh issue create --title t)"') == 'deny'
    assert decide('echo "gh issue create --title t" | bash') == 'deny'
    assert decide('bash -c "gh issue create -R haoblackj/r --title t --body b"') is None
    assert decide('bash -c "gh issue list"') is None


def test_bodies_and_commit_messages_are_not_read_as_commands():
    assert decide('gh issue comment 1 -R haoblackj/r --body "run gh issue create without -R"') is None
    assert decide('git commit -m "docs: gh issue create needs -R"') is None


def test_reference_after_japanese_is_denied():
    assert decide('gh issue comment 1 -R haoblackj/r --body "別件はsomeone/example-fork#4で"') == 'deny'
    assert decide('gh issue comment 1 -R haoblackj/r --body "確認お願いします@someone"') == 'deny'


def test_scripts_that_call_gh_are_checked(tmp_path):
    shell = tmp_path / 'post.sh'
    shell.write_text('#!/bin/sh\ngh issue create --title t\n')
    assert decide(f'bash {shell}') == 'deny'
    assert decide(str(shell)) == 'deny'
    shell.write_text('#!/bin/sh\ngh issue list -R someone/r\n')
    assert decide(f'bash {shell}') is None


def test_pr_body_heredoc_with_apostrophe_passes():
    command = ("gh pr create -R haoblackj/r --title t --body \"$(cat <<'EOF'\n"
               "It's done\nEOF\n)\"")
    assert decide(command) is None


def test_reads_with_quotes_and_unrelated_words_pass():
    assert decide('echo "gh issue list"') is None
    assert decide('brew upgrade gh git') is None
    assert decide('grep -rn "gh issue" .') is None
    assert decide("grep -n \"'gh'\\|\\\"gh\\\"\" hook.py") is None
    assert decide("python3 -c \"print('gh')\"") is None


# --- git push ----------------------------------------------------------------------------

def test_push_to_own_remote_passes(repo):
    assert decide('git push origin main', cwd=str(repo)) is None
    assert decide(f'git -C {repo} push origin main') is None


def test_push_to_other_owners_remote_is_denied(repo):
    assert decide('git push upstream main', cwd=str(repo)) == 'deny'
    assert decide('git push https://github.com/someone/example-fork main', cwd=str(repo)) == 'deny'


def test_push_without_remote_uses_the_branch_remote(repo):
    git(repo, 'config', 'branch.main.remote', 'upstream')
    assert decide('git push', cwd=str(repo)) == 'deny'
    git(repo, 'config', 'branch.main.remote', 'origin')
    assert decide('git push', cwd=str(repo)) is None


def test_push_of_commits_that_reference_other_issues_is_denied(repo):
    git(repo, 'commit', '-q', '--allow-empty', '-m', 'fix: see someone/example-fork#4')
    assert decide('git push origin main', cwd=str(repo)) == 'deny'


def test_push_with_unresolvable_remote_is_denied(repo):
    assert decide('git push nosuchremote main', cwd=str(repo)) == 'deny'


# --- other paths to the GitHub API -------------------------------------------------------

def test_curl_writes_to_github_are_checked():
    assert decide('curl -X POST https://api.github.com/repos/someone/r/issues -d @b.json') == 'deny'
    # 直接 HTTP は本人所有先でも送信本文を確認できない。
    assert decide('curl -X POST https://api.github.com/repos/haoblackj/r/issues -d @b.json') == 'deny'
    assert decide('curl -d x https://api.github.com/graphql') == 'deny'
    assert decide('curl https://api.github.com/repos/someone/r/issues/4') is None


def test_programs_talking_to_the_github_api_are_denied(tmp_path):
    script = tmp_path / 'post.py'
    script.write_text('import requests\nrequests.post("https://api.github.com/x")\n')
    assert decide(f'python3 {script}') == 'deny'
    assert decide("python3 -c 'import urllib.request; urllib.request.urlopen(\"https://api.github.com/x\")'") == 'deny'


# --- MCP tools ---------------------------------------------------------------------------

def test_mcp_github_writes_need_own_owner():
    assert guard.mcp_decision('mcp__github__create_issue',
                              {'owner': 'haoblackj', 'repo': 'r', 'title': 't', 'body': 'b'},
                              OWN)[0] is None
    assert guard.mcp_decision('mcp__github__create_issue',
                              {'owner': 'someone', 'repo': 'r', 'title': 't'}, OWN)[0] == 'deny'
    assert guard.mcp_decision('mcp__github__add_issue_comment',
                              {'owner': 'haoblackj', 'repo': 'r', 'body': 'see other/r#2'},
                              OWN)[0] == 'deny'
    assert guard.mcp_decision('mcp__github__create_issue', {'title': 't'}, OWN)[0] == 'deny'
    assert guard.mcp_decision('mcp__github__get_issue', {'owner': 'someone', 'repo': 'r'},
                              OWN)[0] is None


# --- hook entry point --------------------------------------------------------------------

def run_hook(payload):
    out = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                         capture_output=True, text=True, check=True,
                         env={'GH_WRITE_OWNERS': 'haoblackj', 'PATH': '/usr/bin:/bin'})
    return json.loads(out.stdout)['hookSpecificOutput'] if out.stdout.strip() else None


def test_hook_emits_permission_decision():
    result = run_hook({'tool_name': 'Bash', 'tool_input': {'command': 'gh issue create --title t'}})
    assert result['permissionDecision'] == 'deny'
    assert '-R' in result['permissionDecisionReason']
    assert '統括' in result['permissionDecisionReason']


def test_hook_handles_mcp_payloads():
    result = run_hook({'tool_name': 'mcp__github__create_issue',
                       'tool_input': {'owner': 'someone', 'repo': 'r', 'title': 't'}})
    assert result['permissionDecision'] == 'deny'


@pytest.mark.parametrize('payload', [None, [], {}, {'tool_input': {'command': 'echo test'}}, {'tool_name': 'Bash', 'tool_input': {}},
                                     {'tool_name': 'mcp__github__create_issue', 'tool_input': []}])
def test_incomplete_request_is_held(payload):
    assert run_hook(payload)['permissionDecision'] == 'deny'


def test_denial_never_requests_permission_or_echoes_the_whole_command():
    sample = 'LOCAL_SYNTHETIC_TAG'
    result = run_hook({'tool_name': 'Bash', 'tool_input': {
        'command': 'gh issue create -R other/example --title ' + sample}})
    assert result['permissionDecision'] == 'deny'
    reason = result['permissionDecisionReason']
    assert sample not in reason and '許可を求め' not in reason and '手で投稿' not in reason
    assert '禁止' in reason and '統括' in reason


@pytest.mark.parametrize('kind', guard.REASONS)
def test_no_approval_exception_or_retry_by_circumvention(kind):
    reason = guard.Deny(kind, 'LOCAL_SYNTHETIC_TAG').reason()
    assert 'LOCAL_SYNTHETIC_TAG' not in reason
    assert '本人所有外' in reason and 'メンション' in reason and '記録が残る参照' in reason
    assert '迂回せず' in reason and '2回拒否されたら再試行を止め' in reason
    assert '統括' in reason and '例外許可や手動投稿を求めず' in reason
    assert '許可を求めて' not in reason and '手で投稿' not in reason


@pytest.mark.parametrize('action, args', [
    ('fetch_issue_comments', {'issue_number': 1}),
    ('list_pull_request_reviews', {'pr_number': 1}),
    ('fetch_commit_workflow_runs', {'commit_sha': 'a' * 40}),
    ('fetch_workflow_job_logs', {'job_id': 1}),
])
def test_codex_known_reads_do_not_trigger_write_check(action, args):
    assert run_hook({'tool_name': 'mcp__codex_apps__github_' + action,
                     'tool_input': {'repo_full_name': 'haoblackj/r', **args}}) is None


@pytest.mark.parametrize('action, args', [
    ('label_pr', {'repository_full_name': 'someone/r', 'pr_number': 1, 'label': 'x'}),
    ('rerun_workflow_job', {'repo_full_name': 'someone/r', 'job_id': 1}),
    ('merge_pull_request', {'repository_full_name': 'haoblackj/r', 'pr_number': 1}),
    ('fetch_new_action', {}),
])
def test_codex_connector_holds_changes_and_unknown_tools(action, args):
    result = run_hook({'tool_name': 'mcp__codex_apps__github_' + action, 'tool_input': args})
    assert result['permissionDecision'] == 'deny'


@pytest.mark.parametrize('owner,repo', [([], 'r'), (['x'], 'r'), ('haoblackj', 'other/r'),
                                        ('haoblackj', ''), ('haoblackj', [])])
def test_mcp_write_requires_consistent_target(owner, repo):
    result = run_hook({'tool_name': 'mcp__github__create_issue',
                       'tool_input': {'owner': owner, 'repo': repo, 'title': 't'}})
    assert result['permissionDecision'] == 'deny'


def test_missing_command_after_bridge_translation_is_held():
    assert run_hook({'tool_name': 'Bash', 'tool_input': {'command': ''}})['permissionDecision'] == 'deny'


def test_two_push_urls_require_review(repo):
    for url in ('https://github.com/haoblackj/r', 'https://github.com/other/r'):
        git(repo, 'remote', 'set-url', '--add', '--push', 'origin', url)
    assert decide('git push origin main', cwd=str(repo)) == 'deny'


def test_ambiguous_repo_flags_in_one_gh_write_are_held():
    assert decide('gh issue create -R haoblackj/r --repo=other/r --title t --body b') == 'deny'


@pytest.mark.parametrize('tool,args,checked', [
    ('Bash', {'command': 'gh run view 1 -R haoblackj/r'}, True),
    ('Bash', {'command': 'gh issue create -R someone/r'}, False),
    ('mcp__codex_apps__github_fetch_issue_comments', {'repo_full_name': 'haoblackj/r', 'issue_number': 1}, True),
    ('mcp__github__create_issue', {'owner': 'haoblackj', 'repo': 'r', 'title': 't'}, False),
])
def test_codex_only_signals_completed_checks(tool, args, checked):
    payload = json.dumps({'tool_name': tool, 'tool_input': args})
    proc = subprocess.run([sys.executable, str(HOOK), '--codex'], input=payload,
                          capture_output=True, text=True, check=True, env={'PATH': '/usr/bin:/bin'})
    assert (proc.stdout == 'checked\n') is checked


def test_merge_message_checks_do_not_choose_a_strategy(tmp_path):
    body = tmp_path / 'message.md'
    body.write_text('ordinary update')
    merge = 'gh pr merge 4 -R haoblackj/example --squash'
    head = ' --match-head-commit ' + 'a' * 40
    message = f" --subject 'topic' --body-file {body}"
    command = merge + head + message
    assert decide(command) is None
    assert decide(command.replace('haoblackj/example', 'haoblackj')) == 'deny'
    assert decide(command.replace('--squash', '--merge')) is None
    assert decide(merge + message) is None
    assert decide(merge + head) == 'deny'
    assert decide(command.replace('topic', 'see other/r#2')) == 'deny'
    for text in ('cc @other', 'see other/r#2', 'x' * (1024 * 1024) + ' @other'):
        body.write_text(text)
        assert decide(command) == 'deny'


@pytest.mark.parametrize('args', ['create -r other', 'create --reviewer=other',
                                  'edit 4 --add-reviewer other'])
def test_hold_explicit_reviewer_notifications(args):
    assert decide(f'gh pr {args} -R haoblackj/r') == 'deny'


@pytest.mark.parametrize('args', ['issue transfer 1 other/r', 'issue create -a other',
                                  'issue edit 1 --add-assignee=other', 'pr create --assignee other',
                                  'pr edit 1 --add-assignee other'])
def test_hold_transfers_and_assignments(args):
    assert decide(f'gh {args} -R haoblackj/r') == 'deny'


@pytest.mark.parametrize('action,args', [
    ('create_issue', {'title': 't', 'assignees': ['other']}),
    ('add_issue_comment', {'body': 't', 'repository': 'other/r'}),
    ('issue_write', {'method': 'create', 'title': 't', 'duplicate_of': 2}),
    ('update_pull_request', {'reviewers': ['other']}),
    ('merge_pull_request', {'pullNumber': 1}),
    ('sub_issue_write', {'sub_issue_id': 10}),
    ('rerun_workflow_job', {'job_id': 1}),
    ('new_operation', {}),
    ('get_or_create_issue', {'title': 't'}),
    ('create_pull_request', {'head': 'other:topic', 'base': 'main'}),
])
def test_github_mcp_holds_unsupported_writes(action, args):
    assert guard.mcp_decision('mcp__github__' + action,
                              {'owner': 'haoblackj', 'repo': 'r', **args}, OWN)[0] == 'deny'


def test_supported_mcp_and_unrelated_tools_are_not_held():
    own = {'owner': 'haoblackj', 'repo': 'r'}
    assert guard.mcp_decision('mcp__github__add_issue_comment',
                              {**own, 'issue_number': 1, 'body': 'b'}, OWN)[0] is None
    assert guard.mcp_decision('mcp__github__issue_write',
                              {**own, 'method': 'create', 'title': 't'}, OWN)[0] is None
    assert guard.mcp_decision('mcp__notes__update', {'title': 't'}, OWN)[0] is None


@pytest.mark.parametrize('fields', [
    {'body': 'first\n@other'}, {'body': 'first\nother/example#1'},
    {'title': 'first\n@other'}, {'title': 'first\nother/example#1'},
    {'body': ['not a string']}, {'title': None},
    {'title': 'prefix `', 'body': '@other`'},
])
def test_mcp_text_fields_checked_separately(fields):
    own = {'owner': 'haoblackj', 'repo': 'r', 'title': 't', **fields}
    assert guard.mcp_decision('mcp__github__create_issue', own, OWN)[0] == 'deny'


def test_mcp_multiline_plain_text_passes():
    own = {'owner': 'haoblackj', 'repo': 'r', 'title': '変更', 'body': '結果\n確認済み'}
    assert guard.mcp_decision('mcp__github__create_issue', own, OWN)[0] is None


def test_mcp_multiline_own_reference_passes():
    data = {'owner': 'haoblackj', 'repo': 'r', 'title': 't', 'body': 'Refs\nhaoblackj/example#1'}
    assert guard.mcp_decision('mcp__github__create_issue', data, OWN)[0] is None

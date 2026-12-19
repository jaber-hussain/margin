import os
import subprocess

import pytest

from margin import gitlog

pytestmark = pytest.mark.skipif(not gitlog.git_exe(), reason="git not installed")


def git(repo, *args, env=None):
    subprocess.run([gitlog.git_exe(), *args], cwd=repo, check=True, capture_output=True,
                   env={**os.environ, **(env or {})})


def commit(repo, msg, ts, name="Jaber", email="me@example.com"):
    (repo / f"f{ts}.txt").write_text(msg)
    git(repo, "add", ".")
    when = f"@{ts} +0500"
    git(repo, "-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "-q", "-m", msg,
        env={"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when})


def test_reads_only_my_commits_for_the_day_and_labels_the_client(tmp_path):
    root = tmp_path / "workplace"
    repo = root / "tellajob"
    repo.mkdir(parents=True)
    (root / "notes").mkdir()  # not a repo: ignored
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "me@example.com")
    git(repo, "config", "user.name", "Jaber")
    day = 1_800_000_000
    commit(repo, "Fix #142 login redirect", day + 3600)
    commit(repo, "Teammate change", day + 7200, name="Ali", email="ali@example.com")
    commit(repo, "Yesterday's work", day - 3600)

    assert [r.name for r in gitlog.find_repos([str(root)])] == ["tellajob"]
    cs = gitlog.commits([str(root)], day, day + 86400)
    assert [(c["repo"], c["subject"]) for c in cs] == [("tellajob", "Fix #142 login redirect")]

    lines = gitlog.describe(cs, [{"kind": "PR opened", "repo": "acme/tellajob", "number": 7, "state": "merged",
                                  "title": "Login fixes", "url": "u"}],
                            lambda text: "Pumpkindeal" if "tellajob" in text else "")
    assert lines[0] == "COMMITS (from git):"
    assert lines[1].endswith("tellajob [Pumpkindeal]: Fix #142 login redirect")
    assert lines[3] == "- PR opened acme/tellajob#7 (merged) [Pumpkindeal]: Login fixes"


def test_issue_numbers_in_the_message_body_are_kept(tmp_path):
    repo = tmp_path / "margin"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "me@example.com")
    day = 1_800_000_000
    commit(repo, "Add a weekly report\n\nEvery Monday...\n\nCloses #15, see also #3", day + 60)
    commit(repo, "Fix #9 crash", day + 120)
    cs = gitlog.commits([str(repo)], day, day + 86400)
    assert [c["subject"] for c in cs] == ["Add a weekly report (#15, #3)", "Fix #9 crash"]


def test_missing_folders_are_ignored():
    assert gitlog.find_repos([r"Z:\does\not\exist", ""]) == []
    assert gitlog.commits([r"Z:\does\not\exist"], 0, 10) == []


def test_grouped_by_client_in_code():
    cs = [{"repo": "tellajob", "sha": "a", "ts": 1, "subject": "Fix #142 login redirect"},
          {"repo": "dotfiles", "sha": "b", "ts": 2, "subject": "Tweak prompt"}]
    gh = [{"kind": "PR reviewed", "repo": "acme/tellajob", "number": 9, "title": "Cache", "state": "open", "url": "u"}]
    g = gitlog.grouped(cs, gh, lambda t: "Pumpkindeal" if "tellajob" in t else "")
    assert g == [{"client": "Pumpkindeal", "items": ["Fix #142 login redirect", "Reviewed PR acme/tellajob#9: Cache (open)"]},
                 {"client": "Other", "items": ["Tweak prompt"]}]

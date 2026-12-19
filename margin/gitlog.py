"""What you shipped on a day: commits from your local repos, and (optional) your GitHub PRs and issues.

Commits come from plain `git log` in the folders you choose in Settings: no account or token needed, and
only commits whose author email or name is yours (from each repo's git config) are read.

GitHub is opt-in. It uses the GitHub CLI (`gh`) if it is installed and signed in, else a token you paste in
Settings. It asks GitHub's search for: PRs you opened, PRs you reviewed, and issues assigned to you, that
were touched that day.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

log = logging.getLogger("margin.gitlog")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # don't flash a console window
_SEP = "\x1f"
_REC = "\x1e"
_REF = re.compile(r"(?<![\w/])#(\d{1,6})\b")  # issue and PR numbers mentioned in the message


def _run(args: list[str], cwd: Path | None = None, timeout: float = 10) -> str:
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.info("%s failed: %s", args[0], e)
        return ""
    return r.stdout if r.returncode == 0 else ""


def git_exe() -> str | None:
    return shutil.which("git")


def find_repos(roots: list[str]) -> list[Path]:
    """Each root is a repo, or a folder whose sub-folders are repos (one level down)."""
    out: list[Path] = []
    for raw in roots:
        root = Path(os.path.expandvars(os.path.expanduser(raw.strip().strip('"'))))
        if not raw.strip() or not root.is_dir():
            continue
        if (root / ".git").exists():
            out.append(root)
            continue
        try:
            subs = sorted(p for p in root.iterdir() if p.is_dir() and (p / ".git").exists())
        except OSError:
            continue
        out += subs
    seen, uniq = set(), []
    for p in out:
        k = str(p.resolve()).lower()
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq[:60]


def _me(repo: Path, git: str) -> set[str]:
    ids = set()
    for key in ("user.email", "user.name"):
        v = _run([git, "config", key], cwd=repo).strip().lower()
        if v:
            ids.add(v)
    return ids


def commits(roots: list[str], start: int, end: int) -> list[dict]:
    """Your commits between start and end (unix time) across the repos, oldest first."""
    git = git_exe()
    if not git:
        return []
    out = []
    for repo in find_repos(roots):
        me = _me(repo, git)
        # git stops walking at the first commit older than --since, and rebased history isn't in date order,
        # so give it a month of slack and filter on the author time here
        raw = _run([git, "log", "--all", "--no-merges", f"--since=@{start - 30 * 86400}",
                    f"--format=%h{_SEP}%at{_SEP}%ae{_SEP}%an{_SEP}%s{_SEP}%b{_REC}"], cwd=repo)
        for rec in raw.split(_REC):
            parts = rec.strip("\n").split(_SEP)
            if len(parts) != 6:
                continue
            sha, ts, email, name, subject, body = parts
            refs = [r for r in dict.fromkeys(_REF.findall(subject + "\n" + body)) if f"#{r}" not in subject]
            if refs:
                subject = f"{subject.strip()} ({', '.join('#' + r for r in refs)})"
            if not ts.isdigit() or not start <= int(ts) < end:
                continue
            if me and email.lower() not in me and name.lower() not in me:
                continue  # someone else's commit
            out.append({"repo": repo.name, "sha": sha, "ts": int(ts), "subject": subject.strip()[:200]})
    seen, uniq = set(), []
    for c in sorted(out, key=lambda c: c["ts"]):
        # the same commit on several branches, or rebased/cherry-picked (new sha, same message), counts once
        key = (c["repo"], c["subject"].lower())
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    return uniq


# ------------------------------------------------------------------ GitHub
def _gh() -> str | None:
    return shutil.which("gh")


def _search(q: str, token: str = "") -> list[dict]:
    """GitHub issue/PR search through the CLI, or the REST API with a token."""
    if token:
        url = "https://api.github.com/search/issues?" + urllib.parse.urlencode({"q": q, "per_page": 30})
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                                   "User-Agent": "margin-desk"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read().decode("utf-8")).get("items", [])
        except (OSError, ValueError) as e:
            log.info("GitHub search failed: %s", e)
            return []
    gh = _gh()
    if not gh:
        return []
    raw = _run([gh, "api", "-X", "GET", "search/issues", "-f", f"q={q}", "-f", "per_page=30"], timeout=15)
    try:
        return json.loads(raw).get("items", []) if raw else []
    except ValueError:
        return []


def _login(token: str) -> str:
    req = urllib.request.Request("https://api.github.com/user", headers={"Authorization": f"Bearer {token}",
                                                                         "User-Agent": "margin-desk"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8")).get("login", "")
    except (OSError, ValueError):
        return ""


def _repo_of(item: dict) -> str:
    m = re.search(r"repos/([^/]+/[^/]+)$", item.get("repository_url", ""))
    return m.group(1) if m else ""


def github_day(day: str, token: str = "") -> list[dict]:
    """PRs you opened or reviewed and issues assigned to you that were updated on `day` (YYYY-MM-DD)."""
    me = "@me"
    if token:
        me = _login(token)
        if not me:
            return []
    found: dict[str, dict] = {}
    for kind, q in (("PR opened", f"is:pr author:{me} created:{day}"),
                    ("PR reviewed", f"is:pr reviewed-by:{me} -author:{me} updated:{day}"),
                    ("PR updated", f"is:pr author:{me} updated:{day} -created:{day}"),
                    ("Issue", f"is:issue assignee:{me} updated:{day}")):
        for it in _search(q, token):
            key = it.get("html_url", "")
            if not key or key in found:
                continue
            state = "closed" if it.get("state") == "closed" else "open"
            if it.get("pull_request", {}).get("merged_at"):
                state = "merged"
            found[key] = {"kind": kind, "repo": _repo_of(it), "number": it.get("number"), "title": it.get("title", "")[:160],
                          "state": state, "url": key}
    return list(found.values())


def describe(commit_list: list[dict], gh_items: list[dict], owner_of) -> list[str]:
    """Lines for the model: '- 14:32 tellajob [Pumpkindeal]: Fix #142 login redirect'."""
    lines = []
    if commit_list:
        lines.append("COMMITS (from git):")
        for c in commit_list[:60]:
            who = owner_of(f"{c['repo']} {c['subject']}")
            lines.append(f"- {datetime.fromtimestamp(c['ts']):%H:%M} {c['repo']}" + (f" [{who}]" if who else "") + f": {c['subject']}")
    if gh_items:
        lines.append("GITHUB (PRs and issues):")
        for g in gh_items[:30]:
            who = owner_of(f"{g['repo']} {g['title']}")
            lines.append(f"- {g['kind']} {g['repo']}#{g['number']} ({g['state']})" + (f" [{who}]" if who else "") + f": {g['title']}")
    return lines


def grouped(commit_list: list[dict], gh_items: list[dict], owner_of) -> list[dict]:
    """[{"client": "Pumpkindeal", "items": ["Fix #142 login redirect", ...]}], clients first, then 'Other'."""
    groups: dict[str, list[str]] = {}
    repos: dict[str, set] = {}
    for c in commit_list:
        repos.setdefault(owner_of(f"{c['repo']} {c['subject']}") or "", set()).add(c["repo"])
    for c in commit_list:
        who = owner_of(f"{c['repo']} {c['subject']}") or ""
        many = len(repos[who]) > 1  # name the repo only when a client's work spans several
        groups.setdefault(who, []).append(f"{c['subject']} ({c['repo']})" if many else c["subject"])
    for g in gh_items:
        verb = {"PR opened": "Opened PR", "PR reviewed": "Reviewed PR", "PR updated": "Updated PR"}.get(g["kind"], "Worked on issue")
        groups.setdefault(owner_of(f"{g['repo']} {g['title']}") or "", []).append(
            f"{verb} {g['repo']}#{g['number']}: {g['title']} ({g['state']})")
    out = [{"client": k, "items": v} for k, v in groups.items() if k]
    if "" in groups:
        out.append({"client": "Other", "items": groups[""]})
    return out


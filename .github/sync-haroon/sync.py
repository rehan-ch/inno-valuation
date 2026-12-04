#!/usr/bin/env python3
"""Two-way bridge between this repository's main and Haroon's (haroonkhandev/InnoValuation).

Run by .github/workflows/sync-haroon.yml. This script only plans and builds commits; the
workflow pushes them. It creates git objects and never moves a ref, so it is safe to run
by hand:

    git fetch origin && git fetch rehan
    python3 .github/sync-haroon/sync.py --ours rehan/main --theirs origin/main

How it decides
- Haroon's main holds a copy of our main without the personal paths (see `personal`),
  committed as Haroon Khan.
- An anchor is a commit X on Haroon's main whose tree equals the copy of one of our
  commits, C. The newest anchor says how far the two repositories agree.
- X is Haroon's tip: everything he has is already in our main. If our main has moved on,
  the copy of our main is built on top of his tip ("push").
- X is older: Haroon has changes we do not have. One commit H, authored by him, is built
  on C so that its copy equals his tip, for a pull request here ("pr"). Nothing goes to
  his main until H is merged into ours, so his work is never overwritten. Once merged, H
  is the new anchor and the next run copies our main to his again.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterable

HAROON_NAME = "Haroon Khan"
HAROON_EMAIL = "haroonkhandev1@gmail.com"
SYNC_SUBJECT = "chore(sync): bring in Haroon's main up to "

# docs/ is personal apart from the files the code and tests load, and apart from any file
# Haroon's main holds (docs/demo.md went to him early; whatever he adds stays his).
KEEP_DOCS = {
    "docs/methodology/dimensions.yml",
    "docs/methodology/scoring-spec.md",
    "docs/architecture/permissions.md",
}
PERSONAL = re.compile(
    r"^(\.claude/|\.personal/|planning/|ask-amy/|files3/|reference/|\.github/sync-haroon/"
    r"|\.github/workflows/sync-haroon\.yml$)|(^|/)(CLAUDE|AGENTS)\.md$"
)
# Mentions that must never reach Haroon's repository. AI model names are allowed.
LEAK = re.compile(rb"claude(?!-(sonnet|opus|haiku|fable)-\d)|rehan|ninja", re.IGNORECASE)
LEAK_ALLOWED = {"backend/app/core/common_passwords.txt"}  # a public password list
# The commit message rules of bin/check, which his CI runs on every push to his main.
SUBJECT = re.compile(
    r"^(feat|fix|chore|docs|test|refactor|perf|build|ci|style|revert)(\([a-z0-9._/-]+\))?!?: [^ ].*"
)
# The bridge's own commits and pull requests use the scope "sync" and stay out of the
# messages that reach Haroon's main.
SYNC_SCOPE = re.compile(r"^[a-z]+\(sync\)!?: ")
TYPE_ORDER = ["feat", "fix", "perf", "refactor", "build", "ci", "test", "docs", "style", "chore"]

THEIR_DEPTH = 200  # commits of his main's first-parent line searched for an anchor
OUR_DEPTH = 400  # commits of our main searched for an anchor


class SyncError(Exception):
    pass


def git(*args: str, stdin: bytes | None = None, env: dict[str, str] | None = None) -> str:
    return git_bytes(*args, stdin=stdin, env=env).decode()


def git_bytes(*args: str, stdin: bytes | None = None, env: dict[str, str] | None = None) -> bytes:
    done = subprocess.run(["git", *args], input=stdin, capture_output=True, env=env, check=False)
    if done.returncode:
        raise SyncError(f"git {' '.join(args)}: {done.stderr.decode().strip()}")
    return done.stdout


def rev(ref: str) -> str:
    return git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").strip()


def tree_of(ref: str) -> str:
    return git("rev-parse", f"{ref}^{{tree}}").strip()


def entries(tree: str) -> dict[str, str]:
    """path -> 'mode type sha' for every file under a tree."""
    out: dict[str, str] = {}
    for record in git("ls-tree", "-r", "-z", "--full-tree", tree).split("\0"):
        if record:
            meta, path = record.split("\t", 1)
            out[path] = meta
    return out


def personal(path: str, theirs: set[str]) -> bool:
    if path in theirs:
        return False
    if path.startswith("docs/"):
        return path not in KEEP_DOCS
    return bool(PERSONAL.search(path))


class Trees:
    """Builds trees in a private index; remembers the copy of each of our trees."""

    def __init__(self, their_paths: set[str]) -> None:
        self.their_paths = their_paths
        self.env = {**os.environ, "GIT_INDEX_FILE": os.path.join(tempfile.mkdtemp(), "index")}
        self.copies: dict[str, str] = {}

    def write(self, files: dict[str, str]) -> str:
        git("read-tree", "--empty", env=self.env)
        if files:
            info = "".join(f"{meta}\t{path}\0" for path, meta in files.items())
            git("update-index", "-z", "--index-info", stdin=info.encode(), env=self.env)
        return git("write-tree", env=self.env).strip()

    def copy(self, tree: str) -> str:
        """The tree Haroon's main gets for one of our trees: personal paths left out."""
        if tree not in self.copies:
            files = {p: m for p, m in entries(tree).items() if not personal(p, self.their_paths)}
            self.copies[tree] = self.write(files)
        return self.copies[tree]


def find_anchor(ours: str, theirs: str, trees: Trees) -> tuple[str, str]:
    """(X on his main, C in ours): the newest X whose tree is the copy of some C."""
    their_line = git("log", "--first-parent", f"-n{THEIR_DEPTH}", "--format=%H %T", theirs)
    newest: dict[str, tuple[int, str]] = {}
    for index, line in enumerate(their_line.split("\n")):
        if line:
            commit, tree = line.split()
            newest.setdefault(tree, (index, commit))

    best: tuple[int, int, str, str] | None = None  # (his index, our distance, X, C)
    our_line = git("log", "--topo-order", f"-n{OUR_DEPTH}", "--format=%H %T", ours)
    for line in our_line.split("\n"):
        if not line:
            continue
        commit, tree = line.split()
        found = newest.get(trees.copy(tree))
        if found is None or (best is not None and found[0] > best[0]):
            continue
        distance = int(git("rev-list", "--count", f"{commit}..{ours}").strip())
        candidate = (found[0], distance, found[1], commit)
        if best is None or candidate[:2] < best[:2]:
            best = candidate
    if best is None:
        raise SyncError(
            f"no commit in the last {THEIR_DEPTH} of Haroon's main matches any of our last "
            f"{OUR_DEPTH} commits. The repositories have drifted apart: sync them by hand."
        )
    return best[2], best[3]


def blobs(shas: Iterable[str]) -> dict[str, bytes]:
    wanted = list(dict.fromkeys(shas))
    if not wanted:
        return {}
    raw = git_bytes("cat-file", "--batch", stdin="".join(f"{s}\n" for s in wanted).encode())
    out: dict[str, bytes] = {}
    at = 0
    for sha in wanted:
        header_end = raw.index(b"\n", at)
        size = int(raw[at:header_end].split()[2])
        out[sha] = raw[header_end + 1 : header_end + 1 + size]
        at = header_end + 1 + size + 1
    return out


def leaks(new_tree: str, their_tree: str) -> list[str]:
    """Lines and paths we would add to his main that mention what must stay here."""
    theirs = entries(their_tree)
    added = {p: m for p, m in entries(new_tree).items() if theirs.get(p) != m}
    found = [f"{p}: (path)" for p in added if LEAK.search(p.encode())]
    files = {p: m.split()[2] for p, m in added.items() if m.split()[1] == "blob"}
    contents = blobs(files.values())
    for path, sha in sorted(files.items()):
        if path in LEAK_ALLOWED:
            continue
        for number, line in enumerate(contents[sha].splitlines(), 1):
            if LEAK.search(line):
                found.append(f"{path}:{number}: {line.decode(errors='replace').strip()[:100]}")
    return found


def commit(tree: str, parent: str, message: str, date: str | None = None) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": HAROON_NAME,
        "GIT_AUTHOR_EMAIL": HAROON_EMAIL,
        "GIT_COMMITTER_NAME": HAROON_NAME,
        "GIT_COMMITTER_EMAIL": HAROON_EMAIL,
    }
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    return git("commit-tree", tree, "-p", parent, stdin=message.encode(), env=env).strip()


def commit_type(subject: str) -> str | None:
    match = SUBJECT.match(subject)
    return match.group(1) if match else None


def copy_message(anchor: str, ours: str, trees: Trees) -> str:
    """Message of the copy: the titles of the pull requests merged since the anchor, and
    the subjects of the commits that change what Haroon's main holds."""
    titles = []
    for record in git(
        "log", "--first-parent", "--merges", "--reverse", "--format=%B%x00", f"{anchor}..{ours}"
    ).split("\0"):
        lines = record.strip().split("\n")
        if lines[0].startswith("Merge pull request") and len(lines) > 2:
            title = lines[2].strip()
            if title and not SYNC_SCOPE.match(title):
                titles.append(title)

    subjects = []
    for line in git("log", "--no-merges", "--reverse", "--format=%H %s", f"{anchor}..{ours}").split(
        "\n"
    ):
        if not line:
            continue
        sha, subject = line.split(" ", 1)
        if SYNC_SCOPE.match(subject):
            continue
        changed = git("diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--root", sha)
        if any(p and not personal(p, trees.their_paths) for p in changed.split("\0")):
            subjects.append(subject)

    types = {commit_type(s) for s in subjects} | {commit_type(t) for t in titles}
    kind = next((t for t in TYPE_ORDER if t in types), "chore")
    if len(titles) == 1 and SUBJECT.match(titles[0]):
        subject = titles[0]
    elif titles:
        subject = f"{kind}: {'; '.join(titles)}"
        if len(subject) > 100:
            subject = f"{kind}: {titles[-1]} and {len(titles) - 1} more"
    elif len(subjects) == 1:
        subject = subjects[0]
    else:
        subject = f"{kind}: {len(subjects)} changes"
    if len(subject) > 100 or not SUBJECT.match(subject) or LEAK.search(subject.encode()):
        subject = f"{kind}: bring in the latest changes"

    body = [f"- {s}" for s in subjects if not LEAK.search(s.encode())]
    return subject + ("\n\n" + "\n".join(body) if body else "") + "\n"


def sync_message(anchor: str, tip: str) -> tuple[str, str, str]:
    """Message of H, and the title and body of its pull request."""
    his = (
        git(
            "log", "--no-merges", "--reverse", "--format=- %h %s (%an, %as)", f"{anchor}..{tip}"
        ).strip()
        or "- (merge commits only)"
    )
    message = f"{SYNC_SUBJECT}{tip[:12]}\n\nHis commits since {anchor[:12]}:\n{his}\n"
    title = f"chore(sync): Haroon's changes up to {tip[:7]}"
    body = f"""Haroon's repository has changes that are not here yet. This brings them in as one
commit authored by him, on top of the last commit both repositories agree on.

Until this is merged, the bridge copies nothing to his main, so his work is never overwritten.

His commits since `{anchor[:12]}`:
{his}

Before merging
- Review his changes: behaviour, tests, accessibility, the method's rules.
- Merge with **Create a merge commit**, not squash or rebase: the bridge recognises his
  changes by this commit.
- Fix what needs fixing after the merge, on a new branch. Fixes pushed to this branch are
  kept, but if Haroon pushes again before the merge the bridge stops until this is merged.
- CI on this branch starts through a manual run (a pull request opened by Actions starts
  none); its checks show on the commit.
"""
    return message, title, body


def plan(ours_ref: str, theirs_ref: str, branch_ref: str | None) -> dict[str, str]:
    ours, tip = rev(ours_ref), rev(theirs_ref)
    their_tree = tree_of(tip)
    trees = Trees(set(entries(their_tree)))
    anchor, base = find_anchor(ours, tip, trees)
    result = {"anchor_theirs": anchor, "anchor_ours": base, "theirs": tip, "ours": ours}

    if anchor == tip:
        new_tree = trees.copy(tree_of(ours))
        if new_tree == their_tree:
            result.update(action="none", reason="Haroon's main already holds our main.")
        else:
            found = leaks(new_tree, their_tree)
            if found:
                raise SyncError(
                    "refused: these would reach Haroon's repository:\n" + "\n".join(found[:50])
                )
            message = copy_message(base, ours, trees)
            result.update(
                action="push",
                commit=commit(new_tree, tip, message),
                reason="Our main has changes Haroon's main does not hold yet.",
                title=message.split("\n", 1)[0],
            )
    else:
        h_files = entries(their_tree)
        h_files.update(
            {p: m for p, m in entries(tree_of(base)).items() if personal(p, trees.their_paths)}
        )
        h_tree = trees.write(h_files)
        if trees.copy(h_tree) != their_tree:
            raise SyncError("the commit built from Haroon's changes does not copy back to his tip")
        message, title, body = sync_message(anchor, tip)
        date = git("log", "-1", "--format=%cI", tip).strip()
        result.update(
            action="pr",
            commit=commit(h_tree, base, message, date),
            title=title,
            body=body,
            reason="Haroon's main has changes our main does not hold yet.",
        )

    # What to do with the sync branch here. It is replaced only while it holds nothing but
    # a commit of this bridge, and removed only once our main holds all of it.
    branch = (
        rev(branch_ref)
        if branch_ref and git_ok("rev-parse", "--verify", "--quiet", branch_ref)
        else ""
    )
    branch_untouched = bool(branch) and git("log", "-1", "--format=%s", branch).startswith(
        SYNC_SUBJECT
    )
    if result["action"] == "pr":
        new = result["commit"]
        if not branch:
            result["branch"] = "push"
        elif branch == new or git_ok("merge-base", "--is-ancestor", new, branch):
            result["branch"] = "keep"
        elif branch_untouched:
            result["branch"] = "push"
        else:
            raise SyncError(
                "Haroon pushed again while the sync branch holds commits added by hand. "
                "Merge or close its pull request, then run the bridge again."
            )
    elif branch and (branch_untouched or git_ok("merge-base", "--is-ancestor", branch, ours)):
        result["branch"] = "delete"
    else:
        result["branch"] = ""
    return result


def git_ok(*args: str) -> bool:
    return subprocess.run(["git", *args], capture_output=True, check=False).returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ours", required=True, help="our main, e.g. origin/main")
    parser.add_argument("--theirs", required=True, help="Haroon's main, e.g. haroon/main")
    parser.add_argument("--branch", help="the sync branch here, if it exists")
    parser.add_argument("--github-output", help="file to write the step outputs to")
    args = parser.parse_args()

    try:
        result = plan(args.ours, args.theirs, args.branch)
    except SyncError as error:
        print(f"sync: {error}", file=sys.stderr)
        return 1

    for key in (
        "action",
        "reason",
        "branch",
        "ours",
        "theirs",
        "anchor_ours",
        "anchor_theirs",
        "commit",
        "title",
    ):
        if result.get(key):
            print(f"{key}: {result[key]}")
    if result.get("commit"):
        print(
            "\n"
            + git(
                "log",
                "-1",
                "--format=author:    %an <%ae>%ncommitter: %cn <%ce>%n%n%B",
                result["commit"],
            )
        )
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as out:
            for key, value in result.items():
                out.write(f"{key}<<SYNC_EOF\n{value}\nSYNC_EOF\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

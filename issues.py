"""Derive issue status from real version logs and sync newly confirmed fixes."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
WINDOW = 10


@dataclass
class Issue:
    title: str
    report: str = ""
    fix: str = ""
    quiet: int = 0
    evidence: str = ""

    @property
    def status(self):
        if not self.fix:
            return "Open"
        if not self.evidence:
            return "Needs verification"
        return "Resolved" if self.quiet >= WINDOW else "Watching"


def evaluate(history, versions):
    updates = history["updates"]
    if not versions or len(versions) != len(set(versions)) or [u["version"] for u in updates] != versions:
        raise ValueError("Match each versioned changelog entry once, oldest first.")
    issues = {key: Issue(title) for key, title in history["issues"].items()}
    for u in [*updates, {"version":"Pending", "reported":history["pending_reports"]}]:
        if set(u) - {"version","reported","fixed","verified"} or "reported" not in u:
            raise ValueError("Each update requires an explicit reported list.")
        reported, fixed, verified = u["reported"], u.get("fixed", []), u.get("verified", {})
        if not isinstance(reported,list) or not isinstance(fixed,list) or not isinstance(verified,dict):
            raise ValueError("Invalid issue events.")
        if (set(reported) | set(fixed) | set(verified)) - issues.keys():
            raise ValueError("Unknown issue ID.")
        for key, issue in issues.items():
            if key in reported:
                issue.report = u["version"]
                issue.fix = issue.evidence = ""
                issue.quiet = 0
            if key in fixed:
                if not issue.report:
                    raise ValueError(f"Missing report for {key}.")
                issue.fix = u["version"]
                issue.evidence = ""
                issue.quiet = 0
            elif issue.fix and u["version"] != "Pending":
                issue.quiet += 1
            if key in verified:
                if not issue.fix or not isinstance(verified[key],str) or not verified[key].strip():
                    raise ValueError(f"Missing fix or verification details for {key}.")
                issue.evidence = verified[key].strip()
    return issues


def load(root):
    history = json.loads((root/"issue-history.json").read_text(encoding="utf8"))
    log = (root/"CHANGELOG.md").read_text(encoding="utf8")
    versions = re.findall(r"^## (\d+\.\d+\.\d+(?:-[a-z0-9.]+)?) *$", log, re.M)[::-1]
    if not versions or versions[-1] != (root/"VERSION").read_text().strip():
        raise ValueError("The latest changelog entry must match VERSION.")
    return history, evaluate(history, versions)


def render(issues):
    lines = [
        "# Reported issues", "",
        "A fix needs verification and ten later [update logs](CHANGELOG.md) without a repeat report. "
        "The fix itself counts as zero. A repeat reopens the issue immediately and clears the previous verification.", "",
        "| Issue | Status | Latest report | Latest fix | Updates without a repeat |",
        "| --- | --- | --- | --- | ---: |"
    ]
    for issue in issues.values():
        score = f"{min(issue.quiet, WINDOW)}/{WINDOW}" if issue.fix else "—"
        lines.append(f"| {issue.title} | {issue.status} | {issue.report or '—'} | {issue.fix or '—'} | {score} |")
    lines += ["", "## Verification evidence", ""]
    lines += [f"- **{i.title}** — {i.evidence}" for i in issues.values() if i.evidence]
    lines += ["", "See the [report history](issue-history.json) and [update procedure](DEVELOPMENT.md#reported-issues)."]
    return "\n".join(lines)+"\n"


def transitions(old, current):
    """Include new resolutions and reopened fixes even if the same ID resolved before."""
    def resolved(items):
        return {(key, i.fix) for key,i in items.items() if i.status=="Resolved"}
    return resolved(old) ^ resolved(current)


def sync(history, issues):
    from publish import API, REPO, URL, git, github_client, require
    require(git("branch","--show-current")=="main", "Finish the reviewed update on main.")
    for flags in ((), ("--push",)):
        require(git("remote","get-url",*flags,"--all","origin")==URL,"Unexpected repository.")
    commit = git("rev-parse","HEAD")
    git("fetch","--quiet","origin","main")
    base = git("rev-parse","FETCH_HEAD")
    git("merge-base","--is-ancestor",base,commit)
    prior = json.loads(subprocess.check_output(["git","show",base+":issue-history.json"],cwd=ROOT))
    before = evaluate(prior,[u["version"] for u in prior["updates"]])
    if not transitions(before, issues):
        print("No new resolution or reopening to sync.")
        return
    require(history["updates"][:len(prior["updates"])]==prior["updates"],"Review edits to older logs before syncing.")
    require(not git("status","--porcelain"),"Sync only a clean, reviewed main branch.")
    api = github_client()
    repo = api(API)
    require(repo["full_name"]==REPO and repo["private"] and not repo["fork"],"Expected the private TabZ repository.")
    subprocess.run([sys.executable,"-B","release.py","test"],cwd=ROOT,check=True)
    require(git("rev-parse","HEAD")==commit and not git("status","--porcelain"),"Checkout changed during testing.")
    git("push","origin",commit+":refs/heads/main")
    require(api(API+"/commits/main")["sha"]==commit,"Verify the remote main revision.")
    print("Verified private main at",commit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["refresh","check","sync"])
    args = parser.parse_args()
    history, issues = load(ROOT)
    path = ROOT/"ISSUES.md"
    table = render(issues)
    if args.action=="refresh":
        path.write_text(table,encoding="utf8",newline="\n")
    elif not path.exists() or path.read_text(encoding="utf8")!=table:
        raise SystemExit("Run python -B issues.py refresh and review ISSUES.md.")
    print(f"{len(issues)} reports, {sum(i.status=='Resolved' for i in issues.values())} resolved.")
    if args.action=="sync":
        sync(history,issues)


if __name__=="__main__":
    main()

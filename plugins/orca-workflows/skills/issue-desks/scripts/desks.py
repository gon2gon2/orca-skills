#!/usr/bin/env python3
"""Open and close one Orca worktree (a desk) per GitHub issue per day.

Run it from any checkout of the repo; the primary worktree is found at run time as the
`orca worktree ps` row with `isMainWorktree: true`. Settings come from the committed repo
config `.orca/issue-desks.json` in the primary:

  {"label": "triage", "open": "10:40", "close": "19:00", "timezone": "Asia/Seoul",
   "days": ["mon", "tue", "wed", "thu", "fri"],
   "open_after": {"issue_title": "Daily triage {date}"}, "language": "ko", "agent": "claude"}

  desks.py plan [--json]      what to open and close now, and every conflict found
  desks.py --has-work         exit 0 when there is something to open or close now, 1 otherwise
  desks.py open <n>           create the desk for issue #n and print the brief for its agent
  desks.py close <n> --handoff-file <path>
                              WIP-commit, push, post the handoff comment, remove the worktree

Desks are opened in the open window (open <= now < close, on the configured days, once
`open_after` holds) and are due to close from the close time on, once per evening: a desk kept
at closing time is not due again until the next evening, though `close` can be run on it at
any time. A kept desk is still open the next morning and is not opened again.

`close` exits 2 when it kept the worktree because a check failed (push rejected, handoff comment
failed, a shell in use, an agent that is not done); the save steps still ran. A shell is idle only
when it is the one Orca opened with the desk (recorded by `open`) and has printed nothing since its
first prompt; any other non-agent terminal is in use. When nothing keeps the desk, it closes the
agents' terminals and the idle shells (`orca terminal close`) before removing the worktree. When a
commit hook rejects the WIP commit, it also exits 2, and then pushes nothing and posts no handoff.
A desk with no commits ahead of the default branch pushes no branch, and its handoff says so. It
commits through the repo's hooks, never force pushes, pushes only to `<login>/issue-<n>`, and
removes only worktrees it recorded as its own.

State lives in <state>/<OWNER>__<NAME>/ (desks.json and the lock): <state> is --state-dir, then
$ISSUE_DESKS_STATE, then ~/.local/state/issue-desks. plan, open and close hold the lock; a run
that cannot take it within $ISSUE_DESKS_LOCK_WAIT seconds (default 180) exits 1 and names the
holder. --has-work only reads and takes no lock.
"""
import argparse
import atexit
import datetime
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from zoneinfo import ZoneInfo

CONFIG = os.path.join(".orca", "issue-desks.json")
HEADER = "issue-desks handoff"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# Below this many GraphQL points left, a run reads nothing more and opens nothing.
MIN_BUDGET = 200
# Network blips and a flapping VPN clear up within seconds; anything else fails at once.
RETRIES = 3
# A shell Orca opened with a desk draws its first prompt within this long of being recorded.
SHELL_GRACE_MS = 60_000
NETWORK = re.compile(r"IP allow list|timeout|timed out|connection|could not resolve|EOF|50\d", re.I)

QUERY = """
query($owner: String!, $name: String!, $label: String!, $after: String!, $withAfter: Boolean!) {
  rateLimit { remaining resetAt }
  viewer { login }
  repository(owner: $owner, name: $name) {
    url
    defaultBranchRef { name }
    issues(first: 100, states: OPEN, labels: [$label], orderBy: {field: CREATED_AT, direction: ASC}) {
      nodes {
        number title url body
        assignees(first: 20) { nodes { login } }
        comments(last: 100) { totalCount nodes { author { login } body createdAt url } }
      }
    }
    refs(refPrefix: "refs/heads/", query: "issue-", first: 100) {
      nodes { name target { oid ... on Commit { author { name user { login } } } } }
    }
  }
  after: search(query: $after, type: ISSUE, first: 1) @include(if: $withAfter) { issueCount }
}
"""


def run(cmd, cwd=None, retry=False):
    """Run a command; return the CompletedProcess. Retries network failures when asked."""
    for attempt in range(RETRIES if retry else 1):
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
        if p.returncode == 0 or not retry or not NETWORK.search(p.stderr):
            return p
        time.sleep(3 * (attempt + 1))
    return p


def must(cmd, cwd=None, retry=False):
    p = run(cmd, cwd, retry)
    if p.returncode != 0:
        sys.exit(f"{' '.join(cmd[:4])} failed: {(p.stderr or p.stdout).strip()}")
    return p.stdout


def gh(*args):
    return must(["gh", *args], retry=True)


def git(path, *args, retry=False):
    return must(["git", "-C", path, *args], retry=retry).strip()


def orca(*args):
    out = must(["orca", *args, "--json"])
    try:
        d = json.loads(out)
    except ValueError:
        sys.exit(f"orca {' '.join(args[:2])}: not JSON: {out[:200]}")
    if not d.get("ok", True):
        sys.exit(f"orca {' '.join(args[:2])} failed: {json.dumps(d.get('error', d))[:300]}")
    return d.get("result", d)


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path, rec):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------- lock


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def take_lock(folder, what):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "lock")
    me = {"pid": os.getpid(), "host": socket.gethostname(), "cmd": what, "at": now_iso()}
    deadline = time.time() + float(os.environ.get("ISSUE_DESKS_LOCK_WAIT", "180"))
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                with open(path) as f:
                    holder = json.load(f)
            except (OSError, ValueError):
                holder = {}
            # A holder on this machine that is gone left the lock behind; take it over.
            if holder.get("host") == me["host"] and isinstance(holder.get("pid"), int) and not alive(holder["pid"]):
                try:
                    os.remove(path)
                except FileNotFoundError:
                    pass
                continue
            if time.time() >= deadline:
                sys.exit(f"the issue-desks lock is busy: held by pid {holder.get('pid', '?')} on "
                         f"{holder.get('host', '?')} running `{holder.get('cmd', '?')}` since "
                         f"{holder.get('at', '?')} ({path}). Try again later.")
            time.sleep(1)
            continue
        with os.fdopen(fd, "w") as f:
            json.dump(me, f)
        break

    def release():
        try:
            with open(path) as f:
                if json.load(f).get("pid") == me["pid"]:
                    os.remove(path)
        except (OSError, ValueError):
            pass

    atexit.register(release)


# ---------------------------------------------------------------- context


class Ctx:
    pass


def main_worktree():
    common = git(os.getcwd(), "rev-parse", "--path-format=absolute", "--git-common-dir")
    return os.path.realpath(os.path.dirname(common) if os.path.basename(common) == ".git" else common)


def load_config(primary):
    path = os.path.join(primary, CONFIG)
    try:
        with open(path) as f:
            cfg = json.load(f)
    except FileNotFoundError:
        sys.exit(f"no {CONFIG} in {primary}; the bootstrap writes it")
    except ValueError as e:
        sys.exit(f"{path} is not valid JSON: {e}")
    if cfg.get("repos"):
        sys.exit("cross-repo desks (`repos` in the config): not yet implemented")
    for k in ("label", "open", "close", "timezone"):
        if not cfg.get(k):
            sys.exit(f"{path}: `{k}` is missing")
    cfg.setdefault("days", list(DAYS[:5]))
    return cfg


def context(a):
    c = Ctx()
    c.repo = a.repo or gh("repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner").strip()
    c.owner, c.name = c.repo.split("/", 1)
    c.folder = os.path.join(a.state_dir or os.environ.get("ISSUE_DESKS_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "issue-desks"),
        c.repo.replace("/", "__"))
    c.main_path = main_worktree()
    c.cfg = load_config(c.main_path)
    c.tz = ZoneInfo(c.cfg["timezone"])
    at = a.now or os.environ.get("ISSUE_DESKS_NOW")
    c.now = datetime.datetime.fromisoformat(at).astimezone(c.tz) if at else datetime.datetime.now(c.tz)
    c.today = c.now.date().isoformat()
    return c


def read_github(c):
    after = c.cfg.get("open_after") or {}
    title = after.get("issue_title", "").replace("{date}", c.today)
    q = f'repo:{c.repo} is:issue in:title "{title}"' if title else ""
    out = json.loads(gh("api", "graphql", "-f", f"query={QUERY}", "-f", f"owner={c.owner}", "-f", f"name={c.name}",
                        "-f", f"label={c.cfg['label']}", "-f", f"after={q}", "-F", f"withAfter={'true' if title else 'false'}"))
    if out.get("errors"):
        sys.exit(f"GitHub GraphQL error: {json.dumps(out['errors'])[:300]}")
    d = out["data"]
    c.login = d["viewer"]["login"]
    c.budget = d["rateLimit"]["remaining"]
    c.reset_at = d["rateLimit"].get("resetAt", "")
    c.default = d["repository"]["defaultBranchRef"]["name"]
    c.issues = {i["number"]: i for i in d["repository"]["issues"]["nodes"]}
    c.refs = {r["name"]: r["target"] for r in d["repository"]["refs"]["nodes"]}
    c.after_title = title
    c.after_met = (not title) or d.get("after", {}).get("issueCount", 0) > 0


def read_orca(c):
    res = orca("worktree", "ps", "--limit", "10000")
    if res.get("truncated"):
        sys.exit("orca worktree ps was truncated; refusing to decide on a partial list")
    rows = [w for w in res["worktrees"] if not w.get("isArchived")]
    prim = [w for w in rows if w.get("isMainWorktree") and os.path.realpath(w.get("path", "")) == c.main_path]
    if not prim:
        sys.exit(f"Orca has no primary worktree at {c.main_path}; add the repo to Orca first")
    c.primary = prim[0]
    c.repo_id = c.primary["repoId"]
    c.rows = {w["worktreeId"]: w for w in rows}
    c.repo_rows = [w for w in rows if w.get("repoId") == c.repo_id and not w.get("isMainWorktree")]


def load_state(c):
    try:
        with open(os.path.join(c.folder, "desks.json")) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"desks": {}}


def save_state(c, st):
    write_json(os.path.join(c.folder, "desks.json"), st)


def branch_for(c, n):
    return f"{c.login}/issue-{n}"


def safe_branch(c, n, branch):
    """The only branches issue-desks pushes to: <login>/issue-<n>, or <login>/<repo>-issue-<n>."""
    if not re.fullmatch(rf"{re.escape(c.login)}/(?:[A-Za-z0-9._-]+-)?issue-{n}", branch or ""):
        sys.exit(f"refusing to push #{n} to `{branch}`: issue-desks only pushes to {c.login}/issue-{n}")


def desk_name(c, n):
    return f"desk-{c.name}-{n}"


def linked_number(w):
    li = w.get("linkedIssue")
    if isinstance(li, dict):
        return li.get("number")
    return li


# ---------------------------------------------------------------- plan


def last_handoff(c, issue):
    """(handoff comment or None, comments after it)."""
    cs = issue["comments"]["nodes"]
    for i in range(len(cs) - 1, -1, -1):
        a = (cs[i].get("author") or {}).get("login")
        if a == c.login and cs[i]["body"].lstrip().startswith(HEADER):
            return cs[i], cs[i + 1:]
    return None, cs


def holders(c, n, issue, mine_id):
    """Worktrees other than my own desk that hold the key of #n."""
    out = {}
    branch = "refs/heads/" + branch_for(c, n)
    for w in c.repo_rows:
        if w["worktreeId"] == mine_id:
            continue
        how = []
        if linked_number(w) == n:
            how.append("linked issue")
        if w.get("branch") == branch:
            how.append("branch")
        if w.get("displayName") == desk_name(c, n):
            how.append("desk name")
        if how:
            out[w["worktreeId"]] = (w.get("displayName") or w.get("path"), ", ".join(how))
    for m in orca("reference", "find", issue["url"]).get("matches", []):
        ws = m.get("workspace") or {}
        if ws.get("id") and ws["id"] != mine_id and ws["id"] not in out:
            out[ws["id"]] = (ws.get("name") or ws["id"], "reference")
    return [{"id": k, "name": v[0], "how": v[1]} for k, v in out.items()]


def local_branch(c, branch, remote):
    """none | contained | ahead: is there a local branch with commits on no remote?"""
    p = run(["git", "-C", c.main_path, "rev-parse", "--verify", "-q", "refs/heads/" + branch])
    if p.returncode != 0:
        return "none"
    if remote:
        run(["git", "-C", c.main_path, "fetch", "-q", "origin",
             f"+refs/heads/{branch}:refs/remotes/origin/{branch}"], retry=True)
    for base in ([f"origin/{branch}"] if remote else []) + [f"origin/{c.default}"]:
        if run(["git", "-C", c.main_path, "merge-base", "--is-ancestor", "refs/heads/" + branch, base]).returncode == 0:
            return "contained"
    return "ahead"


def check_row(w):
    """Why the desk must be kept, from what its `orca worktree ps` row says about its agents."""
    why = []
    for ag in w.get("agents") or []:
        if ag.get("state") != "done":
            why.append(f"agent {ag.get('agentType') or ag.get('address') or '?'} is {ag.get('state')}")
    if w.get("unverifiableTerminalCount", 0) > 0:
        why.append(f"unverifiableTerminalCount is {w['unverifiableTerminalCount']}")
    return why


def desk_terminals(wid):
    """The live terminals of a worktree from `orca terminal list`, or None when Orca cannot say."""
    r = run(["orca", "terminal", "list", "--worktree", f"id:{wid}", "--limit", "1000", "--json"])
    try:
        res = json.loads(r.stdout).get("result") or {}
    except ValueError:
        return None
    if r.returncode != 0 or res.get("truncated") or not isinstance(res.get("terminals"), list):
        return None
    return res["terminals"]


def check_terminals(c, desk, w, terms):
    """(why the desk must be kept, the terminals close may stop) for a desk about to be removed.

    Orca reports no foreground process for a terminal, so a shell counts as idle only when it is
    one Orca opened with the desk (recorded by `open`) and it has printed nothing since its first
    prompt. Agent terminals may be stopped once every agent is done. Any other shell is in use.
    """
    why = check_row(w)
    if terms is None:
        return why + ["cannot list the desk's terminals (`orca terminal list` failed)"], []
    agent_handles = {ag.get("address") for ag in w.get("agents") or []}
    shells = {s["handle"]: s for s in desk.get("shells") or []}
    stop = []
    for t in terms:
        h = t.get("handle")
        if t.get("agentIdentity") or h in agent_handles:
            stop.append(h)
            continue
        label = f"terminal {h} ({t.get('title') or 'untitled'})"
        s = shells.get(h)
        if s is None:
            why.append(f"{label} is not an agent's and was not opened with the desk")
            continue
        quiet_until = max(desk.get("opened_ms") or 0, s.get("lastOutputAt") or 0) + SHELL_GRACE_MS
        last = t.get("lastOutputAt") or 0
        if last > quiet_until:
            at = datetime.datetime.fromtimestamp(last / 1000, c.tz).strftime("%Y-%m-%d %H:%M")
            why.append(f"{label} has output since the desk opened (last at {at})")
        else:
            stop.append(h)
    live = w.get("liveTerminalCount", 0)
    if live > len(terms):
        why.append(f"liveTerminalCount is {live}, but `orca terminal list` shows {len(terms)}")
    return why, stop


def build_plan(c):
    st = load_state(c)
    desks = {int(k): v for k, v in st["desks"].items() if v.get("status") == "open"}
    conflicts, candidates, opened, to_close = [], [], [], []
    low = c.budget < MIN_BUDGET
    if low:
        conflicts.append({"kind": "rate-limit", "issue": None, "blocking": True,
                          "detail": f"GitHub API budget is {c.budget} (< {MIN_BUDGET}) until {c.reset_at}; "
                                    "opening nothing this run"})
    t = c.now.strftime("%H:%M")
    day_ok = DAYS[c.now.weekday()] in c.cfg["days"]
    in_window = day_ok and c.cfg["open"] <= t < c.cfg["close"]
    closing = t >= c.cfg["close"]
    hh, mm = map(int, c.cfg["close"].split(":"))
    close_at = c.now.replace(hour=hh, minute=mm, second=0, microsecond=0)

    for n, issue in sorted(c.issues.items()):
        who = [x["login"] for x in issue["assignees"]["nodes"]]
        if c.login not in who:
            conflicts.append({"kind": "not-mine", "issue": n, "blocking": True,
                              "detail": f"assigned to {', '.join(who)}" if who else "unassigned"})
            continue
        desk = desks.get(n)
        if desk and desk["worktree_id"] in c.rows:
            opened.append({"number": n, "worktree": desk["path"], "branch": desk["branch"],
                           "opened": desk["opened_date"]})
            continue
        if desk:
            continue  # recorded open but gone: listed under close below
        branch = branch_for(c, n)
        remote = c.refs.get(branch)
        blocked = False
        if not low:
            for h in holders(c, n, issue, None):
                conflicts.append({"kind": "held-elsewhere", "issue": n, "blocking": True, "worktree": h["name"],
                                  "detail": f"{h['id']} holds #{n} ({h['how']})"})
                blocked = True
        if local_branch(c, branch, remote) == "ahead":
            conflicts.append({"kind": "local-branch-ahead", "issue": n, "blocking": True, "branch": branch,
                              "detail": f"local branch {branch} has commits on no remote; push or delete it by hand"})
            blocked = True
        if remote:
            author = (remote.get("author") or {})
            alogin = (author.get("user") or {}).get("login") or author.get("name")
            if alogin and alogin != c.login:
                conflicts.append({"kind": "others-pushed", "issue": n, "blocking": False, "branch": branch,
                                  "detail": f"head {remote['oid'][:7]} of {branch} is by {alogin}; "
                                            "the desk starts from the remote head"})
        if not blocked:
            candidates.append({"number": n, "title": issue["title"], "url": issue["url"], "branch": branch,
                               "base": f"origin/{branch}" if remote else f"origin/{c.default}"})

    for n, desk in sorted(desks.items()):
        w = c.rows.get(desk["worktree_id"])
        # One close attempt per evening: a desk kept at closing time stays open until the next
        # evening (or a manual close), so a later run does not post a second handoff.
        tried = (desk.get("last_close") or {}).get("attempt_at")
        due = closing and not (tried and datetime.datetime.fromisoformat(tried) >= close_at)
        entry = {"number": n, "worktree": desk["path"], "branch": desk["branch"], "gone": w is None,
                 "keep": check_row(w) if w else []}
        if w is None:
            conflicts.append({"kind": "closed-by-merge", "issue": n, "blocking": False, "worktree": desk["path"],
                              "detail": "the worktree is gone (R3 removed it after a merge); close records it"})
        if due or w is None:
            to_close.append(entry)

    waiting = None
    if not in_window:
        waiting = (f"outside the open window ({c.cfg['open']}-{c.cfg['close']} {c.cfg['timezone']}, "
                   f"{','.join(c.cfg['days'])}); now {c.now.strftime('%a %H:%M')}")
    elif not c.after_met:
        waiting = f"open_after: no issue titled \"{c.after_title}\" yet"
    elif low:
        waiting = "GitHub API budget is low"
    return {
        "repo": c.repo, "login": c.login, "now": c.now.isoformat(), "budget": c.budget,
        "open_after": {"title": c.after_title, "met": c.after_met} if c.after_title else None,
        "waiting": waiting,
        "to_open": [] if waiting else candidates,
        "later": candidates if waiting else [],
        "to_close": to_close,
        "open": opened,
        "conflicts": conflicts,
    }


def print_plan(p):
    print(f"{p['repo']} · {p['login']} · {p['now'][:16]} · API budget {p['budget']}")
    if p["waiting"]:
        print(f"not opening now: {p['waiting']}")
    for title, rows in (("open", p["to_open"]), ("close", p["to_close"]), ("already open", p["open"]),
                        ("to open later", p["later"])):
        if not rows:
            continue
        print(f"\n## {title} ({len(rows)})")
        for r in rows:
            extra = ""
            if title == "open" or title == "to open later":
                extra = f" · {r['branch']} from {r['base']} · {r['title'][:70]}"
            elif title == "close":
                extra = f" · {r['worktree']}" + (" · gone" if r["gone"] else "")
                extra += (" · will keep: " + "; ".join(r["keep"])) if r["keep"] else ""
            else:
                extra = f" · {r['worktree']} · since {r['opened']}"
            print(f"#{r['number']}{extra}")
    if p["conflicts"]:
        print(f"\n## conflicts ({len(p['conflicts'])})")
        for x in p["conflicts"]:
            where = x.get("worktree") or x.get("branch") or ""
            print(f"{'#' + str(x['issue']) if x['issue'] else '-'} {x['kind']}"
                  + (f" · {where}" if where else "") + f" · {x['detail']}"
                  + ("" if x["blocking"] else " (not blocking)"))


# ---------------------------------------------------------------- open


def brief(c, n, issue, path, branch, base, others):
    out = [f"Desk for #{n} in {c.repo}: {issue['title']}", f"URL: {issue['url']}",
           f"Worktree: {path} · branch `{branch}` from {base}", ""]
    for x in others:
        out.append(f"Note: {x['detail']}.")
    out += ["## Issue", issue["body"].strip() or "(no body)", ""]
    h, after = last_handoff(c, issue)
    if h:
        out += [f"## My last handoff ({h['createdAt'][:10]})", h["body"].strip(), ""]
    elif issue["comments"]["totalCount"] > len(issue["comments"]["nodes"]):
        out += [f"(No handoff from {c.login} in the last {len(issue['comments']['nodes'])} comments; "
                f"older ones are not shown.)", ""]
    out.append(f"## Comments {'since that handoff' if h else 'so far'} ({len(after)})")
    for cm in after:
        out.append(f"- {(cm.get('author') or {}).get('login', '?')} {cm['createdAt'][:10]}:")
        out += ["    " + line for line in cm["body"].strip().splitlines()]
    log = git(path, "log", "--format=%h %s (%an)", f"origin/{c.default}..HEAD")
    commits = log.splitlines() if log else []
    out += ["", f"## Commits on the branch ahead of {c.default} ({len(commits)})"] + [f"  {x}" for x in commits]
    return "\n".join(out)


def parse_key(c, key):
    m = re.fullmatch(r"(?:([\w.-]+/[\w.-]+)#)?(\d+)", key)
    if not m:
        sys.exit(f"`{key}` is not an issue number")
    if m.group(1) and m.group(1) != c.repo:
        sys.exit(f"{key}: cross-repo desks are not yet implemented; open it from {m.group(1)}'s primary")
    return int(m.group(2))


def cmd_open(c, a):
    n = parse_key(c, a.key)
    take_lock(c.folder, f"open {n}")
    read_github(c)
    read_orca(c)
    p = build_plan(c)
    if n not in c.issues:
        sys.exit(f"#{n} is not an open issue labelled `{c.cfg['label']}` in {c.repo}")
    if any(o["number"] == n for o in p["open"]):
        sys.exit(f"#{n} already has an open desk")
    bad = [x for x in p["conflicts"] if x["blocking"] and x["issue"] in (n, None)]
    if bad:
        sys.exit(f"not opening #{n}:\n" + "\n".join(f"  {x['kind']}: {x['detail']}" for x in bad))
    cand = [x for x in p["to_open"] + p["later"] if x["number"] == n]
    if not cand:
        sys.exit(f"#{n} has nothing to open (see `desks.py plan`)")
    cand = cand[0]
    branch, base = cand["branch"], cand["base"]
    safe_branch(c, n, branch)
    git(c.main_path, "fetch", "-q", "origin", c.default, retry=True)
    if c.refs.get(branch):
        git(c.main_path, "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}", retry=True)
    # Yesterday's local branch: every commit of it is on a remote (checked above), so drop it and
    # let the desk take the name again from the remote head.
    if local_branch(c, branch, c.refs.get(branch)) == "contained":
        git(c.main_path, "branch", "-D", branch)
    res = orca("worktree", "create", "--repo", f"id:{c.repo_id}", "--name", desk_name(c, n), "--issue", str(n),
               "--parent-worktree", f"id:{c.primary['worktreeId']}", "--base-branch", base, "--branch", branch)
    wt = res.get("worktree") if isinstance(res.get("worktree"), dict) else res
    wid, path = wt.get("id") or wt.get("worktreeId"), wt.get("path")
    if not (wid and path):
        read_orca(c)
        rows = [w for w in c.repo_rows if w.get("displayName") == desk_name(c, n)]
        if not rows:
            sys.exit(f"created {desk_name(c, n)}, but cannot find it in `orca worktree ps`; it is not recorded")
        wid, path = rows[0]["worktreeId"], rows[0]["path"]
    opened_ms = int(time.time() * 1000)
    st = load_state(c)
    st["desks"][str(n)] = {"number": n, "made_by": "issue-desks", "status": "open", "worktree_id": wid,
                           "path": path, "name": desk_name(c, n), "branch": branch, "base": base,
                           "opened_at": now_iso(), "opened_date": c.today, "opened_ms": opened_ms, "shells": []}
    save_state(c, st)
    # Orca opens a plain shell in every new worktree (`worktree create` has no flag to skip it).
    # Record it, so close can tell it from a shell someone opened later.
    deadline = time.time() + float(os.environ.get("ISSUE_DESKS_TERMINAL_WAIT", "5"))
    while True:
        shells = [{"handle": t["handle"], "lastOutputAt": t.get("lastOutputAt")}
                  for t in desk_terminals(wid) or [] if t.get("handle") and not t.get("agentIdentity")]
        if shells or time.time() >= deadline:
            break
        time.sleep(1)
    st["desks"][str(n)]["shells"] = shells
    save_state(c, st)
    # `--issue` sets linkedIssue only; the reference is what `orca reference find <url>` sees.
    ref = run(["orca", "reference", "add", c.issues[n]["url"], "--worktree", f"id:{wid}", "--json"])
    if ref.returncode != 0:
        print(f"Warning: orca reference add failed, so a flow that only runs `orca reference find "
              f"{c.issues[n]['url']}` will not see this desk. The desk is open and recorded. Orca said: "
              f"{(ref.stderr or ref.stdout).strip()[:300]}\n")
    others = [x for x in p["conflicts"] if x["issue"] == n and not x["blocking"]]
    print(brief(c, n, c.issues[n], path, branch, base, others))


# ---------------------------------------------------------------- close


def wip_commit(c, n, path):
    """Commit everything except untracked pnpm-lock.yaml files, through the repo's commit hooks.

    Returns (committed, error): error is the output of a commit that failed, such as a hook's.
    """
    lines = git(path, "status", "--porcelain", "-uall").splitlines()
    skip = [ln[3:] for ln in lines if ln.startswith("?? ") and os.path.basename(ln[3:]) == "pnpm-lock.yaml"]
    if len(lines) == len(skip):
        return False, None
    git(path, "add", "-A")
    if skip:
        git(path, "reset", "-q", "--", *skip)
    p = run(["git", "-C", path, "commit", "-q", "-m", f"WIP: issue-desks {c.today} (#{n})"])
    if p.returncode != 0:
        return False, "\n".join(x for x in (p.stdout.strip(), p.stderr.strip()) if x) or f"exit {p.returncode}"
    return True, None


def handoff_body(c, text, branch, sha, pushed, ahead):
    lines = text.strip().splitlines()
    if lines and lines[0].startswith(HEADER):
        lines = lines[1:]
    if not ahead:
        tail = f"Branch: none (no commits ahead of {c.default})"
    else:
        tail = f"Branch: `{branch}` @ {sha[:7]}" + ("" if pushed else " (not pushed: the push was rejected)")
    return f"{HEADER} {c.today} · {c.login}\n\n" + "\n".join(lines).strip() + f"\n\n{tail}\n"


def cmd_close(c, a):
    n = parse_key(c, a.key)
    take_lock(c.folder, f"close {n}")
    st = load_state(c)
    desk = st["desks"].get(str(n))
    if not desk or desk.get("made_by") != "issue-desks":
        sys.exit(f"#{n}: no desk recorded in {c.folder}; a worktree not made by issue-desks is never closed")
    if desk.get("status") != "open":
        sys.exit(f"#{n}: the desk is already {desk.get('status')}")
    read_github(c)
    read_orca(c)
    w = c.rows.get(desk["worktree_id"])
    if w is None:
        desk.update(status="closed-by-merge", closed_at=now_iso())
        save_state(c, st)
        print(f"#{n}: the worktree {desk['path']} is already gone (R3 removes desks whose PR merged); "
              "recorded as closed by merge")
        return
    try:
        with open(a.handoff_file) as f:
            text = f.read()
    except OSError as e:
        sys.exit(f"cannot read the handoff file: {e}")
    if not text.strip():
        sys.exit(f"{a.handoff_file} is empty")
    branch = desk["branch"]
    safe_branch(c, n, branch)
    path = w["path"]

    keep = []
    committed, err = wip_commit(c, n, path)
    if err:
        # Nothing new was saved, so post no handoff that would say it was, and push nothing.
        desk["last_close"] = {"at": now_iso(), "attempt_at": c.now.isoformat(), "kept": ["WIP commit rejected"],
                              "pushed": False}
        save_state(c, st)
        print(f"#{n}: kept the worktree {path}:\n  WIP commit rejected; the changes are still uncommitted there, "
              "no push and no handoff comment. The commit said:")
        print("\n".join("    " + line for line in err.splitlines()))
        sys.exit(2)
    sha = git(path, "rev-parse", "HEAD")
    git(path, "fetch", "-q", "origin", c.default, retry=True)
    ahead = int(git(path, "rev-list", "--count", f"origin/{c.default}..HEAD") or 0)
    pushed = False
    if ahead:
        p = run(["git", "-C", path, "push", "-q", "origin", f"HEAD:refs/heads/{branch}"], retry=True)
        pushed = p.returncode == 0
        if not pushed:
            keep.append(f"push rejected: {p.stderr.strip().splitlines()[-1] if p.stderr.strip() else 'no message'}")
    # With nothing ahead of the default branch there is no work branch to push (or to leave behind).
    body = handoff_body(c, text, branch, sha, pushed, ahead)
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
    # One attempt only: a retry after a dropped connection could post the comment twice.
    p = run(["gh", "issue", "comment", str(n), "--repo", c.repo, "--body-file", f.name])
    os.unlink(f.name)
    if p.returncode != 0:
        keep.append(f"handoff comment failed: {p.stderr.strip()} (check the issue before retrying)")
    why, stop = check_terminals(c, desk, w, desk_terminals(desk["worktree_id"]))
    keep += why
    if not keep and stop:
        # Every agent is done and every shell is the untouched one Orca opened: stop them. The
        # handoff and the work are on GitHub by now, and the desk is scratch space.
        for h in stop:
            r = run(["orca", "terminal", "close", "--terminal", h, "--json"])
            if r.returncode != 0:
                keep.append(f"could not close the terminal {h}: {(r.stderr or r.stdout).strip()[:200]}")
        if not keep:
            read_orca(c)
            w2 = c.rows.get(desk["worktree_id"])
            if w2 and w2.get("liveTerminalCount", 0) > 0:
                keep.append(f"liveTerminalCount is still {w2['liveTerminalCount']} after closing the idle terminals")

    saved = (f"#{n}: " + ("WIP committed, " if committed else "nothing to commit, ")
             + (f"pushed {sha[:7]} to {branch}" if pushed else
                f"nothing ahead of {c.default}, no branch pushed" if not ahead else "not pushed")
             + (", handoff posted" if not any(k.startswith("handoff") for k in keep) else ""))
    if not keep:
        res = run(["orca", "worktree", "rm", "--worktree", f"id:{desk['worktree_id']}", "--delete-branch",
                   "--run-hooks", "--json"])
        if res.returncode != 0:
            keep.append(f"orca worktree rm failed: {(res.stderr or res.stdout).strip()[:300]}")
    if keep:
        desk["last_close"] = {"at": now_iso(), "attempt_at": c.now.isoformat(), "kept": keep, "sha": sha,
                              "pushed": pushed}
        save_state(c, st)
        print(saved)
        print(f"#{n}: kept the worktree {path}:\n" + "\n".join(f"  {k}" for k in keep))
        sys.exit(2)
    desk.update(status="closed", closed_at=now_iso(), sha=sha)
    save_state(c, st)
    print(saved + f"; removed {path}")


# ---------------------------------------------------------------- main


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", help="OWNER/NAME; defaults to the repo of the current directory")
    ap.add_argument("--state-dir")
    ap.add_argument("--now", help=argparse.SUPPRESS)
    ap.add_argument("--has-work", action="store_true")
    sub = ap.add_subparsers(dest="action")
    s = sub.add_parser("plan")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("open")
    s.add_argument("key", help="issue number")
    s = sub.add_parser("close")
    s.add_argument("key", help="issue number")
    s.add_argument("--handoff-file", required=True)
    a = ap.parse_args()
    if not a.has_work and not a.action:
        ap.error("give plan, open, close or --has-work")
    c = context(a)

    if a.has_work:
        read_github(c)
        read_orca(c)
        p = build_plan(c)
        if p["to_open"]:
            print(f"{len(p['to_open'])} desk(s) to open in {c.repo}: " + ", ".join(f"#{x['number']}" for x in p["to_open"]))
        if p["to_close"]:
            print(f"{len(p['to_close'])} desk(s) to close: " + ", ".join(f"#{x['number']}" for x in p["to_close"]))
        if not (p["to_open"] or p["to_close"]):
            print(f"nothing to do in {c.repo}" + (f" ({p['waiting']})" if p["waiting"] and p["later"] else ""))
        sys.exit(0 if p["to_open"] or p["to_close"] else 1)
    if a.action == "plan":
        take_lock(c.folder, "plan")
        read_github(c)
        read_orca(c)
        p = build_plan(c)
        if a.json:
            print(json.dumps(p, ensure_ascii=False, indent=1))
        else:
            print_plan(p)
        return
    {"open": cmd_open, "close": cmd_close}[a.action](c, a)


if __name__ == "__main__":
    main()

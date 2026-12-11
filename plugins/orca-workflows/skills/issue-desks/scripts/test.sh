#!/bin/sh
# Tests for desks.py against a fake `gh` and a fake `orca`, with real git repos in a temp folder.
# Run: sh test.sh. No network: "origin" is a bare repo on disk.
#
# The fake gh answers the GraphQL query from $FAKE/gh.json plus the branches in origin.git, and
# logs every `gh issue comment` to $FAKE/comments.log. The fake orca keeps its worktrees and
# references in $FAKE/orca.json, creates worktrees with `git worktree add`, and logs every
# create, reference add, terminal close and rm to $FAKE/orca.log.
set -u
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/state" "$tmp/wt"

cat > "$tmp/bin/gh" <<'PY'
#!/usr/bin/env python3
import json, os, subprocess, sys
a = sys.argv[1:]
d = os.environ["FAKE"]
data = json.load(open(os.path.join(d, "gh.json")))
def var(name):
    for i, x in enumerate(a):
        if x in ("-f", "-F") and a[i + 1].startswith(name + "="):
            return a[i + 1].split("=", 1)[1]
    return None
if a[:2] == ["repo", "view"]:
    print("o/r")
elif a[:2] == ["api", "graphql"]:
    out = subprocess.run(["git", "-C", os.path.join(d, "origin.git"), "for-each-ref", "refs/heads",
                          "--format=%(refname:short) %(objectname) %(authorname)"],
                         capture_output=True, text=True).stdout.split("\n")
    refs = []
    for line in filter(None, out):
        name, oid, author = line.split(" ", 2)
        if "issue-" in name:
            refs.append({"name": name, "target": {"oid": oid, "author": {"name": author, "user": {"login": author}}}})
    issues = [i for i in data["issues"] if var("label") in i.get("labels", [var("label")])]
    for i in issues:
        i.setdefault("title", f"Issue {i['number']}")
        i.setdefault("url", f"https://github.com/o/r/issues/{i['number']}")
        i.setdefault("body", f"Body of {i['number']}")
        i["assignees"] = {"nodes": [{"login": x} for x in i.get("assign", [])]}
        cs = i.get("comm", [])
        i["comments"] = {"totalCount": len(cs), "nodes": [{"author": {"login": c[0]}, "body": c[1],
                         "createdAt": f"2026-12-0{k + 1}T00:00:00Z", "url": "u"} for k, c in enumerate(cs)]}
    res = {"rateLimit": {"remaining": data.get("remaining", 5000), "resetAt": "2026-12-10T12:00:00Z"},
           "viewer": {"login": data["login"]},
           "repository": {"url": "https://github.com/o/r", "defaultBranchRef": {"name": "main"},
                          "issues": {"nodes": issues}, "refs": {"nodes": refs}}}
    if var("withAfter") == "true":
        q = var("after")
        res["after"] = {"issueCount": sum(1 for t in data.get("titles", []) if f'"{t}"' in q)}
    print(json.dumps({"data": res}))
elif a[:2] == ["issue", "comment"]:
    if os.path.exists(os.path.join(d, "fail-comment")):
        sys.exit("boom")
    body = open(a[a.index("--body-file") + 1]).read()
    with open(os.path.join(d, "comments.log"), "a") as f:
        f.write(f"=== #{a[2]} {' '.join(a[3:5])}\n{body}\n")
else:
    sys.exit("fake gh: unexpected " + " ".join(a))
PY

cat > "$tmp/bin/orca" <<'PY'
#!/usr/bin/env python3
import json, os, subprocess, sys, time
a = sys.argv[1:]
d = os.environ["FAKE"]
path = os.path.join(d, "orca.json")
st = json.load(open(path))
def opt(name):
    return a[a.index(name) + 1] if name in a else None
def log(line):
    with open(os.path.join(d, "orca.log"), "a") as f:
        f.write(line + "\n")
def ok(result):
    print(json.dumps({"ok": True, "result": result}))
for w in st["worktrees"]:
    if "terminals" in w:
        w["liveTerminalCount"] = len(w["terminals"])
if a[:2] == ["worktree", "ps"]:
    ok({"worktrees": st["worktrees"], "truncated": False})
elif a[:2] == ["terminal", "list"]:
    sel = opt("--worktree")
    ok({"terminals": [dict(t, worktreeId=w["worktreeId"]) for w in st["worktrees"] if "id:" + w["worktreeId"] == sel
                      for t in w.get("terminals", [])], "truncated": False})
elif a[:2] == ["reference", "find"]:
    ok({"kind": "reference_matches", "matches": st["refs"].get(a[2], []), "truncated": False})
elif a[:2] == ["reference", "add"]:
    log("reference add " + " ".join(a[2:]))
    if os.path.exists(os.path.join(d, "fail-reference")):
        sys.exit("reference add: boom")
    sel = opt("--worktree")
    st["refs"].setdefault(a[2], []).append({"workspace": {"id": sel[3:], "name": sel}, "agents": []})
    json.dump(st, open(path, "w"))
    ok({"added": [a[2]]})
elif a[:2] == ["worktree", "create"]:
    log("create " + " ".join(a[2:]))
    primary = [w for w in st["worktrees"] if w["isMainWorktree"]][0]["path"]
    wt = os.path.join(d, "wt", opt("--name"))
    p = subprocess.run(["git", "-C", primary, "worktree", "add", "-q", "-b", opt("--branch"), wt,
                        opt("--base-branch")], capture_output=True, text=True)
    if p.returncode:
        sys.exit(p.stderr)
    wid = "R1::" + wt
    st["worktrees"].append({"worktreeId": wid, "repoId": "R1", "repo": "r", "path": wt, "isMainWorktree": False,
                            "branch": "refs/heads/" + opt("--branch"), "displayName": opt("--name"),
                            "linkedIssue": {"number": int(opt("--issue"))}, "isArchived": False,
                            "liveTerminalCount": 0, "unverifiableTerminalCount": 0, "agents": [],
                            # Like Orca, a new worktree gets a plain shell that has drawn its prompt.
                            "terminals": [{"handle": "term_sh_" + opt("--name"), "title": "..sk-" + opt("--issue"),
                                           "agentIdentity": None, "lastOutputAt": int(time.time() * 1000),
                                           "preview": "~/wt %"}]})
    json.dump(st, open(path, "w"))
    ok({"worktree": {"id": wid, "path": wt}})
elif a[:2] == ["terminal", "close"]:
    log("terminal close " + " ".join(a[2:]))
    h = opt("--terminal")
    for w in st["worktrees"]:
        w["agents"] = [ag for ag in w["agents"] if ag.get("address") != h]
        w["terminals"] = [t for t in w.get("terminals", []) if t["handle"] != h]
    json.dump(st, open(path, "w"))
    ok({"closed": h})
elif a[:2] == ["worktree", "rm"]:
    log("rm " + " ".join(a[2:]))
    sel = opt("--worktree")
    gone = [w for w in st["worktrees"] if "id:" + w["worktreeId"] == sel]
    primary = [w for w in st["worktrees"] if w["isMainWorktree"]][0]["path"]
    for w in gone:
        # What Orca does underneath; the branch stays, as Orca keeps a branch it can't prove merged.
        subprocess.run(["git", "-C", primary, "worktree", "remove", "--force", w["path"]], capture_output=True)
    st["worktrees"] = [w for w in st["worktrees"] if w not in gone]
    for url in st["refs"]:
        st["refs"][url] = [m for m in st["refs"][url] if "id:" + m["workspace"]["id"] != sel]
    json.dump(st, open(path, "w"))
    ok({"removed": True})
else:
    sys.exit("fake orca: unexpected " + " ".join(a))
PY
chmod +x "$tmp/bin/gh" "$tmp/bin/orca"
export FAKE="$tmp" ISSUE_DESKS_STATE="$tmp/state" PATH="$tmp/bin:$PATH" ISSUE_DESKS_LOCK_WAIT=1
export GIT_AUTHOR_NAME=me GIT_AUTHOR_EMAIL=me@x GIT_COMMITTER_NAME=me GIT_COMMITTER_EMAIL=me@x

# Repos: origin (bare), the primary checkout, and bob's clone.
git init -q --bare -b main "$tmp/origin.git"
git clone -q "$tmp/origin.git" "$tmp/primary" 2>/dev/null
P="$tmp/primary"
mkdir -p "$P/.orca"
cat > "$P/.orca/issue-desks.json" <<'JSON'
{"label": "triage", "open": "10:40", "close": "19:00", "timezone": "Asia/Seoul",
 "days": ["mon", "tue", "wed", "thu", "fri"], "open_after": {"issue_title": "Daily triage {date}"},
 "language": "ko", "agent": "claude"}
JSON
echo hi > "$P/README"
git -C "$P" add -A && git -C "$P" commit -q -m init && git -C "$P" push -q origin main 2>/dev/null
# Issue 2 has a work branch: my commit, then bob's on top.
git -C "$P" switch -q -c me/issue-2
echo mine > "$P/two" && git -C "$P" add two && git -C "$P" commit -q -m "two: mine"
git -C "$P" push -q origin me/issue-2 2>/dev/null
git -C "$P" switch -q main && git -C "$P" branch -q -D me/issue-2
git clone -q "$tmp/origin.git" "$tmp/bob" 2>/dev/null
bobgit() { GIT_AUTHOR_NAME=bob GIT_COMMITTER_NAME=bob git -C "$tmp/bob" "$@"; }
bobgit switch -q me/issue-2 && echo bob > "$tmp/bob/two-bob" && bobgit add two-bob \
  && bobgit commit -q -m "two: bob" && bobgit push -q origin me/issue-2 2>/dev/null
# Issue 7: a local branch with a commit that is on no remote.
git -C "$P" switch -q -c me/issue-7 && echo x > "$P/seven" && git -C "$P" add seven \
  && git -C "$P" commit -q -m local7 && git -C "$P" switch -q main

cat > "$tmp/gh.json" <<'JSON'
{"login": "me", "remaining": 5000, "titles": [],
 "issues": [
  {"number": 1, "assign": ["me"], "body": "Fix the thing", "comm": [["bob", "first look"]]},
  {"number": 2, "assign": ["me"], "comm": [["me", "old note"], ["me", "issue-desks handoff 2026-12-09 · me\n\ndid A"],
                                         ["bob", "after handoff"]]},
  {"number": 3, "assign": ["bob"]},
  {"number": 4, "assign": []},
  {"number": 5, "assign": ["me"]},
  {"number": 6, "assign": ["me"]},
  {"number": 7, "assign": ["me"]},
  {"number": 8, "assign": ["me"]},
  {"number": 9, "assign": ["me"], "labels": ["other"]}
 ]}
JSON
python3 - "$tmp" <<'PY'
import json, sys
t = sys.argv[1]
row = lambda wid, path, main, **kw: {"worktreeId": wid, "repoId": kw.pop("repo_id", "R1"), "repo": "r", "path": path,
    "isMainWorktree": main, "branch": "refs/heads/main", "displayName": kw.pop("name", "r"), "linkedIssue": None,
    "isArchived": False, "liveTerminalCount": 0, "unverifiableTerminalCount": 0, "agents": [], **kw}
st = {"worktrees": [row("R1::" + t + "/primary", t + "/primary", True),
                    row("R1::/wt/my-worker", "/wt/my-worker", False, name="my-worker", linkedIssue={"number": 6}),
                    row("R2::/elsewhere/x", "/elsewhere/x", True, repo_id="R2")],
      "refs": {"https://github.com/o/r/issues/5": [{"workspace": {"id": "R9::/wt/autopilot-5", "name": "autopilot-5"},
                                                    "agents": []}]}}
json.dump(st, open(t + "/orca.json", "w"))
PY
# orca_row NAME KEY JSON-VALUE : set a field on the fake worktree whose displayName is NAME.
orca_row() {
  python3 - "$tmp/orca.json" "$1" "$2" "$3" <<'PY'
import json, sys
p, name, k, v = sys.argv[1:]
st = json.load(open(p))
for w in st["worktrees"]:
    if w["displayName"] == name:
        w[k] = json.loads(v)
st["worktrees"] = [w for w in st["worktrees"] if w.get("gone") is not True]
json.dump(st, open(p, "w"))
PY
}
gh_set() {
  python3 - "$tmp/gh.json" "$1" "$2" <<'PY'
import json, sys
p, k, v = sys.argv[1:]
d = json.load(open(p)); d[k] = json.loads(v); json.dump(d, open(p, "w"))
PY
}

BEFORE=2026-12-10T09:00:00+09:00 DAY=2026-12-10T11:00:00+09:00 EVENING=2026-12-10T19:30:00+09:00
SAT=2026-12-12T11:00:00+09:00 NEXTDAY=2026-12-11T11:00:00+09:00
D() { (cd "$P" && python3 "$here/desks.py" --repo o/r "$@"); }
pass=0 fail=0
ok() { pass=$((pass + 1)); }
no() { fail=$((fail + 1)); echo "FAIL: $1"; }
has() { case "$2" in *"$3"*) ok ;; *) no "$1: expected '$3' in: $2" ;; esac; }
hasnt() { case "$2" in *"$3"*) no "$1: did not expect '$3' in: $2" ;; *) ok ;; esac; }
code() { if [ "$2" = "$3" ]; then ok; else no "$1: exit $2, expected $3"; fi; }
jq_() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

# --- never: static checks on the script itself
hasnt "no force push" "$(grep -n -e '--force' -e 'push -f' "$here/desks.py")" "push"
hasnt "no git worktree remove" "$(grep -n 'worktree", "remove\|worktree remove' "$here/desks.py")" "remove"
hasnt "no rm -rf" "$(grep -n 'rmtree\|rm -rf' "$here/desks.py")" "r"
hasnt "no --no-verify: commits go through the repo's hooks" "$(grep -n 'no-verify' "$here/desks.py")" "verify"

# --- timing and open_after
out=$(ISSUE_DESKS_NOW=$BEFORE D --has-work); code "has-work before the open time" $? 1
out=$(ISSUE_DESKS_NOW=$DAY D --has-work); code "has-work with open_after unmet" $? 1
has "open_after reported" "$out" "Daily triage 2026-12-10"
gh_set titles '["Daily triage 2026-12-10"]'
out=$(ISSUE_DESKS_NOW=$DAY D --has-work); code "has-work in the open window" $? 0
has "has-work names desks" "$out" "#1, #2, #8"
out=$(ISSUE_DESKS_NOW=$SAT D --has-work); code "has-work on a day off" $? 1

# --- plan: every conflict row
out=$(ISSUE_DESKS_NOW=$DAY D plan)
has "plan text: open list" "$out" "## open (3)"
plan=$(ISSUE_DESKS_NOW=$DAY D plan --json)
has "to_open" "$(echo "$plan" | jq_ '[o["number"] for o in d["to_open"]]')" "[1, 2, 8]"
c() { echo "$plan" | jq_ "[(x['kind'], x.get('worktree') or x.get('branch') or x.get('detail')) for x in d['conflicts'] if x['issue'] == $1]"; }
has "row: another person took the issue" "$(c 3)" "not-mine"; has "names the assignee" "$(c 3)" "bob"
has "row: unassigned is not opened" "$(c 4)" "unassigned"
has "row: another flow holds the key (reference)" "$(c 5)" "('held-elsewhere', 'autopilot-5')"
has "row: a worktree not made by issue-desks (linked issue)" "$(c 6)" "('held-elsewhere', 'my-worker')"
has "local branch with unpushed commits" "$(c 7)" "('local-branch-ahead', 'me/issue-7')"
has "row: another person pushed to my branch" "$(c 2)" "('others-pushed', 'me/issue-2')"
hasnt "a label filter drops #9" "$plan" '"issue": 9'
has "has the budget" "$plan" '"budget": 5000'

# --- open refuses conflicts and cross-repo keys
out=$(ISSUE_DESKS_NOW=$DAY D open 5 2>&1); code "open refuses a held key" $? 1; has "says who holds it" "$out" "autopilot-5"
out=$(ISSUE_DESKS_NOW=$DAY D open 6 2>&1); code "open refuses a key held by my-worker" $? 1
out=$(ISSUE_DESKS_NOW=$DAY D open 3 2>&1); code "open refuses an issue not mine" $? 1; has "not mine msg" "$out" "bob"
out=$(ISSUE_DESKS_NOW=$DAY D open 7 2>&1); code "open refuses an unpushed local branch" $? 1
out=$(ISSUE_DESKS_NOW=$DAY D open 9 2>&1); code "open refuses an issue without the label" $? 1
out=$(ISSUE_DESKS_NOW=$DAY D open other/x#3 2>&1); code "cross-repo open" $? 1; has "cross-repo not yet" "$out" "not yet"
[ -e "$tmp/orca.log" ] && no "a refused open created a worktree" || ok

# --- rate limit
gh_set remaining 50
out=$(ISSUE_DESKS_NOW=$DAY D --has-work); code "has-work with a low budget" $? 1; has "low budget msg" "$out" "budget"
has "row: API budget low" "$(ISSUE_DESKS_NOW=$DAY D plan)" "rate-limit"
out=$(ISSUE_DESKS_NOW=$DAY D open 1 2>&1); code "open refuses on a low budget" $? 1
gh_set remaining 5000

# --- lock
mkdir -p "$tmp/state/o__r"
echo "{\"pid\": $$, \"host\": \"$(hostname)\", \"cmd\": \"close 9\", \"at\": \"x\"}" > "$tmp/state/o__r/lock"
out=$(ISSUE_DESKS_NOW=$DAY D plan 2>&1); code "row: a busy lock stops the run" $? 1
has "says who holds the lock" "$out" "pid $$"; has "and what it runs" "$out" "close 9"
echo '{"pid": 999999, "host": "'"$(hostname)"'", "cmd": "plan", "at": "x"}' > "$tmp/state/o__r/lock"
out=$(ISSUE_DESKS_NOW=$DAY D plan 2>&1); code "a stale lock is taken over" $? 0
[ -e "$tmp/state/o__r/lock" ] && no "lock left behind" || ok

# --- open
out=$(ISSUE_DESKS_NOW=$DAY D open 1); code "open 1" $? 0
log=$(cat "$tmp/orca.log")
has "create name" "$log" "--name desk-r-1"; has "create issue" "$log" "--issue 1"
has "create parent is the primary" "$log" "--parent-worktree id:R1::$P"
has "create base is the default branch" "$log" "--base-branch origin/main"
has "create branch" "$log" "--branch me/issue-1"
has "brief body" "$out" "Fix the thing"; has "brief comment" "$out" "first look"
has "state made_by" "$(cat "$tmp/state/o__r/desks.json")" '"made_by": "issue-desks"'
has "reference add after create" "$(grep '^reference add' "$tmp/orca.log")" \
  "reference add https://github.com/o/r/issues/1 --worktree id:R1::$tmp/wt/desk-r-1"
has "reference find now finds the desk" "$(orca reference find https://github.com/o/r/issues/1 --json)" "R1::$tmp/wt/desk-r-1"
hasnt "the desk's own reference is not a holder" "$(ISSUE_DESKS_NOW=$DAY D plan --json)" "held-elsewhere\", \"issue\": 1"
out=$(ISSUE_DESKS_NOW=$DAY D open 1 2>&1); code "open twice refuses" $? 1; has "already open" "$out" "already"

out=$(ISSUE_DESKS_NOW=$DAY D open 2); code "open 2 from the remote branch" $? 0
has "row: morning starts from the remote head" "$(grep '^create' "$tmp/orca.log" | tail -1)" "--base-branch origin/me/issue-2"
has "row: comments since my last handoff" "$out" "after handoff"; has "last handoff" "$out" "did A"
hasnt "no comments before the handoff" "$out" "old note"
has "brief commits ahead" "$out" "two: bob"; has "brief commits ahead (mine)" "$out" "two: mine"
has "brief warns about others" "$out" "bob"
touch "$tmp/fail-reference"
out=$(ISSUE_DESKS_NOW=$DAY D open 8 2>&1); code "open 8 keeps the desk when reference add fails" $? 0
rm "$tmp/fail-reference"
has "reference failure reported" "$out" "orca reference add failed"
has "brief still printed" "$out" "Desk for #8"
has "desk 8 recorded despite it" "$(cat "$tmp/state/o__r/desks.json")" '"path": "'"$tmp"'/wt/desk-r-8"'
[ -d "$tmp/wt/desk-r-8" ] && ok || no "desk 8 worktree missing"
out=$(ISSUE_DESKS_NOW=$DAY D --has-work); code "has-work after opening everything" $? 1

# --- close
W1="$tmp/wt/desk-r-1"
echo "work" > "$W1/fix.txt"; echo lock > "$W1/pnpm-lock.yaml"; mkdir -p "$W1/sub" && echo l > "$W1/sub/pnpm-lock.yaml"
printf 'Done: fixed\nLeft: tests\n' > "$tmp/h1.md"
out=$(ISSUE_DESKS_NOW=$EVENING D --has-work); code "has-work at closing time" $? 0
out=$(ISSUE_DESKS_NOW=$EVENING D close 1 --handoff-file "$tmp/h1.md"); code "close 1 with the shell Orca opened untouched" $? 0
has "the untouched shell is closed" "$(cat "$tmp/orca.log")" "terminal close --terminal term_sh_desk-r-1"
has "WIP pushed" "$(git -C "$tmp/origin.git" ls-tree -r --name-only me/issue-1)" "fix.txt"
hasnt "pnpm-lock not committed" "$(git -C "$tmp/origin.git" ls-tree -r --name-only me/issue-1)" "pnpm-lock"
has "handoff header" "$(cat "$tmp/comments.log")" "issue-desks handoff 2026-12-10 · me"
has "handoff body" "$(cat "$tmp/comments.log")" "Done: fixed"
has "handoff branch line" "$(cat "$tmp/comments.log")" "me/issue-1"
has "rm flags" "$(tail -1 "$tmp/orca.log")" "rm --worktree id:R1::$W1 --delete-branch --run-hooks"
has "state closed" "$(cat "$tmp/state/o__r/desks.json")" '"status": "closed"'

# row: another person pushed to my WIP branch during the day: push rejected, desk kept, no force.
bobgit pull -q 2>/dev/null; echo more > "$tmp/bob/b2" && bobgit add b2 && bobgit commit -q -m "bob again" \
  && bobgit push -q origin me/issue-2 2>/dev/null
bob_head=$(git -C "$tmp/origin.git" rev-parse me/issue-2)
echo mine2 > "$tmp/wt/desk-r-2/m2"
n_before=$(grep -c '^=== ' "$tmp/comments.log")
out=$(ISSUE_DESKS_NOW=$EVENING D close 2 --handoff-file "$tmp/h1.md" 2>&1); code "close 2 keeps the desk" $? 2
has "push rejected reported" "$out" "push rejected"
[ "$(git -C "$tmp/origin.git" rev-parse me/issue-2)" = "$bob_head" ] && ok || no "remote branch was overwritten"
[ "$(grep -c '^=== ' "$tmp/comments.log")" = $((n_before + 1)) ] && ok || no "handoff not posted when the push failed"
hasnt "no rm for a kept desk" "$(grep '^rm' "$tmp/orca.log")" "desk-r-2"
has "the WIP commit was made" "$(git -C "$tmp/wt/desk-r-2" log -1 --format=%s)" "WIP"
# A kept desk is tried once per evening: a later run that evening does not post another handoff.
closing=$(ISSUE_DESKS_NOW=$EVENING D plan --json | jq_ '[x["number"] for x in d["to_close"]]')
hasnt "a kept desk is not due again the same evening" "$closing" "2"; has "others still due" "$closing" "8"
# Next morning a kept desk is simply still open: it is not closed, and not opened again.
next=$(ISSUE_DESKS_NOW=$NEXTDAY D plan --json)
hasnt "kept desk not closed in the morning" "$(echo "$next" | jq_ '[x["number"] for x in d["to_close"]]')" "2"
has "kept desk listed as open" "$(echo "$next" | jq_ '[x["number"] for x in d["open"]]')" "2"
hasnt "kept desk not reopened" "$(echo "$next" | jq_ '[x["number"] for x in d["to_open"]]')" "2"

# row: the user is still working at closing time. The shell Orca opened with the desk has output
# since the desk opened (someone typed in it), so it is in use.
has "open recorded the shell Orca opened" "$(cat "$tmp/state/o__r/desks.json")" "term_sh_desk-r-8"
later=$(( $(date +%s) * 1000 + 3600000 ))
SH8='{"handle": "term_sh_desk-r-8", "title": "vim", "agentIdentity": null, "lastOutputAt": '$later'}'
IDLE8='{"handle": "term_sh_desk-r-8", "title": "..sk-8", "agentIdentity": null, "lastOutputAt": 0}'
AG8='{"handle": "term_8", "title": "claude", "agentIdentity": "claude", "lastOutputAt": '$later'}'
orca_row desk-r-8 terminals "[$SH8]"
echo w8 > "$tmp/wt/desk-r-8/w8"
out=$(ISSUE_DESKS_NOW=$EVENING D close 8 --handoff-file "$tmp/h1.md" 2>&1); code "a used shell keeps the desk" $? 2
has "names the terminal" "$out" "term_sh_desk-r-8"; has "says why" "$out" "output since the desk opened"
has "saved anyway" "$(git -C "$tmp/origin.git" ls-tree -r --name-only me/issue-8)" "w8"
# A shell someone opened later counts as in use, however quiet.
orca_row desk-r-8 terminals '[{"handle": "term_mine", "title": "zsh", "agentIdentity": null, "lastOutputAt": 0}]'
out=$(ISSUE_DESKS_NOW=$EVENING D close 8 --handoff-file "$tmp/h1.md" 2>&1); code "a shell opened later keeps the desk" $? 2
has "names it" "$out" "term_mine"; has "says it was not opened with the desk" "$out" "not opened with the desk"
orca_row desk-r-8 terminals "[$IDLE8]"
orca_row desk-r-8 agents '[{"agentType": "claude", "state": "working"}]'
out=$(ISSUE_DESKS_NOW=$EVENING D close 8 --handoff-file "$tmp/h1.md" 2>&1); code "busy agent keeps the desk" $? 2
has "names the agent" "$out" "working"
# The desk's own agent is done, but the shell is in use: the user is still in there.
orca_row desk-r-8 agents '[{"agentType": "claude", "state": "done", "hasLivePty": true, "address": "term_8"}]'
orca_row desk-r-8 terminals "[$AG8, $SH8]"
out=$(ISSUE_DESKS_NOW=$EVENING D close 8 --handoff-file "$tmp/h1.md" 2>&1); code "a used shell keeps a desk whose agent is done" $? 2
has "names the used shell" "$out" "term_sh_desk-r-8"
hasnt "the done agent is left alone then" "$(cat "$tmp/orca.log")" "terminal close --terminal term_8"
hasnt "and so is the shell" "$(cat "$tmp/orca.log")" "terminal close --terminal term_sh_desk-r-8"
orca_row desk-r-8 terminals "[$AG8, $IDLE8]"
# Never push to a branch that is not <login>/issue-<n>.
python3 - "$tmp/state/o__r/desks.json" <<'PY'
import json, sys
p = sys.argv[1]; s = json.load(open(p)); s["desks"]["8"]["branch"] = "main"; json.dump(s, open(p, "w"))
PY
main_before=$(git -C "$tmp/origin.git" rev-parse main)
out=$(ISSUE_DESKS_NOW=$EVENING D close 8 --handoff-file "$tmp/h1.md" 2>&1); code "refuses a foreign branch" $? 1
has "branch refusal" "$out" "main"
[ "$(git -C "$tmp/origin.git" rev-parse main)" = "$main_before" ] && ok || no "pushed to main"
python3 - "$tmp/state/o__r/desks.json" <<'PY'
import json, sys
p = sys.argv[1]; s = json.load(open(p)); s["desks"]["8"]["branch"] = "me/issue-8"; json.dump(s, open(p, "w"))
PY
out=$(ISSUE_DESKS_NOW=$EVENING D close 8 --handoff-file "$tmp/h1.md"); code "close 8 once checks pass" $? 0
has "the done agent's terminal is closed first" "$(cat "$tmp/orca.log")" "terminal close --terminal term_8"
has "and the untouched shell" "$(cat "$tmp/orca.log")" "terminal close --terminal term_sh_desk-r-8"
has "then the desk is removed" "$(tail -1 "$tmp/orca.log")" "rm --worktree id:R1::$tmp/wt/desk-r-8"

# row: a desk not made by issue-desks is never closed.
out=$(ISSUE_DESKS_NOW=$EVENING D close 6 --handoff-file "$tmp/h1.md" 2>&1); code "close refuses an unrecorded desk" $? 1
has "not recorded msg" "$out" "not made by issue-desks"
hasnt "no rm of my-worker" "$(cat "$tmp/orca.log")" "my-worker"

# row: R3 removed the desk after a merge.
orca_row desk-r-2 gone true
has "plan lists it" "$(ISSUE_DESKS_NOW=$EVENING D plan)" "closed-by-merge"
n_before=$(grep -c '^=== ' "$tmp/comments.log")
out=$(ISSUE_DESKS_NOW=$EVENING D close 2 --handoff-file "$tmp/h1.md"); code "closed by merge is not an error" $? 0
has "closed by merge msg" "$out" "closed by merge"
has "state merged" "$(cat "$tmp/state/o__r/desks.json")" '"status": "closed-by-merge"'
[ "$(grep -c '^=== ' "$tmp/comments.log")" = "$n_before" ] && ok || no "posted a handoff for a merged desk"
out=$(ISSUE_DESKS_NOW=$EVENING D --has-work); code "has-work after closing everything" $? 1

# A failed handoff comment keeps the desk.
ISSUE_DESKS_NOW=$DAY D open 1 >/dev/null; code "reopen 1 from its branch" $? 0
has "reopen base" "$(grep '^create' "$tmp/orca.log" | tail -1)" "--base-branch origin/me/issue-1"
touch "$tmp/fail-comment"
out=$(ISSUE_DESKS_NOW=$EVENING D close 1 --handoff-file "$tmp/h1.md" 2>&1); code "failed comment keeps the desk" $? 2
has "comment failure named" "$out" "handoff comment"
rm "$tmp/fail-comment"

# A commit hook that rejects the WIP commit: nothing pushed, no handoff, desk kept, hook output shown.
printf '#!/bin/sh\necho "world-guard: blocked this commit" >&2\nexit 1\n' > "$P/.git/hooks/pre-commit"
chmod +x "$P/.git/hooks/pre-commit"
echo hooked > "$tmp/wt/desk-r-1/hooked.txt"
head_before=$(git -C "$tmp/origin.git" rev-parse me/issue-1)
n_before=$(grep -c '^=== ' "$tmp/comments.log")
rm_before=$(grep -c '^rm' "$tmp/orca.log")
out=$(ISSUE_DESKS_NOW=$EVENING D close 1 --handoff-file "$tmp/h1.md" 2>&1); code "a rejecting hook keeps the desk" $? 2
has "hook output reported" "$out" "world-guard: blocked this commit"
has "names the failed check" "$out" "WIP commit rejected"
[ "$(grep -c '^=== ' "$tmp/comments.log")" = "$n_before" ] && ok || no "posted a handoff although the work was not saved"
[ "$(grep -c '^rm' "$tmp/orca.log")" = "$rm_before" ] && ok || no "removed a desk whose work was not saved"
[ "$(git -C "$tmp/origin.git" rev-parse me/issue-1)" = "$head_before" ] && ok || no "pushed although the commit failed"
has "work still uncommitted" "$(git -C "$tmp/wt/desk-r-1" status --porcelain)" "hooked.txt"
has "state still open" "$(cat "$tmp/state/o__r/desks.json")" '"status": "open"'
rm "$P/.git/hooks/pre-commit"

# A desk with no commits and no changes: no work branch is pushed, and the handoff says so.
python3 - "$tmp/gh.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); d["issues"].append({"number": 10, "assign": ["me"]}); json.dump(d, open(p, "w"))
PY
ISSUE_DESKS_NOW=$DAY D open 10 >/dev/null; code "open 10" $? 0
n_before=$(grep -c '^=== ' "$tmp/comments.log")
out=$(ISSUE_DESKS_NOW=$EVENING D close 10 --handoff-file "$tmp/h1.md"); code "close 10 with nothing ahead of main" $? 0
git -C "$tmp/origin.git" rev-parse -q --verify refs/heads/me/issue-10 >/dev/null && no "pushed a branch with nothing ahead of main" || ok
has "says nothing was pushed" "$out" "nothing ahead of main"
[ "$(grep -c '^=== ' "$tmp/comments.log")" = $((n_before + 1)) ] && ok || no "no handoff for an empty desk"
has "handoff says there is no branch" "$(tail -5 "$tmp/comments.log")" "Branch: none"
has "empty desk removed" "$(tail -1 "$tmp/orca.log")" "rm --worktree id:R1::$tmp/wt/desk-r-10"

# Cross-repo config.
cp "$P/.orca/issue-desks.json" "$tmp/cfg.bak"
python3 - "$P/.orca/issue-desks.json" <<'PY'
import json, sys
p = sys.argv[1]; c = json.load(open(p)); c["repos"] = ["o/other"]; json.dump(c, open(p, "w"))
PY
out=$(ISSUE_DESKS_NOW=$DAY D plan 2>&1); code "cross-repo config" $? 1; has "cross-repo config msg" "$out" "not yet"
cp "$tmp/cfg.bak" "$P/.orca/issue-desks.json"

echo "$pass passed, $fail failed"
[ "$fail" = 0 ]

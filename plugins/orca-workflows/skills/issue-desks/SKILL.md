---
name: issue-desks
description: >-
  Give each GitHub issue assigned to you its own Orca worktree for the day (a desk), and carry the work over to
  the next day through GitHub. Every morning an Orca automation opens one desk per issue, with an agent that
  reads the issue, its comments and the work branch, sums up where things stand and waits for you. Every evening
  another one gets a handoff from that agent, commits and pushes the work in progress, posts the handoff on the
  issue and removes the worktree. Conflicts with other people, machines and flows are reported, never overwritten.
  Opening a PR stays with you. Use when the user says "issue-desks", "/issue-desks", "이슈마다 워크트리 열어줘",
  "아침에 이슈 데스크 열어", "저녁에 데스크 닫아", "핸드오프 남기고 정리해", "desk 열어줘", "set up desks for my
  issues", "open my issue desks", or "close the desks". Requires Orca (https://github.com/stablyai/orca) with its
  `orca` CLI and the GitHub CLI `gh`.
---

# issue-desks

A desk is an Orca worktree for one issue for one day. GitHub holds everything that lasts: the issue, its
comments and the branch `<login>/issue-<n>`. The worktree is scratch space, removed every evening and made again
the next morning from that branch and the last handoff comment.

`desks.py` does everything that needs no judgement: what to open and close, the conflict checks, creating and
removing worktrees, the WIP commit, the push and the handoff comment. Your part is the agent in each desk, the
handoff text, and telling the user what happened.

Run it only from the repo's primary worktree (`isMainWorktree: true` in `orca worktree ps --json`). That session
coordinates; it creates and removes the desks. If `orca status --json` fails, stop and tell the user that Orca is
required.

```bash
S="${CLAUDE_PLUGIN_ROOT:-<this skill's folder>}/skills/issue-desks/scripts"   # Codex: path to this skill
DESKS="python3 $S/desks.py --repo OWNER/NAME"
```

`DESIGN.md` next to this file explains why each rule exists. Read it when something here doesn't cover a case.

## 1. Set it up (once per repo)

### Settle the config with the user

Ask for each value, then write `.orca/issue-desks.json` at the repo root:

```json
{"label": "triage", "open": "10:40", "close": "19:00", "timezone": "Asia/Seoul",
 "days": ["mon", "tue", "wed", "thu", "fri"],
 "open_after": {"issue_title": "Daily triage {date}"},
 "language": "ko", "agent": "claude"}
```

- `label`: desks are opened for open issues with this label that are **assigned to the `gh` user**. Issues with
  the label that are unassigned or assigned to someone else are reported, not opened. Assigning is how the user
  claims an issue, so tell them.
- `open` and `close` (`HH:MM`), `timezone` (IANA) and `days`: the working day.
- `open_after` (optional): desks wait until an issue with this title exists, for when another automation files
  the day's issues. `{date}` is today, `YYYY-MM-DD`, in that time zone.
- `language`: the language of the handoff comments and of the desk agent's summary.
- `agent`: the agent to start in each desk. `orca agent installed --json` lists the ids; `default: true` is the
  user's default.

The config holds decisions only: no absolute paths, worktree ids or automation ids. Show it to the user, then
commit it to the default branch with their go-ahead, and pull it into the primary (the script reads it there).
Then check it with:

```bash
$DESKS plan
```

### Create the two automations

Both run in the primary with `--workspace-mode existing`, so a run never leaves a worktree of its own behind.
The precheck runs outside the agent, so give it absolute paths; `${CLAUDE_PLUGIN_ROOT}` isn't set there.

```bash
PRECHECK="cd <abs path of the primary> && python3 <abs path to desks.py> --repo OWNER/NAME --has-work"

orca automations create --name "<repo> issue desks: open" \
  --workspace path:<abs path of the primary> --workspace-mode existing --reuse-session \
  --provider <agent> --trigger "*/20 <open hour>-<close hour - 1> * * <days>" --timezone <IANA tz> \
  --precheck "$PRECHECK" --precheck-timeout 120 \
  --prompt "/orca-workflows:issue-desks morning run" --disabled --json        # Codex: "$issue-desks morning run"

orca automations create --name "<repo> issue desks: close" \
  --workspace path:<abs path of the primary> --workspace-mode existing --reuse-session \
  --provider <agent> --trigger "<close minute> <close hour> * * <days>" --timezone <IANA tz> \
  --precheck "$PRECHECK" --precheck-timeout 120 \
  --prompt "/orca-workflows:issue-desks evening run" --disabled --json        # Codex: "$issue-desks evening run"
```

For 10:40 to 19:00 on weekdays that is `*/20 10-18 * * 1-5` and `0 19 * * 1-5`. The open automation fires every
20 minutes, and its precheck lets a run through only when there is a desk to open: before `open`, before
`open_after` holds, and once every desk is open, it skips. The close automation fires once; a desk kept at
closing time is tried again the next evening, not by a second run that evening.

Flags change between Orca versions: read `orca skills get orca-cli --reference automations` and
`orca automations create --help` first, and follow them where they differ. `orca automations run <id>` skips the
precheck, which is how to test a run by hand. Watch one supervised morning run and one evening run end to end,
then enable both with `orca automations edit <id> --enabled --json`.

## 2. Morning run

1. `$DESKS plan`. Read it before acting: `## open` lists the desks to open, `## close` any desk to record, and
   `## conflicts` everything left as it is.
2. A desk under `## close` marked `gone` was removed by the R3 clean-up after its PR merged. Record it:
   `$DESKS close <n> --handoff-file /dev/null` (no comment is posted for it).
3. For each issue under `## open`:

   ```bash
   mkdir -p "${TMPDIR:-/tmp}/issue-desks"
   B="${TMPDIR:-/tmp}/issue-desks/brief-<n>.md"
   $DESKS open <n> > "$B"
   ```

   Exit 1 means it refused (a conflict found since `plan`, the lock, GitHub); note the reason and go on to the
   next issue. On success the brief's third line names the worktree; a `Warning:` line before the brief means the
   desk is open but other flows' `orca reference find` won't see it, so mention it in the report. Then start the
   desk's agent:

   ```bash
   orca agent launch --agent <config agent> --worktree path:<desk worktree> --prompt "<desk prompt>" --json
   ```

   The desk prompt, filled in:

   > You are the issue-desks desk for issue #<n> of OWNER/NAME, in this worktree on branch `<login>/issue-<n>`.
   > Read <brief path>: the issue, my last handoff, every comment since and the commits on the branch. In
   > <language>, sum up in a few lines what is done, what is left, what is blocked, what changed since the last
   > handoff (comments, commits by others), and what you would do next. Then wait for me; don't change code until
   > I ask. Commit as you go. Never push to any other branch, never force push, never open a PR unless I ask.
   > When you are asked for a handoff, write it to the file the message names.

4. Report in a few lines: desks opened, desks already open (kept from an earlier evening), what waits and why
   (the line `not opening now: ...`), and every conflict with the worktree, branch or issue it names.

## 3. Evening run

1. `$DESKS plan`. Work through `## close`.
2. A desk marked `gone`: `$DESKS close <n> --handoff-file /dev/null`, as in the morning.
3. For every other desk, get a handoff from its agent. Find the agent's handle in the desk's row of
   `orca worktree ps --json` (`agents[].address`, a `term_...` handle), then:

   ```bash
   H="${TMPDIR:-/tmp}/issue-desks/handoff-<n>.md"; rm -f "$H"
   orca orchestration send --to <handle> --delivery queue --subject "issue-desks handoff #<n>" \
     --body "Closing time for this desk. Write a handoff for issue #<n> to $H, in <language>: done, left, blocked, \
   and anything the next person must know first. Plain text, no header line. Write only that file."
   for i in $(seq 60); do [ -s "$H" ] && break; sleep 10; done
   ```

   `--delivery queue` waits behind a turn in progress instead of interrupting it. If the desk has no agent, or the
   file doesn't appear within the 10 minutes, write the handoff yourself from what the desk shows and say so in
   its first line ("Written by the coordinator; the desk's agent did not answer."):
   `git -C <desk> log --format='%h %s' origin/<default branch>..HEAD`, `git -C <desk> status --short`,
   `git -C <desk> diff --stat`, and the agent's `lastAssistantMessage` in the `ps` row.
4. Close it:

   ```bash
   $DESKS close <n> --handoff-file "$H"
   ```

   - Exit 0: saved and removed.
   - Exit 2: the work was saved as far as it could be, but the worktree is kept; the output names each check
     that failed. A rejected push (someone else pushed to the branch), a live terminal that is not an agent's
     that someone used (the user is still there), an agent that is not `done`, a failed handoff comment. When a commit hook rejects
     the WIP commit, nothing is pushed and no handoff is posted; the hook's output is printed. Leave a kept desk
     as it is; the next evening tries again.
   - Exit 1: refused or failed before saving anything (the lock, a desk issue-desks did not make, a branch it
     won't push to). Report the message.

   `close` writes the handoff's first line itself (`issue-desks handoff <date> · <login>`) and adds the branch
   and its last commit, or `Branch: none` when the desk has no commits ahead of the default branch (then nothing
   is pushed). Before removing the worktree it closes the agents' terminals once every agent is `done`, and the
   shell Orca opened with the desk if nobody has typed in it. Any other shell, or that one with output since the
   morning, keeps the desk.
5. Report: desks closed, desks kept and why, desks recorded as closed by merge.

## Running it by hand

The same commands work outside the automations: `$DESKS plan`, `$DESKS open <n>`, and
`$DESKS close <n> --handoff-file <file>`. `open <n>` ignores the time window but not the conflicts. `close <n>`
works at any time on a desk issue-desks recorded. Run `--has-work` to see what a precheck would decide.

## Conflicts

`plan` lists each conflict with the issue and the worktree or branch involved. issue-desks never resolves one by
overwriting; pass them on to the user.

| Kind | What it means | What the user can do |
|---|---|---|
| `not-mine` | the issue is unassigned or assigned to someone else | assign it to themselves, or leave it |
| `held-elsewhere` | another worktree already holds the issue (another flow, or a worktree made by hand) | finish or remove that worktree; issue-desks never touches it |
| `local-branch-ahead` | the primary has a local `<login>/issue-<n>` with commits on no remote | push or delete that branch |
| `others-pushed` | someone else's commit is the head of the work branch (not blocking) | nothing; the desk starts from it |
| `closed-by-merge` | the desk's worktree is gone after a merge (not blocking) | nothing; the next run records it |
| `rate-limit` | the GitHub API budget is low; nothing opens this run | wait for the reset time it names |

## Rules

- Open PRs only when the user asks. issue-desks pushes WIP branches and nothing else.
- Never force push, never push to a branch other than `<login>/issue-<n>`, never close or remove a worktree that
  `desks.py` did not record. Never use `git worktree remove` or `rm -rf` on a worktree; `close` removes desks with
  `orca worktree rm --delete-branch --run-hooks`.
- A run changes neither the config nor the automations. Changes to either go through the user.
- Never skip a commit hook. If a hook rejects the WIP commit, report it; the user decides.

## Where the state lives

`<state>/<OWNER>__<NAME>/desks.json` records each desk issue-desks made (worktree, branch, status, the last
close attempt), next to the `lock` file. `<state>` is `--state-dir`, then `$ISSUE_DESKS_STATE`, then
`~/.local/state/issue-desks`. Deleting `desks.json` makes issue-desks forget its desks: they then count as
`held-elsewhere` and are never closed by it, so remove them by hand first.

## Troubleshooting

- **`the issue-desks lock is busy`**: another plan, open or close is running in this repo (another automation, or
  a run by hand). The message names its pid and command. A holder that died on this machine is taken over
  automatically.
- **`gh ... failed` after three tries**: the script retries timeouts, dropped connections and an IP allow-list
  403. If it still fails, tell the user and stop.
- **`created desk-<repo>-<n>, but cannot find it in orca worktree ps`**: Orca made the worktree, but its answer
  didn't say where. It isn't recorded, so issue-desks won't close it. Find it in `orca worktree ps`, then remove it
  by hand or tell the user.
- **Cross-repo desks** (an issue fixed in another repo) are not implemented yet; `desks.py` stops with "not yet".

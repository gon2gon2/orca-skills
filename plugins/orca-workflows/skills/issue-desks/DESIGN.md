# issue-desks design

Status: `scripts/desks.py` and `SKILL.md` (with the bootstrap) are written, and `desks.py` is tested against
fakes (`scripts/test.sh`). Nothing has run against a real repo yet, and cross-repo desks are not implemented.
Where the script settled or changed something below, "What desks.py does" at the end says so.

## What it is for

A repo collects issues that need fixing (in the first user's case, the ones a daily triage automation files). The
person works on them with an agent, or alone, over several days. issue-desks gives each issue its own Orca
worktree for the day and keeps the work alive between days through GitHub, so a worktree can be thrown away every
evening without losing anything.

- Every morning at a set time it opens one worktree (a desk) per issue that is the user's to work on. It reads
  the issue, its comments and the work branch to see where things stand, and starts an agent that summarises that
  and waits.
- Every evening at a set time it closes each desk. The agent in the desk writes a handoff comment on the issue
  (what was done, what is left, what is blocked), uncommitted work is committed as WIP and pushed to the issue's
  branch, and the worktree is removed.
- The next morning the desk is opened again from that branch and that comment.

GitHub (issue, comments, branch) is the durable record. The worktree is scratch space for one day. Opening a PR
stays with the user: issue-desks only pushes WIP branches.

It differs from issue-autopilot, which has an agent implement one issue alone in one run and end in a PR.
issue-desks is for work that a person steers and that may take more than a day.

## Rules it builds on

orca-setup's rules apply as they are:

- R1: the primary worktree coordinates. Only the session in the primary worktree creates or removes desks. Both
  automations run in the primary with `--workspace-mode existing`, so a run never leaves a worktree of its own
  behind.
- R3: the coordinator removes worktrees whose PR merged. A desk with no merged PR is never removed by R3, and a
  desk whose PR merged during the day may be removed by R3 before the evening close (see below).

## Conflicts

Several things can claim the same issue or branch: other people, issue-desks on another machine, and the user's
own agents in other flows (orchestration workers, issue-autopilot runs, review-queue workers). issue-desks keeps
two kinds of claim and never overwrites anything to resolve a conflict; it stops, leaves things as they are and
reports.

Between people and machines, the only shared state is GitHub, so the claim lives there:

- A desk is opened only for an issue assigned to the `gh` user (`assignee:@me`). Issues with the configured
  label that are unassigned or assigned to someone else are listed in the morning report and not opened.
- Work branches carry the login: `<login>/issue-<n>`. Two people never push to the same branch by naming.

Between agents on one machine, Orca is the ledger. The key of a desk is the issue it serves, `owner/repo#n`.
Before any flow creates a worktree for an issue or PR it asks Orca for a worktree that already holds that key
(`orca reference find`, below), and issue-desks does the same before opening a desk.

| Who | Situation | What issue-desks does |
|---|---|---|
| Another person | took the same issue | opens only issues assigned to me; reports the rest |
| Another person | pushed to my WIP branch | morning: starts from the remote head. Evening: a rejected push keeps the desk and reports it; never force-pushes |
| Another person | commented on the issue | the morning brief includes every comment since my last handoff, whoever wrote it |
| My other flows | an orchestration worker, issue-autopilot run or another worktree already holds the key | does not open a desk; reports which worktree holds it |
| My other flows | a desk exists for the key but was not made by issue-desks | never closes or removes it; only desks recorded in its own state are closed |
| R3 clean-up | the issue's PR merged during the day and R3 removed the desk | the evening close records "closed by merge" and does not treat the missing worktree as an error |
| Other automations in the same primary (triage, review-queue) | fire at the same time | a lock file in the state folder serialises open, close and plan; a run that cannot take the lock within a few minutes exits and reports |
| The automation that files the issues | still running when the morning open fires | `open_after` (optional) names a condition, such as "today's `Daily triage` issue exists"; until it holds, the precheck skips the run and a later run opens the desks |
| The user | still working in a desk at closing time | saves everything (WIP commit, push, handoff comment) and keeps the worktree if a terminal is live; reports it |
| Every flow | GitHub's API limit (5,000 an hour, shared by all agents of the account) | reads issues, comments and branches in one GraphQL query per run; skips and reports when the remaining budget is low |

A conflict a run can't resolve is left as it is and listed in that run's report, with the worktree, branch or
issue involved.

## Across repos

Each repo's primary owns the desks for its own issues. No coordinator spans repos.

An issue in repo A may need changes in repo B (for example a stagify-fleet issue fixed in stagify). One desk may
then hold worktrees in several repos. It is owned by A's primary, and every worktree in it is attached as a child
of A's primary. The branch in B is `<login>/<A>-issue-<n>`. The handoff comment lists every branch of the desk.
If B also runs issue-desks, the key check stops a second desk, because the key is always the issue's, `A#n`.

## Parts

- `scripts/desks.py`, which does everything that needs no judgement:
  - `plan`: which desks to open or close today, and the conflicts found, as text or `--json`.
  - `open <key>`: create the worktree from the remote work branch or the default branch, attach it to the
    primary, record it in the state folder and print the brief for the agent.
  - `close <key>`: WIP commit, push, post the handoff comment given in a file, remove the worktree with
    `orca worktree rm --delete-branch --run-hooks`, update the state. Refuses when a check fails and says which.
  - `--has-work`: exit 0 when a run has something to open or close, for the automation precheck.
- `SKILL.md`: how the agent runs each step. The brief format for the morning agent, how to ask a live agent in a
  desk for its handoff in the evening (falling back to a summary from the diff and commits), and how to report
  conflicts.
- Repo config `.orca/issue-desks.json`, committed, holding only decisions people make: the label, open and close
  times with time zone and days, `open_after`, the language of comments, the agent to start. No absolute
  paths, worktree ids or automation ids; the primary is found at run time as the worktree with
  `isMainWorktree: true`.
- Local state in `~/.local/state/issue-desks/<OWNER>__<NAME>/` (or `$ISSUE_DESKS_STATE`): which desk lives in
  which worktree, which desks issue-desks made, and the lock.
- Bootstrap: writes the config with the user and registers two Orca automations in the primary, open and close,
  each with `desks.py --has-work` as its precheck.

## Handoff comment

One comment per close, on the issue, in the configured language. It has a fixed first line so the next open can
find the latest one:

```
issue-desks handoff <YYYY-MM-DD> · <login>
```

Then: done, left, blocked, the branches and the last commit of each. The morning brief is built from the newest
handoff by the same login plus every comment after it.

## What Orca provides (checked on Orca 1.4.300)

The key needs no field of our own. `orca worktree create --issue <n>` and `orca worktree set --issue <n>` record
the issue on the worktree (`linkedIssue` in `orca worktree ps --json`), and `--worktree issue:<n>` selects it.
`orca reference add` attaches an issue URL to any workspace, which covers a desk worktree in another repo, and
`orca reference find <issue url> --json` lists every workspace and agent tied to that issue, whichever flow made
it. That is the ledger check. Two limits: `reference find` takes a full URL (bare numbers are refused), and a
match means a reference was recorded, not that the agent there owns the issue. issue-desks therefore treats any
match it did not make as "held by someone else" and asks no further.

`orca worktree ps --json` rows carry what the close checks need: `liveTerminalCount`,
`unverifiableTerminalCount`, `agents[].state`, `agents[].lastAssistantMessage` and `parentWorktreeId`.

The evening handoff request goes to the desk's agent with
`orca orchestration send --to <term_ handle or dispatch:id> --delivery queue`, which waits behind a turn in progress
instead of interrupting it. The message names a file for the agent to write the handoff to; `close` reads that
file, and falls back to a summary from the diff and commits when the file does not appear within the timeout.

`--reuse-session` reuses the previous live session of the same automation only. Two automations in the same
primary run in separate sessions and can overlap, so the lock in the state folder is the only thing that
serialises them. Both automations are created with `--reuse-session`, so each keeps one session in the primary
instead of opening a terminal per run.

## First user

stagify-fleet: label `triage`, open 10:40 and close 19:00 Asia/Seoul on weekdays, `open_after` today's
`Daily triage <date>` issue, comments in Korean. It runs there for about a week before the skill is released in
a plugin version.

## What desks.py does

These points were settled while writing `scripts/desks.py`; they change or add to what is above.

- Config keys: `label`, `open` and `close` (`HH:MM`), `timezone`, `days` (default `mon`..`fri`), `open_after` as
  `{"issue_title": "Daily triage {date}"}` (`{date}` is today in that time zone), `language`, `agent`. There is no
  branch prefix: the branch is always `<login>/issue-<n>`, because the login in the name is the claim between
  people, so it is not a setting.
- What is due: desks open in the window `open <= now < close` on the configured days once `open_after` holds, and
  are due to close from `close` on, once per evening. A desk kept at closing time (`close` exited 2) is not due
  again until the next evening, so a second run that evening posts no second handoff; `close <n>` by hand still
  works at any time. The next morning a kept desk is simply still open: it is neither closed nor opened again.
  `--has-work` answers from that, reads only and takes no lock, so a precheck never waits on the lock.
- A plain `liveTerminalCount > 0` check would keep every desk: the desk's own agent keeps a terminal live all
  day, and Orca opens a plain shell in every new worktree (`orca worktree create` has no flag to skip it; only
  `--agent` turns that first terminal into an agent's). The live smoke test on stagify-fleet #85 kept its desk
  for exactly that shell. So `close` sorts the rows of `orca terminal list --worktree id:<desk>`:
  - A terminal with an `agentIdentity`, or whose handle is an `agents[].address`, is an agent's. It may be
    stopped once every agent is `done`.
  - Orca exposes no foreground process for a terminal: `orca terminal list` and `show` give `title`, `preview`
    and `lastOutputAt`, and `orca terminal wait` only knows `exit` and `tui-idle`. Titles and previews depend on
    the user's shell prompt, so they are not used. The rule uses what `open` can know for sure: right after the
    create, it records the handles of the non-agent terminals in the new desk (waiting up to 5 seconds,
    `$ISSUE_DESKS_TERMINAL_WAIT`, for Orca to open the shell) and when the desk was opened.
  - A shell is idle, and may be stopped, only when it is one of those recorded shells and its `lastOutputAt` is
    no later than one minute after the desk opened (or after the `lastOutputAt` recorded then), so it has printed
    nothing beyond its first prompt. Any other non-agent terminal is in use and keeps the desk: a recorded shell
    with later output (someone typed in it, or ran something), and any shell not opened with the desk, however
    quiet. The output names the terminal, its title and when it last printed.
  - This errs toward keeping. A prompt that redraws itself (on a pane resize, or a prompt with a clock that
    repaints) counts as output, so such a desk is kept until the user closes that shell. Desks opened before this
    rule have no recorded shells, so their shells always keep them.
  When nothing keeps the desk, `close` stops the agent terminals and idle shells with
  `orca terminal close --terminal <handle>`, checks `liveTerminalCount` is 0 again, and removes the worktree. If
  `orca terminal list` fails or is truncated, or `liveTerminalCount` is higher than the terminals it lists, the
  desk is kept.
- The API budget is read from the same GraphQL query, so it is checked after that one query: below 200 points
  left, the run opens nothing and says so.
- One more conflict: a local branch `<login>/issue-<n>` in the primary with commits on no remote blocks the open
  (push it or delete it by hand). A local branch whose commits are all on the remote, which is what yesterday's
  desk leaves behind because `--delete-branch` keeps branches it cannot prove merged, is deleted before the new
  desk takes the name.
- The desk is created with `--issue <n>`, which sets `linkedIssue`. `orca worktree create` refuses `--reference`
  together with that flag, so after the create succeeds `open` runs `orca reference add <issue url> --worktree
  id:<worktree id>`, and a flow that only runs `orca reference find <issue url>` finds the desk too. If
  `reference add` fails, the desk stays open and recorded and `open` prints a warning before the brief.
  issue-desks itself finds holders through `linkedIssue`, the branch and the desk name in `orca worktree ps` as
  well as `orca reference find`.
- `close` needs the handoff file; the fallback summary from the diff and commits is the SKILL's job. The WIP
  commit goes through the repo's commit hooks (stagify-fleet has world-guard hooks). When a hook rejects it,
  `close` keeps the worktree with the changes uncommitted, pushes nothing, posts no handoff, prints the hook's
  output and exits 2. Otherwise, besides a rejected push, a live terminal and an agent that is not `done`, the
  worktree is also kept when `unverifiableTerminalCount` > 0, when the handoff comment fails (it is posted once,
  never retried, so it is never doubled) and when `orca worktree rm` fails. `close` exits 2 when it kept the
  worktree, after the save steps ran.
- A work branch exists on GitHub only when it carries work. After the WIP commit, `close` fetches the default
  branch and counts the commits on HEAD ahead of it. With none (the desk was opened and nothing was committed or
  changed), it pushes nothing, the handoff says `Branch: none (no commits ahead of <default>)`, and the desk is
  removed as usual. `open` still makes the local `<login>/issue-<n>` branch for the worktree; `--delete-branch`
  removes it with the desk.
- A desk whose worktree is already gone is recorded as closed by merge and gets no handoff comment, since there is
  nothing left to save.
- Cross-repo desks stop with a "not yet implemented" error: a `repos` key in the config, or `open owner/other#n`.

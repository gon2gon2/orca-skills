---
name: wrap
description: >-
  Close out a session: save what is worth remembering, clean up finished Orca worktrees, and report what was kept and
  what is left. Use when the user says "wrap", "/wrap", "$wrap", "wrap up", "save memory and clean up", "기억 남길 거
  있음 남기고 정리해", "정리하고 끝내자", "마무리해", or otherwise asks to finish the session tidily. The clean-up step
  requires Orca (https://github.com/stablyai/orca) with its `orca` CLI and is skipped without it; the GitHub CLI `gh`
  makes the merge check more reliable.
---

# wrap: save what matters, clean up, say what is left

Three steps, in this order. Do them without asking; the user invoked this so they would not have to type the request
again. Stop and ask only where a step below says to.

## 1. Memory

Skip this step if the agent has no persistent memory (a memory directory with an index such as `MEMORY.md`).

Look back over the session for things that would change what a future session does:

- a correction or a preference the user stated, with their words and the date
- a decision the user made about ongoing work that the repository does not record
- an environment fact someone would otherwise have to rediscover (a tool quirk, where something lives, an id)

Do not save a record of what was done today, anything the repository, git history or an issue already holds, or
anything a connector or other tool returned.

Read the index first. Update an existing memory when one covers the topic; create a file only for a new topic, and add
its line to the index. Delete a memory this session showed to be wrong. If nothing qualifies, save nothing and say so in
one line.

## 2. Clean up

Skip this step when `orca` is not on PATH or the directory is not an Orca workspace.

List the project's worktrees with `orca worktree ps --limit 10000 --json`. Keep rows with this project's `repoId` and
`isMainWorktree: false`, and leave out the worktree you are running in. If the result is `truncated`, stop and tell the
user.

Remove a worktree only when every check passes. Keep it when a check fails or cannot run.

| Check | Passes when |
|---|---|
| Work is landed | Its PR is merged (below); or the worktree never had a PR and has 0 commits ahead of the default branch |
| Tree is clean | `git -C <path> status --porcelain` prints nothing. An untracked `pnpm-lock.yaml`, which installs leave behind, does not count: delete that file just before removing |
| Nothing unpushed | The branch has an upstream and `git -C <path> log @{u}..` prints nothing; a worktree with 0 commits ahead of the default branch passes without an upstream |
| Nobody is in it | `unverifiableTerminalCount` is 0 and every `agents[].state` is `done`; `liveTerminalCount` is 0, unless the only live terminal belongs to an agent that is `done` |

The PR is merged when `linkedPR.state` is `merged`. When it says anything else or there is no `linkedPR`, Orca's copy
may be out of date: run `gh pr list --head <branch> --state merged --json number,headRefOid` in the worktree. The PR is
merged only if one it returns has a `headRefOid` equal to `git -C <path> rev-parse HEAD`; a matching branch name is not
enough, because a branch that got more commits after its merge still holds unmerged work. Without `gh`, go by
`linkedPR.state` alone.

Remove with `orca worktree rm --worktree "path:<path>" --delete-branch --run-hooks`. `--run-hooks` runs the project's
archive script, if it has one, before the folder goes. Confirm the flags with `orca worktree rm --help`. Never use
`--force`, `git worktree remove` or `rm -rf`: the last two leave the workspace registered in Orca with no folder behind
it. If the archive script fails, the worktree stays; report it as kept.

For a worktree you keep whose PR is merged and whose card is still `in-review`, run
`orca worktree set --worktree "path:<path>" --workspace-status completed`. If you are a worker whose own work is
finished with no PR to merge, set your own card to `completed` with a one-line `--comment`.

Also name any worktree Orca lists on this machine whose folder no longer exists; it needs `orca worktree rm` to clear
the entry.

Outside the worktrees, delete only scratch files this session created. Leave branches, stashes and other people's files
alone.

## 3. Report

A few lines, in the user's language:

- memories saved or updated, by name, or "none"
- worktrees removed
- worktrees kept, each with the check it failed
- branches Orca kept after a removal (`--delete-branch` deletes only a branch Orca can prove was merged, so a
  squash-merged one can survive)
- work this session left unfinished, with where it is tracked (issue, PR, hand-off note)

If unfinished work is tracked nowhere, write it where the project keeps such things (an issue, or the hand-off the
project's instructions name) before reporting.

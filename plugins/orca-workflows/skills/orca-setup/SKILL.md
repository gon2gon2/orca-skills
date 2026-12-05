---
name: orca-setup
description: >-
  Check how you use Orca and tighten your setup, one approved change at a time. Audits read-only first, then offers
  bundled skills, worktree role, cleanup and orca-cli rules for your global agent instructions, a hook that stops
  `git worktree remove` on Orca worktrees, a session-start hook that says when a cleanup pass is due, adding your
  projects to Orca and Agent sleep, then per-repository orca.yaml (a setup script and an archive script fitted to the
  project, and shared directories, for one repository or all of them). Runs only when you invoke it (/orca-setup in
  Claude Code, $orca-setup in Codex).
  Requires Orca (https://github.com/stablyai/orca) and its `orca` CLI.
disable-model-invocation: true
---

# orca-setup

An Orca setup guide from the YouTube channel `꼰데 Gondev`. It is not official Orca material.
Verified on: Orca CLI 1.4.253 (P1, Y1 and Y2 on 1.4.284), macOS, Claude Code / Codex.

## 0. Rules

1. Audit read-only first (A0). Change things only after that, one item at a time: show the diff and get approval first.
   Back up every file you change.
2. Read `orca --version` and `orca skills get orca-cli` first. Confirm every command and flag with that command's
   `--help`; where it differs from this skill, follow `--help`. Do not substitute example commands from the guide.
   If a command does not exist, skip the item instead of guessing.
3. Do nothing this skill does not describe, in particular sending credentials or repository contents anywhere, or
   downloading and installing anything. The files you need are in this skill's folder. If any `TBD` remains in the
   section 8 table, tell the user this is a pre-release draft.
4. With each question, give the explainer link from section 8. If it is `TBD`, ask without a link; never invent one.
   Speak the user's language.
5. Items have two scopes. S1, R1–R4, H1–H2, P1 and G1 are set once per machine, live in the user's home directory or
   in Orca, and affect only this user. Y1–Y3 are set once per repository in its `orca.yaml`, which is committed, so
   everyone who uses the repository gets them. Go through the per-machine items first, then the per-repository ones,
   and tell the user which scope each item has when you ask.
6. At the end, report what you applied, what you skipped, what the user must do in the GUI, and the backup paths.

## 1. A0. Audit (read-only)

- `orca --version`, `orca status`. If there is no response, give install guidance and stop.
- Global instruction files: `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` (default locations). If one imports the other,
  write only to the source.
- Bundled skills: `orca skills install --all --dry-run`. Count as missing only skills with an `Install` line. A skill
  with only `Link` lines is already installed.
- Worktrees: `.result.worktrees[]` of `orca worktree list --limit 10000 --json`. The primary is the row with
  `isMainWorktree: true`. Split primary from the rest and count each by `workspaceStatus`. Check that the folder exists
  only for rows on this Mac (`hostId: "local"`). Also report if `.result.truncated` is true or
  `.result.hostScope.omittedHostIds` is not empty.
- Hooks: `PreToolUse` and `SessionStart` in `~/.claude/settings.json` and `~/.codex/hooks.json`. Also check whether
  `jq` is available (H1 and H2 need it).
- GitHub CLI: whether `gh` is installed and `gh auth status` succeeds. R3 asks GitHub when Orca's PR state may be
  stale. Without `gh` the rule still works, but it keeps every worktree Orca does not already show as merged.

Report one line per item ID, grouped by scope as in rule 5 (per machine, then per repository): its current state
and whether you recommend it. Do not ask about items already done.

## 2. S1. Bundled skills

- Ask: "Orca's skills are not installed automatically, and `skills update` does not add them. Which of the N missing
  ones should I install? I recommend at least `orca-cli` and `orchestration`. They go into the shared
  `~/.agents/skills` and are linked to every detected agent (<list from the dry-run>)."
- Apply: `orca skills install --skill <name>`. Verify: run the dry-run again.

## 3. Global instruction rules (R1–R4)

Skip a rule if one with the same meaning already exists. If an existing rule matches an earlier version of this
skill's text, for example an R3 that checks only `linkedPR.state`, has no session-start trigger or removes without
`--run-hooks`, show the diff
between it and the current text and offer to replace it. Keep the choices the user made before (automatic removal or
a list, the card bullet) and the language the rule is written in. You may translate the wording into the file's
language. Tell the user the rules take effect from the next session.

### R1. The primary worktree coordinates

- Ask: "Do you type prompts only in the primary session and hand implementation to workers in other worktrees? This
  does not fit if you type into each session directly." If not, skip. R2 and R3 work without R1 if you spell out
  coordinator/worker.

```markdown
- In each project, the primary worktree (`isMainWorktree: true` in
  `orca worktree list --json`) is the orchestration layer.
- A session in the primary worktree acts as the coordinator. Hand implementation to
  workers in their own worktrees (the `orchestration` skill) instead of editing in the
  primary checkout.
- A session dispatched as a worker (its prompt carries orchestration Task and Dispatch
  IDs) reports back through orchestration. If the user types directly into any session,
  answer them; a direct prompt always wins over this rule.
```

### R2. Workers keep their card status current

- Ask first: "Do you use the workspace board, or grouping and filtering by status in the sidebar?" If not, skip. Card
  status is used only on those screens, and R3 cleanup looks at PR state, not cards. Its one card step moves an
  `in-review` card to `completed` on a merged worktree it keeps, and that bullet is added only when cards are kept by
  rule (see R3).
- If the installed Orca's board settings have an auto-sync option (for example, sync with agent turns or with linked
  issues), recommend that first. If you cannot tell, ask the user to open the board settings and check. If they turn
  auto-sync on, do not add the rule below; both would move the same cards.
- If they still want the rule: show the A0 numbers (M of the N non-primary worktrees are `in-progress`) and ask:
  "Should agents move their own card to In review when they open a PR, and to Completed when they finish without one?
  Otherwise the whole board stays 'in progress'."

```markdown
- A worker keeps its own workspace card current, because nobody else will. Run
  `orca worktree set --worktree active --workspace-status in-review` when you open a PR,
  and `--workspace-status completed` when you finish work that has no PR to merge. Keep
  `--comment` to one line saying where the work stands.
```

- With separate approval, reconcile existing cards from `orca worktree ps --limit 10000 --json`. A worktree whose PR
  is merged → completed, where merged means what R3's third bullet says: `linkedPR.state` is `merged`, or the `gh`
  query returns a merged PR whose `headRefOid` equals the worktree's `HEAD`. Of the rest, `linkedPR.state` `open` →
  in-review. Leave `draft` and cards with no state alone. If `gh` is missing or fails, go by `linkedPR.state` alone and
  tell the user Orca's copy can be out of date. Show the list of changes first.

### R3. Clean up finished worktrees

- Ask: "Removing a worktree with `git worktree remove` leaves an empty workspace in Orca. For worktrees that pass all
  the checks below, should the agent remove them on its own, along with their local branch, or just give you a list?"
  Read out the checks from the rule text below as they are.
- If they choose automatic removal, add the text below. If they choose a list, replace the third bullet's opening
  (`Right before removing each one, confirm every check, and keep the worktree if any check fails or cannot be run:`)
  with
  `List each one that passes all of these checks, with the reason it qualifies; a check that cannot be run counts as failed. Do not remove any worktree; the user removes them. The checks:`
  and drop its last two sentences (`Removing also deletes ...`, `Then say what you removed ...`). The checks and the
  definition of merged stay. Also change "the coordinator cleans up" to "the coordinator reviews cleanup".
- The fourth bullet (`When you keep a worktree whose PR is merged ...`) depends on
  card status, not on the removal choice. Add it only when cards are kept by rule: R2 was applied in this run, or the
  file already has a rule with the same meaning as R2. Leave it out if R2 was skipped because the user does not use
  card status, or because they turned the board's auto-sync on; auto-sync would move the same cards.
- In the list variant, keep the fourth bullet when that condition holds. Moving a card removes nothing, and with a
  list every merged worktree is kept until the user removes it. Change its opening to
  `For every worktree whose PR is merged, by the same test, and whose card is still in-review, move it with` and leave
  the rest as it is.
- The card's current status is `workspaceStatus` in the same `orca worktree ps` row. A card in any other status stays
  as it is: a worker doing follow-up work in a kept worktree may have set it back to `in-progress`.
- Orca's `linkedPR` can be wrong in both directions: a PR merged on GitHub can stay `open` in Orca for days, and a
  worktree with an open PR can have no `linkedPR` at all. That is why the third bullet asks GitHub whenever Orca does
  not say `merged`. `<branch>` is the short name, the row's `branch` without `refs/heads/`; with the prefix `gh`
  finds nothing. `gh` exits 0 with `[]` when no merged PR has that head branch, which means not merged. Only a `gh`
  that is missing or exits with an error counts as a check that cannot be run.
- The second bullet's last trigger depends on the H2 hook. Without the hook it never fires and does no harm, so keep
  it in the text either way.

```markdown
- Remove a worktree only with
  `orca worktree rm --worktree <selector> --delete-branch --run-hooks` (confirm the flags
  with `orca worktree rm --help`; never substitute `--force`). `--run-hooks` runs the
  project's archive script, which cleans up what the worktree left outside its folder.
  If that script fails, the worktree stays: report it and never pass
  `--allow-failed-archive-hook`. Never use `git worktree remove` or `rm -rf` on a
  worktree: both leave the workspace registered in Orca with no folder behind it.
- The coordinator cleans up without being asked. When a worker reports done, before
  ending a turn in which a PR merged, and on the first turn of a session whose
  session-start hook (`orca-worktree-sweep`) says a cleanup pass is due, run
  `orca worktree ps --limit 10000 --json`. Keep only rows with this project's `repoId`
  and `isMainWorktree: false`, and skip the worktree you are running in. If the result
  is `truncated`, stop and tell the user.
- Right before removing each one, confirm every check, and keep the worktree if any
  check fails or cannot be run: its PR is merged; `git -C <path> status --porcelain`
  prints nothing; the branch has an upstream and `git -C <path> log @{u}..` prints
  nothing; `liveTerminalCount` and `unverifiableTerminalCount` are 0; every
  `agents[].state` is `done`. The PR is merged when `linkedPR.state` is `merged`. When
  it says anything else or there is no `linkedPR`, Orca's copy may be out of date, so
  run `gh pr list --head <branch> --state merged --json number,headRefOid` in the
  worktree; the PR is merged only if a PR it returns has a `headRefOid` equal to the
  worktree's `git -C <path> rev-parse HEAD`. A matching branch name is not enough: a
  branch that got more commits pushed after its merge passes the upstream check and
  still holds unmerged work. If `gh` is missing or fails, that check cannot be run.
  Removing also deletes the local branch. Then say what you removed, and list each kept
  worktree with the check it failed.
- When you keep a worktree whose PR is merged, by the same test, and its card is still
  `in-review`, move it with
  `orca worktree set --worktree <selector> --workspace-status completed`. The worker set
  it to `in-review` when it opened the PR, and nobody else updates it after the merge.
  Leave a card in any other status alone.
- In the same pass, report any worktree Orca lists on this machine whose folder no
  longer exists; it needs `orca worktree rm` to clear the entry.
```

- Do not remove any existing worktree while applying this. Only list the candidates.

### R4. Read the orca-cli skill before other orca commands

- Fits anyone whose agents run `orca` commands, with or without R1. Skip it if the instructions already have a rule
  with the same meaning.
- The bundled `orca-cli` skill loads only when its description matches the request, and an agent that expects to
  learn a command from `--help` often runs it without the skill. The skill holds what `--help` does not: which
  executable to run (on Linux outside Orca's terminals, bare `orca` is usually the GNOME screen reader), how to retry
  `runtime_unavailable` without running a change twice, and never to run `orca open` to retry.
- Ask: "Agents sometimes run `orca` commands from `--help` alone and miss the usage rules in the `orca-cli` skill.
  Should they read that skill first? It adds a few lines to every session's instructions."

```markdown
- Before running an `orca` command these instructions don't spell out
  (`orca agent launch`, `orca terminal`, the embedded browser and so on), read the
  `orca-cli` skill, or `orca skills get orca-cli` where the skill isn't loaded, and
  confirm the flags with that command's `--help`.
```

## 4. Hooks (H1–H2)

For both: if `jq` is missing, skip the item and say why (do not install it). Install and verify following
`hooks/README.md` in this skill's folder. Before installing, show the full script and summarize it. If the summary and
the content disagree, do not install.

### H1. Hook that blocks `git worktree remove`

- Condition: R3 is applied and no hook with the same role exists.
- Ask: "Instructions can be forgotten. Should I also install a hook that stops `git worktree remove` on an Orca
  worktree before it runs? It is a script that runs before every shell command. It does not stop deleting the folder
  with `rm -rf`."

### H2. Hook that says when a cleanup pass is due

- Condition: R3 is applied with its session-start trigger (if the file has an older R3, offer the replacement from
  section 3 first), no hook with the same role exists, and `jq` is present.
- Ask: "R3 runs when a worker reports done or a PR merges during a turn, so a PR that someone merges on GitHub never
  triggers it and its worktree can sit for days. Should I install a session-start hook that tells the agent a cleanup
  pass is due? When a session starts in a primary worktree it reads `orca worktree ps` and, if the repository has
  other worktrees on this machine, prints one line for the agent, at most once per repository every 24 hours. It
  removes and changes nothing. The pass itself still follows R3."
- The hook's line reaches the model as session-start context. This is confirmed in a real session for Claude Code and
  only from the documentation for Codex; `hooks/README.md` says how to check it in each.

## 5. P1. Add projects to Orca

Orca manages worktrees only for the projects registered in it, and Y1–Y3 reach only those.

- Registered projects are `.result.repos[]` of `orca repo list --json` (`path`, `kind`).
- Ask which folder holds the user's repositories. Do not guess it and do not search the home directory. In that
  folder, list the git repositories one or two levels down: directories that contain a `.git` directory. A `.git`
  file marks a linked worktree, so leave those out, along with every path that is already registered.
- Ask: "These N repositories are on this machine but not in Orca: <list>. Which should I add?" Add only the ones the
  user picks.
- Apply: `orca repo add --path <absolute path>` for each. Verify: list again.
- Adding a project changes nothing inside the repository. Never remove or hide a project here.

## 6. G1. Agent sleep (GUI, experimental)

The agent cannot change this. Only point the user to it: Settings → Experimental → Agent sleep, "Sleep after" from
1 minute to 24 hours (default 30 minutes). It may be missing in some versions.

## 7. Per-repository `orca.yaml` (Y1–Y3)

### Which repositories Y1–Y3 cover

Y1–Y3 are set per repository, not globally, and what fits depends on the project.

- Ask which repositories to look at: one, a few, or every project registered in Orca. If the user already said so
  when invoking the skill (for example `/orca-setup all my projects`), do not ask again.
- For every project, take `.result.repos[]` of `orca repo list --json`, keep those with `kind` `git` whose `path`
  exists on this machine, and say which ones you left out.
- With more than one repository, read all of them first and change nothing. Report one line per repository: what
  Y1, Y2 and Y3 would propose, or that it needs nothing. Then go through the repositories that have a proposal one
  at a time, showing the diff and getting approval for each. An answer for one repository never carries over to the
  next.

For each repository:

- Do not scan the whole repository. Read the file names at its root, `.gitignore`, `orca.yaml` if there is one, and
  the install steps in its README or contributing guide. If the project lives in a subdirectory (a monorepo), ask
  which one instead of guessing.
- Read the repository's `hookSettings` from its row in `orca repo list --json`. `scripts.setup` and
  `scripts.archive` there are scripts saved on this machine in Settings → the project → Worktree hooks. If either is
  set, show it and tell the user that the project's **Command source & orca.yaml** setting decides which scripts run:
  **Local only** ignores `orca.yaml`, and **Run both** runs the local script and the `orca.yaml` one back to back.
  The agent cannot change that setting; point the user to it.
- Only edit `orca.yaml`. Ask separately about commit, push and PR. `orca.yaml` is committed, so the change reaches
  everyone who uses the repository.

### Y1. Setup script

`scripts.setup` runs in each new worktree right after Orca creates it, with the new worktree as the working
directory. A new worktree holds only what git tracks, so the setup script puts back what is gitignored: installed
dependencies, env files, generated code.

- Skip if `orca.yaml` already has `scripts.setup`, or if the repository needs nothing before an agent can work in it.
- Build the proposal from the repository. If its README or contributing guide gives an install command, use that.
  Otherwise go by what is at the root:

| At the root | Setup line |
| --- | --- |
| `pnpm-lock.yaml` | `pnpm install --frozen-lockfile` |
| `package-lock.json` | `npm ci` |
| `yarn.lock` | `yarn install` |
| `bun.lock` or `bun.lockb` | `bun install` |
| `uv.lock` | `uv sync` |
| `poetry.lock` | `poetry install` |
| `Gemfile.lock` | `bundle install` |
| `Podfile.lock`, with `Pods/` gitignored | `pod install` |
| `go.mod` | `go mod download` |
| `Cargo.lock` | `cargo fetch` |
| A gitignored file the build needs that exists in the primary (`.env`, `.env.local`, Android `local.properties`) | `cp "$ORCA_ROOT_PATH/<file>" "<file>"` |

- For env files, list the names only. Never print their contents, and copy only the ones the user approves.
- Do not install into a directory Y3 shares: the install would write into the primary's copy. For each directory
  choose one, share it or install it.
- The script must not ask for input and must be safe to run twice. Keep it to a few lines; put anything longer in a
  script file in the repository and call that.
- Orca sets `ORCA_ROOT_PATH` (the primary checkout), `ORCA_WORKTREE_PATH` (the new worktree) and
  `ORCA_WORKSPACE_NAME`. It does not assign a port.
- Ask: "A new worktree has only what git tracks, so an agent starting in it has no dependencies or env files. Should
  Orca run this in every new worktree of this repository? <proposed script>"

```yaml
scripts:
  setup: |
    <line>
    <line>
```

- Tell the user two things. Orca reads `scripts.setup` from the branch a new worktree starts from, so the script
  runs only for worktrees based on a branch that has this change. And `setupRunPolicy` in `hookSettings` says whether
  setup runs by default; if it is not `run-by-default`, name the value and point to Settings → the project →
  Worktree hooks → When to run.
- Verify, with separate approval because it creates a worktree: once the change is on a branch, run
  `orca worktree create --name <name> --base-branch <branch> --setup run`, check that the setup terminal finished
  without errors, then remove the worktree with `orca worktree rm`.

### Y2. Archive script

`scripts.archive` runs before Orca removes a worktree, with that worktree as the working directory. Removing a
worktree deletes its folder, so an archive script is needed only for what the worktree leaves outside its folder.
Most repositories need none.

- Offer it only when one of these applies. Otherwise say no archive script is needed and skip.

| Sign | What stays behind | Archive lines |
| --- | --- | --- |
| An Xcode project (`*.xcodeproj`, `*.xcworkspace`) | One build folder per worktree under `~/Library/Developer/Xcode/DerivedData` | The script below |
| `compose.yaml` or `docker-compose.yml` that is brought up per worktree | Running containers and networks | `docker compose down` |
| A setup script (Y1) that creates something outside the worktree, such as a database or a local site | That thing | The reverse of the setup line |

- Remove only what belongs to this worktree, found through `$ORCA_WORKTREE_PATH` or `$ORCA_WORKSPACE_NAME`. Never
  remove anything machine-wide or shared: simulators, package caches, another worktree's build folder. Do not add
  `-v` to `docker compose down` unless the user says the volumes are per worktree.
- The script must exit 0 when there is nothing to clean, because a failed archive script blocks the removal. Start
  it with a guard so an empty variable can never widen what it deletes.
- For an Xcode project, each DerivedData folder records the project it was built from in `info.plist`. This removes
  the folders built from this worktree and leaves the rest. It assumes Xcode's default DerivedData location; if the
  project builds with `-derivedDataPath` inside the worktree, no script is needed.

```yaml
scripts:
  archive: |
    [ -n "${ORCA_WORKTREE_PATH:-}" ] || exit 0
    for plist in "$HOME"/Library/Developer/Xcode/DerivedData/*/info.plist; do
      [ -f "$plist" ] || continue
      workspace=$(/usr/libexec/PlistBuddy -c "Print :WorkspacePath" "$plist" 2>/dev/null) || continue
      case "$workspace" in
        "$ORCA_WORKTREE_PATH"/*) rm -rf "$(dirname "$plist")" ;;
      esac
    done
    exit 0
```

- Ask: "Removing a worktree deletes its folder, but <what stays behind> stays on disk and adds up with every
  worktree. Should Orca run this before it removes a worktree of this repository? <proposed script>"
- Tell the user when it runs. Deleting a worktree in the Orca app runs it. `orca worktree rm` runs it only with
  `--run-hooks`, and reads `scripts.archive` from the `orca.yaml` in the primary checkout, not from the worktree
  being removed, so the script does nothing until the change is in the primary checkout.
- If the global instructions have an R3 that removes without `--run-hooks`, offer the replacement from section 3.
  Without it, agent cleanup skips the archive script.
- Verify: run the script by hand with `ORCA_WORKTREE_PATH` set to a path that does not exist. It must exit 0 and
  remove nothing.

### Y3. Shared directories

`worktree.sharedDirectories` links a gitignored directory in each new worktree to the primary's copy, so every
worktree uses the same one. A write from any worktree changes it for all of them, the primary included. Most
repositories need none: what a worktree needs to run is the setup script's job (Y1).

- Default to not sharing. Never propose a directory whose contents depend on the branch or that a worktree writes
  to: installed dependencies (`node_modules`, `.venv`, `Pods`, `vendor`), build output (`.next`, `dist`, `build`,
  `target`) or caches a build writes. Branches with different lockfiles would run against the wrong versions,
  agents building at once would overwrite each other, and an install in one worktree would change the primary.
  Some of these also break when linked: a `.venv` holds absolute paths, and Node resolves a linked `node_modules`
  to the primary's path.
- Propose only large directories that are the same on every branch and that worktrees only read: downloaded
  datasets, model weights, test fixtures fetched from outside the repository. Include credential directories only
  if the user names them.
- A directory the setup script (Y1) installs into is never shared. For each directory choose one.
- If nothing qualifies, say no shared directory is needed and skip.
- Ask: "Every worktree reads <candidates> and it is the same on every branch. Should new worktrees link to the
  primary's copy instead of having their own? A change from any worktree applies to all of them."

```yaml
worktree:
  sharedDirectories:
    - <path>
```

- Conditions: the directory is gitignored and exists in the primary when the worktree is created. Verify:
  `git check-ignore -v <path>/`.

## 8. Explainer links

The text refers to these only by ID. When the video is published, edit only this table.

| ID | Topic | Explainer |
| --- | --- | --- |
| A0 | Auditing your Orca usage | TBD |
| S1 | Why bundled skills are not installed | TBD |
| R1 | Using the primary as coordinator | TBD |
| R2 | Keeping workspace status current | TBD |
| R3 | Rules for cleaning up finished worktrees | TBD |
| R4 | Reading the orca-cli skill first | TBD |
| H1 | A hook instead of an instruction | TBD |
| H2 | A session-start reminder for cleanup | TBD |
| P1 | Adding your projects to Orca | TBD |
| G1 | Agent sleep | TBD |
| Y1 | A setup script that fits the project | TBD |
| Y2 | An archive script for what a worktree leaves behind | TBD |
| Y3 | orca.yaml shared directories | TBD |

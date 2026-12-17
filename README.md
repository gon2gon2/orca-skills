# orca-skills

Agent skills for [Orca](https://github.com/stablyai/orca), packaged as one plugin (`orca-workflows`) for Claude Code and Codex.

These skills used to live in [gon2gon2/skills](https://github.com/gon2gon2/skills); their history came along.

## Installation

Install any skill with [`skills`](https://www.npmjs.com/package/skills):

```bash
npx skills add gon2gon2/orca-skills                       # pick from the list
npx skills add gon2gon2/orca-skills --skill orca-setup    # one skill
```

Or install the plugin from this repo's marketplace.

Claude Code:

```bash
claude plugin marketplace add gon2gon2/orca-skills
claude plugin install orca-workflows@orca-skills
```

Codex:

```bash
codex plugin marketplace add gon2gon2/orca-skills
codex plugin add orca-workflows@orca-skills
```

If you installed `orca-workflows@gon2gon2-skills` before, uninstall it and install `orca-workflows@orca-skills`.

## Skills


These skills drive other coding agents through [Orca](https://github.com/stablyai/orca). They need the Orca app running and its `orca` CLI on your `PATH`. Outside an Orca session they do nothing, except wrap, which still saves memory and reports.

- **[rather-than-me](./plugins/orca-workflows/skills/rather-than-me/SKILL.md)** — Second opinions from frontier models made by other AI labs. It writes one brief, has those models review it independently (the one you are talking to sits out), and compares their answers with its own view. Works from Claude Code and Codex.
- **[issue-autopilot](./plugins/orca-workflows/skills/issue-autopilot/SKILL.md)** — A scheduled Orca automation that works through a repo's GitHub issues one at a time. A runbook (`AUTOMATION.md`) is the agent's contract, a precheck skips runs with nothing to do, labels and `Depends on:` lines order the work, and each run implements one issue in a fresh worktree and ends in a PR. Templates for the runbook, the precheck and the issue format are included.
- **[issue-desks](./plugins/orca-workflows/skills/issue-desks/SKILL.md)** — A desk for each GitHub issue assigned to you: one Orca worktree per issue for the day. Each morning it opens the desks, each with an agent that reads the issue, its comments and the work branch and sums up where things stand. Each evening the agent writes a handoff comment on the issue, work in progress is pushed to `<login>/issue-<n>` and the worktree is removed, so the next morning starts from that branch and that comment. Opening a PR stays with you.
- **[review-queue](./plugins/orca-workflows/skills/review-queue/SKILL.md)** — The pull requests waiting on you, reviewed without merging anything. A script sorts a repo's open PRs into new, re-review (pushed since your last review), waiting on the author and approved. Each PR that needs you gets a review in its own Orca worker, and a review is posted only in the form you pick after reading the draft. A precheck flag lets an Orca automation run it on a schedule and skip days with an empty queue.
- **[orca-setup](./plugins/orca-workflows/skills/orca-setup/SKILL.md)** — Checks how you use Orca and tightens your setup, one approved change at a time. It audits read-only first, then offers Orca's bundled skills, worktree role, cleanup and `orca-cli` rules for your global agent instructions, a hook that stops `git worktree remove` on Orca worktrees, a session-start hook that says when a cleanup pass is due, adding your projects to Orca, a per-project `orca.yaml` (shared directories, plus a setup script and an archive script fitted to the project) and Agent sleep. It runs only when you invoke it (`/orca-setup` in Claude Code, `$orca-setup` in Codex).
- **[wrap](./plugins/orca-workflows/skills/wrap/SKILL.md)** — Closes out a session. It saves what a future session should know (a correction, a decision the repo does not record, an environment fact) and skips what git or an issue already holds. Then it removes the project's Orca worktrees that pass every check (PR merged, tree clean, nothing unpushed, no agent still working), runs each project's archive script on the way, and reports what it removed, what it kept and why, and any unfinished work with where it is tracked. Without Orca it does the memory and report steps only.
- **[adopt-pet](./plugins/orca-workflows/skills/adopt-pet/SKILL.md)** — Turns your own character art into an Orca pet that reacts to your agents: it runs while they work, waits when one needs you and reads when work is done. It slices grid images, fits frames into Orca's 8×9 sheet, fills the rows you have no art for, checks the bundle against Orca's import rules and renders a preview. You bring the art; the pet is imported from Orca's status bar.

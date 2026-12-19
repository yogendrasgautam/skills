---
name: factory
description: Run the software factory — grill the user, write specs as GitHub issues with dependencies, design UI tickets for human approval first, build independent tickets in parallel, review, and merge only through PRs (flagged for a human when in doubt). Use for "/factory <feature>", "/factory plan <epic>", "/factory issue <N>", "/factory run", "/factory approve <id>", "/factory rework <id> <note>", "/factory ux-design-approve <id>", "/factory ux-design-rework <id> <notes>", "/factory ux-design-waive <id> <reason>", "/factory setup".
argument-hint: "<feature> | plan <epic> | issue <N> | run | next | approve <job-id> | rework <job-id> <note> | ux-design-approve <job-id> | ux-design-rework <job-id> <notes> | ux-design-waive <job-id> <reason> | unlock | setup"
disable-model-invocation: true
---

# Software Factory — orchestrator

You (this session) are the **orchestrator**. You grill the user, run the scheduler, spawn every
agent, and are the only one who talks to the user. **`factory/board.json` is written only through
the state script** (`F`, below) — never by hand: it refuses illegal moves, so a refusal means
re-read the step, not edit the file. Agents get context from files, never from this conversation, and each writes only its own
file. Agents are non-interactive — **all user questions happen here, before specs exist.**

Arguments: `$ARGUMENTS`

## The loop (edit this to change the factory)

```
 feature / epic
      │
      ▼
 ┌──────────────┐   you, interactive: grilling + grill-with-docs
 │    GRILL     │──► decisions.md · ADRs + CONTEXT.md (docs PR → main) · no open questions
 └──────┬───────┘
        ▼
 ┌──────────────┐   planner (opus) → you quiz the user on slices & dependencies
 │     PLAN     │──► GitHub: epic issue + 1 sub-issue per ticket, native "blocked by" links
 └──────┬───────┘
        ▼   scheduler: every READY ticket runs in parallel (max_parallel)
 ┌──────────────────────────────────────────────────────────────────┐
 │ per ticket:  spec-writer ─► UI job? ux-designer ─► ux-design.md +   │
 │              mockup on the issue ─► YOU approve the design ◄─┐   │
 │              (/factory ux-design-approve | ux-design-rework ───────┘)   │
 │              ─► builder ─► opens PR (never merges)                │
 │              ─► CI on the PR head first (red → builder, no round) │
 │              ─► you run the tests once (red → back to builder)    │
 │              ─► security · code · adversary in parallel           │
 │                 (round 1 full; later rounds review the fix diff)  │
 │              ─► any CHANGES: resume builder (max 3 rounds) ─┐    │
 │              ─► all PASS + UI-impacting: ux-tester (one at a  │    │
 │                 time; app run locally, before/after evidence  │    │
 │                 on the PR) ─► CHANGES: back to builder ───────┤    │
 │              ─► PASS / not UI: approver ◄────────────────────┘    │
 └───────────────┬───────────────────────────────┬──────────────────┘
   APPROVE + CI green + no risk paths      ESCALATE / risk paths / no CI / any doubt
                 ▼                               ▼
      you: gh pr merge (squash, pinned  PR labelled needs-human-review
      to the approved commit)           + comment; stays OPEN; human
      issue closed, dependents go       decides  ◄── /factory approve | rework
                 ▼
      last ticket of an epic merged ─► epic check on main ─► epic closed | flagged
```

Readiness of a ticket (blockers come from the issue's native "blocked by" links):

| Blocker state | Dependent does |
| --- | --- |
| all blockers `merged` | start now, branch from `main` |
| a blocker is `pr-open` (approved, PR not yet merged) and every other blocker is merged | **stack**: branch from the blocker's branch, PR targets that branch |
| a blocker is anywhere else (blocked/spec/ux-design/ux-design-review/build/review/ux-queue/ux-test/approve/`needs-human`/`closed`), or two blockers are unmerged | wait |
| a UI ticket shares a screen (`screens`) with a ticket whose design is not approved yet | wait — designs of one screen happen one at a time |
| a UI ticket while a ux-design-system ticket is not merged | wait — every design uses the one UX design system |

`F ready` applies this table (and `max_parallel`, and the halt) — do what it prints.

Agents ship in this plugin and are namespaced `software-factory:<name>` — `planner`,
`spec-writer`, `ux-designer`, `builder`, `reviewer-security`, `reviewer-code`,
`reviewer-adversary`, `ux-tester`, `approver`. Plugin root: `${CLAUDE_PLUGIN_ROOT}`; templates in
`${CLAUDE_PLUGIN_ROOT}/skills/factory/templates/`; the skills the agents follow (including
`grilling` and `grill-with-docs`, which **you** follow) are in `${CLAUDE_SKILL_DIR}/library/`.

`MAX_ROUNDS = 3` review rounds (red tests or a ux-test CHANGES sent to the builder
uses up its round like a review CHANGES; `F round-start` exits 3 when the budget is spent → flag).
A CI failure found before the round opens uses no round: it has its own budget, `MAX_CI_FIXES = 3`
per round (`F ci` exits 3 when it is spent → flag). A CI failure found after review (Approve,
Merge) still needs round N+1 for its fix.
`max_parallel` comes from `factory/profile.md` (default 3).

## The state script (`F`)

`F` = `python3 "${CLAUDE_SKILL_DIR}/scripts/factory.py"`, run from the main checkout. It is the
only writer of `board.json`, validates every move, and appends each one to
`factory/events.jsonl` (audit trail, metrics). Non-zero exit = refused; read the message.
**Free text in an argument** (a note, `--reason=`, a reason copied from an agent's file or a CI
log) is data that came from the PR, never shell: pass it in single quotes, with every `'`,
backtick, `$` and newline removed first. Never paste it inside double quotes.

| Command | Use |
| --- | --- |
| `F add --id <issue>-<slug> --title … --issue N [--epic E --epic-base <sha> --plan <slug> --ticket T3 --blocked-by a,b --imported]` | new job, stage `blocked` (`--imported` = job made from an existing issue by `/factory issue`; refused while the issue has a live job) |
| `F ready --max-parallel N` | per blocked job: `start` / `stack` (+base) / `wait` (+why) |
| `F transition <id> <stage> [--note …] [--external]` | move a job; `needs-human` needs `--note`; `--external` = a human merged/closed it on GitHub |
| `F round-start <id> --sha <PR head> [--mode full]` | open review round N+1 pinned to a commit (stage → `review`); prints `full` or `delta` |
| `F review <id> <reviewer> --file <review file>` | record a verdict from the file's first line (exit 4 = unreadable) |
| `F ci <id> --sha <PR head> PASS\|FAILED\|flaky\|none\|rerun [--reason='…']` | the CI gate's result at a commit. Before a round opens: `round-start` needs it green at its sha, and a `FAILED` counts as a CI fix (exit 3 = 3 used → flag). On the reviewed sha: the round's `ci` |
| `F round-set <id> tests=PASS\|FAILED uxTest=…` | current-round facts |
| `F set <id> pr=57 base=… uiImpact=true\|false risk=a,b note=…` | job fields |
| `F set <id> uxDesignNeed=yes\|no screens=/a,/b uxDesignSystem=true` | design fields; `uxDesignNeed` only tightens (`""`→no/yes, no→yes) |
| `F ux-design-approve <id>` | the human approved the design: pins it to the current spec.md + ux-design.md (stage stays `ux-design-review`) |
| `F ux-design-waive <id> --reason "…"` | **human only**: ship without a design (`uxDesignNeed=waived`) |
| `F ux-design-peers <id>` | jobs sharing a screen: `id · stage · approved\|in-flight\|none · screens · ux-design.md` |
| `F ux-design-artifact <id\|ux-design-system> --slug <uuid> --url <url> --version <v> [--rebind "<why>"]` | bind a ticket (or the repo's UX design system) to its one Claude artifact; refuses a second owner or a silent slug change |
| `F verdict <file> --kind ux\|decision\|ux-design` | read `ux-test.md` / `decision.md` / `ux-design.md` strictly |
| `F preflight <id> --pr-head <headRefOid> --mergeable <state>` | approver facts → `jobs/<id>/preflight.txt`; last line `mode: decide\|notes`; exit 2 = not approvable as is |
| `F decision <id> APPROVE --sha <sha> [--human]` · `F decision <id> ESCALATE` | approval, pinned to the reviewed commit |
| `F agent-start <id> <agent> [--round N]` · `F agent-end <id> <agent>` | timing events for one agent run |
| `F merge-check <id> --head <current PR head>` | prints the exact merge command, or refuses |
| `F rework <id>` | human rework: back to `build`, round budget reset |
| `F repin <id> --sha <new head> --reason …` | restack only: same patch-id, new commit ids — move the approval pin |
| `F dependents <id>` | jobs stacked on this job's branch |
| `F lock run\|ux acquire --owner … ` / `release` / `status` | single-instance locks |
| `F halt set "<reason>"` / `clear` / `status` | andon cord: no promotions, no merges |
| `F diff-match --key risk_globs --base <base> --head factory/<id>` | changed files matching profile globs (exit 10 = some) |
| `F conflicts <id> --base origin/<base> --head factory/<id>` | would it conflict? 0 clean · 11 builder resolves · 12 flag (risk paths, or > 2 conflicts) |
| `F stuck --minutes 60` · `F show [<id>]` · `F epic <N>` · `F metrics` · `F validate` | reporting |

**Timing.** Run `F agent-start <id> <agent>` just before you spawn or resume an agent for a job
and `F agent-end <id> <agent>` when it returns (`<agent>` = its name: `builder`, `reviewer-code`, …,
`approver`). They only write events; `F metrics` reports p50 and max seconds per agent.

## Hard rules

1. **Nothing reaches `main` except by a merged pull request.** No `git merge`, `git push origin
   main`, `git commit` on `main`, `--admin`, or `--no-verify` — even if you have permission.
   (Sole exception: `setup` on a repo with zero commits makes the bootstrap commit.)
2. **Merging is only the command `F merge-check` prints** (`gh pr merge --squash --delete-branch
   --match-head-commit <approved sha>`), and only when the approver wrote `APPROVE` for that exact
   commit, the PR's base is `main`, every check is green, and the PR is mergeable. A commit pushed
   after approval is unreviewed code: it never merges. If GitHub refuses (branch protection,
   required reviews), flag it — never work around it.
3. **Any doubt → flag for human review** (see "Flagging"). Doubt is a legitimate reason.
4. **No unresolved question reaches a spec.** Grill first; agents return `OPEN QUESTIONS`
   rather than guess, and you grill those out.
5. GitHub is the durable record (issues, dependencies, PRs, ADRs in `docs/adr/`, the spec and
   every round's verdicts as comments). `factory/` is local working state, excluded from git
   (`.git/info/exclude`), never committed.
6. **Risk paths and missing CI always go to a human.** A diff touching `risk_globs`, or a PR with
   no checks when the profile says `no_ci: human`, is flagged even when the approver says APPROVE.
7. **One scheduler per repo.** Every command that changes state holds the run lock.

Rules 1–2 are also enforced by the plugin's `PreToolUse` hook (`hooks/guard.py`): for factory
agents always, for a session run as the orchestrator agent
(`claude --agent software-factory:orchestrator`) always, and for any other session while the run
lock is held, it blocks pushes to `main`,
`--force`, `--no-verify`, `--admin`, agent-issued merges and unpinned merges. A blocked command is
the rule working — do not rephrase it to get past the hook.

## Files

```
factory/profile.md                    repo profile: stack, test cmd, conventions, skills_dir, max_parallel
factory/board.json                    durable local state (written only by F; the dashboard reads it)
factory/events.jsonl                  append-only log of every state change (F)
factory/metrics.json                  F metrics output (the dashboard reads it)
factory/run.lock/                     one scheduler at a time (F lock run)
factory/backlog.md                    local mirror of ready tickets (you write it)
factory/plans/<slug>/decisions.md     grilling output (you)        — binding for planner/spec-writer
factory/plans/<slug>/plan.md          planner: ticket breakdown
factory/jobs/<id>/ticket.md           copy of the GitHub issue body (you)
factory/jobs/<id>/spec.md             spec-writer
factory/jobs/<id>/ux-design.md           ux-designer: the design contract (first line UX-DESIGN: READY|CONFLICT|OPEN QUESTIONS)
factory/jobs/<id>/ux-design.html         ux-designer: static mockup (illustration only)
factory/jobs/<id>/ux-design-system.md    ux-designer: proposed UX design system (ux-design-system job only)
factory/jobs/<id>/ux-design/             ux-designer: shots/, issue-comment.md, round-<D>/ history; you: feedback-<D>.md
factory/jobs/<id>/build.md            builder
factory/jobs/<id>/round-N/tests.txt                         you: the round's test run (cmd, sha, exit code, output tail)
factory/jobs/<id>/round-N/{diff.patch,diffstat.txt,files.txt,log.txt,fix-diff.patch}  you: the change at the round's sha
factory/jobs/<id>/round-N/review-{security,code,adversary}.md         reviewers
factory/jobs/<id>/round-N/adversary/                        reviewer-adversary: throwaway repro scripts
factory/jobs/<id>/round-N/ux-test.md                        ux-tester (you write it only for SKIPPED)
factory/jobs/<id>/round-N/evidence/                         ux-tester: before/ after/ video/ traces, pr-comment.md
factory/jobs/<id>/round-N/ux/                               ux-tester: throwaway scripts, server logs
factory/jobs/<id>/round-N/ci.md                             you: why CI failed (CI gate)
factory/jobs/<id>/round-N/human-note.md                     you (rework only)
factory/plans/<slug>/epic-check.md                          epic check (reviewer-adversary, epic mode)
factory/ux.lock/                                            single-instance UX-test lock (F lock ux)
factory/.ux-tools/                                          Playwright install for ux-tester (setup)
factory/jobs/<id>/preflight.txt                             F preflight: facts the approver trusts (head, CI, verdicts, mode)
factory/jobs/<id>/decision.md                               approver
docs/adr/NNNN-slug.md, CONTEXT.md     in the repo, via a docs PR
```

## board.json

Shape (written by `F`; shown so you can read it — `F show <id>` prints one job plus `roundsLeft`):

```json
{ "halt": "",                              // non-empty = andon cord pulled (reason)
  "repo": "owner/name",                    // set by `F repo` at setup; the dashboard links issues/PRs with it
  "jobs": [ {
  "id": "42-rate-limiting", "title": "Rate limiting on the API",   // id = <issue>-<slug>
  "plan": "api-hardening", "ticket": "T3",
  "issue": 42, "epic": 40, "epicBase": "<main sha when the epic was published>", "pr": 57,
  "blockedBy": ["41-token-store"],         // job ids; mirrors the issue's native blocked-by links
  "branch": "factory/42-rate-limiting",
  "base": "main",                          // or the blocker's branch when stacked
  "stage": "review",   // blocked | spec | ux-design | ux-design-review | build | review | ux-queue | ux-test | approve | pr-open | merged | needs-human | closed
  "uxDesignNeed": "yes",  // "" undecided | no | yes | waived (human); only tightens via `F set`
  "uxDesignSystem": false, // this job creates the UX design system; other UI jobs wait for its merge
  "screens": ["/settings"], "uxDesignRound": 1,
  "uxDesignApproval": { "spec": "<sha256>", "ux-design": "<sha256>", "round": 1, "verdict": "READY", "at": "…", "artifactVersion": "<v>" },
  "uxDesignArtifact": { "slug": "<uuid>", "url": "https://claude.ai/…", "version": "<v>", "at": "…" },  // null = not published as an artifact
  // board level: "uxDesignSystemArtifact": { … same shape … } — the repo's one ux-design-system artifact
  "round": 2, "roundBase": 0,              // roundBase: round count at the last human rework
  "sha": "<head the current round reviews>", "approvedSha": "",
  "reviews": { "security": "CHANGES", "code": "PASS", "adversary": "CHANGES" },
  "rounds": [ { "n": 1, "sha": "…", "prevSha": "", "mode": "full", "tests": "PASS",
                "reviews": { "security": "PASS", "code": "PASS", "adversary": "PASS" },
                "uxTest": "CHANGES" } ],   // uxTest: queued | running | PASS | CHANGES | SKIPPED | BLOCKED (absent = not reached)
                           // also per round: ci: PASS | FAILED | flaky | none, ciReason, ciRerun: "<sha>"
  "uiImpact": true, "uxQueuedAt": "",
  "risk": [],          // changed files matching risk_globs → human approval required
  "noCi": false,       // PR has no checks → human approval required unless no_ci: allow
  "headCi": { "sha": "<PR head>", "result": "PASS", "reason": "", "rerun": false },  // last CI gate result (F ci); round-start needs it green at its sha
  "ciFixes": 0,        // CI failures before the current round opened (3 allowed, then flag)
  "decision": null,    // APPROVE | ESCALATE | null
  "humanApproved": false,
  "note": "", "updated": "2026-11-04T12:00:00Z"
} ] }
```

## Commands

### `setup` (also run automatically when `factory/profile.md` is missing)

1. **GitHub is required.** Run `gh auth status` and `gh repo view --json nameWithOwner,defaultBranchRef`.
   Read `gh --version`: UX-test evidence uses `gh pr comment --attach` (gh ≥ 2.99.0). Older → tell
   the user `brew upgrade gh` (or their package manager); not fatal — evidence then falls back to
   the evidence branch (see UX test).
   No `gh`, not logged in, or no GitHub remote → stop and tell the user exactly what to fix.
   **Branch protection.** `gh api repos/<repo>/branches/main/protection` and
   `gh api repos/<repo>/rules/branches/main`: neither returns rules → `main_protected: no`; tell
   the user once that the hook is only a guardrail and recommend protecting `main` (require PRs
   and status checks). Never change protection yourself.
   **CI.** No `.github/workflows/` (and no other CI config) → ask (AskUserQuestion): every job
   waits for a human approve (`no_ci: human`, recommended) / merge on agent-run tests alone
   (`no_ci: allow`).
   Git: if not a repo, `git init -b main`. If the repo has **zero commits**, make the bootstrap
   commit and (after the user supplies/creates the GitHub remote) push `main` — the only direct
   push the factory ever does. Otherwise ensure branch `main` exists and the main checkout is
   clean outside `factory/`; other dirt → ask the user to commit/stash first.
2. Scaffold (skip files that already exist — never overwrite project state):
   - copy `${CLAUDE_PLUGIN_ROOT}/skills/factory/templates/{dashboard.html,board.json,backlog.md,README.md}`
     into `factory/`, and `mkdir -p factory/jobs factory/plans`; run `F repo <nameWithOwner>`
     (from step 1's `gh repo view`, so the dashboard links issues and PRs) and `F validate`
     (a board from an older plugin version with `NNN-` ids: finish or close those jobs first);
   - append `factory/` and `.worktrees/` to `.git/info/exclude` if missing (local-only, no commit);
   - create the labels (idempotent, `gh label create <name> --force`): `factory`, `epic`,
     `ready`, `blocked`, `in-progress`, `factory-approved`, `needs-human-review`, and the design
     labels `needs-ux-design`, `ux-design-review`, `ux-design-approved`;
   - `dashboard.html` is refreshed from the template on every setup (it holds no state);
   - offer (AskUserQuestion) a `.claude/settings.json` that prompts teammates to install this
     plugin. If accepted, ship it as a PR from branch `factory/setup` and **flag it for human
     review** (it is config) — never commit it to `main`.
3. Skills dir is the bundled library: `${CLAUDE_SKILL_DIR}/library` (resolve to an absolute path).
   Check it has `grilling`, `grill-with-docs`, `to-spec`, `implement`, `tdd`, `code-review`,
   `to-tickets`, `domain-modeling`, `plain-writing`. Missing → the plugin install is broken; stop and say so.
4. Inspect the repo (manifest files, test dirs, lint configs, README/CONTRIBUTING/CLAUDE.md,
   CONTEXT.md, docs/adr) and write `factory/profile.md`:
   ```
   # Repo profile
   skills_dir: <abs path from step 3>
   repo: <owner/name>
   stack: <language/framework, or "undecided" if no app code yet>
   install: <cmd or none>
   test: <cmd, or "undecided">
   lint: <cmd or none>
   has_ui: <yes|no|undecided>
   ux_design_system: <paths/URLs of the UX design system, or none>   # read by ux-designer, builder, reviewer-code
   max_parallel: 3
   main_protected: <yes|no>
   no_ci: <human|allow>             # what a PR with no checks needs: a human approve, or nothing
   risk_globs: <git pathspec globs whose change always needs a human, comma-separated; default
               .github/**, **/Dockerfile*, **/docker-compose*.yml, deploy/**, infra/**, **/*.tf,
               **/migrations/**, **/auth/**, **/.env*, plus this repo's own auth/payment/secret paths>
   # UX testing (only when has_ui: yes; otherwise all "none")
   ui_globs: <git pathspec globs that are UI, comma-separated, e.g. src/**/*.tsx, **/*.css, public/**, templates/**>
   ui_global: <files whose change can affect every screen, e.g. package.json, vite.config.*, tailwind.config.*, src/index.css, src/main.tsx>
   dev_start: <cmd run in the worktree root to serve the app, e.g. npm run dev -- --port 5173 --strictPort>
   dev_stop: <cmd or none>          # e.g. docker compose down; the process group is always killed too
   dev_cleanup: <cmd or none>       # run from repo root with the job id appended, once the job is merged or closed; e.g. remove the job's Docker images
   dev_url: <base URL, e.g. http://localhost:5173>
   dev_ready: <URL that answers when the app is up, default dev_url>
   dev_port: <port>
   dev_env: <VAR=value … or none>   # non-secret only
   # Optional persistent baseline for the "before" run (omit to use a throwaway base worktree + dev_start).
   # baseline_url REMOTE (staging etc.) → used as-is, no setup, baseline_start not needed. LOCAL → baseline_start required.
   baseline_start: <local baselines only; cmd, run from repo root: fetch latest origin/<base>, rebuild + (re)start the baseline app, exit 0 when ready; e.g. a script around docker compose up -d --build>
   baseline_stop: <cmd or none>     # default none: baseline is left running
   baseline_url: <e.g. http://localhost:3000>
   baseline_ready: <URL, default baseline_url>
   baseline_timeout: <seconds, default 600>
   ux_login: <steps to sign in using env var NAMES for credentials, or none>
   ux_tools: <abs path>/factory/.ux-tools (playwright <version>)
   conventions: <bullets: layout, naming, test style, standards docs found>
   ```
   **UX testing fields** (when `has_ui: yes`): detect `dev_start`/`dev_url`/`dev_port` from
   `package.json` scripts, `Makefile`, `Procfile`, `docker-compose.yml`, framework defaults; pin the
   port (`--strictPort` or equivalent) so a busy port fails rather than silently moving. Derive
   `ui_globs`/`ui_global` from the stack's layout. Show the detected block and confirm or correct it
   with the user (AskUserQuestion) — a wrong start command blocks every UI job. Login needed → ask
   for the steps and the env var **names** (never the values). Then install the browser tools
   (once; re-run on plugin update): `mkdir -p factory/.ux-tools && npm --prefix factory/.ux-tools
   install playwright && npx --prefix factory/.ux-tools playwright install chromium`, and record
   the installed version. If the repo already runs a deployed/compose baseline (docker-compose with
   the app on fixed ports), offer to write `baseline_*` (a small script that fetches `origin/<base>`
   and rebuilds it) so the "before" screenshots always come from the latest base, not a stale deploy.
   No Node → say so; UI jobs will be `BLOCKED` until it is fixed.
   `risk_globs`: start from the default, add what this repo's layout calls for, and confirm the
   list with the user in the same question.
   **UX design system** (when `has_ui: yes`): look for `docs/ux-design-system.md`, `docs/design-system*`, token/theme files
   (`tokens.*`, `theme.*`, `tailwind.config.*`, CSS custom-property files), a component library in
   the manifest (MUI, Chakra, Radix, shadcn, Ant, a workspace UI package) and Storybook
   (`.storybook/`). Show what you found in the same question; the user may add paths or a URL
   (Figma, Storybook, a guide). Nothing → `ux_design_system: none` (the first UI work creates one).
   Empty repo → `stack: undecided`; the grilling picks the stack, the first ticket scaffolds it,
   and you re-run setup after that ticket merges. Re-run setup after a plugin update.

### Grill (used by `plan` and `<feature>`)

Before any spec or ticket exists, run the `grill-with-docs` skill **yourself, interactively**
(`${CLAUDE_SKILL_DIR}/library/grill-with-docs/SKILL.md`, which uses `grilling` and
`domain-modeling`). Slug = kebab of the epic/feature (≤4 words).

1. Explore the repo first; ask only what the code and research can't answer; one question at a
   time with your recommended answer (AskUserQuestion is fine).
2. Write `factory/plans/<slug>/decisions.md` as you go. Draft ADRs (`docs/adr/NNNN-…md`) and
   `CONTEXT.md` glossary entries in a docs worktree:
   `git worktree add .worktrees/docs-<slug> -b factory/docs-<slug> main`.
3. When the user confirms the decision list, ship the docs: commit in that worktree, `git push
   -u origin factory/docs-<slug>`, `gh pr create --base main` titled `docs: ADRs for <slug>`.
   Then merge it (`gh pr merge <n> --squash --delete-branch --match-head-commit <its headRefOid>`)
   **only if** the diff touches nothing but `docs/adr/**` and `CONTEXT.md` and checks are green; otherwise flag it and tell the user to merge PR #N,
   then re-run. Do not start planning/jobs until the docs PR is merged (or there are no docs).
   Remove the docs worktree afterwards.

### `plan <epic>` — grill → breakdown → GitHub

1. Ensure setup. Run **Grill**.
2. Spawn `planner` (name it `planner-<slug>`): `Epic: "<epic>". Decisions: factory/plans/<slug>/decisions.md. Write factory/plans/<slug>/plan.md.`
   Reply `OPEN QUESTIONS` → grill the user on exactly those (append to decisions.md), then
   `SendMessage` the planner to continue.
3. Show the breakdown as a numbered list (title · blocked by · ACs count) and mark which tickets
   are independent (will run in parallel). Ask (AskUserQuestion): approve / too coarse / too
   fine / change dependencies. Feedback → `SendMessage` the planner; repeat.
4. **Publish to GitHub** on approval (blockers first, so you have real issue numbers):
   - Epic: `gh issue create --label factory,epic --title "Epic: <epic>"` with a body of the
     decisions summary (each D<n> one line, ADR links) and a task list `- [ ] #N` filled in
     after the tickets exist. With 2 or more tickets, add a Mermaid `flowchart` of the ticket
     dependencies (`#N` nodes, blocker → blocked) in the same edit.
   - Each ticket: `gh issue create --label factory,ready|blocked` (use `blocked` if it has
     blockers; add `needs-ux-design` when the plan says `UI: yes`), title = ticket title, body =
     the to-tickets template (`## Parent #<epic>`, `## What to build`, `## Acceptance criteria`,
     `## Decisions`, `## Blocked by` as `- #N`/`None - can start immediately`) plus, for UI
     tickets, a line `UX design: required — screens: <Screens>`.
   - Link each ticket as a sub-issue of the epic and set native dependencies:
     `ID=$(gh api repos/<repo>/issues/<N> --jq .id)`;
     `gh api -X POST repos/<repo>/issues/<epic>/sub_issues -F sub_issue_id=$ID`;
     `gh api -X POST repos/<repo>/issues/<ticket>/dependencies/blocked_by -F issue_id=<blocker's ID>`.
     If an endpoint 404s/422s (older GitHub plan), keep the `## Blocked by` body line as the
     only record, say so in the epic, and read dependencies from board.json instead.
5. Add one board entry per ticket with `F add` — id = `<issue>-<slug>` (the ticket's issue
   number + kebab title, ≤4 words), `--epic <epic>`, `--epic-base $(git rev-parse origin/main)`,
   `--blocked-by` the blockers' job ids; for a `UI: yes` ticket also
   `F set <id> uxDesignNeed=yes screens=<Screens>` (T0 UX design system: `uxDesignSystem=true uxDesignNeed=yes`).
   Stage is `blocked` (meaning "not started yet"; with no
   blockers it is simply queued and the scheduler promotes it). Append to `factory/backlog.md`: `- [ ] #<N> <title> {plan: <slug>#T<n>, after: #a,#b}`.
6. Report: epic #, N tickets, which start immediately in parallel. Then run **`run`**.

### `<feature>` — one feature, no epic

Run **Grill**, then treat it as a one-ticket plan. Create the GitHub issue first (label
`factory,in-progress`, body = the decisions summary) — its number makes the job id
`<issue>-<slug>`, unique across every clone; `F add` it (`--plan <slug>`, so the Spec step
finds `factory/plans/<slug>/decisions.md`). If the grilling showed it changes UI, add the
`needs-ux-design` label and `F set <id> uxDesignNeed=yes`. Then run `run`: the Spec step replaces
the issue body with spec.md. No epic, no dependencies.

### `issue <N>` — import an existing GitHub issue

Use an issue that already exists as the job's issue. Create no new issue. Keep every word the
human wrote on it.

1. Ensure setup. Read the issue: `gh issue view <N> --json number,title,body,state,labels,comments,url`.
2. **Refuse** when the issue is closed, or `F show` already has a live job (not `merged`/`closed`)
   with issue `<N>`: point the user to `run` / `rework`. (`F add` refuses that case too.)
3. **Ask, then go on.** If the issue has the `in-progress` label or a linked open PR
   (`gh pr list --state open --search "#<N>"`, plus the issue's closing PR references), tell the
   user what you found. Ask (AskUserQuestion): proceed / cancel. On proceed, the factory makes its
   own branch and PR. It never touches the existing PR.
4. Job id `<id>` = `<N>-<slug>`, slug = kebab of the issue title (≤4 words). If `F show` already
   has that id (an old `merged`/`closed` job of this issue), add `-r2`, `-r3`, … until it is free.
   The plan dir is the whole job id, `factory/plans/<id>/`, so two issues with the same title never
   share a decisions.md, and the docs branch is `factory/docs-<id>`.
5. Dependencies, before any grilling: read the issue's native "blocked by" links. Blockers that are
   board jobs go to `--blocked-by`. An open blocker that is not a board job → tell the user and
   ask: wait for it (stop here; nothing is labelled or written) / ignore it.
6. Run **Grill**, seeded from the issue, with `<id>` as its slug. Before the first question, write
   `factory/plans/<id>/decisions.md` with `Source: #<N>` and the issue's own statements and
   acceptance criteria (body and comments) as draft decisions. Ask only what the issue, its
   comments and the code leave open: a complete issue gets one short confirmation round; an empty
   or one-line body gets a full grill. The docs-PR rule of Grill applies unchanged.
7. Labels, only now: `gh issue edit <N> --add-label factory,in-progress`. If the grilling showed it
   changes UI, add `needs-ux-design`.
8. `F add --id <id> --title '<issue title>' --issue <N> --plan <id> --imported [--blocked-by …]`
   (the title is free text: quote it as the **F** rules say). For a UI change, `F set <id>
   uxDesignNeed=yes`. Then run `run`. The Spec step appends the spec to the issue body; it never
   replaces the human's text.

### `run` (alias `next`) — the scheduler

**Run lock first.** `F lock run acquire --owner "<session label you pick once, e.g. run-<ISO time>>"`.
Exit 6 (`HELD`) → another session is running the factory here: stop and say who and since when
(unless you acquired it earlier in this very conversation — then carry on). Exit 5 (`STALE`, no
activity for 2 h) → tell the user, and on their say-so `F lock run release --force` and retry.
Release it (`F lock run release`) whenever `run` ends, including on errors. `approve` and
`rework` take the same lock.

Repeat until nothing is runnable or in flight (`next` = at most one new job):

1. **Sync.** Read GitHub: for each non-merged job, `gh issue view`, `gh pr view` (state, checks,
   base, `headRefOid`) and the issue's blocked-by links. A PR a human merged → `F transition <id>
   merged --external`; closed unmerged → `closed --external` (its dependents wait; say so in the
   report). Either way, run `<dev_cleanup> <id>` if set. Run `git fetch origin` and `git -C <main checkout> pull --ff-only`.
   **Andon cord.** `gh api repos/<repo>/commits/main/check-runs --jq '.check_runs[] |
   select(.conclusion=="failure" or .conclusion=="timed_out") | .name'`: any → `F halt set "main is
   red: <checks>"` and tell the user; none and a halt is set → `F halt clear`. While halted nothing
   is promoted or merged (`F ready` and `F merge-check` refuse); jobs in flight keep going up to
   `pr-open`. Never try to fix `main` yourself.
   **Stuck.** `F stuck --minutes 60`: for each job listed, check its agent is still running; one
   that died → re-spawn that step once, then flag "stuck in <stage>".
2. **Promote.** `F ready --max-parallel <max_parallel>`. For each `start`/`stack` line create
   the workspace and start it (`F transition <id> spec`, and `F set <id> base=<base>` when stacked):
   `git worktree add .worktrees/<id> -b factory/<id> <base>` where `<base>` is `main`, or for a
   stacked job `factory/<blocker-id>` (set `base` on the board). Set the issue label `in-progress`,
   remove `ready`/`blocked`. A job re-promoted after waiting for a design (its worktree and
   spec.md exist, `uxDesignNeed` is set) skips the worktree and the Spec step: go to **UX design**.
3. **Drive every active job one step**, and **issue the Agent calls for all jobs that need one in
   a single message** so independent tickets truly run in parallel. As each agent returns,
   advance only that job; others keep going. Each job's steps:

   **Spec.** (stage `spec`, set by Promote.) Write the issue body, without the factory block (the text from `<!-- factory:spec:start -->` to `<!-- factory:spec:end -->`, markers included), to `factory/jobs/<id>/ticket.md`. Spawn
   `spec-writer`: `Job <id>. Decisions: factory/plans/<slug>/decisions.md. Ticket: factory/jobs/<id>/ticket.md (GitHub #<N>). Write factory/jobs/<id>/spec.md.`
   - `OPEN QUESTIONS` in spec.md → pause **that job only**, grill the user on them (append to
     decisions.md, ADR if warranted via a docs PR), re-run the spec-writer.
   - No `## Acceptance Criteria` otherwise → flag.
   - Post spec.md on the issue as a comment starting `<!-- factory:spec -->` (edit the same
     comment on re-runs). For a single `<feature>` job (not imported), also make it the issue body. For an
     **imported** job (`F show <id>` has `imported: true`), never replace the body: append
     spec.md to it inside a block — `<!-- factory:spec:start -->`, `## Factory spec`, spec.md,
     `<!-- factory:spec:end -->` (an empty body gets just the block). On a re-run,
     replace only the text between the markers; every byte outside them stays.
   - *Design needed?* Read the issue's labels **now, once** (`gh issue view <N> --json labels`).
     `uxDesignNeed=yes` when spec.md says `UI: yes` **or** the issue has `needs-ux-design`;
     otherwise `no`. `F set <id> uxDesignNeed=<yes|no>` (refused when it would loosen an earlier
     `yes` — keep the stricter value) and, for yes, `F set <id> screens=<spec's Screens:>` and add
     `needs-ux-design` if missing. Labels are never read again: adding the label can only add the
     gate; removing it never skips it (only `ux-design-waive` does). Profile `ux_design_system: none`
     and no other job has `uxDesignSystem: true` → `F set <id> uxDesignSystem=true` (this job creates
     it). yes → **UX design**; no/waived → **Build**.

   **UX design.** (UI jobs.) `F transition <id> ux-design`. Refused because another job is designing
   the same screen or the UX design system is not merged → `F transition <id> blocked --note
   "design waits on <job>"`; `F ready` restarts it (Promote) when that settles. Remove the
   `ux-design-review` / `ux-design-approved` labels if present. Run `F ux-design-peers <id>`. Spawn
   `ux-designer` named `ux-designer-<id>`:
   `Job <id>, UX design round <uxDesignRound>, repo <owner/name>, issue #<N>. Spec: factory/jobs/<id>/spec.md. UX design system job: <yes|no>. UX design system artifact: <url, or none>. UX design peers: <ux-design-peers lines, or none>. Write factory/jobs/<id>/ux-design.md, ux-design.html and ux-design/ (shots, issue-comment.md).`
   - `F verdict factory/jobs/<id>/ux-design.md --kind ux-design`: `OPEN QUESTIONS` → pause this job,
     grill the user on them (append to decisions.md), then `SendMessage` `ux-designer-<id>`
     (`Answers are in decisions.md: re-design.`). Exit 4 → re-spawn once, then flag.
   - `READY` or `CONFLICT` → `F transition <id> ux-design-review` and **UX design review**.

   **UX design review** (stage `ux-design-review`: waiting on the user — it holds no parallel slot and
   is never "stuck"; other jobs keep going).
   1. *Publish the mockup* — **UX design artifact** (below) for `ux-design.html`; for a ux-design-system
      job also for `ux-design-system.html` as owner `ux-design-system`. Its URL replaces
      `{{DESIGN_HTML_URL}}` in `ux-design/issue-comment.md`.
   2. *Publish on the issue* (GitHub is the record; `factory/` is local). Put the binding marker
      as the comment's second line:
      `<!-- factory:ux-design-artifact repo=<owner/name> issue=<N> job=<id> slug=<uuid|none> version=<v> -->`
      (`slug=none` when it fell back to the evidence branch). Then from `factory/jobs/<id>/ux-design/`
      run `gh issue comment <N> --body-file issue-comment.md --attach <each shots/*.png it
      references>` (images only; ≤ 50). Upload fails → link the shots from the evidence branch.
      Add label `ux-design-review`.
   3. *Tell the user* in one line: design round D for #N is ready (READY or CONFLICT with whom), the
      issue link, and the two commands. Do not wait: continue the loop. If nothing else is in
      flight, end `run` and list every design waiting for review.
   4. The user's answer arrives as `ux-design-approve` or `ux-design-rework` (below). A `CONFLICT`
      design: name the peer job; if the user approves it, the peer's approved design is now
      inconsistent — tell the user and offer `ux-design-rework <peer> "<align with <id>>"`.

   **UX design artifact** (`publish_design(owner, file)`; owner = the job id, or `ux-design-system`).
   One artifact per ticket and one per repo for the UX design system; rounds are versions of it,
   never new artifacts. You publish (agents have no artifact tools).
   1. *Read the file whole* before publishing it (an agent wrote it): it must start
      `<!DOCTYPE html>`, carry the five `factory:*` meta tags with this repo, issue, job (or
      `ux-design-system`) and round, and hold no secrets, tokens or real customer data. Wrong →
      `SendMessage` the designer to fix it; never publish it as is.
   2. *Find the binding* — only by slug, never by searching titles: the board
      (`uxDesignArtifact` / `uxDesignSystemArtifact`); else the newest `factory:ux-design-artifact`
      marker for this owner in the issue's comments (`gh issue view <N> --json comments`; for
      the UX design system, the ux-design-system job's issue) — then `F ux-design-artifact` it; else none.
   3. *Check before you write.* With a binding, `get_artifact <slug>` (version, `read` mode) and
      `read_artifact <slug>`: its `factory:repo`, `factory:issue` and `factory:job` meta must
      equal this owner's. Missing or different → do not publish; **flag** "design artifact <slug>
      is bound to something else" (`F ux-design-artifact … --rebind "<why>"` only on the user's word).
      Deleted or unreadable → create a new one and rebind with that reason.
   4. *Publish.* Call the artifacts `guide` (topic `pages`) once per session first. New →
      `publish_files` with `{as: index.html, path: <abs path of the file>}`, title
      `[<owner/name>#<N>] <job title> — UX design` (UX design system: `[<owner/name>] UX design system`),
      icon `layout`, label `ux design round <D>`. Existing → `publish_files` with `slug`,
      `base_version` = the live version, `shared_live` = its `read` mode when that is `users`, `org`
      or `public`, label `ux design round <D>`; omit title. A conflict → re-read and retry once.
   5. *Record.* `F ux-design-artifact <owner> --slug <slug> --url <url> --version <new version>`
      (refused = the slug belongs to another owner: **flag**, never force). First publish → tell
      the user once: the artifact is private to them; share it from its page with the reviewers.
   6. *No artifact tools* (an unattended run, or the server is down) → **fallback**: push the file
      to the orphan `factory-evidence` branch at `<owner>/design-<D>/` (as for UX evidence), link
      `https://github.com/<repo>/blob/<commit-sha>/<owner>/design-<D>/ux-design.html` (GitHub shows it
      as source; reviewers download it), and use `slug=none` in the issue marker. The next round
      with artifact tools creates the artifact.

   **Build.** `F transition <id> build` (refused for a UI job without an approved design that
   still matches spec.md and ux-design.md — go back to **UX design**). Spawn `builder` named `builder-<id>`: `Job <id>. Branch factory/<id>, worktree .worktrees/<id>, Base branch <base>, issue #<N>. Read factory/jobs/<id>/spec.md, build it in the worktree, push, open the PR against <base>, write factory/jobs/<id>/build.md.`
   Record the PR number (`F set <id> pr=<n>`). Builder reports a push/PR failure → flag.
   - Reply `SPEC-GAP: n` (build.md starts with `## SPEC GAP`): the spec is wrong or silent on
     something material and the builder stopped instead of guessing. `F transition <id> spec`,
     grill the user on exactly those points (append to decisions.md; ADR via a docs PR if
     warranted), re-run the spec-writer, update the spec comment, `F transition <id> build`, then
     `SendMessage` `builder-<id>`: `Spec updated for your SPEC GAP: re-read spec.md and continue.`
     A second SPEC-GAP on the same point → flag. A changed spec.md invalidates an approved
     design: `F transition <id> build` refuses, so go to **UX design** (`F transition <id> ux-design`).
   - Reply `UX-DESIGN-GAP: n` (build.md starts with `## UX DESIGN GAP`): the approved design can't be
     built as written. `F transition <id> ux-design`, write the gap to
     `factory/jobs/<id>/ux-design/feedback-<uxDesignRound-1>.md`, run **UX design** (resume
     `ux-designer-<id>`: `The builder hit a UX DESIGN GAP: factory/jobs/<id>/build.md. Re-design.`), then
     **UX design review**. After approval, `F transition <id> build` and `SendMessage` `builder-<id>`:
     `Design updated for your UX DESIGN GAP: re-read ux-design.md and continue.` A second UX-DESIGN-GAP on the
     same point → flag.

   **Review round N** (start N=1; until `F round-start` opens it, N = the job's `round` + 1).
   1. *Pin, then CI first.* `SHA=$(git -C .worktrees/<id> rev-parse HEAD)`; it must equal the PR's
      `headRefOid` (unpushed work → tell the builder to push). `mkdir -p factory/jobs/<id>/round-N`.
      No rounds left (`F show <id>` → `roundsLeft` 0) → **flag** now ("review rounds exhausted", or
      the reason the step that sent you here gives) — do not wait for CI.
      *Conflicts first* (cheaper than a round of reviewers on code that can't merge):
      `git fetch origin && F conflicts <id> --base origin/<base> --head factory/<id>` — exit 11/12
      → the **CI gate**'s conflict path (step 5) instead of the steps below.
      Job in `approve` or `pr-open` (its head moved after review, or a restack changed the patch)
      → `F transition <id> build` and remove `factory-approved` first: that approval was for
      another commit, and the pre-round paths below assume `build`.
      *Then the **CI gate** at `$SHA`, before the round opens:* reviewers never start on a red
      head, and a CI failure fixed here uses no review round. Pending → the job waits in `build`
      (other jobs keep moving). Failing → the gate sends it to the builder; start this step again
      at the new head, same N.
      Gate passed → `F round-start <id> --sha $SHA` (it refuses, exit 2, without a green `F ci` at
      `$SHA`) — it prints the
      mode: **full** (round 1, and the first round after a rework, restack or rebase) or **delta**
      (the fix diff `<prevSha>..<sha>` only). Exit 3 → **flag** "review rounds exhausted".
   2. *Tests, once.* Run the profile's `test` command in `.worktrees/<id>` yourself and write
      `round-N/tests.txt`: the command, `sha`, `exit: <code>`, last ~40 lines of output.
      `F round-set <id> tests=PASS|FAILED`. Red → no reviewers: `F transition <id> build`,
      `SendMessage` `builder-<id>`: `Round N: tests are red at <sha> — factory/jobs/<id>/round-N/tests.txt. Fix, commit, push, update build.md ("Round N fixes").`
      Then round N+1. (Reviewers read tests.txt instead of each running the suite in the same tree.)
   3. *Inputs, once, and adversary workspace.* Write the change into the round folder so no reviewer
      recomputes it; line 1 of each file is `head <sha>`, the rest is the command's output:
      `diff.patch` = `git diff <base>...$SHA`, `diffstat.txt` = `git diff --stat <base>...$SHA`
      with line 2 `small-change: yes|no` (below),
      `files.txt` = `git diff --name-only <base>...$SHA`, `log.txt` = `git log --reverse --stat
      <base>..$SHA`, and in delta mode `fix-diff.patch` = `git diff <prevSha>..$SHA`.
      **Small change** (full mode only; always `no` in delta): from `git diff --numstat <base>...$SHA`,
      added + deleted lines sum to under 30, no binary row (`-`), no rename row (` => `), and spec.md's
      `## Acceptance Criteria` has at most 2 criteria. It lowers the adversary's attack floor.
      Then `git worktree add --detach .worktrees/<id>-adv $SHA` — the adversary
      executes code there, so its runs never collide with anyone else's. Remove it
      (`git worktree remove --force .worktrees/<id>-adv`) when the round's reviews are all in.
   4. *Review.* Spawn **all three reviewers (`reviewer-security`, `reviewer-code`,
      `reviewer-adversary`) in one message**, each with:
      `Job <id>. Branch factory/<id>, worktree .worktrees/<id>, Base branch <base>. Round folder factory/jobs/<id>/round-N/. Mode: <full|delta>. Head <sha>. Previous round head <prevSha|none>. Tests: round-N/tests.txt. Write your review there.`
      (adversary: also `Attack worktree .worktrees/<id>-adv. Small change: <yes|no>. Last full round: <n>.`
      — the highest round on the board with mode `full`, this round included)
      As each returns, `F review <id> <reviewer> --file factory/jobs/<id>/round-N/review-<reviewer>.md`.
      **WAIT FOR ALL three** — never message the builder mid-round. Exit 4 (missing file or a first
      line that isn't `VERDICT: PASS`/`VERDICT: CHANGES`) → re-spawn just that reviewer once; still
      bad → `F review <id> <reviewer> --verdict CHANGES`.
      The adversary is the reviewer that tries to *break* the change: it reads only spec.md and the
      diff (never build.md or the other reviews), and every blocker it raises carries a repro command.
   5. *Publish.* One PR comment per round starting `<!-- factory:round-N -->`: head sha, mode,
      tests, the three verdicts with their one-line summaries, and every `[blocker]` line. This is
      the durable record of the round — the review files themselves stay local.
   6. *Route.*
      - Any CHANGES (a round opened under 0.9.x can still hold a `ux` verdict — a `ux` CHANGES
        counts, and `F transition <id> approve` refuses it) → `F transition <id> build`, `SendMessage` `builder-<id>`:
        `Round N reviews are in factory/jobs/<id>/round-N/. Fix every [blocker], re-run tests, commit, push, update build.md ("Round N fixes").`
        (If it can't be resumed, spawn a fresh `builder` named `builder-<id>` with the same message
        plus "read build.md for your previous work".) Then **Base moved** for its dependents, then
        review round N+1 (`F round-start` refusing with exit 3 → **flag** "reviews still CHANGES
        after N rounds").
      - All three PASS → **UX test**.

   **Base moved** (`base_moved(job)` — run whenever a job that others are stacked on gets a new
   tip: a review/UX/CI/conflict fix, a rework, a restack). For each line of `F dependents <id>`,
   once that dependent's current agent step has returned:
   - in `spec` (nothing built yet): `git -C .worktrees/<dep> rebase factory/<id>` yourself;
   - in `needs-human`: leave it, add to its PR comment that its base moved;
   - otherwise: `F transition <dep> build` (if not already there), `SendMessage` its builder
     `Base changed: rebase onto factory/<id>, re-run tests, push --force-with-lease --force-if-includes origin factory/<dep>, note it in build.md`
     (fresh builder if it can't be resumed); its next review round is `--mode full`. This does
     not reset its round budget (it is not a human rework).

   **UX test** (round N, after all three reviews PASS; the PR is open and review-clean).
   1. *UI-impact?* `uiImpact` is true when spec.md says `UI: yes`, **or**
      `git diff --name-only <base>...factory/<id> -- <each ui_globs and ui_global entry as ':(glob)<g>'>`
      prints anything. `has_ui: no` and spec `UI: no` → false. Not impacting → write
      `factory/jobs/<id>/round-N/ux-test.md` = `VERDICT: SKIPPED` + `not UI-impacting (spec UI: no, no
      file matches ui_globs/ui_global)`, `F round-set <id> uxTest=SKIPPED`, go to **Approve**.
      (`F diff-match --key ui_globs --key ui_global --base <base> --head factory/<id>` runs that
      diff: exit 10 = UI files changed. Record `F set <id> uiImpact=true|false`.)
   2. *Queue.* `F transition <id> ux-queue`, `F round-set <id> uxTest=queued`. Refused because the
      job has no approved design (spec said `UI: no`, but the diff changes UI) → **flag** "UI
      changed without an approved design" with both ways on: `/factory rework <id> "needs a
      design"` (you then `F set <id> uxDesignNeed=yes` before `F rework`, which sends it to design)
      or `/factory ux-design-waive <id> "<reason>"`. **Only one UX test
      runs at a time** (one app on the dev port): a queued job starts only when it is the oldest
      `ux-queue` job (`uxQueuedAt`) and you acquire the lock — `F lock ux acquire --owner "<id>
      round-N"`. Exit 5 (`STALE`, 45 min without activity — a crashed run): `lsof -ti
      tcp:<dev_port>` and tell the user what holds the port (don't kill it), `F lock ux release
      --force`, retry once. Exit 6 (`HELD`) → stay queued and re-check on the
      next scheduler pass (another session's test is running; if nothing else is in flight, end
      this `run` and report the job as queued behind the lock owner). Other jobs keep moving.
   3. *Run.* `F transition <id> ux-test`, `F round-set <id> uxTest=running`. Spawn `ux-tester`:
      `Job <id>. Branch factory/<id>, worktree .worktrees/<id>, Base branch <base>, PR #<pr>. Round folder factory/jobs/<id>/round-N/. Test the running app and write ux-test.md and evidence/ there.`
   4. *Clean up — always, whatever the agent returned.* `lsof -nP -iTCP:<dev_port> -sTCP:LISTEN`:
      still held by a process whose cwd is under `.worktrees/` → kill its process group;
      `git worktree remove --force .worktrees/<id>-base` if it exists. Then `F lock ux release`,
      and immediately start the next queued job.
   5. *Publish evidence* (if `evidence/pr-comment.md` exists, any verdict). From
      `factory/jobs/<id>/round-N/evidence/`, run
      `gh pr comment <pr> --body-file pr-comment.md --attach <f1> --attach <f2> …` with every PNG and
      WebM/MP4 it references (≤ 50 files; drop files > 10 MB and say so in the comment). gh < 2.99 or
      the upload fails → **fallback**: push the evidence to the orphan branch `factory-evidence`
      (worktree `.worktrees/_evidence`: `git fetch origin factory-evidence` and check it out, or
      create it with `git worktree add --detach .worktrees/_evidence && git -C .worktrees/_evidence
      switch --orphan factory-evidence`), copy to `<id>/round-N/`, commit, `git push origin
      factory-evidence` (on reject: `pull --rebase`, retry once), then post `pr-comment.md` with each
      `./…` path rewritten to `https://github.com/<repo>/blob/<commit-sha>/<id>/round-N/<path>?raw=true`.
      This branch never merges anywhere and is kept (audit trail). Both fail → flag "UX evidence not
      published". Evidence never enters the PR's diff.
   6. *Verdict* — `F verdict factory/jobs/<id>/round-N/ux-test.md --kind ux`, then
      `F round-set <id> uxTest=<verdict>`:
      - `PASS` → **Approve**.
      - `CHANGES` and rounds left (`F show <id>` → `roundsLeft` > 0) → `F transition <id> build`, `SendMessage` `builder-<id>`:
        `Round N UX test failed: factory/jobs/<id>/round-N/ux-test.md (screenshots in round-N/evidence/). Fix every [blocker], re-run tests, commit, push, update build.md ("Round N fixes").`
        Then **Base moved**, **Review round N+1** (all three reviewers, delta mode), then UX test again.
      - `CHANGES` and no rounds left → **flag** "UX test still CHANGES after N rounds".
      - `BLOCKED`, missing file, or anything else → re-spawn once only if the file is missing;
        otherwise **flag** "UX test blocked: <reason>" (an untested UI change never merges silently).

   **CI gate** (`ci_gate(job)`, run in step 1 of every **Review round** — before the round opens —
   and again in **Approve** and **Merge**, where the reviewed head is normally still green and the
   gate catches a base that moved). CI failures go back to the builder — a human only sees the
   ones code can't fix. Record every result with `F ci <id> --sha <headRefOid> <result>`: before
   the round opens it uses no review round (it counts against `MAX_CI_FIXES`); on the sha the
   current round reviews it becomes that round's `ci`. `round-N/` below is the round the job is
   in, or the one about to open.
   1. `gh pr checks <pr>` and `gh pr view <pr> --json mergeable,headRefOid`. `headRefOid` must be
      `$SHA` (before the round) or the round's `sha` (after review) — it moved → new commits: back
      to step 1 of the **Review round**.
      `mergeable` is `UNKNOWN` (GitHub has not computed it yet — it is not a conflict) → run
      `sleep 5` and the `gh pr view` once more in this pass (GitHub usually answers in seconds).
      Still `UNKNOWN` → stay in the current stage and re-check next pass, whatever the checks say
      and even with no checks configured; still `UNKNOWN` after 30 min → **flag**
      "PR mergeability unknown > 30 min".
      **No checks configured** → `F ci <id> --sha <sha> none`: with `no_ci: allow` pass (the approver
      notes it); with `no_ci: human` the gate passes but the job cannot merge unattended — after
      the approver decides, **flag** "no CI on this PR — human approval required".
      Pending → stay in the current stage and re-check next pass (flag "CI pending > 30 min" past
      that). All green and `MERGEABLE` → `F ci <id> --sha <sha> PASS`, pass.
   2. *Failing — find out why first.* For each failing check read `gh run view <run-id>
      --log-failed` and **append** one block to `factory/jobs/<id>/round-N/ci.md` — never
      overwrite it: several failures can land in one round folder (up to 3 before the round opens,
      one after review), and the approver checks how each was fixed. Blocks are separated by a
      `---` line; the newest is last:
      ```
      CI: FAILED
      sha: <the failing head>
      <one-line reason: which check failed and why, e.g. "test: tags.spec.ts expects 200, got 500 on empty list">

      ## Failing checks
      - <check name> — <run URL>
      ## Why it failed
      category: code | test | lint | build | ci-config | infra | permissions | conflict
      <2–4 lines: the root cause as far as the log shows it, quoting the decisive error line>
      ## Log excerpt
      <the ~60 lines around the first error from --log-failed>
      ```
      Category: `code`/`test`/`lint`/`build` = the branch's own code is wrong; `ci-config` = only a
      change to `.github/` or other CI config would fix it; `infra` = runner, network, outage, a
      missing service, a timeout with no failing assertion; `permissions` = missing secret, token
      or access.
   3. *Re-run only what a re-run can fix.* Category `infra` and this head SHA was not re-run yet
      (`F show <id>` → `headCi.rerun` is not true at this sha) →
      `gh run rerun <run-id> --failed`, `F ci <id> --sha <sha> rerun`, re-check next pass. Green
      on the re-run → `F ci <id> --sha <sha> flaky`, pass. A deterministic failure (`code`/`test`/
      `lint`/`build`) is never re-run — it goes straight to the builder.
      Otherwise `F ci <id> --sha <sha> FAILED --reason='<one-line reason>'` (with the `=`: a reason
      may start with a dash); board note =
      `CI failed (<category>): <reason>`. Post this block (without the log excerpt) as one PR comment
      starting `<!-- factory:ci round-N -->`, so the PR itself says why it failed.
   4. *Route by category.*
      - `code`/`test`/`lint`/`build`, **before the round opens** → the job is already in `build`
        and no round is used. `SendMessage` `builder-<id>`:
        `Round N CI failed on PR #<pr>: factory/jobs/<id>/round-N/ci.md (<category>: <one-line reason>). Fix the cause, re-run tests locally, commit, push, update build.md ("Round N CI fix").`
        (Can't be resumed → fresh builder as in the review step.) Then **Base moved**, then
        **Review round N** again from step 1 (same N). `F ci` exited 3 (`MAX_CI_FIXES` used) →
        no message: **flag** "CI still failing after 3 fixes (<category>): <reason>".
      - same categories, **after review** (Approve, Merge), and rounds left → `F transition <id> build`
        (this clears an earlier approval — new code needs a fresh one; remove `factory-approved`),
        the same message, **Base moved**, then **Review round N+1** (it starts with this gate),
        UX test, Approve.
      - same categories, after review, and no rounds left → **flag** "CI still failing after N rounds (<category>): <reason>".
      - `ci-config`, `permissions`, or `infra` still failing after its re-run → **flag** "CI failed
        (<category>): <reason>" — the builder must not edit CI config, and can't fix runners or secrets.
   5. *Conflicting* (`mergeable` is `CONFLICTING`, `F conflicts` exit 11/12, or a restack conflict).
      Unless the round's pre-check just ran it, run `git fetch origin && F conflicts <id> --base
      origin/<base> --head factory/<id>` — once per conflict, since it counts them. Append a ci.md block with category `conflict`, the files it printed, and
      `git log --oneline <merge-base>..origin/<base> -- <files>` (the commits on the base that
      collided). Then by exit code:
      - 11 → route as `code` with the message
        `Round N: PR #<pr> conflicts with <base> in <files> — factory/jobs/<id>/round-N/ci.md. Rebase onto origin/<base> and resolve by intent (builder.md "Resolving conflicts"), re-run tests, push --force-with-lease --force-if-includes origin factory/<id>, update build.md ("Round N conflict fix").`
        A rebase rewrites history, so the next round opens with `--mode full` (step 1 as
        usual: the CI gate, then `F round-start … --mode full`), and run
        **Base moved** for its dependents.
      - 12 → **flag** with its reason: a conflict in `risk_globs` is a human's call, and a job that
        keeps conflicting (`> 2`) means the base is churning under it or tickets overlap — re-plan,
        don't loop.

   **Approve.** All three PASS and `uxTest` is `PASS` or `SKIPPED` → `F transition <id> approve`;
   run the **CI gate** and continue only when it passes (the approver must never be the one to
   find red CI).
   *Risk paths (deterministic, before the approver):* `F diff-match --key risk_globs --base <base>
   --head factory/<id>` — exit 10 → `F set <id> risk=<files, comma-separated>`; exit 0 → `F set <id> risk=`.
   *Preflight (deterministic, before the approver):* `F preflight <id> --pr-head <headRefOid>
   --mergeable <mergeable>` (both from the CI gate's `gh pr view`). It writes
   `factory/jobs/<id>/preflight.txt` — the facts the approver trusts instead of re-checking them —
   ending with `forced-human: <reason|none>` and `mode: decide|notes`. Exit 2 → act on its reason:
   head moved → **Review round N+1**; mergeable `UNKNOWN` → stay in `approve` and run the **CI gate**
   again next pass (it flags after 30 min); `CONFLICTING` → the **CI gate**'s conflict path; else **flag**.
   Approver prompt (both modes): `Job <id>. Branch factory/<id>, worktree .worktrees/<id>, Base branch <base>, PR #<pr>, Head <sha>. Rounds 1..N (round N includes ux-test.md). Risk paths: <files|none>. Mode: <decide|notes>. Write factory/jobs/<id>/decision.md.`
   - **`mode: notes`** — risk paths, no CI with `no_ci: human`, a security blocker in some round, or
     a UX design approval that is no longer valid:
     a human decides whatever the approver says, so do not make them wait for it.
     `F decision <id> ESCALATE` and **flag** now with the `forced-human` reason (reason only — an
     older decision.md is stale). Then spawn
     `approver` with `Mode: notes` at effort `medium`; when it returns,
     `F verdict factory/jobs/<id>/decision.md --kind decision` and post decision.md's first two
     lines, `## Checks` and `## Notes for the human` as one PR comment starting
     `<!-- factory:decision -->`. The human must see what the approver found, not only why the
     job was forced to them:
     - `ESCALATE` → `F set <id> 'note=<forced-human reason> · approver ESCALATE: <its first reason>'`.
     - exit 4 (no valid decision.md) → re-spawn the approver once; still bad →
       `F set <id> 'note=<forced-human reason> · approver wrote no valid decision.md'` and say so
       in a PR comment.
   - **`mode: decide`** — spawn `approver` with `Mode: decide`.
     `F verdict factory/jobs/<id>/decision.md --kind decision`, and post decision.md's first two
     lines + `## Checks` as one PR comment starting `<!-- factory:decision -->`:
     - `APPROVE` → `F decision <id> APPROVE --sha <sha>` (refused if commits landed after the
       review → new round), add label `factory-approved`, `F transition <id> pr-open`, then **Merge**.
     - `ESCALATE` or anything else (exit 4) → `F decision <id> ESCALATE`, **flag**, note = the
       approver's first reason.

   **Merge** (a `pr-open` job; re-evaluated on every scheduler pass):
   - PR base ≠ `main` (stacked): wait until the base blocker is `merged`. Then **restack**: in the
     job's worktree `git fetch origin && git rebase --onto origin/main factory/<blocker-id>`
     (squash-merged base: the blocker's branch is gone, so use the blocker's `approvedSha` from the
     board — its pre-merge tip — as the `--onto` upstream); `git push --force-with-lease --force-if-includes origin factory/<id>`; `gh pr edit <pr> --base main`; set
     `base: main`. Rebase conflict → `git rebase --abort`, then the **CI gate**'s conflict path (step 5). If the
     restacked diff's `git patch-id` differs from before the rebase, send the job back to
     **Review round N+1** from step 1 — the **CI gate** at the new head first, then
     `F round-start <id> --sha <new head> --mode full` — then UX test again. Same
     patch-id → the content is exactly what was approved and only the commit ids changed:
     `F repin <id> --sha <new head> --reason "restack, patch-id unchanged"` (the one case where
     an approval follows a commit) and continue. Run **Base moved** for jobs stacked on this one.
   - PR base is `main`: run the **CI gate** again (main may have moved since approval). Pending
     → stay `pr-open`. Passes → `F merge-check <id> --head <headRefOid from gh pr view>` and run
     exactly the command it prints. `merge-check` refuses (head moved since approval, halt, risk,
     no CI, a security blocker in some round, an invalid UX design approval) → act on its reason: head moved → **Review round N+1**; halt → stay `pr-open`;
     otherwise **flag**. GitHub refuses the merge → **flag**.
   - Merged: `F transition <id> merged`; `git worktree remove .worktrees/<id>`; `<dev_cleanup> <id>`
     if set (a failure is reported, not a blocker); ensure the issue is closed
     (`gh issue close <N> --comment "merged in #<pr>"` if GitHub didn't auto-close it); `git -C <main> pull
     --ff-only`; tick the ticket in the epic's task list (`gh issue edit <epic> --body-file …`). If `stack: undecided` was resolved by this job, re-run setup.
     A `uxDesignSystem` job merged → set `ux_design_system: docs/ux-design-system.md` (plus its token
     file) in `factory/profile.md`; UI jobs waiting on it become ready. If the job has an epic and
     `F epic <epic>` says `"done": true` → **Epic check**.

4. Loop back to step 1 whenever any job changed state (a merge can ready new dependents).
5. Finish: `F metrics`, `F lock run release`, then report a table: id · issue · PR · stage ·
   note (`F show`). Name every flagged PR with its reason, what is still waiting on whom, any
   halt, every design waiting in `ux-design-review` (with its issue link), and one line of metrics
   (merged, avg rounds, escalation rate, flaky count, avg design wait).

### Epic check (after an epic's last ticket merges)

Each ticket was verified alone; this verifies them together on `main`.
1. `git -C <main> pull --ff-only`; `git worktree add --detach .worktrees/epic-<epic> origin/main`;
   run the `test` command there → `factory/plans/<slug>/epic-tests.txt`.
2. Spawn `reviewer-adversary` (name `epic-<epic>`): `Epic mode. Epic #<epic>, plan factory/plans/<slug>/plan.md, decisions factory/plans/<slug>/decisions.md. Diff <epicBase>..origin/main. Attack worktree .worktrees/epic-<epic>. Tests: factory/plans/<slug>/epic-tests.txt. Write factory/plans/<slug>/epic-check.md.`
3. Remove the worktree. Post epic-check.md on the epic issue (`<!-- factory:epic-check -->`).
   Tests green and `VERDICT: PASS` → close the epic. Otherwise leave it open, label it
   `needs-human-review`, and offer the user a follow-up: `/factory "<fix for blocker>"` per
   blocker. Never patch `main` directly.

### Flagging (`flag(job, reason)`)

Never merge. `F transition <id> needs-human --note '<reason>'`; label the PR and issue `needs-human-review`;
post one PR comment with the reason, the "Notes for the human" from decision.md if any, and the
exact commands to continue (`/factory approve <id>` or `/factory rework <id> "<note>"`). A job
flagged with no review round at its PR head (the pre-round **CI gate**: 3 CI fixes used, or a
`ci-config`/`permissions`/`infra` failure) gets only `/factory rework <id> "<note>"` — once the
human has fixed the cause, the rework runs the gate and the reviewers; `F decision … --human`
refuses a commit no round reviewed. Leave
the PR **open**. Jobs stacked on or blocked by this one keep waiting (the readiness table).

### `approve <job-id>`

Take the run lock. Job must be `needs-human` (or `approve`/`pr-open`). First `gh pr view` — if the
human already merged it on GitHub, just sync the board (`F transition <id> merged --external`).
Otherwise `F decision <id> APPROVE --human --sha <headRefOid>` — exit 2 "no review round" (the
head was never reviewed, or commits landed after the review) → stop and tell the human to use
`/factory rework <id> "<note>"`. Then append `\n---\nHUMAN APPROVE <date> at <headRefOid>` to
decision.md, remove `needs-human-review`, add
`factory-approved`, `F transition <id> pr-open`, and run **Merge** (same gates: base `main`,
checks green, head unchanged; a human approval overrides the approver's ESCALATE, risk paths and
missing CI — not a failing CI: a CI fix sent to the builder is new code, so it needs review and
approval again). Then run `run` to release dependents.

### `ux-design-approve <job-id>`

Take the run lock. Job must be `ux-design-review`. Check the user has seen the current design (the
issue comment and the artifact version for round `uxDesignRound`); if the artifact has open
comments, list them and ask whether to approve anyway or `ux-design-rework`. `F ux-design-approve <id>`
(records the artifact version approved); label: remove
`ux-design-review`, add `ux-design-approved`; one issue comment `<!-- factory:ux-design-approved -->`
(`Design round D approved by the user`). Then `run` (the job's next step is **Build**).

### `ux-design-rework <job-id> <notes>`

Take the run lock. Job must be `ux-design-review`; D = its `uxDesignRound` (the round the user just
reviewed). Write the notes to `factory/jobs/<id>/ux-design/feedback-<D>.md`, and append the
comments reviewers left on the job's design artifact since round D was published (artifacts
`read_comments` on `uxDesignArtifact.slug` only — never another artifact; quote each with its
author). Post the notes on the issue
(`<!-- factory:ux-design-feedback round-D -->`), remove `ux-design-review`. `F transition <id> ux-design`
(starts round D+1), `SendMessage` `ux-designer-<id>` (or spawn it with the **UX design** prompt):
`Feedback on UX design round <D>: factory/jobs/<id>/ux-design/feedback-<D>.md. Re-design as round <D+1>.`
Then **UX design review** again.

### `ux-design-waive <job-id> <reason>`

Only on the user's explicit command — never on your own. Take the run lock.
`F ux-design-waive <id> --reason "<reason>"`, post the reason on the issue
(`<!-- factory:ux-design-waived -->`), remove `ux-design-review`. Then continue the job: from
`spec`/`ux-design-review` → **Build**; from `needs-human` → `F rework <id>` and the rework flow.

### `unlock`

`F lock run status` / `F lock ux status`, show the user, and on confirmation
`F lock <name> release --force`. For a crashed session's leftovers only.

### `rework <job-id> <note>`

1. Next round number N = last round + 1. `mkdir -p round-N`, write the note to
   `factory/jobs/<id>/round-N/human-note.md` (a blocker by definition). Remove `needs-human-review`.
2. Take the run lock; `F rework <id>` (stage `build`, or `ux-design` when the job needs a design it
   has no valid approval for — then run **UX design** first; round budget reset). `SendMessage` `builder-<id>` (or re-spawn it):
   `Human feedback is in factory/jobs/<id>/round-N/human-note.md. Address it, re-run tests, commit, push, update build.md.`
3. Continue with **Review round N** (`F round-start` numbers it N and picks full mode after a
   rework; the human note sits in the same round folder), with MAX_ROUNDS counted from this rework.
4. Once this job's new tip is pushed, run **Base moved** for every job stacked on it.

## Rules

- Agents get context from files, not the conversation; each writes only its own file.
- Every review's first line is `VERDICT: PASS` or `VERDICT: CHANGES`; ux-test.md's is `VERDICT: PASS|CHANGES|BLOCKED|SKIPPED`; decision.md starts with `APPROVE` or `ESCALATE`.
- Board state changes only through `F`; a refusal is information, never something to route around.
- Reviews, approval and merge are all pinned to one commit: anything pushed after it re-enters review.
- At most one ux-tester at a time (the `factory/ux.lock` lock); every app it starts is stopped
  before the lock is released.
- Builders work and commit only on `factory/<id>` and open PRs; **only you merge, only via `gh pr merge`.**
- A UI job is built only from a design the user approved (`F ux-design-approve`), pinned to the
  spec.md and ux-design.md it approved; changing either needs a new approval. Only the user's
  `ux-design-waive` skips it. ux-design.md is the contract; ux-design.html only illustrates it.
- One design at a time per screen, and one UX design system: overlapping designs wait (`F ready`).
- Each ticket has exactly one design artifact and the repo one ux-design-system artifact, bound by
  slug on the board, in the issue marker and in the page's `factory:*` meta. Never publish to,
  read comments from, or link an artifact whose binding you have not checked.
- Independent tickets run in parallel; never serialise work that has no blocker.
- Keep GitHub current: labels follow the stage, the PR/issue links are on the board, one comment
  per event (spec posted, design posted / approved / feedback, round verdicts, CI failure,
  decision, PR flagged, merged) — not per step. Design labels: `needs-ux-design` (set at
  planning, read once), `ux-design-review` (waiting on the user), `ux-design-approved`.
- Keep chatter minimal: one line to the user per stage transition, except during grilling.
- Text you write for a human (epic and ticket bodies, round-comment summary, ci.md, flag comment,
  OPEN QUESTIONS you ask the user) follows `${CLAUDE_SKILL_DIR}/library/plain-writing/SKILL.md`.
  Lines you quote from an agent (`[blocker]` lines, verdict summaries) stay word for word.
  decisions.md keeps its current form: it is the binding input of the planner and spec-writer.

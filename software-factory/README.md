# Software Factory — a Claude Code plugin

Hands-off feature delivery. `/software-factory:factory` is the orchestrator procedure; ten role
agents do the work, each following bundled engineering skills (`skills/factory/library/`).

## Install
```
/plugin marketplace add yogendrasgautam/skills
/plugin install software-factory@engineering-skills
```

## Layout
```
software-factory/
├── .claude-plugin/plugin.json      # self-contained, no dependencies
├── skills/factory/SKILL.md         # the orchestrator (loop diagram + commands)
├── skills/factory/scripts/factory.py  # state machine: only writer of board.json (stdlib, py3.9+)
├── hooks/                          # hooks.json + guard.py: hard rules enforced on Bash calls
├── tests/                          # unittest: state script, guard, skill rules
├── skills/factory/templates/       # copied into a project's factory/ by setup
└── agents/                         # orchestrator (main session), planner, spec-writer, ux-designer, builder, reviewer-{security,ux,code,adversary}, ux-tester, approver
```

```
grill (you) ─► ADRs + decisions ─► planner ─► GitHub epic + ticket issues (native blocked-by)
                                                   │ independent tickets run in parallel
   ticket ─► spec-writer ─► ux-designer† ─► YOU approve design† ─► builder ─► PR
              (opus)         (opus)                                    (opus)
          ─► [security · ux · code · adversary] ─► ux-tester* ─► approver
              (opus  sonnet sonnet  opus)         (sonnet)     (opus)
   † UI jobs only: ux-design.md (contract) + ux-design.html mockup + screenshots on the issue;
     /factory ux-design-approve | ux-design-rework; one design per screen at a time; no design
     system yet → a ux-design-system ticket goes first
   CI runs on the PR before the reviewers: red → back to the builder, no review round used
     (3 CI fixes per round, then flagged).
   * UI-impacting jobs only, one at a time: starts the app locally (base + branch), drives it with
     Playwright, posts before/after screenshots + video on the PR, stops the app. CHANGES → builder → full re-review.
                                                   │
     APPROVE + green CI ─► gh pr merge (squash, pinned to the approved commit)
     doubt · risk paths · no CI ─► PR flagged needs-human-review
     epic's last ticket merged ─► epic check on main (tests + adversary across tickets)
```

## What setup creates in your project (`factory/`)
| Path | What |
|---|---|
| `profile.md` | repo profile (stack, test cmd, conventions, `risk_globs`, `no_ci`, skills dir) — written by setup |
| `board.json` | job state; written only by the state script (`factory.py`), which refuses illegal moves; drives the dashboard |
| `events.jsonl`, `metrics.json` | append-only log of every state change; rounds / cycle time / escalation / flaky rates |
| `run.lock/` | present while a factory run is in progress (one scheduler per repo) |
| `backlog.md` | local mirror of ready tickets for `/factory run` |
| `plans/<slug>/` | `decisions.md` (grilling output) and `plan.md` (planner ticket breakdown) |
| `jobs/<id>/` | `spec.md`, `ux-design.md` + `ux-design.html` + `ux-design/` (UI jobs), `build.md`, `round-N/tests.txt`, `round-N/review-*.md`, `round-N/ux-test.md` + `evidence/`, `round-N/ci.md`, `decision.md` |
| `ux.lock/`, `.ux-tools/` | single-instance UX-test lock; Playwright + Chromium for the ux-tester |
| `dashboard.html` | visual board (refreshed from the plugin on every setup) |

## Agents → bundled skills (`skills/factory/library/`)
| Agent | Skills |
|---|---|
| (orchestrator) — your session, or `agents/orchestrator.md` run as the session | grilling, grill-with-docs, plain-writing (text it posts) |
| planner | to-tickets, domain-modeling, plain-writing |
| spec-writer | wayfinder, to-spec, domain-modeling, plain-writing |
| ux-designer | the repo's UX design system; prototype/UI.md lens — writes ux-design.md + static mockup, never code; plain-writing (issue comment) |
| builder | implement, tdd, codebase-design, diagnosing-bugs, plain-writing (PR body) |
| reviewer-security | code-review (diff process) + security checklist |
| reviewer-code | code-review (Standards + Spec), tdd, prototype/UI.md lens (UX: errors, copy, accessibility, design system) |
| reviewer-adversary | none — reads only spec + diff (not build.md), tries to break each AC with throwaway repro scripts; blockers need a repro; plain-writing (epic-check.md) |
| ux-tester | Playwright (headless) against the app it starts locally; plain-writing (PR comment) |
| approver | codebase-design, plain-writing (reason + notes for the human) |

## Safety rails
- **State script** (`skills/factory/scripts/factory.py`): the only writer of `board.json`. Stage
  moves are validated (three PASS reviews + green tests before approval, UI jobs can't skip the UX
  test, max review rounds), and reviews → approval → merge are pinned to one commit — anything
  pushed after approval goes back to review.
- **Guard hook** (`hooks/guard.py`, PreToolUse on Bash): for the factory's agents always, for a
  session run as the orchestrator agent always, and for any other session while a run is in
  progress, blocks pushes to `main` (by name, or as `HEAD` while
  on it), pushes that name no branch, `--force`, force pushes outside `factory/*` or without
  `--force-if-includes`, `--no-verify`,
  `--admin`, agent-issued merges, merges not pinned with `--match-head-commit`, and conflict
  "resolutions" that pick a side (`--ours`/`--theirs`, `-X ours|theirs`, `rebase --skip`). Outside a
  factory run it does nothing. It is a guardrail, not a sandbox — protect `main` on GitHub too
  (setup checks and tells you).
- **Merge conflicts** go back to the builder, who rebases and resolves by intent (keeps both
  changes, regenerates generated files, logs each file's resolution for the reviewers); the next
  review round is full. `F conflicts` flags a human instead when the conflict is in `risk_globs`
  or the job has conflicted more than twice. The planner chains tickets that edit the same hot spot.
- **Always a human**: diffs touching `risk_globs` (CI config, Dockerfiles, migrations, auth, …
  — edit the list in `profile.md`), and PRs with no CI unless the profile says `no_ci: allow`.
- **Andon cord**: if `main`'s checks go red the factory halts promotions and merges until it is green.
- **Metrics**: `python3 <plugin>/skills/factory/scripts/factory.py metrics` (also on the dashboard).

## Orchestrator agent (optional)
Start the session as the orchestrator: `claude --agent software-factory:orchestrator`. It runs on
Opus, reports factory status on its first turn (stages, needs-human, halt; stuck jobs once a
factory command has loaded the state script), delegates all work to the role agents, and maps
plain-word requests to the `/software-factory:factory` command to type. It merges or changes the
board only after you have run a factory command in the session.
The guard hook holds its own Bash calls to the orchestrator's merge rules even outside a run;
agents it starts from outside the plugin are guarded only while a run is in progress. Never spawn
it as a subagent: subagents cannot spawn agents (and the guard treats it as one, so it cannot
merge). Session vs subagent detection is verified on Claude Code 2.1.337.

## UX design gate (UI jobs)
A job is a UI job when its ticket is labelled `needs-ux-design` (the planner sets it) or its spec
says `UI: yes`. Before it is built, `ux-designer` writes `ux-design.md` (the contract: flow,
screens, states, copy, components, tokens) and `ux-design.html` (a mockup). The mockup is published
as the ticket's **Claude artifact** — a rendered page reviewers click through and comment on —
and posted on the issue with screenshots; the issue gets `ux-design-review`, and the job waits
in **Design review** without holding a parallel slot. You answer with
`/software-factory:factory ux-design-approve <id>` or `ux-design-rework <id> "<notes>"`.
- **UX design system:** setup records it in `profile.md` (`ux_design_system`). If there is none, a
  ux-design-system ticket goes first and every UI ticket waits for it to merge.
- **Same screen:** two tickets that share a screen are designed one after the other; the second
  designer reads the first's approved design and must stay consistent or report a `CONFLICT`.
- **Pinned approval:** an approval covers the exact spec.md and ux-design.md. A changed spec, a
  builder `UX-DESIGN-GAP` or edited design needs a new approval. A UI change in a job without an
  approved design cannot reach the UX test; only `ux-design-waive <id> "<reason>"` (you) skips it.
- **One artifact per ticket:** each round is a new version of the same artifact. It is bound by
  slug in three places that must agree — the board (`uxDesignArtifact`), a hidden marker in the
  issue comment (`<!-- factory:ux-design-artifact repo=… issue=… job=… slug=… -->`) and `factory:*`
  meta tags in the page. The factory never finds an artifact by title search, checks the binding
  before every publish, and reads comments only from that ticket's artifact. The UX design system
  has one artifact per repo. Artifacts start private: share them from their page. No artifact
  tools (unattended run) → falls back to the `factory-evidence` branch.
- **Status:** dashboard columns `Design` and `Design review (you)`, a design chip per card, and
  the labels `needs-ux-design` → `ux-design-review` → `ux-design-approved` on the issue.

## Use
```
/software-factory:factory setup                      # scaffold factory/, detect stack
/software-factory:factory plan "Todo app with tags"  # grill → ADRs → epic + ticket issues, then run
/software-factory:factory run                        # run every ready ticket in parallel (next = one)
/software-factory:factory "Add rate limiting"        # grill, then run one feature directly
/software-factory:factory issue 57                   # import existing issue #57; keeps its text, appends the spec
/software-factory:factory approve 42-rate-limiting    # job id = <issue number>-<slug>
/software-factory:factory ux-design-approve 43-settings  # approve a UI job's design
/software-factory:factory ux-design-rework 43-settings "denser table, keep filters visible"
/software-factory:factory rework 42-rate-limiting "use a token bucket"
/software-factory:factory unlock                      # clear a crashed session's run/ux lock
```
Dashboard: `cd factory && python3 -m http.server 8000` → http://localhost:8000/dashboard.html

Builders work in git worktrees (`.worktrees/<id>`, branch `factory/<id>`) and open PRs; nothing reaches `main` except a merged PR (squash, after approval + green CI, pinned to the approved commit). Anything doubtful is left open with the `needs-human-review` label.

UX testing needs, for UI repos: Node (Playwright is installed into `factory/.ux-tools/` by setup),
the dev-server fields setup writes to `profile.md` (`dev_start`, `dev_url`, `dev_port`, …; optional
`dev_cleanup` runs with the job id after a job merges or closes, e.g. to remove its Docker images; optional
`baseline_url` for the "before" app: a remote URL is used as-is, a local one is rebuilt from the latest base branch by `baseline_start`, e.g. via docker compose), and
`gh` ≥ 2.99 for inline evidence (`gh pr comment --attach`; older gh falls back to an orphan
`factory-evidence` branch). Login credentials come only from env vars named in `ux_login`.

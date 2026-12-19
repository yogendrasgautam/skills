"""Static checks: the prompts stay wired to the state script, the guard and each other."""
import json
import os
import re
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "skills", "factory", "scripts"))
import factory  # noqa: E402


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class SkillRulesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skill = read("skills", "factory", "SKILL.md")

    def test_every_F_command_exists(self):
        sub = factory.build_parser()._subparsers._group_actions[0].choices
        used = set(re.findall(r"`F ([a-z][a-z-]+)", self.skill))
        self.assertTrue(used)
        self.assertEqual(used - set(sub), set(), "SKILL.md uses unknown factory.py commands")

    def _issue_section(self):
        return self.skill.split("### `issue <N>`")[1].split("### `run`")[0]

    def test_issue_command_listed(self):
        self.assertIn('"/factory issue <N>"', self.skill.split("---")[1])

    def test_issue_command_steps_in_order(self):
        s = self._issue_section()
        order = ["gh issue view <N>", "in-progress", "AskUserQuestion", "**Grill**",
                 "F add --id <id>", "--imported", "run `run`"]
        idx = [s.index(x) for x in order]
        self.assertEqual(idx, sorted(idx))
        self.assertIn("Source: #<N>", s)
        self.assertIn("blocked by", s)

    def test_issue_ids_and_plan_dirs_never_collide(self):
        s = self._issue_section()
        self.assertIn("-r2", s)                          # re-import after a closed/merged job
        self.assertIn("factory/plans/<id>/decisions.md", s)
        self.assertIn("--plan <id>", s)
        self.assertNotIn("factory/plans/<slug>/", s)

    def test_issue_blockers_before_grill_labels_just_before_add(self):
        s = self._issue_section()
        idx = [s.index(x) for x in ('"blocked by"', "**Grill**",
                                    "--add-label factory,in-progress", "F add --id")]
        self.assertEqual(idx, sorted(idx))

    def test_feature_body_replace_excludes_imported(self):
        spec = self.skill.split("**Spec.** (stage `spec`")[1].split("*Design needed?*")[0]
        self.assertIn("For a single `<feature>` job (not imported)", spec)

    def test_imported_body_is_appended_not_replaced(self):
        spec = self.skill.split("**Spec.** (stage `spec`")[1].split("*Design needed?*")[0]
        for x in ("<!-- factory:spec:start -->", "<!-- factory:spec:end -->",
                  "imported", "only the text between the markers"):
            self.assertIn(x, spec)
        self.assertIn("ticket.md", spec)
        self.assertIn("without the factory block", spec)

    def test_every_command_documented(self):
        sub = factory.build_parser()._subparsers._group_actions[0].choices
        for name in sub:
            self.assertIn("`F %s" % name, self.skill, name)

    def test_ci_gate_runs_before_the_review_round_opens(self):
        rnd = self.skill.split("**Review round N** (start N=1")[1].split("**Base moved**")[0]
        self.assertLess(rnd.index("**CI gate** at `$SHA`"), rnd.index("F round-start <id> --sha $SHA"))
        # a head that moved after an approval: back to build before the gate, approval cleared
        self.assertLess(rnd.index("`approve` or `pr-open`"), rnd.index("**CI gate** at `$SHA`"))
        gate = self.skill.split("**CI gate** (`ci_gate(job)`")[1].split("**Approve.**")[0]
        self.assertIn("F ci <id> --sha", gate)
        self.assertNotIn("F round-set <id> ci", self.skill)  # one way to record CI
        self.assertIn("MAX_CI_FIXES = 3", self.skill)
        self.assertNotIn("or a CI failure sent to the builder", self.skill)  # it uses no round now
        # every path to a round goes through step 1 — round-start refuses without a green `F ci`
        for m in re.finditer(r"`F round-start <id> --sha <new head>[^`]*`", self.skill):
            self.assertIn("CI gate", self.skill[max(0, m.start() - 200):m.start()])
        self.assertNotIn("--reason '", self.skill)  # `--reason=…`: a reason may start with a dash
        # several CI failures can land in one round folder: each one is kept for the approver
        self.assertNotIn("overwrite on a later failure", self.skill)
        self.assertIn("append", gate)
        self.assertIn("every block", read("agents", "approver.md"))
        self.assertIn("last block", read("agents", "builder.md"))
        # a job flagged before its code was reviewed can only be reworked, never approved
        flag = self.skill.split("### Flagging")[1].split("### `approve")[0]
        self.assertIn("no review round", flag)

    def test_stages_match_script_and_dashboard(self):
        dash = read("skills", "factory", "templates", "dashboard.html")
        for stage in factory.STAGES:
            self.assertIn(stage, self.skill)
            self.assertIn('["%s"' % stage, dash)

    def test_no_hand_written_board(self):
        self.assertNotIn("Rewrite the whole file", self.skill)
        self.assertNotIn("json.tool", self.skill)
        self.assertNotIn("3-digit", self.skill)

    def test_merge_is_pinned(self):
        self.assertIn("--match-head-commit", self.skill)
        self.assertNotIn("`gh pr merge <pr> --squash --delete-branch`", self.skill)

    def test_run_lock_and_andon(self):
        for needle in ("F lock run acquire", "F lock run release", "F halt set", "risk_globs", "no_ci"):
            self.assertIn(needle, self.skill)

    def test_agents_exist_for_every_spawn(self):
        names = set(re.findall(r"`(planner|spec-writer|ux-designer|builder|reviewer-[a-z]+|ux-tester|approver)`", self.skill))
        for n in names:
            self.assertTrue(os.path.exists(os.path.join(ROOT, "agents", n + ".md")), n)
        for r in factory.REVIEWERS:
            self.assertIn("reviewer-" + r, names)

    def test_orchestrator_agent_defers_to_the_skill(self):
        text = read("agents", "orchestrator.md")
        self.assertIn("name: orchestrator", text)
        self.assertNotIn("\ntools:", text)  # needs Agent, SendMessage, AskUserQuestion, Skill …
        self.assertIn("/software-factory:factory", text)
        sub = factory.build_parser()._subparsers._group_actions[0].choices
        used = set(re.findall(r"`F ([a-z][a-z-]+)", text))
        self.assertLessEqual({"merge-check", "stuck", "show"}, used)
        self.assertEqual(used - set(sub), set(), "orchestrator.md uses unknown factory.py commands")
        self.assertIn("git worktree list", text)  # factory/ lives only in the main checkout
        self.assertIn("Without `F`", text)  # no merge or board change before the skill loads
        self.assertIn("orchestrator agent", self.skill)  # guard scope stays documented

    def test_design_stage_is_wired(self):
        self.assertIn("ux-designer", self.skill)
        for cmd in ("ux-design-approve", "ux-design-rework", "ux-design-waive"):
            self.assertIn("### `%s" % cmd, self.skill)
            self.assertIn(cmd, read("agents", "orchestrator.md"))
        for label in ("needs-ux-design", "ux-design-review", "ux-design-approved"):
            self.assertIn(label, self.skill)
        self.assertIn("ux_design_system:", self.skill)  # setup writes it into the profile
        designer = read("agents", "ux-designer.md")
        for needle in ("UX-DESIGN: READY | CONFLICT | OPEN QUESTIONS", "{{DESIGN_HTML_URL}}",
                       "UX design system job: yes", "ux-design-peers"):
            self.assertIn(needle, designer)
        self.assertIn("{{DESIGN_HTML_URL}}", self.skill)
        # one artifact per ticket, bound by slug in board + issue marker + page meta
        for needle in ("factory:ux-design-artifact", "`F ux-design-artifact", "read_artifact",
                       "never by searching titles", "shared_live", "read_comments"):
            self.assertIn(needle, self.skill)
        for meta in ("factory:repo", "factory:issue", "factory:job", "factory:round",
                     "factory:spec-sha"):
            self.assertIn(meta, designer)
            self.assertIn("factory:", self.skill)
        self.assertIn("#screen-", designer)  # bare #settings etc. are reserved by the viewer
        self.assertIn("UX design system job:", self.skill)
        self.assertTrue(factory.VERDICT_RE["ux-design"].match("UX-DESIGN: OPEN QUESTIONS"))
        builder = read("agents", "builder.md")
        self.assertIn("UX-DESIGN-GAP", builder)
        self.assertIn("UX-DESIGN-GAP", self.skill)
        for agent in ("builder", "reviewer-code", "ux-tester", "approver"):
            self.assertIn("ux-design.md", read("agents", agent + ".md"), agent)
        planner = read("agents", "planner.md")
        self.assertIn("T0: UX design system", planner)
        self.assertIn("Screens:", planner)
        self.assertIn("Screens:", read("agents", "spec-writer.md"))

    def test_reviewers_do_not_run_the_suite(self):
        for r in ("code", "security"):
            text = read("agents", "reviewer-%s.md" % r)
            self.assertIn("tests.txt", text)
            self.assertIn("delta", text)
            self.assertNotIn("you may run tests", text)

    def test_no_separate_ux_reviewer(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, "agents", "reviewer-ux.md")))
        texts = [self.skill, read("README.md"),
                 read("skills", "factory", "templates", "README.md"),
                 read("skills", "factory", "templates", "dashboard.html"),
                 read(".claude-plugin", "plugin.json")]
        if os.path.exists(os.path.join(ROOT, ".claude-plugin", "marketplace-entry.json")):
            texts.append(read(".claude-plugin", "marketplace-entry.json"))  # regen deletes it after a merge
        texts += [read("agents", n) for n in sorted(os.listdir(os.path.join(ROOT, "agents")))]
        for text in texts:
            self.assertNotIn("reviewer-ux", text)
            self.assertNotIn("review-ux", text)
            self.assertNotIn("UX reviewer", text)
            self.assertNotRegex(text, r"(?i)four (PASS )?review|all four|four parallel|4 parallel")
        code = read("agents", "reviewer-code.md")
        self.assertIn("## UX", code)  # the code reviewer now owns the static UX checks
        for needle in ("recoverable", "defaults", "contrast", "hierarchy", "typography", "responsive"):
            self.assertIn(needle, code)  # nothing the UX reviewer checked is left without an owner
        self.assertIn("prototype/UI.md", code)
        self.assertIn("CLI output", code)  # formatting has an owner when the ux-tester is SKIPPED
        self.assertIn("design-system misuse", code)  # a blocker under an approved ux-design.md

    def test_round_inputs_are_precomputed(self):
        for name in ("diff.patch", "diffstat.txt", "files.txt", "log.txt", "fix-diff.patch"):
            self.assertIn(name, self.skill)
        for r in factory.REVIEWERS:
            text = read("agents", "reviewer-%s.md" % r)
            self.assertIn("diffstat.txt", text, r)
            self.assertIn("fix-diff.patch", text, r)
            # reviewers read the precomputed files instead of re-running the diffs
            self.assertNotIn("git diff <base>...<Head>", text, r)
            self.assertNotIn("git diff <Previous round head>..<Head>", text, r)
            self.assertNotIn("git log --reverse --stat", text, r)
        self.assertIn("log.txt", read("agents", "reviewer-code.md"))
        adv = read("agents", "reviewer-adversary.md")
        do_not_read = adv[adv.index("**Do not read**"):].split("\n- ")[0]
        self.assertIn("log.txt", do_not_read)  # commit messages are builder claims

    def test_adversary_is_sized_to_the_change(self):
        adv = read("agents", "reviewer-adversary.md")
        approver = read("agents", "approver.md")
        self.assertIn("effort: high", adv)
        self.assertNotIn("xhigh", adv)
        self.assertIn("two new attacks", adv)  # lighter delta rounds
        self.assertNotIn("three new", adv)
        # delta rounds need not re-cover ACs; a full round does (the code may have been rewritten)
        self.assertIn("coverage since the last `full` round counts", adv)
        self.assertIn("Last full round: <n>", self.skill)  # the adversary is told which round that was
        self.assertIn("`Last full round: <n>` in your prompt", adv)
        self.assertIn("In\n  a `full` round every AC needs an attack in this round", adv)
        self.assertIn("in the last `full` round or a round after it", approver)
        self.assertNotIn("attack in some round", approver)
        self.assertIn("callers of anything in `fix-diff.patch`", adv)  # fix regressions stay in scope
        self.assertIn("Small change never applies", adv)  # epic mode has no diffstat
        # one orchestrator-computed value decides the floor, for adversary and approver alike
        self.assertIn("--numstat", self.skill)
        self.assertIn("small-change: yes|no", self.skill)
        self.assertIn("Small change: <yes|no>", self.skill)
        self.assertIn("Small change: yes", adv)
        self.assertIn("small-change: yes", approver)
        floor = re.compile(r"full mode: (\w+)\b.*?one per AC, at least (\w+).*?delta mode: (\w+) new", re.S)
        a, b = floor.search(adv), floor.search(approver)
        self.assertTrue(a and b)
        self.assertEqual([w.replace("attacks", "").strip() for w in a.groups()], list(b.groups()))

    def test_approver_is_fast_and_reads_preflight(self):
        appr = read("agents", "approver.md")
        self.assertIn("effort: high", appr)
        self.assertNotIn("xhigh", appr)
        self.assertIn("preflight.txt", appr)
        self.assertIn("diff.patch", appr)  # the whole change, precomputed
        # deterministic facts come from preflight: no gh calls, no second suite run when CI exists
        self.assertNotIn("gh pr", appr)
        self.assertNotIn("Run the test command in the worktree yourself. Must be green.", appr)
        self.assertIn("`ci: none`", appr)  # the one case it still runs the tests
        self.assertNotIn("every `round-*/` file", appr)
        self.assertIn("Mode: notes", appr)
        sub = factory.build_parser()._subparsers._group_actions[0].choices
        for cmd in ("preflight", "agent-start", "agent-end"):
            self.assertIn(cmd, sub)
            self.assertIn("`F %s" % cmd, self.skill)
        for needle in ("preflight.txt", "Mode: notes", "Mode: decide"):
            self.assertIn(needle, self.skill)
        # preflight vouches for the PR, not the local checkout the approver reads and tests in
        self.assertIn("git -C .worktrees/<id> rev-parse HEAD", appr)
        self.assertIn("worktree is not at Head", appr)
        self.assertIn("compare it with preflight's `head:` line", appr)  # full sha on both sides
        self.assertIn("re-run what it\n   says would settle it only when the worktree is at `Head`", appr)
        # GitHub still computing mergeability is a retry, not a conflict
        self.assertRegex(self.skill, r"mergeable `UNKNOWN` → stay in `approve`")
        # notes mode still reads the approver's verdict back onto the board
        notes = self.skill.split("**`mode: notes`**")[1].split("**`mode: decide`**")[0]
        self.assertIn("F verdict factory/jobs/<id>/decision.md --kind decision", notes)
        self.assertIn("approver ESCALATE:", notes)
        self.assertIn("no valid decision.md", notes)
        self.assertIn("design approval", notes)
        self.assertIn("cannot read the code at Head", appr)  # never judge files from another commit
        self.assertIn('PR mergeability unknown > 30 min', self.skill)  # UNKNOWN is a bounded wait
        self.assertIn("`gh pr view` once more in this pass", self.skill)  # no full pass lost to UNKNOWN
        # no extra review rounds for theme nits when no design was approved
        self.assertIn("so is a hard-coded colour, spacing or font\nwhen there is no `ux-design.md`",
                      read("agents", "reviewer-code.md"))
        # free text from agent files never goes into a double-quoted shell argument
        self.assertIn("Never paste it inside double quotes", self.skill)
        self.assertNotRegex(self.skill, r'"(note|ciReason)=<')
        self.assertNotIn('--note "<', self.skill)
        # one approver only: no shadow run anywhere
        self.assertNotIn("shadow", sub)
        for text in (appr, self.skill, read("skills", "factory", "scripts", "factory.py")):
            self.assertNotIn("shadow", text.lower())

    def test_builder_and_approver_contracts(self):
        self.assertIn("SPEC-GAP", read("agents", "builder.md"))
        self.assertIn("SPEC-GAP", self.skill)
        self.assertIn("Commit: <Head sha>", read("agents", "approver.md"))
        self.assertIn("Epic mode", read("agents", "reviewer-adversary.md"))

    def test_conflict_contract(self):
        builder = read("agents", "builder.md")
        self.assertIn('"Resolving conflicts"', self.skill)
        self.assertIn("## Resolving conflicts", builder)
        self.assertIn("conflict fix", builder)
        self.assertIn("zdiff3", builder)
        self.assertIn("conflict fix", read("agents", "reviewer-code.md"))

    def test_force_pushes_are_safe(self):
        for text in (self.skill, read("agents", "builder.md")):
            for m in re.finditer(r"force-with-lease[^`\n]*", text):
                self.assertIn("--force-if-includes", m.group(0), m.group(0))

    def test_prompts_only_use_pushes_the_guard_allows(self):
        sys.path.insert(0, os.path.join(ROOT, "hooks"))
        import guard
        found = 0
        for text in (self.skill, read("agents", "builder.md")):
            for cmd in re.findall(r"`(git(?: -C \S+)? push[^`]*)`", text.replace("\n", " ")):
                cmd = re.sub(r"\s+", " ", cmd)
                if cmd in ("git push", "git push --force", "git push origin main"):
                    continue  # quoted as forbidden
                found += 1
                self.assertIsNone(guard.check(cmd.replace("<", "").replace(">", ""), True), cmd)
        self.assertGreater(found, 3)

    def test_plain_writing_only_for_human_read_text(self):
        self.assertIn("name: plain-writing", read("skills", "factory", "library", "plain-writing", "SKILL.md"))
        self.assertIn("plain-writing/SKILL.md", self.skill)
        for name in ("spec-writer", "planner", "ux-designer", "builder", "approver", "ux-tester",
                     "reviewer-adversary"):
            self.assertIn("plain-writing/SKILL.md", read("agents", name + ".md"), name)
        for name in ("reviewer-code", "reviewer-security"):
            self.assertNotIn("plain-writing", read("agents", name + ".md"), name)

    def test_plugin_manifest(self):
        m = json.loads(read(".claude-plugin", "plugin.json"))
        self.assertEqual(m["name"], "software-factory")
        self.assertRegex(m["version"], r"^\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()

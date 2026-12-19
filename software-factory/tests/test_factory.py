"""Unit tests for the factory state script (unittest, stdlib only)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "skills", "factory", "scripts"))
import factory  # noqa: E402

SHA1, SHA2 = "a" * 40, "b" * 40


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = os.path.join(self.tmp.name, "factory")
        os.mkdir(self.d)
        with open(os.path.join(self.d, "board.json"), "w") as f:
            f.write('{ "jobs": [] }\n')

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = factory.main(["--dir", self.d] + [str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def ok(self, *args):
        code, out, err = self.run_cli(*args)
        self.assertEqual(code, 0, "%s -> %s %s" % (args, code, err))
        return out

    def job(self, jid):
        with open(os.path.join(self.d, "board.json")) as f:
            return [j for j in json.load(f)["jobs"] if j["id"] == jid][0]

    def add(self, jid="42-rate-limit", **kw):
        args = ["add", "--id", jid, "--title", "t", "--issue", jid.split("-")[0]]
        for k, v in kw.items():
            args += ["--" + k.replace("_", "-"), v]
        self.ok(*args)

    def to_review(self, jid="42-rate-limit", sha=SHA1):
        self.ok("transition", jid, "spec")
        self.ok("transition", jid, "build")
        self.start(jid, sha)

    def start(self, jid, sha, *extra):
        self.ok("ci", jid, "--sha", sha, "PASS")
        self.ok("round-start", jid, "--sha", sha, *extra)

    def pass_all(self, jid="42-rate-limit"):
        self.ok("round-set", jid, "tests=PASS")
        for r in factory.REVIEWERS:
            self.ok("review", jid, r, "--verdict", "PASS")

    def to_pr_open(self, jid="42-rate-limit", sha=SHA1):
        self.to_review(jid, sha)
        self.pass_all(jid)
        self.ok("round-set", jid, "uxTest=SKIPPED")
        self.ok("transition", jid, "approve")
        self.ok("decision", jid, "APPROVE", "--sha", sha)
        self.ok("set", jid, "pr=57")
        self.ok("transition", jid, "pr-open")


class AddTest(Base):
    def test_id_must_be_issue_slug(self):
        code, _, err = self.run_cli("add", "--id", "003-foo", "--title", "t", "--issue", 42)
        self.assertEqual(code, 1)
        self.assertIn("must start with its issue number", err)
        self.assertEqual(self.run_cli("add", "--id", "Foo", "--title", "t")[0], 1)

    def test_imported_flag_recorded(self):
        self.ok("add", "--id", "57-fix-login", "--title", "t", "--issue", 57, "--imported")
        self.assertTrue(self.job("57-fix-login")["imported"])
        self.add("58-other")
        self.assertFalse(self.job("58-other")["imported"])

    def test_second_live_job_for_same_issue_refused(self):
        self.add("57-fix-login")
        code, _, err = self.run_cli("add", "--id", "57-fix-login-again", "--title", "t", "--issue", 57)
        self.assertEqual(code, 1)
        self.assertIn("already has job 57-fix-login", err)

    def test_issue_with_closed_job_can_be_imported_again(self):
        self.add("57-fix-login")
        self.ok("transition", "57-fix-login", "closed", "--external")
        self.ok("add", "--id", "57-fix-login-r2", "--title", "t", "--issue", 57, "--imported")

    def test_duplicate_rejected(self):
        self.add()
        self.assertEqual(self.run_cli("add", "--id", "42-rate-limit", "--title", "t")[0], 1)

    def test_branch_derived(self):
        self.add()
        self.assertEqual(self.job("42-rate-limit")["branch"], "factory/42-rate-limit")


class TransitionTest(Base):
    def test_illegal_edge(self):
        self.add()
        code, _, err = self.run_cli("transition", "42-rate-limit", "approve")
        self.assertEqual(code, 2)
        self.assertIn("illegal transition", err)

    def test_review_only_via_round_start(self):
        self.add()
        self.ok("transition", "42-rate-limit", "spec")
        self.ok("transition", "42-rate-limit", "build")
        code, _, err = self.run_cli("transition", "42-rate-limit", "review")
        self.assertEqual(code, 2)
        self.assertIn("round-start", err)

    def test_needs_human_requires_note(self):
        self.add()
        self.assertEqual(self.run_cli("transition", "42-rate-limit", "needs-human")[0], 1)
        self.ok("transition", "42-rate-limit", "needs-human", "--note", "doubt")
        self.assertEqual(self.job("42-rate-limit")["note"], "doubt")

    def test_approve_needs_three_pass_and_tests(self):
        self.add()
        self.to_review()
        self.ok("round-set", "42-rate-limit", "tests=PASS", "uxTest=SKIPPED")
        for r in ("security", "code"):
            self.ok("review", "42-rate-limit", r, "--verdict", "PASS")
        self.assertEqual(self.run_cli("transition", "42-rate-limit", "approve")[0], 2)
        self.ok("review", "42-rate-limit", "adversary", "--verdict", "PASS")
        self.ok("transition", "42-rate-limit", "approve")

    def test_reviewers_are_security_code_adversary(self):
        self.assertEqual(factory.REVIEWERS, ("security", "code", "adversary"))
        self.add()
        self.to_review()
        self.assertEqual(self.run_cli("review", "42-rate-limit", "ux", "--verdict", "PASS")[0], 1)

    def test_legacy_round_with_ux_key_still_approves(self):
        self.add()
        self.to_review()
        path = os.path.join(self.d, "board.json")
        with open(path) as f:
            board = json.load(f)
        board["jobs"][0]["rounds"][-1]["reviews"]["ux"] = "pending"  # round opened by 0.9.x
        with open(path, "w") as f:
            json.dump(board, f)
        self.ok("round-set", "42-rate-limit", "tests=PASS", "uxTest=SKIPPED")
        for r in factory.REVIEWERS:
            self.ok("review", "42-rate-limit", r, "--verdict", "PASS")
        self.ok("transition", "42-rate-limit", "approve")

    def test_legacy_round_with_ux_changes_does_not_approve(self):
        self.add()
        self.to_review()
        path = os.path.join(self.d, "board.json")
        with open(path) as f:
            board = json.load(f)
        board["jobs"][0]["rounds"][-1]["reviews"]["ux"] = "CHANGES"  # recorded by 0.9.x
        with open(path, "w") as f:
            json.dump(board, f)
        self.ok("round-set", "42-rate-limit", "tests=PASS", "uxTest=SKIPPED")
        for r in factory.REVIEWERS:
            self.ok("review", "42-rate-limit", r, "--verdict", "PASS")
        code, _, err = self.run_cli("transition", "42-rate-limit", "approve")
        self.assertEqual(code, 2)
        self.assertIn("ux", err)

    def test_ui_job_cannot_skip_ux_test(self):
        self.add()
        self.to_review()
        self.pass_all()
        self.assertEqual(self.run_cli("transition", "42-rate-limit", "approve")[0], 2)
        self.ok("ux-design-waive", "42-rate-limit", "--reason", "test")
        self.ok("transition", "42-rate-limit", "ux-queue")
        self.assertTrue(self.job("42-rate-limit")["uxQueuedAt"])

    def test_external_merge_from_any_stage(self):
        self.add()
        self.to_review()
        self.assertEqual(self.run_cli("transition", "42-rate-limit", "merged")[0], 2)
        self.ok("transition", "42-rate-limit", "merged", "--external")
        self.assertEqual(self.run_cli("transition", "42-rate-limit", "closed", "--external")[0], 2)

    def test_back_to_build_clears_approval(self):
        self.add()
        self.to_pr_open()
        self.ok("transition", "42-rate-limit", "build", "--note", "CI failed")
        j = self.job("42-rate-limit")
        self.assertIsNone(j["decision"])
        self.assertEqual(j["approvedSha"], "")

    def test_events_logged(self):
        self.add()
        self.ok("transition", "42-rate-limit", "spec")
        with open(os.path.join(self.d, "events.jsonl")) as f:
            events = [json.loads(l) for l in f]
        self.assertEqual([e["event"] for e in events], ["add", "transition"])


class RoundTest(Base):
    def test_round_budget(self):
        self.add()
        self.to_review()
        for sha in ("c" * 40, "d" * 40):
            self.ok("transition", "42-rate-limit", "build")
            self.start("42-rate-limit", sha)
        self.ok("transition", "42-rate-limit", "build")
        code, _, err = self.run_cli("round-start", "42-rate-limit", "--sha", "e" * 40)
        self.assertEqual(code, 3)
        self.ok("rework", "42-rate-limit")
        self.start("42-rate-limit", "e" * 40)
        self.assertEqual(self.job("42-rate-limit")["round"], 4)

    def test_second_round_is_delta_with_prev_sha(self):
        self.add()
        self.to_review()
        self.assertEqual(self.job("42-rate-limit")["rounds"][0]["mode"], "full")
        self.ok("transition", "42-rate-limit", "build")
        self.start("42-rate-limit", SHA2)
        r = self.job("42-rate-limit")["rounds"][1]
        self.assertEqual((r["mode"], r["prevSha"], r["sha"]), ("delta", SHA1, SHA2))

    def test_round_after_rework_is_full(self):
        self.add()
        self.to_review()
        self.ok("rework", "42-rate-limit")
        self.start("42-rate-limit", SHA2)
        self.assertEqual(self.job("42-rate-limit")["rounds"][1]["mode"], "full")

    def test_review_from_file(self):
        self.add()
        self.to_review()
        p = os.path.join(self.tmp.name, "review-code.md")
        with open(p, "w") as f:
            f.write("VERDICT: CHANGES\nsummary\n")
        self.ok("review", "42-rate-limit", "code", "--file", p)
        self.assertEqual(self.job("42-rate-limit")["reviews"]["code"], "CHANGES")
        with open(p, "w") as f:
            f.write("Looks good to me\n")
        self.assertEqual(self.run_cli("review", "42-rate-limit", "code", "--file", p)[0], 4)
        self.assertEqual(self.run_cli("review", "42-rate-limit", "code", "--file", p + ".nope")[0], 4)

    def test_round_set_enums(self):
        self.add()
        self.to_review()
        self.assertEqual(self.run_cli("round-set", "42-rate-limit", "uxTest=MAYBE")[0], 1)
        self.assertEqual(self.run_cli("round-set", "42-rate-limit", "bogus=1")[0], 1)

    def test_verdict_kinds(self):
        p = os.path.join(self.tmp.name, "decision.md")
        with open(p, "w") as f:
            f.write("ESCALATE\nreason\n")
        self.assertEqual(self.ok("verdict", p, "--kind", "decision").strip(), "ESCALATE")


class CiFirstTest(Base):
    """CI is checked on the PR head before a review round opens: a red check costs no round."""
    JID = "42-rate-limit"

    def to_build(self):
        self.add()
        self.ok("transition", self.JID, "spec")
        self.ok("transition", self.JID, "build")

    def ci(self, sha, result, *extra):
        return self.run_cli("ci", self.JID, "--sha", sha, result, *extra)[0]

    def round_start(self, sha):
        return self.run_cli("round-start", self.JID, "--sha", sha)

    def test_round_start_needs_green_ci_at_that_sha(self):
        self.to_build()
        code, _, err = self.round_start(SHA1)
        self.assertEqual(code, 2)
        self.assertIn("CI gate", err)
        self.assertEqual(self.ci(SHA1, "FAILED", "--reason", "test: x"), 0)
        self.assertEqual(self.round_start(SHA1)[0], 2)
        self.assertEqual(self.ci(SHA2, "PASS"), 0)
        self.assertEqual(self.round_start(SHA1)[0], 2)  # green, but at another commit
        self.assertEqual(self.round_start(SHA2)[0], 0)

    def test_ci_failure_before_review_uses_no_round(self):
        self.to_build()
        self.assertEqual(self.ci(SHA1, "FAILED", "--reason", "lint: unused import"), 0)
        j = self.job(self.JID)
        self.assertEqual((j["stage"], j.get("round", 0), j["ciFixes"]), ("build", 0, 1))
        self.assertEqual(self.ci(SHA2, "PASS"), 0)
        code, out, _ = self.round_start(SHA2)
        self.assertEqual(code, 0)
        self.assertIn("2 left after this", out)
        j = self.job(self.JID)
        self.assertEqual((j["round"], j["rounds"][0]["ci"], j["ciFixes"]), (1, "PASS", 0))

    def test_ci_fix_cap_then_rework_resets_it(self):
        self.to_build()
        for c in "cde":
            self.assertEqual(self.ci(c * 40, "FAILED"), 0)
        code, _, err = self.run_cli("ci", self.JID, "--sha", "f" * 40, "FAILED")
        self.assertEqual(code, 3)
        self.assertIn("CI", err)
        self.assertEqual(self.ci("f" * 40, "FAILED"), 3)  # recorded again: still over budget
        self.ok("rework", self.JID)
        self.assertEqual(self.ci("1" * 40, "FAILED"), 0)

    def test_same_sha_failure_counts_once(self):
        self.to_build()
        self.ci(SHA1, "FAILED")
        self.ci(SHA1, "FAILED")
        self.assertEqual(self.job(self.JID)["ciFixes"], 1)

    def test_no_ci_before_review_marks_job(self):
        self.to_build()
        self.assertEqual(self.ci(SHA1, "none"), 0)
        self.assertEqual(self.round_start(SHA1)[0], 0)
        j = self.job(self.JID)
        self.assertEqual((j["noCi"], j["rounds"][0]["ci"]), (True, "none"))

    def test_rerun_is_remembered_and_flaky_opens_the_round(self):
        self.to_build()
        self.assertEqual(self.ci(SHA1, "rerun"), 0)
        self.assertTrue(self.job(self.JID)["headCi"]["rerun"])
        self.assertEqual(self.round_start(SHA1)[0], 2)  # still waiting on the re-run
        self.assertEqual(self.ci(SHA1, "flaky"), 0)
        self.assertTrue(self.job(self.JID)["headCi"]["rerun"])
        self.assertEqual(self.round_start(SHA1)[0], 0)
        self.assertEqual(self.job(self.JID)["rounds"][0]["ci"], "flaky")

    def test_ci_on_the_reviewed_sha_updates_the_round_not_the_fix_count(self):
        self.add()
        self.to_review()
        self.assertEqual(self.ci(SHA1, "FAILED", "--reason", "main moved"), 0)
        j = self.job(self.JID)
        self.assertEqual((j["rounds"][0]["ci"], j["rounds"][0]["ciReason"], j["ciFixes"]),
                         ("FAILED", "main moved", 0))

    def test_ci_on_a_repinned_head_is_a_round_fact(self):
        self.add()
        self.to_pr_open()
        self.ok("repin", self.JID, "--sha", SHA2, "--reason", "restack, patch-id unchanged")
        self.assertEqual(self.ci(SHA2, "FAILED", "--reason", "main moved"), 0)
        j = self.job(self.JID)
        self.assertEqual((j["rounds"][0]["ci"], j.get("ciFixes", 0)), ("FAILED", 0))

    def test_human_approve_needs_a_review_round_at_that_sha(self):
        self.to_build()
        self.ci(SHA1, "FAILED", "--reason=permissions: missing secret")
        self.ok("transition", self.JID, "needs-human", "--note", "CI failed (permissions)")
        code, _, err = self.run_cli("decision", self.JID, "APPROVE", "--human", "--sha", SHA1)
        self.assertEqual(code, 2)
        self.assertIn("rework", err)
        self.assertEqual(self.run_cli("transition", self.JID, "pr-open")[0], 2)

    def test_human_approve_refuses_commits_after_the_review(self):
        self.add()
        self.to_review()
        self.ok("transition", self.JID, "needs-human", "--note", "doubt")
        self.assertEqual(self.run_cli("decision", self.JID, "APPROVE", "--human", "--sha", SHA2)[0], 2)
        self.ok("decision", self.JID, "APPROVE", "--human", "--sha", SHA1)

    def test_round_set_does_not_record_ci(self):
        self.add()
        self.to_review()
        for pair in ("ci=FAILED", "ciReason=x", "ciRerun=" + SHA1):
            code, _, err = self.run_cli("round-set", self.JID, pair)
            self.assertEqual(code, 1, pair)
        self.assertIn("`ci <id> --sha", err)
        self.assertEqual(self.job(self.JID)["rounds"][0]["ci"], "PASS")

    def test_reason_may_start_with_a_dash(self):
        self.to_build()
        self.assertEqual(self.ci(SHA1, "FAILED", "--reason=-Werror: unused variable"), 0)
        self.assertEqual(self.job(self.JID)["headCi"]["reason"], "-Werror: unused variable")

    def test_preflight_reads_the_ci_recorded_before_review(self):
        self.add()
        self.to_review()
        self.pass_all()
        self.ok("round-set", self.JID, "uxTest=SKIPPED")
        self.ok("transition", self.JID, "approve")
        out = self.ok("preflight", self.JID, "--pr-head", SHA1, "--mergeable", "MERGEABLE",
                      "--profile", os.path.join(self.d, "profile.md"))
        self.assertIn("ci: PASS", out)

    def test_metrics_count_ci_failures_before_review(self):
        self.to_build()
        self.ci(SHA1, "FAILED")
        self.ci(SHA1, "FAILED")  # the same failure recorded again on a later pass
        self.ci(SHA2, "rerun")
        self.ci(SHA2, "flaky")
        self.ci(SHA2, "flaky")
        summary = json.loads(self.ok("metrics").splitlines()[0])
        self.assertEqual((summary["ciFailures"], summary["flaky"]), (1, 1))


class MergeGateTest(Base):
    def test_approve_pinned_to_reviewed_sha(self):
        self.add()
        self.to_review()
        self.pass_all()
        self.ok("round-set", "42-rate-limit", "uxTest=SKIPPED")
        self.ok("transition", "42-rate-limit", "approve")
        code, _, err = self.run_cli("decision", "42-rate-limit", "APPROVE", "--sha", SHA2)
        self.assertEqual(code, 2)
        self.assertIn("not the reviewed sha", err)

    def test_merge_check_happy_path(self):
        self.add()
        self.to_pr_open()
        out = self.ok("merge-check", "42-rate-limit", "--head", SHA1)
        self.assertEqual(out.strip(), "gh pr merge 57 --squash --delete-branch --match-head-commit " + SHA1)

    def test_merge_refused_when_head_moved(self):
        self.add()
        self.to_pr_open()
        code, _, err = self.run_cli("merge-check", "42-rate-limit", "--head", SHA2)
        self.assertEqual(code, 2)
        self.assertIn("new commits need review", err)

    def test_merge_refused_when_stacked(self):
        self.add()
        self.to_pr_open()
        self.ok("set", "42-rate-limit", "base=factory/41-x")
        self.assertEqual(self.run_cli("merge-check", "42-rate-limit", "--head", SHA1)[0], 2)

    def test_risk_paths_need_human(self):
        self.add()
        self.to_pr_open()
        self.ok("set", "42-rate-limit", "risk=.github/workflows/ci.yml")
        self.assertEqual(self.run_cli("merge-check", "42-rate-limit", "--head", SHA1)[0], 2)
        self.ok("decision", "42-rate-limit", "APPROVE", "--human", "--sha", SHA1)
        self.ok("merge-check", "42-rate-limit", "--head", SHA1)

    def test_no_ci_needs_human(self):
        self.add()
        self.to_pr_open()
        self.ok("ci", "42-rate-limit", "--sha", SHA1, "none")
        self.assertEqual(self.run_cli("merge-check", "42-rate-limit", "--head", SHA1)[0], 2)

    def test_security_blocker_round_needs_human(self):
        self.add()
        self.to_review()
        self.ok("round-set", "42-rate-limit", "tests=PASS", "uxTest=SKIPPED")
        review = os.path.join(self.d, "review-security.md")
        with open(review, "w") as f:
            f.write("VERDICT: CHANGES\nx\n- [blocker] a.py:1 — sqli\n")
        self.ok("review", "42-rate-limit", "security", "--file", review)
        for r in factory.REVIEWERS:
            self.ok("review", "42-rate-limit", r, "--verdict", "PASS")
        self.ok("transition", "42-rate-limit", "approve")
        self.ok("decision", "42-rate-limit", "APPROVE", "--sha", SHA1)  # orchestrator skipped notes mode
        self.ok("set", "42-rate-limit", "pr=57")
        self.ok("transition", "42-rate-limit", "pr-open")
        code, _, err = self.run_cli("merge-check", "42-rate-limit", "--head", SHA1)
        self.assertEqual(code, 2)
        self.assertIn("security blocker in round 1", err)
        self.ok("decision", "42-rate-limit", "APPROVE", "--human", "--sha", SHA1)
        self.ok("merge-check", "42-rate-limit", "--head", SHA1)

    def test_invalid_design_approval_needs_human(self):
        self.add()
        self.to_pr_open()
        path = os.path.join(self.d, "board.json")
        with open(path) as f:
            board = json.load(f)
        board["jobs"][0]["uxDesignNeed"] = "yes"  # no valid uxDesignApproval on the job
        with open(path, "w") as f:
            json.dump(board, f)
        code, _, err = self.run_cli("merge-check", "42-rate-limit", "--head", SHA1)
        self.assertEqual(code, 2)
        self.assertIn("UX design approval is not valid", err)
        self.ok("decision", "42-rate-limit", "APPROVE", "--human", "--sha", SHA1)
        self.ok("merge-check", "42-rate-limit", "--head", SHA1)

    def test_halt_blocks_merge_and_promotion(self):
        self.add()
        self.to_pr_open()
        self.add("43-other")
        self.ok("halt", "set", "main is red: ci")
        self.assertEqual(self.run_cli("merge-check", "42-rate-limit", "--head", SHA1)[0], 2)
        r = json.loads(self.ok("ready").strip())
        self.assertEqual(r["action"], "wait")
        self.ok("halt", "clear")
        self.ok("merge-check", "42-rate-limit", "--head", SHA1)

    def test_repo_sets_owner_name_for_dashboard_links(self):
        self.assertIn("no repo set", self.ok("repo"))
        self.ok("repo", "octo/widgets")
        with open(os.path.join(self.d, "board.json")) as f:
            self.assertEqual(json.load(f)["repo"], "octo/widgets")
        self.assertIn("octo/widgets", self.ok("repo"))
        self.assertEqual(self.run_cli("repo", "not a repo")[0], 1)
        self.ok("validate")

    def test_needs_human_to_pr_open_only_with_human_approve(self):
        self.add()
        self.to_review()
        self.ok("transition", "42-rate-limit", "needs-human", "--note", "doubt")
        self.assertEqual(self.run_cli("transition", "42-rate-limit", "pr-open")[0], 2)
        self.ok("decision", "42-rate-limit", "APPROVE", "--human", "--sha", SHA1)
        self.ok("transition", "42-rate-limit", "pr-open")

    def test_repin_only_when_approved_pr_open(self):
        self.add()
        self.to_review()
        self.assertEqual(self.run_cli("repin", "42-rate-limit", "--sha", SHA2, "--reason", "r")[0], 2)
        self.add("43-b")
        self.to_pr_open("43-b")
        self.ok("repin", "43-b", "--sha", SHA2, "--reason", "restack, patch-id unchanged")
        self.ok("merge-check", "43-b", "--head", SHA2)

    def test_restack_round_from_pr_open_clears_approval(self):
        self.add()
        self.to_pr_open()
        self.start("42-rate-limit", SHA2, "--mode", "full")
        j = self.job("42-rate-limit")
        self.assertEqual((j["stage"], j["decision"], j["approvedSha"]), ("review", None, ""))


class DesignTest(Base):
    J = "42-settings"

    def write(self, name, text, jid=None):
        folder = os.path.join(self.d, "jobs", jid or self.J)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "w") as f:
            f.write(text)

    def to_design(self, jid=None, screens="/settings"):
        jid = jid or self.J
        self.add(jid)
        self.ok("transition", jid, "spec")
        self.write("spec.md", "# Spec\nUI: yes\n", jid)
        self.ok("set", jid, "uxDesignNeed=yes", "screens=" + screens)
        self.ok("transition", jid, "ux-design")

    def to_design_review(self, jid=None, **kw):
        jid = jid or self.J
        self.to_design(jid, **kw)
        self.write("ux-design.md", "UX-DESIGN: READY\n# Design\n", jid)
        self.ok("transition", jid, "ux-design-review")

    def refused(self, *args):
        code, _, err = self.run_cli(*args)
        self.assertEqual(code, 2, "%s was not refused" % (args,))
        return err

    def test_ui_job_needs_approved_design_before_build(self):
        self.add(self.J)
        self.ok("transition", self.J, "spec")
        self.write("spec.md", "# Spec\nUI: yes\n")
        self.ok("set", self.J, "uxDesignNeed=yes")
        self.assertIn("approved UX design", self.refused("transition", self.J, "build"))
        self.ok("transition", self.J, "ux-design")
        self.assertIn("ux-design.md", self.refused("transition", self.J, "ux-design-review"))
        self.write("ux-design.md", "UX-DESIGN: OPEN QUESTIONS\n1. ?\n")
        self.refused("transition", self.J, "ux-design-review")
        self.write("ux-design.md", "UX-DESIGN: READY\n# Design\n")
        self.ok("transition", self.J, "ux-design-review")
        self.refused("transition", self.J, "build")
        self.ok("ux-design-approve", self.J)
        self.ok("transition", self.J, "build")
        self.assertEqual(self.job(self.J)["uxDesignApproval"]["round"], 1)

    def test_design_approve_only_in_design_review(self):
        self.to_design()
        self.refused("ux-design-approve", self.J)

    def test_spec_change_invalidates_approval(self):
        self.to_design_review()
        self.ok("ux-design-approve", self.J)
        self.ok("transition", self.J, "build")
        self.ok("transition", self.J, "spec", "--note", "SPEC GAP")
        self.write("spec.md", "# Spec\nUI: yes\nchanged\n")
        self.assertIn("spec.md changed", self.refused("transition", self.J, "build"))
        self.ok("transition", self.J, "ux-design")
        self.assertIsNone(self.job(self.J)["uxDesignApproval"])
        self.assertEqual(self.job(self.J)["uxDesignRound"], 2)

    def test_design_edit_after_approval_refused(self):
        self.to_design_review()
        self.ok("ux-design-approve", self.J)
        self.write("ux-design.md", "UX-DESIGN: READY\n# Design v2\n")
        self.assertIn("ux-design.md changed", self.refused("transition", self.J, "build"))

    def test_design_gap_and_rework_return_to_design(self):
        self.to_design_review()
        self.ok("ux-design-approve", self.J)
        self.ok("transition", self.J, "build")
        self.ok("transition", self.J, "ux-design", "--note", "UX DESIGN GAP")
        self.assertIsNone(self.job(self.J)["uxDesignApproval"])
        self.ok("transition", self.J, "needs-human", "--note", "stuck")
        self.ok("rework", self.J)
        self.assertEqual(self.job(self.J)["stage"], "ux-design")

    def test_design_need_only_tightens(self):
        self.add(self.J)
        self.ok("set", self.J, "uxDesignNeed=no")
        self.ok("set", self.J, "uxDesignNeed=yes")
        self.assertEqual(self.run_cli("set", self.J, "uxDesignNeed=no")[0], 1)
        self.assertEqual(self.run_cli("set", self.J, "uxDesignNeed=waived")[0], 1)
        self.assertEqual(self.run_cli("ux-design-waive", self.J)[0], 2)  # needs --reason
        self.ok("ux-design-waive", self.J, "--reason", "copy-only change")
        self.ok("transition", self.J, "spec")
        self.ok("transition", self.J, "build")

    def test_ui_change_without_design_cannot_reach_ux_test(self):
        for need in ("", "no"):
            jid = "4%d-x" % len(need)
            self.add(jid)
            if need:
                self.ok("set", jid, "uxDesignNeed=" + need)
            self.to_review(jid)
            self.pass_all(jid)
            self.assertIn("approved UX design", self.refused("transition", jid, "ux-queue"))

    def test_design_review_waits_without_holding_a_slot(self):
        self.to_design_review()
        self.add("43-other")
        self.assertNotIn(self.J, self.ok("stuck", "--minutes", 0))
        r = json.loads(self.ok("ready", "--max-parallel", 1).strip())
        self.assertEqual(r["action"], "start")

    def test_overlapping_screens_design_one_at_a_time(self):
        self.to_design_review(screens="/settings, /settings/billing")
        self.add("43-billing")
        self.ok("set", "43-billing", "screens=/Settings/Billing/")
        self.add("44-home")
        self.ok("set", "44-home", "screens=/home")
        r = dict((x["id"], x) for x in map(json.loads, self.ok("ready").splitlines()))
        self.assertEqual(r["43-billing"]["action"], "wait")
        self.assertIn(self.J, r["43-billing"]["reason"])
        self.assertEqual(r["44-home"]["action"], "start")
        self.ok("transition", "43-billing", "spec")  # promoted anyway (e.g. screens learnt late)
        self.ok("set", "43-billing", "uxDesignNeed=yes")
        self.assertIn(self.J, self.refused("transition", "43-billing", "ux-design"))
        self.ok("transition", "43-billing", "blocked", "--note", "design waits on " + self.J)
        self.ok("ux-design-approve", self.J)
        r = dict((x["id"], x) for x in map(json.loads, self.ok("ready").splitlines()))
        self.assertEqual(r["43-billing"]["action"], "start")
        peers = self.ok("ux-design-peers", "43-billing")
        self.assertIn(self.J, peers)
        self.assertIn("approved", peers)

    def test_waived_job_does_not_wait_for_design_peers(self):
        self.to_design_review()
        self.add("43-copy")
        self.ok("set", "43-copy", "screens=/settings")
        self.ok("ux-design-waive", "43-copy", "--reason", "copy only")
        r = dict((x["id"], x) for x in map(json.loads, self.ok("ready").splitlines()))
        self.assertEqual(r["43-copy"]["action"], "start")

    def test_design_system_job_gates_other_ui_jobs(self):
        self.add("41-design-system")
        self.ok("set", "41-design-system", "uxDesignSystem=true", "uxDesignNeed=yes")
        self.add("43-ui")
        self.ok("set", "43-ui", "screens=/x")
        self.add("44-api")
        r = dict((x["id"], x) for x in map(json.loads, self.ok("ready").splitlines()))
        self.assertEqual(r["41-design-system"]["action"], "start")
        self.assertEqual(r["43-ui"]["action"], "wait")
        self.assertIn("UX design system", r["43-ui"]["reason"])
        self.assertEqual(r["44-api"]["action"], "start")
        self.ok("transition", "41-design-system", "merged", "--external")
        r = dict((x["id"], x) for x in map(json.loads, self.ok("ready").splitlines()))
        self.assertEqual(r["43-ui"]["action"], "start")

    SLUG = "0f8c2a5e-1b2c-4d3e-8f90-123456789abc"

    def test_design_artifact_bound_once(self):
        self.to_design_review()
        url = "https://claude.ai/artifact/" + self.SLUG
        self.ok("ux-design-artifact", self.J, "--slug", self.SLUG, "--url", url, "--version", "v1")
        self.assertEqual(self.job(self.J)["uxDesignArtifact"]["slug"], self.SLUG)
        self.ok("ux-design-artifact", self.J, "--slug", self.SLUG, "--url", url, "--version", "v2")
        self.assertEqual(self.job(self.J)["uxDesignArtifact"]["version"], "v2")
        other = "1" + self.SLUG[1:]
        self.assertIn("bound", self.refused("ux-design-artifact", self.J, "--slug", other,
                                            "--url", url, "--version", "v3"))
        self.assertEqual(self.run_cli("ux-design-artifact", self.J, "--slug", "not-a-uuid",
                                      "--url", url, "--version", "v3")[0], 1)
        self.ok("ux-design-artifact", self.J, "--slug", other, "--url", url, "--version", "v1",
                "--rebind", "old artifact deleted")

    def test_one_artifact_never_bound_to_two_jobs(self):
        url = "https://claude.ai/artifact/" + self.SLUG
        self.add("41-a")
        self.add("43-b")
        self.ok("ux-design-artifact", "41-a", "--slug", self.SLUG, "--url", url, "--version", "v1")
        self.assertIn("41-a", self.refused("ux-design-artifact", "43-b", "--slug", self.SLUG,
                                           "--url", url, "--version", "v1"))

    def test_design_system_artifact_is_repo_level(self):
        url = "https://claude.ai/artifact/" + self.SLUG
        self.ok("ux-design-artifact", "ux-design-system", "--slug", self.SLUG, "--url", url,
                "--version", "v1")
        with open(os.path.join(self.d, "board.json")) as f:
            self.assertEqual(json.load(f)["uxDesignSystemArtifact"]["slug"], self.SLUG)
        self.add(self.J)
        self.assertIn("ux-design-system", self.refused(
            "ux-design-artifact", self.J, "--slug", self.SLUG, "--url", url, "--version", "v1"))

    def test_approval_records_artifact_version(self):
        self.to_design_review()
        url = "https://claude.ai/artifact/" + self.SLUG
        self.ok("ux-design-artifact", self.J, "--slug", self.SLUG, "--url", url, "--version", "v7")
        self.ok("ux-design-approve", self.J)
        self.assertEqual(self.job(self.J)["uxDesignApproval"]["artifactVersion"], "v7")

    def test_design_verdict_kind(self):
        self.write("ux-design.md", "UX-DESIGN: CONFLICT\nwith 41-x\n")
        path = os.path.join(self.d, "jobs", self.J, "ux-design.md")
        self.assertEqual(self.ok("verdict", path, "--kind", "ux-design").strip(), "CONFLICT")

    def test_metrics_report_design_wait(self):
        self.to_design_review()
        self.ok("ux-design-approve", self.J)
        self.ok("transition", self.J, "build")
        out = self.ok("metrics")
        self.assertEqual(json.loads(out.splitlines()[0])["avgUxDesignWaitMin"], 0)
        with open(os.path.join(self.d, "metrics.json")) as f:
            self.assertIn("uxDesignWaitMin", json.load(f)["jobs"][0])


class ApproverTest(Base):
    JID = "42-rate-limit"

    def to_approve(self, ci="PASS"):
        self.add()
        self.to_review()
        self.pass_all()
        self.ok("round-set", self.JID, "uxTest=SKIPPED")
        self.ok("ci", self.JID, "--sha", SHA1, ci)
        self.ok("transition", self.JID, "approve")

    def preflight(self, *extra, **kw):
        return self.run_cli("preflight", self.JID, "--pr-head", kw.get("head", SHA1),
                            "--mergeable", kw.get("mergeable", "MERGEABLE"),
                            "--profile", os.path.join(self.d, "profile.md"), *extra)

    def profile(self, text):
        with open(os.path.join(self.d, "profile.md"), "w") as f:
            f.write(text)

    def test_preflight_clean_job_is_decide_mode(self):
        self.to_approve()
        code, out, _ = self.preflight()
        self.assertEqual(code, 0)
        for line in ("head: " + SHA1, "pr-head: match", "mergeable: yes", "tests: PASS", "ci: PASS",
                     "ux-test: SKIPPED", "security-blocker-rounds: none", "forced-human: none",
                     "mode: decide"):
            self.assertIn(line, out.splitlines(), line)
        with open(os.path.join(self.d, "jobs", self.JID, "preflight.txt")) as f:
            self.assertEqual(f.read(), out)

    def test_preflight_refuses_moved_head_and_unmergeable(self):
        self.to_approve()
        self.assertEqual(self.preflight(head=SHA2)[0], 2)
        self.assertEqual(self.preflight(mergeable="CONFLICTING")[0], 2)
        self.assertFalse(os.path.exists(os.path.join(self.d, "jobs", self.JID, "preflight.txt")))

    def test_preflight_unknown_mergeable_is_retry_not_conflict(self):
        self.to_approve()
        code, _, err = self.preflight(mergeable="UNKNOWN")
        self.assertEqual(code, 2)
        self.assertIn("not computed", err)
        self.assertNotIn("conflict", err)
        self.assertIn("conflict", self.preflight(mergeable="CONFLICTING")[2])

    def test_preflight_needs_approve_stage(self):
        self.add()
        self.to_review()
        self.assertEqual(self.preflight()[0], 2)

    def test_risk_paths_force_notes_mode(self):
        self.to_approve()
        self.ok("set", self.JID, "risk=.github/ci.yml,infra/main.tf")
        out = self.preflight()[1]
        self.assertIn("forced-human: risk paths touched: .github/ci.yml, infra/main.tf", out)
        self.assertIn("mode: notes", out.splitlines())

    def test_security_blocker_in_any_round_forces_notes_mode(self):
        self.add()
        self.to_review()
        self.ok("round-set", self.JID, "tests=PASS")
        self.ok("review", self.JID, "security", "--file", self.review_file("VERDICT: CHANGES\nx\n- [blocker] a.py:1 — sqli\n"))
        self.second_round_to_approve()
        out = self.preflight(head=SHA2)[1]
        self.assertIn("security-blocker-rounds: 1", out.splitlines())
        self.assertIn("forced-human: security blocker in round 1", out)
        self.assertIn("mode: notes", out.splitlines())

    def review_file(self, text, rnd=1):
        folder = os.path.join(self.d, "jobs", self.JID, "round-%d" % rnd)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "review-security.md")
        with open(path, "w") as f:
            f.write(text)
        return path

    def second_round_to_approve(self):
        for r in ("code", "adversary"):
            self.ok("review", self.JID, r, "--verdict", "PASS")
        self.ok("transition", self.JID, "build")
        self.start(self.JID, SHA2)
        self.pass_all()
        self.ok("round-set", self.JID, "uxTest=SKIPPED")
        self.ok("transition", self.JID, "approve")

    def test_forced_changes_for_unreadable_review_fails_closed(self):
        self.add()
        self.to_review()
        self.ok("round-set", self.JID, "tests=PASS")
        self.ok("review", self.JID, "security", "--verdict", "CHANGES")  # nobody knows what it found
        self.second_round_to_approve()
        out = self.preflight(head=SHA2)[1]
        self.assertIn("security-blocker-rounds: 1", out.splitlines())
        self.assertIn("mode: notes", out.splitlines())

    def test_legacy_round_blocker_survives_a_pass_recorded_after_upgrade(self):
        self.add()
        self.to_review()
        self.ok("round-set", self.JID, "tests=PASS", "uxTest=SKIPPED")
        self.ok("review", self.JID, "security", "--verdict", "CHANGES")
        path = os.path.join(self.d, "board.json")
        with open(path) as f:
            board = json.load(f)
        del board["jobs"][0]["rounds"][0]["securityBlocker"]  # round recorded before 0.11.1
        with open(path, "w") as f:
            json.dump(board, f)
        for r in factory.REVIEWERS:
            self.ok("review", self.JID, r, "--verdict", "PASS")
        self.ok("transition", self.JID, "approve")
        self.assertIn("security-blocker-rounds: 1", self.preflight()[1].splitlines())

    def test_security_blocker_survives_a_pass_recorded_in_the_same_round(self):
        self.add()
        self.to_review()
        self.ok("round-set", self.JID, "tests=PASS", "uxTest=SKIPPED")
        self.ok("review", self.JID, "security", "--file", self.review_file("VERDICT: CHANGES\nx\n- [blocker] a.py:1 — sqli\n"))
        self.ok("review", self.JID, "security", "--verdict", "PASS")
        for r in ("code", "adversary"):
            self.ok("review", self.JID, r, "--verdict", "PASS")
        self.ok("transition", self.JID, "approve")
        out = self.preflight()[1]
        self.assertIn("security-blocker-rounds: 1", out.splitlines())
        self.assertIn("mode: notes", out.splitlines())

    def test_legacy_round_security_changes_counts_as_blocker(self):
        self.add()
        self.to_review()
        self.ok("round-set", self.JID, "tests=PASS")
        self.ok("review", self.JID, "security", "--verdict", "CHANGES")
        path = os.path.join(self.d, "board.json")
        with open(path) as f:
            board = json.load(f)
        del board["jobs"][0]["rounds"][0]["securityBlocker"]  # round recorded before 0.11.1
        with open(path, "w") as f:
            json.dump(board, f)
        self.second_round_to_approve()
        self.assertIn("security-blocker-rounds: 1", self.preflight(head=SHA2)[1].splitlines())

    def test_invalid_design_approval_forces_notes_mode(self):
        self.to_approve()
        path = os.path.join(self.d, "board.json")
        with open(path) as f:
            board = json.load(f)
        board["jobs"][0]["uxDesignNeed"] = "yes"  # no uxDesignApproval on the job
        with open(path, "w") as f:
            json.dump(board, f)
        out = self.preflight()[1]
        self.assertIn("approved=no", out)
        self.assertIn("forced-human: UX design approval is not valid", out)
        self.assertIn("mode: notes", out.splitlines())

    def test_no_ci_forces_notes_unless_profile_allows(self):
        self.to_approve(ci="none")
        out = self.preflight()[1]  # no profile → the safe default: a human
        self.assertIn("ci: none", out.splitlines())
        self.assertIn("mode: notes", out.splitlines())
        self.profile("no_ci: human\n")
        self.assertIn("mode: notes", self.preflight()[1].splitlines())
        self.profile("no_ci: allow   # trusted repo\n")
        self.assertIn("mode: decide", self.preflight()[1].splitlines())

    def events(self):
        with open(os.path.join(self.d, "events.jsonl")) as f:
            return [json.loads(line) for line in f]

    def test_agent_timing_events_and_metrics(self):
        self.add()
        self.ok("agent-start", self.JID, "approver", "--round", "2")
        self.ok("agent-end", self.JID, "approver")
        ev = [e for e in self.events() if e["event"].startswith("agent-")]
        self.assertEqual([(e["event"], e["agent"]) for e in ev],
                         [("agent-start", "approver"), ("agent-end", "approver")])
        self.assertEqual(ev[0]["round"], 2)
        self.assertEqual(self.run_cli("agent-end", self.JID, "builder")[0], 0)  # unmatched: ignored
        with open(os.path.join(self.d, "events.jsonl"), "w") as f:
            for ts, kind, agent in (("2026-01-01T00:00:00Z", "agent-start", "approver"),
                                    ("2026-01-01T00:00:10Z", "agent-start", "reviewer-adversary"),
                                    ("2026-01-01T00:01:40Z", "agent-end", "approver"),
                                    ("2026-01-01T00:05:10Z", "agent-end", "reviewer-adversary"),
                                    ("2026-01-01T01:00:00Z", "agent-start", "approver"),
                                    ("2026-01-01T01:05:00Z", "agent-end", "approver"),
                                    ("2026-01-01T02:00:00Z", "agent-start", "approver")):  # never ended
                f.write(json.dumps({"ts": ts, "event": kind, "job": self.JID, "agent": agent}) + "\n")
        summary = json.loads(self.ok("metrics").splitlines()[0])
        self.assertEqual(summary["agents"]["approver"], {"n": 2, "p50Sec": 200, "maxSec": 300})
        self.assertEqual(summary["agents"]["reviewer-adversary"], {"n": 1, "p50Sec": 300, "maxSec": 300})


class ReadyTest(Base):
    def ready(self, *args):
        return dict((r["id"], r) for r in
                    (json.loads(l) for l in self.ok("ready", *args).splitlines()))

    def test_start_stack_wait(self):
        self.add("41-store")
        self.add("42-api", blocked_by="41-store")
        self.add("43-ui", blocked_by="41-store,42-api")
        r = self.ready()
        self.assertEqual(r["41-store"]["action"], "start")
        self.assertEqual(r["42-api"]["action"], "wait")
        self.to_pr_open("41-store")
        r = self.ready()
        self.assertEqual((r["42-api"]["action"], r["42-api"]["base"]), ("stack", "factory/41-store"))
        self.assertEqual(r["43-ui"]["action"], "wait")

    def test_max_parallel(self):
        for i in (1, 2, 3):
            self.add("%d-t" % i)
        acts = [r["action"] for r in self.ready("--max-parallel", 2).values()]
        self.assertEqual(sorted(acts), ["start", "start", "wait"])

    def test_dependents(self):
        self.add("41-store")
        self.add("42-api", blocked_by="41-store")
        self.ok("transition", "42-api", "spec")
        self.ok("set", "42-api", "base=factory/41-store")
        self.assertIn("42-api", self.ok("dependents", "41-store"))


class LockTest(Base):
    def test_acquire_held_release(self):
        self.ok("lock", "run", "acquire", "--owner", "s1")
        self.ok("lock", "run", "acquire", "--owner", "s1")
        self.assertEqual(self.run_cli("lock", "run", "acquire", "--owner", "s2")[0], 6)
        self.assertEqual(self.run_cli("lock", "run", "release", "--owner", "s2")[0], 6)
        self.ok("lock", "run", "release", "--owner", "s1")
        self.ok("lock", "run", "acquire", "--owner", "s2")

    def test_stale(self):
        self.ok("lock", "ux", "acquire", "--owner", "j1")
        old = time.time() - 3 * 3600
        os.utime(os.path.join(self.d, "ux.lock", "owner"), (old, old))
        self.assertEqual(self.run_cli("lock", "ux", "acquire", "--owner", "j2")[0], 5)

    def test_board_write_is_heartbeat(self):
        self.ok("lock", "run", "acquire", "--owner", "s1")
        owner = os.path.join(self.d, "run.lock", "owner")
        old = time.time() - 3 * 3600
        os.utime(owner, (old, old))
        self.add()
        self.assertGreater(os.path.getmtime(owner), old + 3600)


class MiscTest(Base):
    def test_validate(self):
        self.add()
        self.ok("validate")
        with open(os.path.join(self.d, "board.json"), "w") as f:
            json.dump({"jobs": [{"id": "42-x", "stage": "nope", "blockedBy": ["9-y"]}]}, f)
        code, out, _ = self.run_cli("validate")
        self.assertEqual(code, 1)
        self.assertIn("unknown stage", out)
        self.assertIn("unknown job", out)

    def test_epic(self):
        self.add("41-a", epic="40", epic_base=SHA1)
        self.add("42-b", epic="40")
        e = json.loads(self.ok("epic", 40))
        self.assertEqual((e["total"], e["done"], e["base"]), (2, False, SHA1))

    def test_metrics(self):
        self.add()
        self.to_pr_open()
        self.ok("transition", "42-rate-limit", "merged")
        summary = json.loads(self.ok("metrics").splitlines()[0])
        self.assertEqual((summary["merged"], summary["firstPassRate"]), (1, 1.0))
        self.assertTrue(os.path.exists(os.path.join(self.d, "metrics.json")))

    def test_stuck(self):
        self.add()
        self.ok("transition", "42-rate-limit", "spec")
        self.assertEqual(self.ok("stuck", "--minutes", 60), "")
        self.assertIn("42-rate-limit", self.ok("stuck", "--minutes", 0))

    def test_diff_match(self):
        repo = os.path.join(self.tmp.name, "repo")
        os.mkdir(repo)

        def git(*a):
            subprocess.run(("git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t") + a,
                           check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        git("init", "-q", "-b", "main")
        open(os.path.join(repo, "a.txt"), "w").close()
        git("add", "."), git("commit", "-qm", "init")
        git("switch", "-qc", "factory/1-x")
        os.makedirs(os.path.join(repo, ".github", "workflows"))
        open(os.path.join(repo, ".github", "workflows", "ci.yml"), "w").close()
        open(os.path.join(repo, "b.txt"), "w").close()
        git("add", "."), git("commit", "-qm", "work")
        profile = os.path.join(self.d, "profile.md")
        with open(profile, "w") as f:
            f.write("risk_globs: .github/**, **/migrations/**   # comment\nui_globs: none\n")
        common = ["--profile", profile, "--base", "main", "--head", "factory/1-x", "--repo", repo]
        code, out, _ = self.run_cli("diff-match", "--key", "risk_globs", *common)
        self.assertEqual((code, out.strip()), (10, ".github/workflows/ci.yml"))
        self.assertEqual(self.run_cli("diff-match", "--key", "ui_globs", *common)[0], 0)


class ConflictsTest(Base):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp.name, "repo")
        os.mkdir(self.repo)
        self.git("init", "-q", "-b", "main")
        for f in ("a.txt", "auth.py", "c.txt"):
            self.write(f, "base\n")
        self.git("add", "."), self.git("commit", "-qm", "init")
        self.git("switch", "-qc", "factory/1-x")
        self.write("a.txt", "branch\n"), self.write("auth.py", "branch\n")
        self.git("commit", "-qam", "work")
        self.git("switch", "-q", "main")
        self.profile = os.path.join(self.d, "profile.md")
        with open(self.profile, "w") as f:
            f.write("risk_globs: auth.py\n")
        self.add("1-x")

    def git(self, *a):
        subprocess.run(("git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t") + a,
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def write(self, name, text):
        with open(os.path.join(self.repo, name), "w") as f:
            f.write(text)

    def check(self):
        return self.run_cli("conflicts", "1-x", "--base", "main", "--head", "factory/1-x",
                            "--profile", self.profile, "--repo", self.repo)

    def test_clean_merge(self):
        self.write("c.txt", "main\n"), self.git("commit", "-qam", "main moved")
        code, out, _ = self.check()
        self.assertEqual((code, out.strip()), (0, "clean"))
        self.assertNotIn("conflicts", self.job("1-x"))

    def test_conflict_goes_to_builder_then_human(self):
        self.write("a.txt", "main\n"), self.git("commit", "-qam", "main moved")
        code, out, _ = self.check()
        self.assertEqual((code, out.strip(), self.job("1-x")["conflicts"]), (11, "a.txt", 1))
        self.assertEqual(self.check()[0], 11)
        code, _, err = self.check()
        self.assertEqual(code, 12)
        self.assertIn("conflict #3", err)

    def test_conflict_in_risk_path_needs_human(self):
        self.write("auth.py", "main\n"), self.git("commit", "-qam", "main moved")
        code, out, err = self.check()
        self.assertEqual((code, out.strip()), (12, "auth.py"))
        self.assertIn("risk paths: auth.py", err)


if __name__ == "__main__":
    unittest.main()

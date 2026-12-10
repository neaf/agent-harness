"""run_state.py: run state under `.ai-notes/`, and the move of a run from its old root folder (FR-XS-03, FR-XS-07)."""
import json, os, subprocess, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "run_state.py"
ISOLATED = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com", "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com"}


class RunState(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.repo = self.tmp / "shop"
        self.git("init", "-q", str(self.repo), cwd=self.tmp)
        self.env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CONFIG_DIR")}
        self.env.update(ISOLATED, HOME=str(self.home), PYTHONDONTWRITEBYTECODE="1")

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)], check=True)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=dict(os.environ, **ISOLATED),
                              capture_output=True, text=True, check=True).stdout

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def exclude(self, *lines):
        self.write(".git/info/exclude", "".join(line + "\n" for line in lines))

    def run_state(self, *args, **env):
        done = subprocess.run(["/usr/bin/python3", "-I", str(SCRIPT), *args], cwd=self.repo,
                              env=dict(self.env, **env), capture_output=True, text=True)
        return done.returncode, done.stdout.strip(), done.stderr.strip()

    def live(self, sid, cwd):
        """A pid file for a process that runs (this test's), and that session's transcript."""
        sessions = self.home / ".claude" / "sessions"
        sessions.mkdir(parents=True, exist_ok=True)
        (sessions / f"{os.getpid()}.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": sid,
                                                                  "cwd": str(cwd), "status": "busy"}))
        transcript = self.home / ".claude" / "projects" / "-shop" / f"{sid}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        return transcript

    def test_FR_XS_03_a_new_run_goes_under_ai_notes(self):
        self.assertEqual(self.run_state("attack-plan", "billing"), (0, "new .ai-notes/billing/", ""))
        self.assertEqual(self.run_state("rearch"), (0, "new .ai-notes/rearch/", ""))

    def test_FR_XS_07_a_run_at_the_new_place_wins_and_the_old_folder_stays(self):
        self.write(".ai-notes/billing/STATE.md", "Next: step 2.\n")
        self.write(".attack-plan/billing/STATE.md", "Next: step 1.\n")
        self.assertEqual(self.run_state("attack-plan", "billing")[1],
                         "use .ai-notes/billing/ (.attack-plan/billing/ is left as it is)")
        self.assertTrue((self.repo / ".attack-plan/billing/STATE.md").is_file())

    def test_FR_XS_07_an_excluded_run_moves_stays_private_and_its_paths_follow(self):
        self.exclude("# local", ".attack-plan/")
        self.write(".attack-plan/billing/STATE.md",
                   f"Next: Continue from .attack-plan/billing/STATE.md.\nFull: {self.repo}/.attack-plan/billing/ledger.md\n"
                   "Code: [app](../../src/app.py). Sibling: .attack-plan/billing-old/STATE.md\n")
        self.write(".attack-plan/billing/draft/attack-plan.md", "See `draft/evidence.md` and ../../../src/app.py\n")
        self.write(".attack-plan/other/STATE.md", "Another run.\n")
        code, line, _ = self.run_state("attack-plan", "billing")
        self.assertEqual((code, line), (0, "moved .ai-notes/billing/ from .attack-plan/billing/ "
                                           "(moved, 1 file with paths rewritten, exclude: .ai-notes/billing/ added)"))
        state = (self.repo / ".ai-notes/billing/STATE.md").read_text()
        self.assertIn("Continue from .ai-notes/billing/STATE.md.", state)
        self.assertIn(f"Full: {self.repo}/.ai-notes/billing/ledger.md", state)
        self.assertIn("[app](../../src/app.py)", state)
        self.assertIn("Sibling: .attack-plan/billing-old/STATE.md", state)
        self.assertEqual((self.repo / ".ai-notes/billing/draft/attack-plan.md").read_text(),
                         "See `draft/evidence.md` and ../../../src/app.py\n")
        self.assertFalse((self.repo / ".attack-plan/billing").exists())
        self.assertEqual((self.repo / ".git/info/exclude").read_text(), "# local\n.attack-plan/\n.ai-notes/billing/\n")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_FR_XS_07_the_last_run_takes_the_old_exclude_line_with_it(self):
        self.exclude(".ai-notes/", ".attack-plan/")
        self.write(".attack-plan/billing/STATE.md", "Next.\n")
        self.assertEqual(self.run_state("attack-plan", "billing")[1],
                         "moved .ai-notes/billing/ from .attack-plan/billing/ "
                         "(moved, 0 files with paths rewritten, exclude: 1 old line removed)")
        self.assertFalse((self.repo / ".attack-plan").exists())
        self.assertEqual((self.repo / ".git/info/exclude").read_text(), ".ai-notes/\n")

    def test_FR_XS_07_a_tracked_rearch_moves_with_git_mv_and_its_links_go_one_level_deeper(self):
        self.write("src/a.py", "")
        self.write(".rearch/STATE.md", "Use the rearchitect skill. Continue from .rearch/STATE.md.\n"
                                       "Branch: rearch/2026-10-29. See [a](../src/a.py) and [p](phases.md).\n")
        self.write(".rearch/audit/core.md", "Read ../../src/a.py and ../STATE.md\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "setup")
        self.write(".rearch/audit/new.md", "Untracked.\n")
        line = self.run_state("rearch")[1]
        self.assertEqual(line, "moved .ai-notes/rearch/ from .rearch/ (git mv, 2 files with paths rewritten)")
        self.assertEqual((self.repo / ".ai-notes/rearch/STATE.md").read_text(),
                         "Use the rearchitect skill. Continue from .ai-notes/rearch/STATE.md.\n"
                         "Branch: rearch/2026-10-29. See [a](../../src/a.py) and [p](phases.md).\n")
        self.assertEqual((self.repo / ".ai-notes/rearch/audit/core.md").read_text(),
                         "Read ../../../src/a.py and ../STATE.md\n")
        self.assertTrue((self.repo / ".ai-notes/rearch/audit/new.md").is_file())
        self.assertFalse((self.repo / ".rearch").exists())
        self.assertEqual(self.git("ls-files").split(), [".ai-notes/rearch/STATE.md", ".ai-notes/rearch/audit/core.md",
                                                        "src/a.py"])
        self.assertEqual(self.git("diff", "--name-only"), "")  # the rewrites are staged with the move
        self.assertIn("?? .ai-notes/rearch/audit/new.md", self.git("status", "--porcelain").splitlines())

    def test_FR_XS_07_a_live_session_in_the_run_log_keeps_the_old_folder(self):
        self.write(".attack-plan/billing/STATE.md", "Next.\n")
        self.write(".attack-plan/billing/sessions.md",
                   "# Sessions\n\n- 2026-12-09 | Claude Code | sess-1 | ~/elsewhere | - | Drafted step 1.\n")
        self.live("sess-1", self.tmp / "elsewhere")
        code, line, _ = self.run_state("attack-plan", "billing")
        self.assertEqual(code, 0)
        self.assertTrue(line.startswith(f"kept .attack-plan/billing/: a live session uses it (pid {os.getpid()}, "))
        self.assertTrue((self.repo / ".attack-plan/billing/STATE.md").is_file())
        self.assertFalse((self.repo / ".ai-notes").exists())

    def test_FR_XS_07_a_live_session_in_the_repo_that_names_the_folder_keeps_it_but_this_session_does_not(self):
        self.write(".rearch/STATE.md", "Phase 2.\n")
        self.live("sess-2", self.repo).write_text(json.dumps({"cwd": str(self.repo), "message": "read .rearch/STATE.md"}) + "\n")
        self.assertTrue(self.run_state("rearch")[1].startswith("kept .rearch/: a live session uses it"))
        self.assertTrue(self.run_state("rearch", CLAUDE_CODE_SESSION_ID="sess-2")[1].startswith("moved .ai-notes/rearch/"))

    def test_FR_XS_07_a_live_session_in_the_repo_on_other_work_does_not_keep_it(self):
        self.write(".rearch/STATE.md", "Phase 2.\n")
        self.live("sess-3", self.repo).write_text(json.dumps({"cwd": str(self.repo), "message": "fix the tests"}) + "\n")
        self.assertTrue(self.run_state("rearch")[1].startswith("moved .ai-notes/rearch/ from .rearch/"))

    def test_FR_XS_07_a_name_in_both_places_keeps_the_old_folder(self):
        self.write(".ai-notes/billing/ledger.md", "Notes.\n")
        self.write(".attack-plan/billing/ledger.md", "Facts.\n")
        self.write(".attack-plan/billing/STATE.md", "Next.\n")
        self.assertEqual(self.run_state("attack-plan", "billing")[1],
                         "kept .attack-plan/billing/: .ai-notes/billing/ also holds ledger.md")

    def test_bad_arguments_exit_2(self):
        self.assertEqual(self.run_state("attack-plan")[0], 2)
        self.assertEqual(self.run_state("attack-plan", "../x")[0], 2)
        self.assertEqual(self.run_state("rearch", "x")[0], 2)


if __name__ == "__main__":
    unittest.main()

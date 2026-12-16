"""sessions.py: the session log of an area, transcript paths, --find and --add (FR-NOTES-13..16).

Every transcript, id, title and folder here is invented.
"""
import contextlib, io, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sessions.py"
sys.path.insert(0, str(SCRIPT.parent))
import sessions  # noqa: E402
import claude_code  # noqa: E402  (on sys.path through sessions)

LOGGED = "11111111-aaaa-4aaa-8aaa-000000000001"
UNLOGGED = "22222222-bbbb-4bbb-8bbb-000000000002"
FILLER = "33333333-cccc-4ccc-8ccc-000000000003"
OTHER = "44444444-dddd-4ddd-8ddd-000000000004"
VIA_SUB = "55555555-eeee-4eee-8eee-000000000005"
SECRET_TEXT = "the invented prompt body that must never be printed"


class Sessions(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.home = self.tmp / "home"
        self.repo = self.home / "dev" / "shop"
        self.area = self.repo / ".ai-notes" / "checkout"
        self.area.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.claude = self.home / ".claude"
        self.project = self.claude / "projects" / "-x-dev-shop"
        self.project.mkdir(parents=True)
        cwd = str(self.repo)
        self.transcript(LOGGED, "2026-12-01", cwd, f"read .ai-notes/checkout/README.md {SECRET_TEXT}",
                        ai_title="Checkout plan")
        self.transcript(UNLOGGED, "2026-12-03", cwd, "edit .ai-notes/checkout/plan.md",
                        ai_title="Generated name", custom_title="Checkout | totals")
        self.transcript(FILLER, "2026-12-05", cwd, "update .ai-notes/checkout/README.md")
        self.transcript(OTHER, "2026-12-04", cwd, "work on .ai-notes/billing/README.md", ai_title="Billing")
        self.transcript(VIA_SUB, "2026-12-06", cwd, "spawn a reader")
        sub = self.project / VIA_SUB / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-a1b2c3.jsonl").write_text(json.dumps({"type": "user", "message": "read .ai-notes/checkout"}) + "\n")
        (self.project / LOGGED / "subagents").mkdir(parents=True)
        (self.project / LOGGED / "subagents" / "agent-f00d.jsonl").write_text("{}\n")
        self.log = self.area / "sessions.md"
        self.log.write_text(sessions.HEADER
                            + f"- 2026-12-01 | Claude Code | {LOGGED} | ~/dev/shop | - | Wrote the plan.\n"
                            + "  - subagent | f00d | Read the code.\n"
                            + "- 2026-12-02 | opencode | ses_invented | ~/dev/shop | Totals | Checked totals.\n"
                            + "- 2026-12-05 | Plumie (Claude Code) | ? | ~/dev/shop | - | Fixed the README.\n")

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)], check=True)

    def transcript(self, sid, date, cwd, text, ai_title=None, custom_title=None):
        entries = [{"type": "queue-operation", "sessionId": sid},
                   {"type": "user", "timestamp": f"{date}T10:00:00.000Z", "cwd": cwd, "message": text}]
        if ai_title:
            entries.append({"type": "ai-title", "aiTitle": ai_title, "sessionId": sid})
        if custom_title:
            entries.append({"type": "custom-title", "customTitle": custom_title, "sessionId": sid})
        (self.project / f"{sid}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sessions.main(["checkout", "--repo", str(self.repo), "--home", str(self.home),
                                  "--claude-dir", str(self.claude), *args])
        return code, out.getvalue(), err.getvalue()

    def test_parse_log(self):
        rows = sessions.parse(self.log.read_text())
        self.assertEqual([r["id"] for r in rows], [LOGGED, "ses_invented", "?"])
        self.assertEqual(rows[0]["subagents"], [{"id": "f00d", "did": "Read the code."}])
        self.assertEqual(rows[2]["host"], "Plumie (Claude Code)")

    def test_list(self):
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), 4)
        self.assertIn(f"~/.claude/projects/-x-dev-shop/{LOGGED}.jsonl", lines[0])
        self.assertIn("transcripts unverified for this host", lines[1])
        self.assertIn("no id", lines[2])
        self.assertEqual(lines[3], "checkout: 3 sessions, 1 with transcripts, 1 without id, 1 subagents "
                                   "(~/dev/shop/.ai-notes/checkout/sessions.md)")

    def test_verbose_shows_title_from_transcript_and_subagent_path(self):
        _, out, _ = self.run_cli("-v")
        self.assertIn("title: Checkout plan | folder: ~/dev/shop | did: Wrote the plan.", out)
        self.assertIn(f"subagent f00d  ~/.claude/projects/-x-dev-shop/{LOGGED}/subagents/agent-f00d.jsonl", out)

    def test_find_lists_and_writes_nothing(self):
        before = self.log.read_text()
        _, out, _ = self.run_cli("--find")
        self.assertEqual(self.log.read_text(), before)
        self.assertIn("fill: line 8 -> " + FILLER, out)
        self.assertIn(f"not in log: 2026-12-03  {UNLOGGED}  ~/dev/shop  Checkout | totals", out)
        self.assertIn(f"not in log: 2026-12-06  {VIA_SUB}", out)
        self.assertNotIn(OTHER, out)
        self.assertNotIn(SECRET_TEXT, out)
        self.assertTrue(out.splitlines()[-1].startswith("2 sessions mention .ai-notes/checkout and are not in the log, "
                                                        "1 fill a missing id"))

    def test_add_appends_and_fills(self):
        _, out, _ = self.run_cli("--add")
        self.assertIn("added 2 lines, filled 1 ids", out)
        rows = sessions.parse(self.log.read_text())
        self.assertEqual([r["id"] for r in rows], [LOGGED, "ses_invented", FILLER, UNLOGGED, VIA_SUB])
        self.assertEqual(rows[2]["did"], "Fixed the README.")
        self.assertEqual(rows[3]["title"], "Checkout / totals")
        self.assertEqual(rows[3]["did"], sessions.FOUND)
        self.assertNotIn(SECRET_TEXT, self.log.read_text())
        _, out, _ = self.run_cli("--find")
        self.assertTrue(out.splitlines()[-1].startswith("0 sessions mention"))

    def test_add_without_titles_and_without_log(self):
        self.log.unlink()
        self.run_cli("--add", "--no-titles")
        text = self.log.read_text()
        self.assertTrue(text.startswith("# Sessions"))
        rows = sessions.parse(text)
        self.assertEqual(len(rows), 4)
        self.assertEqual({r["title"] for r in rows}, {"-"})

    def test_bad_area(self):
        code, err = self.run_cli_area("nowhere")
        self.assertEqual(code, 2)
        self.assertIn("no area folder", err)

    def run_cli_area(self, area):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sessions.main([area, "--repo", str(self.repo), "--home", str(self.home),
                                  "--claude-dir", str(self.claude)])
        return code, err.getvalue()

    def test_area_folder_path(self):
        code, _ = self.run_cli_area(str(self.area))
        self.assertEqual(code, 0)

    def test_config_dir(self):
        self.assertEqual(claude_code.config_dir("/h", env={}), Path("/h/.claude"))
        self.assertEqual(claude_code.config_dir("/h", env={"CLAUDE_CONFIG_DIR": "/c"}), Path("/c"))

    def test_script_runs_isolated(self):
        done = subprocess.run(["/usr/bin/python3", "-I", str(SCRIPT), "checkout", "--repo", str(self.repo),
                               "--home", str(self.home), "--claude-dir", str(self.claude)],
                              capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("3 sessions", done.stdout)

    # FR-NOTES-18: the session log hook.
    def run_hook(self, payload, *args):
        """sessions.py --hook as Claude Code runs it: the JSON on stdin, from another folder."""
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run(["/usr/bin/python3", "-I", str(SCRIPT), "--hook", "--home", str(self.home), *args],
                              input=stdin, capture_output=True, text=True, cwd=str(self.tmp),
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))

    def payload(self, sid, cwd=None, event="SessionEnd"):
        return {"session_id": sid, "transcript_path": str(self.project / f"{sid}.jsonl"),
                "cwd": str(cwd or self.repo), "hook_event_name": event, "reason": "other"}

    def test_hook_logs_only_the_areas_the_session_touched(self):
        (self.repo / ".ai-notes" / "billing").mkdir()
        (self.repo / ".ai-notes" / "infra").mkdir()
        (self.repo / ".git" / "info" / "exclude").write_text(".ai-notes/\n")  # a private area is logged too
        done = self.run_hook(self.payload(UNLOGGED, cwd=self.repo / ".ai-notes"))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout.splitlines(), [
            "Session log: added this session's line to .ai-notes/checkout/sessions.md; "
            "rewrite its last field, `-`, to what it did."])
        self.assertEqual(self.log.read_text().splitlines()[-1],
                         f"- 2026-12-03 | Claude Code | {UNLOGGED} | ~/dev/shop | Checkout / totals | -")
        self.assertFalse((self.repo / ".ai-notes" / "billing" / "sessions.md").exists())
        self.assertFalse((self.repo / ".ai-notes" / "infra" / "sessions.md").exists())
        self.assertNotIn(SECRET_TEXT, done.stdout + self.log.read_text())
        before = self.log.read_text()
        again = self.run_hook(self.payload(UNLOGGED, event="PreCompact"))
        self.assertEqual((again.returncode, again.stdout, self.log.read_text()), (0, "", before))
        self.assertEqual(subprocess.run(["git", "-C", str(self.repo), "status", "--porcelain"],
                                        capture_output=True, text=True).stdout, "")

    def test_hook_creates_a_missing_log_from_a_subagent_mention(self):
        self.log.unlink()
        done = self.run_hook(self.payload(VIA_SUB), "--no-titles")
        self.assertEqual(done.returncode, 0)
        text = self.log.read_text()
        self.assertTrue(text.startswith(sessions.HEADER))
        self.assertEqual([(r["id"], r["title"], r["did"]) for r in sessions.parse(text)], [(VIA_SUB, "-", "-")])

    def test_hook_skips_a_logged_session_and_survives_bad_input(self):
        before = self.log.read_text()
        for payload in (self.payload(LOGGED), "not json", "[]", {"session_id": "../x"},
                        dict(self.payload(UNLOGGED), transcript_path=str(self.tmp / "gone.jsonl"))):
            done = self.run_hook(payload)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""), payload)
        self.assertEqual(self.log.read_text(), before)

    def test_hook_outside_a_repo_and_on_a_big_transcript_is_quick(self):
        import time
        self.assertIsNone(sessions.hook(self.payload(UNLOGGED, cwd=self.tmp), self.home))
        filler = json.dumps({"type": "assistant", "message": "x" * 2000}) + "\n"
        with open(self.project / f"{OTHER}.jsonl", "a") as handle:
            handle.write(filler * 25_000)  # about 50 MB
            handle.write(json.dumps({"type": "user", "message": "open .ai-notes/checkout/README.md"}) + "\n")
        start = time.monotonic()
        line = sessions.hook(self.payload(OTHER), self.home)
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertIn(".ai-notes/checkout/sessions.md", line)


if __name__ == "__main__":
    unittest.main()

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


if __name__ == "__main__":
    unittest.main()

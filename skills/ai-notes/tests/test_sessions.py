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
        cwd = self.cwd = str(self.repo)
        self.transcript(LOGGED, "2026-12-01", cwd, [SECRET_TEXT, ("Read", {"file_path": self.note("README.md")})],
                        ai_title="Checkout plan")
        self.transcript(UNLOGGED, "2026-12-03", cwd, [("Edit", {"file_path": self.note("plan.md"),
                                                               "old_string": "a", "new_string": "b"})],
                        ai_title="Generated name", custom_title="Checkout | totals")
        self.transcript(FILLER, "2026-12-05", cwd, [("Bash", {"command": "sed -i '' s/a/b/ .ai-notes/checkout/README.md"})])
        self.transcript(OTHER, "2026-12-04", cwd, [("Read", {"file_path": f"{cwd}/.ai-notes/billing/README.md"})],
                        ai_title="Billing")
        self.transcript(VIA_SUB, "2026-12-06", cwd, ["spawn a reader"])
        sub = self.project / VIA_SUB / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-a1b2c3.jsonl").write_text(json.dumps(self.call(cwd, "Read", {"file_path": self.note("x.md")})) + "\n")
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

    def note(self, name, area="checkout"):
        return f"{self.repo}/.ai-notes/{area}/{name}"

    @staticmethod
    def call(cwd, name, args):
        """An assistant entry with one tool_use block, in the shape Claude Code.md's tool-call quirk records."""
        return {"type": "assistant", "cwd": cwd, "message": {"role": "assistant", "content": [
            {"type": "text", "text": "next"}, {"type": "tool_use", "id": "toolu_x", "name": name, "input": args}]}}

    @staticmethod
    def result(cwd, text):
        return {"type": "user", "cwd": cwd, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_x", "content": text}]}}

    def transcript(self, sid, date, cwd, items, ai_title=None, custom_title=None):
        """items: user text (str), a tool call (name, input), or a ready entry (dict)."""
        entries = [{"type": "queue-operation", "sessionId": sid},
                   {"type": "user", "timestamp": f"{date}T10:00:00.000Z", "cwd": cwd, "message": "start"}]
        for item in items:
            entries.append(item if isinstance(item, dict) else
                           {"type": "user", "cwd": cwd, "message": item} if isinstance(item, str) else
                           self.call(cwd, *item))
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
        self.assertTrue(out.splitlines()[-1].startswith("2 sessions read or wrote .ai-notes/checkout and are not in "
                                                        "the log, 1 fill a missing id"))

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
        self.assertTrue(out.splitlines()[-1].startswith("0 sessions read or wrote"))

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
            handle.write(json.dumps(self.call(self.cwd, "Read", {"file_path": self.note("README.md")})) + "\n")
        start = time.monotonic()
        line = sessions.hook(self.payload(OTHER), self.home)
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertIn(".ai-notes/checkout/sessions.md", line)

    # FR-NOTES-20: only a read or a write inside the area counts.
    def mentions_only(self, sid, extra=()):
        """A session that lists `.ai-notes/`, greps it, follows a link and gets the way of working, then works
        in `extra` only: the 2026-12-16 repro, with three areas."""
        for name in ("billing", "infra"):
            (self.repo / ".ai-notes" / name).mkdir(exist_ok=True)
        cwd = self.cwd
        self.transcript(sid, "2026-12-07", cwd, [
            "way of working: log the session in .ai-notes/checkout/sessions.md and .ai-notes/<area>/",
            ("Bash", {"command": "ls .ai-notes/ && find .ai-notes/billing -name '*.md'"}),
            self.result(cwd, ".ai-notes/checkout\n.ai-notes/billing\n.ai-notes/infra"),
            ("Bash", {"command": "grep -rn totals .ai-notes/ | head; git status --short .ai-notes/infra"}),
            self.result(cwd, ".ai-notes/infra/README.md:2: see .ai-notes/checkout/plan.md"),
            ("Grep", {"pattern": "totals", "path": f"{cwd}/.ai-notes/checkout"}),
            ("Glob", {"pattern": ".ai-notes/checkout/*.md"}),
            ("Bash", {"command": 'git commit -m "link .ai-notes/billing/README.md"'}),
            *extra])

    def test_listing_grep_link_and_way_of_working_do_not_log(self):
        sid = "66666666-ffff-4fff-8fff-000000000006"
        self.mentions_only(sid)
        self.assertEqual(sessions.used_areas(self.project / f"{sid}.jsonl", ["checkout", "billing", "infra"]), set())
        self.assertIsNone(sessions.hook(self.payload(sid), self.home))
        _, out, _ = self.run_cli("--find")
        self.assertNotIn(sid, out)

    def test_a_read_or_edit_in_one_area_logs_that_area_only(self):
        sid = "66666666-ffff-4fff-8fff-000000000006"
        self.mentions_only(sid, [("Read", {"file_path": self.note("README.md", "infra")}),
                                 ("Bash", {"command": "cd .ai-notes/infra && cat >> plan.md <<'EOF'\nit's done\nEOF"})])
        line = sessions.hook(self.payload(sid), self.home)
        self.assertEqual(line, "Session log: added this session's line to .ai-notes/infra/sessions.md; "
                               "rewrite its last field, `-`, to what it did.")
        self.assertNotIn(sid, self.log.read_text())
        self.assertFalse((self.repo / ".ai-notes" / "billing" / "sessions.md").exists())

    def test_a_subagent_edit_logs_the_parent_session(self):
        sid = "66666666-ffff-4fff-8fff-000000000006"
        self.mentions_only(sid)
        sub = self.project / sid / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-c0ffee.jsonl").write_text(json.dumps(self.call(self.cwd, "Write", {
            "file_path": self.note("notes.md", "billing"), "content": "x"})) + "\n")
        self.assertIn(".ai-notes/billing/sessions.md", sessions.hook(self.payload(sid), self.home))

    def test_shell_commands_that_open_or_change_a_file(self):
        def areas(command, cwd="/r"):
            paths, words = sessions.shell_targets(command, cwd)
            return {m.group(1) for m in map(sessions.IN_AREA.search, paths) if m} | {w for w in words if w == "a"}
        for command in ("cat .ai-notes/a/README.md", "sed -n 1,9p /r/.ai-notes/a/x.md", "echo x > .ai-notes/a/f",
                        "printf x | tee -a .ai-notes/a/f", "git -C /r add .ai-notes/a/", "git mv .ai-notes/a .ai-notes/b",
                        "cd .ai-notes && head a/README.md", "/usr/bin/python3 -I ~/s/sessions.py a --find",
                        "X=1 bash ~/s/fix.sh .ai-notes/a/x.md", "cat <<'EOF' > .ai-notes/a/n.md\nit's\nEOF"):
            self.assertIn("a", areas(command), command)
        for command in ("ls .ai-notes/a", "find .ai-notes/a -name x", "grep -rn x .ai-notes/a/README.md",
                        "git status .ai-notes/a", "git log -- .ai-notes/a", "echo see .ai-notes/a/README.md",
                        "# cat .ai-notes/a/x\nls", "cat .ai-notes/*/README.md", "git commit -m 'in .ai-notes/a/x'"):
            self.assertEqual(areas(command), set(), command)

    def test_prune_finds_hook_lines_of_sessions_that_never_worked_here(self):
        wrong = "66666666-ffff-4fff-8fff-000000000006"
        self.mentions_only(wrong)
        written = "77777777-aaaa-4aaa-8aaa-000000000007"
        self.transcript(written, "2026-12-08", self.cwd, ["mentions .ai-notes/checkout only"])
        with open(self.log, "a") as handle:
            handle.write(f"- 2026-12-03 | Claude Code | {UNLOGGED} | ~/dev/shop | Totals | -\n"
                         f"- 2026-12-07 | Claude Code | {wrong} | ~/dev/shop | Secret title | -\n"
                         f"- 2026-12-08 | Claude Code | {written} | ~/dev/shop | - | Wrote the summary.\n"
                         f"- 2026-12-09 | Claude Code | {OTHER} | ~/dev/shop | - | {sessions.FOUND}\n"
                         "- 2026-12-09 | Claude Code | 88888888-0000-4000-8000-000000000008 | ~/dev/shop | - | -\n")
        before = self.log.read_text()
        code, out, _ = self.run_cli("--prune")
        self.assertEqual((code, self.log.read_text()), (0, before))
        self.assertEqual(out.splitlines()[-3:], [
            f"prune: line 10  2026-12-07  {wrong}", f"prune: line 12  2026-12-09  {OTHER}",
            "2 lines the hook or --add wrote for sessions that never read or wrote .ai-notes/checkout, "
            "1 kept without a transcript; --write removes them"])
        self.assertNotIn("Secret title", out)
        code, out, _ = self.run_cli("--prune", "--write")
        self.assertIn("removed 2 lines", out.splitlines()[-1])
        self.assertEqual([r["id"] for r in sessions.parse(self.log.read_text())],
                         [LOGGED, "ses_invented", "?", UNLOGGED, written, "88888888-0000-4000-8000-000000000008"])
        self.assertEqual(self.log.read_text(), before.replace(before.splitlines(True)[9], "")
                         .replace(before.splitlines(True)[11], ""))
        _, out, _ = self.run_cli("--prune")
        self.assertTrue(out.splitlines()[-1].startswith("0 lines"))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            sessions.main(["checkout", "--write"])


if __name__ == "__main__":
    unittest.main()

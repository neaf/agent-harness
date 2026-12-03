"""overview.py: notes parsing, stages, blockers, stacks, the page and the run, with a fake gh and a temp git repo.

All data is invented. Every test that runs git uses a throwaway HOME and no user or system git config.
"""
import io, json, os, re, subprocess, sys, tempfile, unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import overview  # noqa: E402
from github import GhError  # noqa: E402

ISOLATED = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "gc.auto", "GIT_CONFIG_VALUE_0": "0",
            "GIT_CONFIG_KEY_1": "maintenance.auto", "GIT_CONFIG_VALUE_1": "false"}

README = """# Billing M1: invoices

Some text with a table that is not the state:

| PR | note |
|---|---|
| #999 | an older PR of someone else |

## State (start here)

| prefix | PR | ticket | branch | base | status |
|---|---|---|---|---|---|
| BIL M1-1 | #101 | BIL-11 | `bil-1` | main | merged, on QA |
| BIL M1-2 | #102 | BIL-12 | `bil-2` | #101 | draft |
| BIL M1-3 | [#103](https://example.test/103) and #77 | BIL-13 | `bil-3` | `bil-2` | released |

```
| PR | inside a fence |
| #555 | ignored |
```

## Later

| PR | state |
|---|---|
| #888 | not in the start-here section |
"""


def pr(number, title=None, state="OPEN", base="main", head=None, draft=False, decision=None, queue=None,
       requested=(), threads=(), events=(), url=None):
    return {"number": number, "title": title if title is not None else f"[BIL M1-{number % 100}] Change {number}",
            "url": url or f"https://example.test/{number}", "state": state, "draft": draft, "base": base,
            "head": head or f"bil-{number % 100}", "merged_at": None, "review_decision": decision,
            "queue": queue, "requested": list(requested), "threads": list(threads), "events": list(events),
            "threads_partial": False}


def run_item(name, conclusion="SUCCESS", status="COMPLETED"):
    return {"name": name, "workflowName": "ci", "status": status, "conclusion": conclusion,
            "startedAt": "2026-11-20T10:00:00Z"}


def detail(*items, merge_state="CLEAN", behind=0):
    return {"merge_state": merge_state, "behind": behind, "rollup": list(items) or [run_item("test")]}


class NotesTest(unittest.TestCase):
    """FR-PRO-02: the notes table."""

    def test_FR_PRO_02_the_start_here_tables_name_the_prs_outside_fences(self):
        notes = overview.parse_notes(README)
        self.assertEqual(sorted(n for n, note in notes.items() if note["primary"]), [101, 102, 103])
        self.assertNotIn(555, notes)
        self.assertEqual(notes[101]["prefix"], ("M1", "1"))
        self.assertEqual(notes[101]["ticket"], "BIL-11")
        self.assertEqual(notes[102]["base"], 101)
        self.assertEqual(notes[103]["base"], "bil-2")
        self.assertEqual(overview.notes_stage(notes[101]["status"]), "qa")
        self.assertEqual(overview.notes_stage(notes[103]["status"]), "released")
        self.assertIsNone(overview.notes_stage(notes[102]["status"]))

    def test_FR_PRO_02_without_a_start_here_section_every_table_counts(self):
        notes = overview.parse_notes("# X\n\n| # | workstream | state |\n|---|---|---|\n| M2-4 | api | T-1, #42, draft |\n")
        self.assertEqual(notes[42]["prefix"], ("M2", "4"))
        self.assertTrue(notes[42]["primary"])

    def test_FR_PRO_02_base_and_stack_notes_in_any_cell_and_other_tables_fill_gaps(self):
        text = ("# X\n\n## Workstreams\n\n| # | workstream | state |\n|---|---|---|\n"
                "| M1-1 | api | T-1, #11, branch `a`, stack 900 bottom |\n"
                "| M1-2 | api | T-2, #12, branch `b`, base M1-1, draft |\n"
                "| M1-3 | ui | T-3, #13, base master, ui stack bottom |\n"
                "| M1-4 | ui | T-4, #14, base #13, ui stack 901 |\n"
                "| M1-5 | api | #15, base `feature/x-y`, stack #900 |\n"
                "| M1-6 | api | #99, not in the start-here table |\n\n"
                "## State (start here)\n\n| PR | ticket | state |\n|---|---|---|\n"
                + "".join(f"| #{n} [AB M1-{n - 10}] | T-{n - 10} | open |\n" for n in (11, 12, 13, 14, 15)))
        notes = overview.parse_notes(text)
        self.assertEqual(sorted(n for n, note in notes.items() if note["primary"]), [11, 12, 13, 14, 15])
        self.assertEqual(notes[11]["stack"], "900")
        self.assertEqual(notes[12]["base"], ("M1", "1"))
        self.assertEqual(notes[13]["base"], "master")
        self.assertEqual((notes[14]["base"], notes[14]["stack"]), (13, "901"))
        self.assertEqual((notes[15]["base"], notes[15]["stack"]), ("feature/x-y", "900"))
        self.assertEqual(notes[12]["status"], "open")  # the start-here row wins

    def test_FR_PRO_02_the_grouping_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prs.json"
            self.assertEqual(overview.load_grouping(path), ({}, {}))
            path.write_text(json.dumps({"milestones": {"M0": [5, 6]}, "stages": {"on QA": [5], "released": [6]}}))
            self.assertEqual(overview.load_grouping(path), ({5: "M0", 6: "M0"}, {5: "qa", 6: "released"}))
            path.write_text(json.dumps({"stages": {"shipped": [1]}}))
            with self.assertRaisesRegex(ValueError, "unknown stage"):
                overview.load_grouping(path)

    def test_FR_PRO_02_the_title_prefix(self):
        self.assertEqual(overview.title_prefix("[BIL M2-3] Add totals"), (("M2", "3"), "Add totals"))
        self.assertEqual(overview.title_prefix("[M1-QA] Do not merge"), (("M1", "QA"), "Do not merge"))
        self.assertEqual(overview.title_prefix("Add totals [M2-3]"), (None, "Add totals [M2-3]"))
        self.assertEqual(overview.title_prefix("[WIP] Add totals"), (None, "[WIP] Add totals"))


class StageTest(unittest.TestCase):
    """FR-PRO-05: one stage per PR."""

    def stage(self, item, d=None, extra=None):
        return overview.stage_of(item, d, "main", extra)[0]

    def test_FR_PRO_05_stages(self):
        self.assertEqual(self.stage(pr(1, draft=True), detail(run_item("t", "FAILURE"))), "draft")
        self.assertEqual(self.stage(pr(1), detail(run_item("t", None, "IN_PROGRESS"))), "ci")
        self.assertEqual(self.stage(pr(1), detail(run_item("t", "FAILURE"))), "ci")
        self.assertEqual(self.stage(pr(1, decision="REVIEW_REQUIRED"), detail()), "review")
        self.assertEqual(self.stage(pr(1, requested=["ana"]), detail()), "review")
        self.assertEqual(self.stage(pr(1, decision="APPROVED"), detail()), "ready")
        self.assertEqual(self.stage(pr(1), detail()), "ready")
        self.assertEqual(self.stage(pr(1, draft=True, queue={"state": "QUEUED", "position": 1})), "queue")
        self.assertEqual(self.stage(pr(1, state="MERGED")), "merged")
        self.assertEqual(self.stage(pr(1, state="MERGED"), extra="released"), "released")
        self.assertEqual(self.stage(pr(1, state="CLOSED")), "closed")

    def test_FR_PRO_05_a_pr_merged_into_another_branch_is_closed_with_the_reason(self):
        self.assertEqual(overview.stage_of(pr(1, state="MERGED", base="bil-0"), None, "main", None),
                         ("closed", "merged into bil-0, not main"))

    def test_FR_PRO_05_a_superseded_cancelled_run_is_not_a_failure(self):
        items = [run_item("t", "CANCELLED"), dict(run_item("t"), startedAt="2026-11-21T10:00:00Z")]
        self.assertEqual(self.stage(pr(1, decision="APPROVED"), detail(*items)), "ready")


RUNNING = run_item("tests", None, "IN_PROGRESS")
RED = run_item("lint", "FAILURE")


class CategoryTest(unittest.TestCase):
    """FR-PRO-13: what each PR asks of you, one category per PR (storyboard-states.html, option C)."""

    def cat(self, item, d=None, others=()):
        rows = overview.build([item, *others], {item["number"]: d or detail(),
                                                **{o["number"]: detail() for o in others}}, {}, ({}, {}), "main")
        row = next(r for r in rows["rows"] if r["number"] == item["number"])
        return row["category"], row["reason"]

    def test_FR_PRO_13_needs_you(self):
        thread = {"login": "ana", "resolved": False, "is_bot": True}
        self.assertEqual(self.cat(dict(pr(1, threads=[thread]), author="dev"))[0], "needs")  # a bot's thread too
        self.assertEqual(self.cat(pr(1, decision="CHANGES_REQUESTED"))[0], "needs")
        self.assertEqual(self.cat(pr(1, draft=True), detail(merge_state="DIRTY"))[0], "needs")  # a conflict
        self.assertEqual(self.cat(pr(1), detail(RED))[0], "needs")  # red CI out of draft
        self.assertEqual(self.cat(pr(1, events=[{"kind": "queued"}, {"kind": "unqueued", "reason": "MANUAL"}]))[0],
                         "needs")
        self.assertEqual(self.cat(pr(1, decision="APPROVED")), ("needs", "queue it"))
        self.assertEqual(self.cat(pr(1)), ("needs", "queue it"))  # no review required
        self.assertEqual(self.cat(pr(1, draft=True)), ("needs", "mark it ready"))  # green, nothing running

    def test_FR_PRO_13_running(self):
        self.assertEqual(self.cat(pr(1, queue={"state": "QUEUED", "position": 2})), ("running", "merge queue, 2nd"))
        self.assertEqual(self.cat(pr(1), detail(RUNNING)), ("running", "tests"))
        rerun = dict(RED, startedAt="2026-11-20T09:00:00Z")
        self.assertEqual(self.cat(pr(1), detail(rerun, RUNNING | {"name": "lint"}))[0], "running")  # flaky: a rerun runs
        # Any check not finished runs, on a draft too: queued, pending, a status still expected, a bot review.
        for unfinished in (run_item("tests", None, "QUEUED"), run_item("tests", None, "PENDING"),
                           run_item("tests", None, "WAITING"), {"context": "tests", "state": "PENDING"},
                           {"context": "tests", "state": "EXPECTED"}):
            with self.subTest(unfinished=unfinished):
                self.assertEqual(self.cat(pr(1, draft=True), detail(unfinished)), ("running", "tests"))
        self.assertEqual(self.cat(pr(1, draft=True), detail(RUNNING, run_item("review-bot", None, "IN_PROGRESS"))),
                         ("running", "2 checks"))
        qa = pr(6, title="[BIL M1-QA] Do not merge: review app", draft=True)
        self.assertEqual(self.cat(qa, detail(RUNNING)), ("running", "tests"))
        # Finished checks never move.
        self.assertEqual(self.cat(pr(1, draft=True), detail(RED))[0], "draft")
        self.assertEqual(overview.ordinal(1), "1st")
        self.assertEqual(overview.ordinal(13), "13th")

    def test_FR_PRO_13_waiting_draft_merged(self):
        self.assertEqual(self.cat(pr(1, requested=["ana", "core"])), ("waiting", "review by ana, core"))
        below = pr(1, head="bil-1")
        self.assertEqual(self.cat(pr(2, base="bil-1", decision="APPROVED"), others=[below]), ("waiting", "on M1-1"))
        self.assertEqual(self.cat(pr(1, draft=True), detail(RED)), ("draft", ""))  # red CI on a draft is not yours
        # A green draft is yours only as the lowest open PR of its stack.
        self.assertEqual(self.cat(pr(2, base="bil-1", draft=True), others=[below]), ("draft", ""))
        merged_below = pr(1, head="bil-1", state="MERGED")
        self.assertEqual(self.cat(pr(2, draft=True, events=[{"kind": "base", "previous": "bil-1"}]),
                                  others=[merged_below]), ("needs", "mark it ready"))
        self.assertEqual(self.cat(pr(1, state="MERGED")), ("merged", ""))

    def test_FR_PRO_13_a_qa_integration_pr_asks_only_for_a_conflict_or_red_ci(self):
        qa = pr(6, title="[BIL M1-QA] Do not merge: review app", draft=True)
        self.assertEqual(self.cat(qa), ("draft", ""))  # never "mark it ready"
        self.assertEqual(self.cat(qa, detail(merge_state="DIRTY"))[0], "needs")

    def test_FR_PRO_13_the_word_and_its_look(self):
        rows = overview.build([pr(1, decision="APPROVED"), pr(2, queue={"state": "QUEUED", "position": 1}),
                               pr(3, requested=["ana"]), pr(4, draft=True), pr(5, state="MERGED")],
                              {1: detail(), 2: detail(), 3: detail(), 4: detail(RED)}, {}, ({}, {}), "main")["rows"]
        html = [overview.render_row(r) for r in rows]
        words = [re.search(r'<span class="stage c-(\w+)">(?:<span class="ring"[^>]*></span>)?([^<]*)</span>', h)
                 .groups() for h in html]
        self.assertEqual(words, [("needs", "Needs you"), ("running", "Running"), ("waiting", "Waiting"),
                                 ("draft", "Draft"), ("merged", "Merged")])
        self.assertIn(" needs", html[0].split(">")[0])
        self.assertNotIn(" needs", html[1].split(">")[0])
        self.assertNotIn(".pr.needs::after", overview.TEMPLATE.read_text())  # no card edge: the word is the signal
        self.assertIn('<span class="why">queue it</span>', html[0])
        self.assertIn('<span class="ring" aria-hidden="true"></span>', html[1])  # only Running moves
        self.assertEqual(sum('class="ring"' in h for h in html), 1)
        css = overview.TEMPLATE.read_text()
        self.assertIn("animation: spin 1.6s linear infinite", css)
        self.assertIn("@media (prefers-reduced-motion: reduce) { .ring { animation: none; } }", css)
        self.assertIn("border-top: 1px solid var(--hair)", css)  # the hairline
        cards = [pr(1, state="MERGED"), pr(2), pr(3), pr(4, state="MERGED"), pr(5)]
        self.assertEqual([overview.card_classes(cards, i) for i in range(5)],
                         ["", "card card-first", "card card-last", "", "card card-first card-last"])


class BlockerTest(unittest.TestCase):
    """FR-PRO-06: what blocks an open PR."""

    def texts(self, item, d=None):
        return overview.blockers(item, d)

    def test_FR_PRO_06_each_blocker(self):
        found = self.texts(
            pr(1, decision="CHANGES_REQUESTED", requested=["ana", "core"],
               threads=[{"resolved": False, "is_bot": False}, {"resolved": False, "is_bot": True},
                        {"resolved": True, "is_bot": False}],
               events=[{"kind": "queued"}, {"kind": "unqueued", "reason": "FAILED_CHECKS"}]),
            detail(run_item("lint", "FAILURE"), merge_state="DIRTY", behind=4))
        self.assertEqual(found, [
            ("red", "CI failing: lint"), ("red", "conflicts with its base"), ("red", "changes requested"),
            ("red", "removed from the merge queue: failed checks"),  # never "behind its base"
            ("amber", "2 open review threads (1 from people)")])  # pending reviewers: Waiting's reason line

    def test_FR_PRO_06_merged_out_of_the_queue_or_back_in_it_is_no_blocker(self):
        self.assertEqual(self.texts(pr(1, events=[{"kind": "unqueued", "reason": "merged"}]), detail()), [])
        self.assertEqual(self.texts(pr(1, queue={"state": "QUEUED"}, events=[{"kind": "unqueued", "reason": "MANUAL"}]),
                                    detail()), [])
        self.assertEqual(self.texts(pr(1, events=[{"kind": "unqueued", "reason": "MANUAL"}, {"kind": "queued"}]),
                                    detail()), [])

    def test_FR_PRO_06_shards_fold_and_long_lists_shorten(self):
        names = [f"unit ({n})" for n in range(12)] + ["lint", "e2e", "types", "docs", "size"]
        self.assertEqual(overview.short_checks(names)[:3], ["docs", "e2e", "lint"])
        self.assertIn("unit (12 shards)", overview.short_checks(names))
        found = self.texts(pr(1), detail(*[run_item(n, "FAILURE") for n in names]))
        self.assertTrue(found[0][1].endswith("and 2 more"), found[0][1])

    def test_FR_PRO_06_thread_wording(self):
        bot = {"resolved": False, "is_bot": True}
        self.assertEqual(self.texts(pr(1, threads=[bot]), detail()), [("amber", "1 open review thread (from bots)")])

    def test_FR_PRO_06_a_qa_integration_pr_shows_only_red_ci_or_a_conflict(self):
        item = pr(6, title="[BIL M1-QA] Do not merge: review app", requested=["ana"],
                  threads=[{"login": "ana", "resolved": False, "is_bot": False}])
        row = overview.build([item], {6: detail(run_item("lint", "FAILURE"), merge_state="DIRTY")}, {}, ({}, {}),
                             "main")["rows"][0]
        self.assertEqual([t for _, t in row["blockers"]], ["CI failing: lint", "conflicts with its base"])

    def test_FR_PRO_06_the_authors_own_threads_are_notes_not_blockers(self):
        note = {"login": "dev", "resolved": False, "is_bot": False}
        reviewer = {"login": "ana", "resolved": False, "is_bot": False}
        item = dict(pr(1, threads=[note, note], decision="REVIEW_REQUIRED"), author="dev")
        self.assertEqual(self.texts(item, detail()), [])
        row = overview.build([item], {1: detail()}, {}, ({}, {}), "main")["rows"][0]
        self.assertNotEqual(row["category"], "needs")  # notes never make it yours
        item = dict(pr(1, threads=[note, reviewer]), author="dev")
        self.assertEqual(self.texts(item, detail()), [("amber", "1 open review thread (from people)")])


class StackTest(unittest.TestCase):
    """FR-PRO-03: milestones, stacks and merge order."""

    def model(self, prs, details=None, notes=None, grouping=({}, {})):
        return overview.build(prs, details or {}, notes or {}, grouping, "main")

    def test_FR_PRO_03_bases_build_stacks_in_merge_order_and_a_retarget_keeps_the_link(self):
        prs = [
            pr(103, base="bil-2"), pr(101, state="MERGED"),
            pr(102, base="main", events=[{"kind": "base", "previous": "bil-1"}]),
            pr(105), pr(104),
            pr(201, title="[BIL M2-1] Next", base="bil-3", head="m2-1"),
            pr(199, title="[BIL M1-QA] Do not merge: review app", head="qa"),
            pr(198, title="[BIL M1-2] Old copy", state="MERGED", base="bil-1", head="bil-2"),
        ]
        model = self.model(prs)
        self.assertEqual([m["name"] for m in model["milestones"]], ["M1", "M2"])
        m1 = model["milestones"][0]["groups"]
        self.assertEqual([(g["kind"], [r["number"] for r in g["rows"]]) for g in m1], [
            ("stack", [101, 102, 103]), ("single", [104, 105]), ("integration", [199]), ("closed", [198])])
        m2 = model["milestones"][1]["groups"]
        self.assertEqual(m2[0]["kind"], "stack")
        self.assertEqual(m2[0]["rows"][0]["parent"]["number"], 103)
        # Its base's stack has no name, so the head is named after the base, the ids in the tooltip.
        self.assertEqual(overview.group_title(m2[0]),
                         '<span class="name">On <a class="on" href="https://example.test/103" '
                         'title="M1-3, #103">M1-3</a></span>')  # no PR count in a stack head

    def test_FR_PRO_03_stack_names_come_from_the_notes_and_carry_up_a_stack(self):
        self.assertEqual(overview.stack_name_of("T-1, #11, base M1-2, backend stack 900"), "Backend")
        self.assertEqual(overview.stack_name_of("base master, frontend stack bottom"), "Frontend")
        self.assertIsNone(overview.stack_name_of("stack 900 bottom; the stack is green"))
        prs = [pr(101), pr(102, base="bil-1"), pr(201, title="[BIL M2-1] Next", base="bil-2", head="m2-1"),
               pr(202, title="[BIL M2-2] More", base="m2-1", head="m2-2"), pr(301, title="[BIL M3-1] Alone",
                                                                             head="m3-1"),
               pr(302, title="[BIL M3-2] Two", base="m3-1", head="m3-2")]
        model = self.model(prs, notes={102: {"stack_name": "Backend"}})
        overview.name_stacks(model)
        names = [g.get("name") for m in model["milestones"] for g in m["groups"]]
        self.assertEqual(names, ["Backend", "Backend", None])
        self.assertTrue(overview.group_title(model["milestones"][2]["groups"][0]).startswith(
            '<span class="name">Stack</span>'))
        head = overview.group_title(model["milestones"][1]["groups"][0])
        self.assertTrue(head.startswith('<span class="name">Backend</span><span class="span">on <a class="on"'), head)
        self.assertIn('title="M1-2, #102">M1 Backend</a>', head)
        rows = {r["number"]: r for r in model["rows"]}
        self.assertEqual((rows[201]["place"], rows[301]["place"]), ("M2 Backend", "M3 Stack"))

    def test_FR_PRO_03_notes_and_grouping_fill_what_titles_lack(self):
        prs = [pr(7, title="Plain title", head="x"), pr(8, title="Another", base="x", head="y"), pr(9, title="Loose")]
        notes = {7: {"prefix": ("M3", "1"), "ticket": "T-7"}, 8: {"prefix": ("M3", "2"), "base": 7}}
        model = self.model(prs, notes=notes, grouping=({9: "M0"}, {}))
        self.assertEqual([m["name"] for m in model["milestones"]], ["M0", "M3"])
        self.assertEqual([r["number"] for r in model["milestones"][1]["groups"][0]["rows"]], [7, 8])

    def test_FR_PRO_03_the_notes_keep_a_merged_stack_together_after_github_retargets_it(self):
        # Every PR reads base=main on GitHub once the one below merged.
        prs = [pr(101, state="MERGED"), pr(102, state="MERGED"), pr(103, state="MERGED"), pr(111, state="MERGED"),
               pr(104), pr(105, base="bil-4")]
        notes = {101: {"stack": "900"}, 102: {"base": ("M1", "1")}, 103: {"base": 102, "stack": "900"},
                 111: {"base": 103}, 104: {"base": "main"}, 105: {"base": "elsewhere"}}
        groups = self.model(prs, notes=notes)["milestones"][0]["groups"]
        self.assertEqual([(g["kind"], [r["number"] for r in g["rows"]]) for g in groups],
                         [("stack", [101, 102, 103, 111]), ("stack", [104, 105])])

    def test_FR_PRO_03_a_stack_note_alone_links_to_the_pr_before_it(self):
        prs = [pr(101, state="MERGED"), pr(103, state="MERGED"), pr(104)]
        notes = {101: {"stack": "7"}, 103: {"stack": "7"}, 104: {"stack": "8"}}
        rows = {r["number"]: r for r in self.model(prs, notes=notes)["rows"]}
        self.assertIs(rows[103]["parent"], rows[101])
        self.assertIsNone(rows[104]["parent"])

    def test_FR_PRO_03_the_notes_win_over_github(self):
        prs = [pr(101), pr(102), pr(103, base="bil-1")]
        rows = {r["number"]: r for r in self.model(prs, notes={103: {"base": 102}})["rows"]}
        self.assertIs(rows[103]["parent"], rows[102])
        rows = {r["number"]: r for r in self.model(prs, notes={103: {"base": "main"}})["rows"]}
        self.assertIsNone(rows[103]["parent"])

    def test_FR_PRO_03_no_milestone_goes_last_and_a_base_loop_is_refused(self):
        prs = [pr(1, title="A", head="a", base="b"), pr(2, title="B", head="b", base="a"), pr(3)]
        model = self.model(prs)
        self.assertEqual([m["name"] for m in model["milestones"]], ["M1", None])
        rows = {r["number"]: r for r in model["rows"]}
        self.assertTrue(rows[1]["parent"] is None or rows[2]["parent"] is None)


class PageTest(unittest.TestCase):
    """FR-PRO-07: the page."""

    def page(self, prs, details=None, known=()):
        model = overview.build(prs, details or {}, {}, ({}, {}), "main")
        return overview.render(model, {"title": "Billing <M1>", "repo": "acme/shop", "when": "1 Dec 2026, 09:00",
                                       "command": "overview.py --area .ai-notes/billing", "known_stages": known})

    def test_FR_PRO_07_one_file_both_themes_links_and_no_network(self):
        text = self.page([pr(101, requested=["ana"]), pr(102, state="MERGED")], {101: detail()})
        # The title is the link; the ids live only in its tooltip.
        self.assertIn('<a class="title" href="https://example.test/101" title="M1-1, #101">Change 101</a>', text)
        self.assertNotIn(">#101<", text)
        self.assertNotIn('class="ref"', text)
        self.assertIn("Billing &lt;M1&gt;", text)
        self.assertIn('[data-theme="dark"]', text)
        self.assertIn("prefers-color-scheme: dark", text)
        self.assertNotIn("Look at these first", text)  # attention is marked in the tree instead
        self.assertIn('<span class="why">review by ana</span>', text)
        self.assertNotIn("<details", text)  # nothing collapses
        self.assertNotIn("chev", text)
        self.assertNotRegex(text, r'<(?:link|img|script)[^>]+(?:src|href)=')
        self.assertNotIn("{{", text)

    def test_FR_PRO_07_the_stage_bar_alone_with_tooltips(self):
        prs = [pr(101, draft=True), pr(102, draft=True), pr(103, decision="REVIEW_REQUIRED"), pr(104, state="MERGED")]
        text = self.page(prs, {101: detail(), 102: detail(), 103: detail()})
        track = re.search(r'<div class="track".*?</div>', text).group(0)
        self.assertEqual(re.findall(r'title="([^"]+)"', track), ["2 drafts", "1 in review", "1 merged"])
        self.assertIn('aria-label="2 drafts, 1 in review, 1 merged"', track)
        self.assertNotIn('class="legend"', text)
        self.assertNotIn("not known", text.split("<footer>")[0])
        self.assertIn('<span class="mark" title="Draft"', text)  # each shape explains itself
        self.assertIn("GitHub does not know these", text)
        self.assertNotIn("GitHub does not know", self.page([pr(104, state="MERGED")], known=("qa", "released")))

    def test_FR_PRO_07_merged_rows_and_all_merged_stacks_are_dimmed(self):
        retargeted = [{"kind": "base", "previous": "bil-1"}]
        text = self.page([pr(101, state="MERGED"), pr(102, state="MERGED", events=retargeted),
                          pr(105, title="[BIL M2-1] Open", head="m2-1"),
                          pr(106, title="[BIL M2-2] Merged", state="MERGED", head="m2-2",
                             events=[{"kind": "base", "previous": "m2-1"}])],
                         {105: detail(run_item("lint", "FAILURE"))})
        self.assertEqual(text.count('class="pr grid s-merged merged"'), 3)
        self.assertEqual(text.count('class="group g-stack all-merged"'), 1)  # M1; M2 still has an open PR
        self.assertEqual(text.count('class="group g-stack"'), 1)
        self.assertIn('class="pr grid s-ci open needs card card-first card-last"', text)
        self.assertIn(".pr.merged .blockers { display: none; }", text)

    def test_FR_PRO_07_four_levels_project_milestone_stack_pr(self):
        retargeted = [{"kind": "base", "previous": "bil-1"}]
        text = self.page([pr(101, state="MERGED"), pr(102, state="MERGED", events=retargeted),
                          pr(201, title="[BIL M2-1] Open", head="m2-1", decision="REVIEW_REQUIRED"),
                          pr(202, title="[BIL M2-2] Next", base="m2-1", head="m2-2", draft=True),
                          pr(203, title="[BIL M2-3] Alone", head="m2-3", draft=True)],
                         {201: detail(), 202: detail(), 203: detail()})
        self.assertIn('<span class="counts">1 needs you, 3 open, 2 merged</span>', text)  # only the lone draft
        m1 = re.search(r'<section class="milestone all-merged"><header class="grid">.*?</header>.*?</section>',
                       text).group(0)
        self.assertIn("<h2>M1</h2>", m1)  # dimmed, never collapsed: its rows are there
        self.assertIn('<span class="counts">0 need you, 0 open, 2 merged</span>', m1)
        self.assertEqual(m1.count('<li class="pr'), 2)
        m2 = re.search(r'<section class="milestone"><header class="grid">.*?</header>', text).group(0)
        self.assertIn('<span class="counts">1 needs you, 3 open, 0 merged</span>', m2)
        self.assertEqual(text.count('<ul class="rows tree">'), 2)  # one per stack
        self.assertIn('<h3 class="grid"><span class="name">Not stacked</span></h3>', text)
        # The full code leads every row as a link; none without a prefix.
        rows = {r["number"]: r for r in overview.build(
            [pr(201, title="[BIL M2-1] Open", head="m2-1"), pr(9, title="No prefix")], {}, {}, ({}, {}), "main")["rows"]}
        code = '<a class="code" href="https://example.test/201" title="M2-1, #201">M2-1</a>'
        row = overview.render_row(rows[201])
        self.assertIn(code, row)
        self.assertLess(row.index('class="code"'), row.index('class="title"'))
        self.assertIn('<span class="code none"></span>', overview.render_row(rows[9]))
        self.assertIn("font: 700 13px/20px ui-monospace", text)  # bold monospace, like an inline code span
        self.assertIn(".pr.merged a.code {", text)
        # An open PR in the tree is a full row on a white card.
        row = re.search(r'<li class="pr grid s-review open card card-first".*?</li>', text).group(0)
        self.assertEqual(re.findall(r'class="(mark|code|title|stage)[ "]', row), ["mark", "code", "title", "stage"])
        self.assertNotIn("place", row)  # the headings give the place
        self.assertIn('<h3 class="grid"><span class="name">Stack</span></h3>', text)  # no ids, no count
        self.assertIn(".pr.card + .pr.card::after {", text)  # a quiet hairline
        self.assertIn('<div class="trackrow grid">', text)  # the project counts share the grid too
        self.assertEqual(text.count('class="track"'), 1)  # the project's bar is the only bar
        self.assertNotIn('class="mini"', text)

    def test_FR_PRO_07_the_page_is_the_header_then_the_milestones(self):
        text = self.page([pr(102, state="MERGED")])
        body = text.split("<main>", 1)[1]
        self.assertLess(body.index('class="trackrow grid"'), body.index('<section class="milestone'))
        self.assertNotIn("Nothing in the way", text)
        self.assertNotIn('class="attention', text)


class FakeGh:
    def __init__(self, fail=None):
        self.fail, self.calls = fail, []

    def repo(self):
        return "acme/shop"

    def search_prs(self, repo, query):
        self.calls.append(("search", query))
        if self.fail:
            raise GhError(self.fail)
        return "main", [pr(101, state="MERGED"), pr(102, base="bil-1", draft=True)]

    def prs_by_number(self, repo, numbers):
        self.calls.append(("numbers", list(numbers)))
        return "main", [pr(n, base="bil-2") for n in numbers if n == 103], [n for n in numbers if n != 103]

    def pr_details(self, repo, prs):
        self.calls.append(("details", [n for n, _ in prs]))
        return {n: detail(run_item("lint", "FAILURE")) for n, _ in prs}


class RunTest(unittest.TestCase):
    """FR-PRO-01, -08, -09: the run, its output and the private report."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        patcher = mock.patch.dict(os.environ, dict(ISOLATED, HOME=str(root / "home")))
        patcher.start()
        self.addCleanup(patcher.stop)
        (root / "home").mkdir()
        self.repo = root / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.area = self.repo / ".ai-notes" / "billing-m1"
        self.area.mkdir(parents=True)
        (self.area / "README.md").write_text(README)

    def run_main(self, *args, gh=None):
        out = io.StringIO()
        with redirect_stdout(out):
            code = overview.main(["--area", str(self.area), *args], gh=gh or FakeGh(),
                                 now=datetime(2026, 12, 1, 9, 0), clock=iter([0.0, 3.2]).__next__)
        return code, out.getvalue().splitlines()

    def test_FR_PRO_01_writes_the_report_prints_one_line_and_keeps_it_private(self):
        gh = FakeGh()
        code, lines = self.run_main("--label", "billing")
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^wrote .*prs\.html: 3 PRs, draft 1, CI 1, on QA 1; 1 need you \(3 s\); "
                                   r"added \.ai-notes/ to \.git/info/exclude$")
        self.assertTrue((self.area / "prs.html").exists())
        exclude = (self.repo / ".git" / "info" / "exclude").read_text()
        self.assertIn(".ai-notes/\n", exclude)
        status = subprocess.run(["git", "-C", str(self.repo), "status", "--porcelain", "--untracked-files=all"],
                                capture_output=True, text=True, check=True).stdout
        self.assertEqual(status, "")
        _, again = self.run_main("--label", "billing")
        self.assertNotIn("exclude", again[0])
        self.assertEqual((self.repo / ".git" / "info" / "exclude").read_text().count(".ai-notes/"), 1)

    def test_FR_PRO_04_one_search_one_number_call_and_details_only_for_open_prs(self):
        gh = FakeGh()
        self.run_main("--label", "billing", "--pr", "103", gh=gh)
        self.assertEqual(gh.calls, [("search", 'label:"billing"'), ("numbers", [103]), ("details", [102, 103])])

    def test_FR_PRO_08_verbose_lists_every_pr(self):
        _, lines = self.run_main("--label", "billing", "-v")
        self.assertEqual(len(lines), 4)
        self.assertIn("#102 M1-2 stack draft draft | CI failing: lint", lines)  # red CI on a draft: not yours
        self.assertIn("#103 M1-3 stack ci needs you | CI failing: lint", lines)

    def test_FR_PRO_08_failures_are_one_line(self):
        code, lines = self.run_main("--label", "billing", gh=FakeGh(fail="HTTP 401: Bad credentials"))
        self.assertEqual((code, lines), (1, ["FAIL HTTP 401: Bad credentials"]))
        (self.area / "README.md").write_text("# Empty\n")
        code, lines = self.run_main()
        self.assertEqual(code, 2)
        self.assertTrue(lines[0].startswith("FAIL no PRs"))
        self.area = self.repo / "nope"
        code, lines = self.run_main()
        self.assertEqual((code, lines[0][:19]), (2, "FAIL no notes area "))

    def test_FR_PRO_08_numbers_gh_cannot_find_are_named(self):
        (self.area / "README.md").write_text("# X\n\n| PR |\n|---|\n| #103 |\n| #104 |\n")
        _, lines = self.run_main()
        self.assertIn("; not found: #104", lines[0])

    def test_FR_PRO_09_a_repository_that_ignores_the_notes_is_left_alone(self):
        (self.repo / ".gitignore").write_text(".ai-notes/\n")
        _, lines = self.run_main("--label", "billing")
        self.assertNotIn("exclude", lines[0])
        self.assertNotIn(".ai-notes", (self.repo / ".git" / "info" / "exclude").read_text())

    def test_FR_PRO_09_a_project_that_commits_its_notes_excludes_the_report_alone(self):
        (self.repo / "AGENTS.md").write_text("# Rules\n\n- Commit `.ai-notes/` with the work.\n")
        _, lines = self.run_main("--label", "billing")
        self.assertTrue(lines[0].endswith("; added /.ai-notes/billing-m1/prs.html to .git/info/exclude"), lines[0])
        exclude = (self.repo / ".git" / "info" / "exclude").read_text()
        self.assertIn("/.ai-notes/billing-m1/prs.html\n", exclude)
        self.assertNotIn("\n.ai-notes/\n", "\n" + exclude)

    def test_FR_PRO_09_tracked_notes_are_left_tracked_and_the_report_is_excluded(self):
        subprocess.run(["git", "-C", str(self.repo), "add", ".ai-notes/billing-m1/README.md"], check=True)
        _, lines = self.run_main("--label", "billing")
        self.assertIn("; added /.ai-notes/billing-m1/prs.html to", lines[0])
        status = subprocess.run(["git", "-C", str(self.repo), "status", "--porcelain", "--untracked-files=all"],
                                capture_output=True, text=True, check=True).stdout
        self.assertEqual(status, "A  .ai-notes/billing-m1/README.md\n")

    def test_FR_PRO_09_the_opt_in_phrase_is_the_one_state_md_names(self):
        state = (Path(__file__).resolve().parents[2] / "harness-common" / "references" / "state.md").read_text()
        self.assertIn(overview.OPT_IN.format(".ai-notes/"), state)


class SkillTextTest(unittest.TestCase):
    """FR-PRO-10: the skill text."""

    def test_FR_PRO_10_the_skill_says_when_and_how_and_names_no_worktree_recipe(self):
        text = (Path(__file__).resolve().parent.parent / "SKILL.md").read_text()
        for needed in ("## When to use it", "overview.py", "scheduled", "-v", "prs.json", "prs.html"):
            self.assertIn(needed, text)
        self.assertNotRegex(text.lower(), r"worktree")


if __name__ == "__main__":
    unittest.main()

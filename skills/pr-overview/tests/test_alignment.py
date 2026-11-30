"""The page's shared column grid, measured in the rendered page with the Chrome headless shell (FR-PRO-12).

The shell is found as the storyboard skill finds it (never a browser app, a temporary profile, no window).
Without one the test is skipped. All data is invented.
"""
import html, json, re, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE.parents[1] / "storyboard" / "scripts"))
import overview  # noqa: E402
import shoot  # noqa: E402

# Measures every visible PR row and head, and writes the result on <html data-align>.
MEASURE = """<script>
window.addEventListener("load", function () {
  function baseline(el) {
    var probe = document.createElement("span");
    probe.style.cssText = "display:inline-block;width:0;height:0;vertical-align:baseline";
    el.appendChild(probe);
    var y = probe.getBoundingClientRect().top;
    probe.remove();
    return y;
  }
  function left(el) { return el.getBoundingClientRect().left; }
  function right(el) { return el.getBoundingClientRect().right; }
  var out = {mark: [], code: [], title: [], stage: [], spread: [], ends: [], names: [], heads: [], chips: [],
             heights: [], titleTop: []};
  document.querySelectorAll("li.pr").forEach(function (li) {
    if (!li.getClientRects().length) return;  // inside a collapsed milestone
    var code = li.querySelector(".code"), title = li.querySelector("a.title");
    var mark = li.querySelector(".mark"), stage = li.querySelector(".stage");
    out.mark.push(left(mark)); out.code.push(left(code)); out.title.push(left(title));
    out.stage.push(right(stage));
    var lines = [baseline(title), baseline(stage), baseline(mark)];
    if (code.tagName === "A") lines.push(baseline(code));
    out.spread.push(Math.max.apply(null, lines) - Math.min.apply(null, lines));
    var chips = li.querySelector(".blockers:not(.empty)");
    if (chips) out.chips.push(left(chips));
    if (li.classList.contains("open")) {  // content height: a card's end rows add padding, hairlines a border
      var style = getComputedStyle(li), edge = parseFloat(style.borderTopWidth) + parseFloat(style.paddingTop);
      var top = li.getBoundingClientRect().top + edge;
      out.heights.push(li.getBoundingClientRect().height - edge - parseFloat(style.paddingBottom)
                       - parseFloat(style.borderBottomWidth));
      out.titleTop.push(baseline(title) - top);
    }
  });
  document.querySelectorAll(".counts, h3 .span").forEach(function (el) {
    if (el.getClientRects().length) out.ends.push(right(el));
  });
  document.querySelectorAll("h3 .name").forEach(function (el) {
    if (el.getClientRects().length) out.names.push(left(el));
  });
  document.querySelectorAll(".milestone > header h2").forEach(function (el) { out.heads.push(left(el)); });
  document.documentElement.setAttribute("data-align", JSON.stringify(out));
});
</script>"""


def pr(number, title, state="OPEN", base="main", head=None, draft=True, **extra):
    item = {"number": number, "title": title, "url": f"https://example.test/{number}", "state": state,
            "draft": draft, "base": base, "head": head or f"b{number}", "merged_at": None, "review_decision": None,
            "queue": None, "requested": [], "threads": [], "events": [], "threads_partial": False}
    item.update(extra)
    return item


def model():
    """Two milestones, a stack with a branch (depth 1), a merged PR, not-stacked and QA rows, blockers."""
    failing = {"merge_state": "DIRTY", "behind": 3, "rollup": [
        {"name": "lint", "workflowName": "ci", "status": "COMPLETED", "conclusion": "FAILURE", "startedAt": "t"}]}
    prs = [
        pr(1, "[AB M1-1] Add the ledger", state="MERGED", head="a1"),
        pr(2, "[AB M1-2] Show the ledger totals on the dashboard", base="a1", head="a2"),
        pr(3, "[AB M1-3] Export", base="a2", head="a3", draft=False, decision="REVIEW_REQUIRED"),
        pr(4, "[AB M1-4] A branch off the second PR", base="a2", head="a4"),
        pr(5, "[AB M1-10] Seed data", head="a10"),
        pr(6, "[AB M1-QA] Do not merge: review app", head="qa"),
        pr(7, "[AB M2-1] Next milestone on top", base="a3", head="b1"),
        pr(8, "No prefix at all", head="x"),
    ]
    details = {n: {"merge_state": "CLEAN", "behind": 0, "rollup": [
        {"name": "t", "workflowName": "ci", "status": "COMPLETED", "conclusion": "SUCCESS", "startedAt": "t"}]}
        for n in range(2, 9)}
    details[2] = failing
    built = overview.build(prs, details, {2: {"stack_name": "Backend"}}, ({}, {}), "main")
    return built


class AlignmentTest(unittest.TestCase):
    """FR-PRO-12: one column grid; columns and baselines measured in the shell, in both themes."""

    @classmethod
    def setUpClass(cls):
        try:
            cls.chrome = shoot.find_chrome()
        except shoot.Fail:
            cls.chrome = None
        if not cls.chrome:
            raise unittest.SkipTest("no chrome-headless-shell")

    def measure(self, theme, width):
        page = overview.render(model(), {"title": "Ledger", "repo": "acme/books", "when": "1 Dec 2026, 09:00",
                                         "command": "overview.py --area .ai-notes/ledger"})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prs.html"
            path.write_text(page.replace("</body>", MEASURE + "</body>"))
            done = shoot.run(self.chrome, Path(tmp) / "profile", width, 900, "--dump-dom",
                             shoot.page_url(path, theme))
        found = re.search(r'data-align="([^"]*)"', done.stdout)
        self.assertIsNotNone(found, done.stderr[-300:])
        return json.loads(html.unescape(found.group(1)))

    def same(self, values, what):
        self.assertTrue(values, what)
        self.assertLessEqual(max(values) - min(values), 0.5, f"{what} differ: {sorted(set(values))}")

    def test_FR_PRO_12_columns_line_up_across_sections_and_depths_and_baselines_match(self):
        for theme in ("light", "dark"):
            for width in (1280, 900):
                with self.subTest(theme=theme, width=width):
                    m = self.measure(theme, width)
                    self.assertGreaterEqual(len(m["code"]), 8)  # every PR in the tree, depth 0 and 1, on and off cards
                    self.same(m["mark"], "shape left edges")
                    self.same(m["code"], "code left edges")
                    self.same(m["title"], "title left edges")
                    self.same(m["stage"], "stage-word right edges")
                    self.same(m["chips"], "blocker chip left edges")
                    self.same(m["title"] + m["chips"], "title and chip left edges")
                    self.same(m["stage"] + m["ends"], "counts in the stage-word column")
                    self.same(m["names"] + m["code"], "stack heads in the code column")
                    self.same(m["heads"] + m["mark"], "milestone heads in the shape column")
                    self.assertLessEqual(max(m["spread"]), 1.0, f"baselines in a row differ: {m['spread']}")
                    # Every open row is a title line plus a chip line tall, chips or not, title on one baseline.
                    self.assertGreaterEqual(len(m["heights"]), 6)
                    self.same(m["heights"], "open row heights")
                    self.same(m["titleTop"], "title baselines within open rows")


if __name__ == "__main__":
    unittest.main()

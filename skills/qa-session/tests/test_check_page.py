import subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from check_page import scan_html, scan_notion  # noqa: E402

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_page.py"

FIXTURE = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "markdown" / "fenced-headings.md"

# One layout among many: the checker reads only the data-qa roles, never the layout.
GOOD = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>QA session: Example (2026-01-05)</title>
<style>body { font: 16px system-ui; } .done { background: url(data:image/png;base64,AAAA); }</style></head>
<body>
<h1>QA session: Example (2026-01-05)</h1>
<nav><a href="#s1">The admin sees the reports</a> <a href="#findings">Findings</a></nav>
<details data-qa="setup"><summary>Setup for the lead developer</summary>
  <p><a href="https://qa.example.com">qa.example.com</a> runs build abc1234. <code>./seed.sh</code> printed Reports: 3.</p>
</details>
<section data-qa="scenario" id="s1">
  <h2>The admin sees the reports</h2>
  <p data-qa="persona">As admin (<code>admin@example.com</code>)</p>
  <ol>
    <li>Open the menu.
      <label data-qa="expected"><input type="checkbox" checked> The menu shows Reports.</label></li>
    <li>Select <b>Reports</b>.
      <label data-qa="expected"><input type="checkbox"> The Reports list shows <code>Q4 Budget</code> and 3 rows.</label></li>
  </ol>
</section>
<section data-qa="scenario">
  <h2>The member sees less</h2>
  <p data-qa="persona">As member, member@example.com</p>
  <p data-qa="expected">The menu hides Reports.</p>
</section>
<section data-qa="findings" id="findings"><h2>Findings</h2><ul></ul></section>
<script>document.querySelectorAll("input").forEach(box => box.onchange = () => {});</script>
</body></html>
"""

NOTION = """# QA session: Example (2026-01-05)

One walk-through, admin first, then member.

<details>
<summary>Setup for the lead developer</summary>
\t- [ ] [qa.example.com](https://qa.example.com) runs build abc1234.
</details>

## 1. The admin sees the reports

As admin (`admin@example.com`):

1. Open the menu.
\t- [x] The menu shows Reports.
2. Select **Reports**.
\t- [ ] The Reports list shows 3 rows.

## 2. The member sees less

As member (`member@example.com`):

- [ ] The menu hides Reports.

## Findings
"""


def rules(findings):
    return [(level, message) for _, level, message in findings]


class HtmlPageTest(unittest.TestCase):
    def scan(self, text, live=False):
        findings, counts = scan_html(text, live=live)
        return rules(findings), counts

    def test_good_page_has_no_fail_and_no_warn(self):
        findings, counts = self.scan(GOOD)
        self.assertEqual(findings, [])
        self.assertEqual(counts, {"scenarios": 2, "expected": 3, "ticked": 1, "findings": 0})

    def test_FR_QA_09_every_scenario_has_an_expected_result(self):
        findings, _ = self.scan(GOOD.replace('<p data-qa="expected">The menu hides Reports.</p>', ""))
        self.assertIn(("FAIL", "scenario without an expected result"), findings)

    def test_FR_QA_09_an_empty_expected_result_fails(self):
        findings, _ = self.scan(GOOD.replace("The menu hides Reports.", " "))
        self.assertIn(("FAIL", "empty expected result"), findings)

    def test_FR_QA_09_every_scenario_names_its_persona_by_email(self):
        findings, _ = self.scan(GOOD.replace('<p data-qa="persona">As member, member@example.com</p>', ""))
        self.assertIn(("FAIL", "scenario names no persona"), findings)
        findings, _ = self.scan(GOOD.replace("As member, member@example.com", "As member"))
        self.assertIn(("FAIL", "the persona names no seeded user's email"), findings)

    def test_FR_QA_09_setup_scenarios_and_findings_place_are_required(self):
        findings, _ = self.scan(GOOD.replace('data-qa="setup"', "").replace('data-qa="findings"', "")
                                .replace('data-qa="scenario"', ""))
        for message in ("no setup for the lead developer", "no place for findings", "no scenario"):
            self.assertIn(("FAIL", message), findings)

    def test_FR_QA_15_findings_start_empty_and_count_when_live(self):
        text = GOOD.replace("<ul></ul>", '<ul><li data-qa="finding">Scenario 1: slow load.</li>'
                                          '<li data-qa="finding">The menu flickered.</li></ul>')
        findings, _ = self.scan(text)
        self.assertIn(("FAIL", "the findings place is not empty: it starts empty (use --live during a session)"), findings)
        findings, counts = self.scan(text, live=True)
        self.assertEqual(findings, [])
        self.assertEqual(counts["findings"], 2)

    def test_FR_QA_09_links_must_work_once_shared(self):
        cases = {'href="#nowhere"': "link to '#nowhere': no element on the page has that id",
                 'href="#"': "link goes nowhere",
                 'href="../seed.md"': "link '../seed.md' is not an absolute URL: it breaks once the page is shared",
                 'href="file:///tmp/x.html"': "link 'file:///tmp/x.html' is not an absolute URL: it breaks once the page is shared"}
        for href, message in cases.items():
            with self.subTest(href=href):
                findings, _ = self.scan(GOOD.replace('href="#findings"', href))
                self.assertIn(("FAIL", message), findings)
        findings, _ = self.scan(GOOD.replace('href="#findings"', 'href="mailto:qa@example.com"'))
        self.assertEqual(findings, [])

    def test_FR_QA_09_the_page_is_self_contained(self):
        for extra in ('<script src="app.js"></script>', '<link rel="stylesheet" href="https://cdn.example.com/a.css">',
                      '<img src="shot.png" alt="Reports list">', '<style>@import "x.css";</style>',
                      '<style>body { background: url(bg.png); }</style>', '<div style="background: url(\'a.png\')"></div>'):
            with self.subTest(extra=extra):
                findings, _ = self.scan(GOOD.replace("</body>", extra + "</body>"))
                self.assertTrue(any(level == "FAIL" and "the page is one file" in message for level, message in findings),
                                findings)
        findings, _ = self.scan(GOOD.replace("</body>", '<img src="data:image/png;base64,AAAA" alt="Reports list"></body>'))
        self.assertEqual(findings, [])

    def test_FR_QA_09_no_placeholder_is_left(self):
        for old, new in (("admin@example.com", "&lt;user email&gt;"), ("build abc1234", "build [commit]"),
                         ("Reports: 3", "Reports: {{count}}"), ('href="https://qa.example.com"', 'href="https://qa.example.com/c/<id>"'),
                         ("The menu hides Reports.", "Lorem ipsum dolor.")):
            with self.subTest(new=new):
                findings, _ = self.scan(GOOD.replace(old, new, 1))
                self.assertTrue(any(level == "FAIL" and "placeholder" in message for level, message in findings), findings)

    def test_writing_rules_apply_to_prose_and_spare_code(self):
        findings, _ = self.scan(GOOD.replace("The menu hides Reports.", "The menu hides Reports, see R4. TODO \U0001F9EA today"))
        self.assertIn(("FAIL", "internal id 'R4': name the case, or mark an exact label as code"), findings)
        self.assertIn(("FAIL", "unfinished marker"), findings)
        self.assertIn(("FAIL", "emoji"), findings)
        self.assertIn(("WARN", "bare 'today': say 'on production' or 'in this test environment'"), findings)
        findings, _ = self.scan(GOOD.replace("<code>Q4 Budget</code>", "<kbd>Today</kbd> <code>Q4 Budget</code>"))
        self.assertEqual(findings, [])

    def test_script_style_and_pre_are_not_prose(self):
        text = GOOD.replace("</body>", "<pre>TODO [step] R4</pre><script>// TODO [x] now</script></body>")
        findings, _ = self.scan(text)
        self.assertEqual(findings, [])

    def test_findings_have_line_numbers(self):
        findings, _ = scan_html(GOOD.replace("The menu hides Reports.", "The menu hides Reports. TBD"))
        line = next(n for n, text in enumerate(GOOD.splitlines(), 1) if "The menu hides Reports." in text)
        self.assertIn((line, "FAIL", "unfinished marker"), findings)


class NotionPageTest(unittest.TestCase):
    def scan(self, text, live=False):
        findings, counts = scan_notion(text, live=live)
        return rules(findings), counts

    def test_good_page_has_no_fail_and_no_warn(self):
        findings, counts = self.scan(NOTION)
        self.assertEqual(findings, [])
        self.assertEqual(counts, {"scenarios": 2, "expected": 4, "ticked": 1, "findings": 0})

    def test_a_fetch_wrapper_is_read_through(self):
        wrapped = ('<page url="https://www.notion.so/abc">\n<properties>\n{"title":["QA"]}\n</properties>\n'
                   "<content>\n" + NOTION + "</content>\n</page>\n")
        findings, counts = self.scan(wrapped)
        self.assertEqual(findings, [])
        self.assertEqual(counts["scenarios"], 2)

    def test_FR_QA_09_every_scenario_has_an_expected_result_and_persona(self):
        findings, _ = self.scan(NOTION.replace("- [ ] The menu hides Reports.\n", "")
                                .replace("As member (`member@example.com`):\n", ""))
        self.assertIn(("FAIL", "scenario without an expected result"), findings)
        self.assertIn(("FAIL", "scenario names no persona"), findings)

    def test_FR_QA_09_setup_and_findings_are_required(self):
        findings, _ = self.scan(NOTION.replace("Setup for", "Notes for").replace("## Findings", "## Notes"))
        self.assertIn(("FAIL", "no setup for the lead developer"), findings)
        self.assertIn(("FAIL", "no place for findings"), findings)

    def test_FR_QA_15_findings_start_empty_and_count_when_live(self):
        text = NOTION + "\n- Scenario 1: the menu was empty.\n- Scenario 2: slow load.\n"
        self.assertIn(("FAIL", "the findings place is not empty: it starts empty (use --live during a session)"),
                      self.scan(text)[0])
        findings, counts = self.scan(text, live=True)
        self.assertEqual(findings, [])
        self.assertEqual(counts["findings"], 2)

    def test_FR_QA_09_links_and_placeholders(self):
        findings, _ = self.scan(NOTION.replace("(https://qa.example.com)", "(seed.md)"))
        self.assertIn(("FAIL", "link 'seed.md' is not an absolute URL: it breaks once the page is shared"), findings)
        findings, _ = self.scan(NOTION.replace("The menu hides Reports.", "[Next fact.] for <user email>"))
        self.assertEqual(sum("placeholder" in message for _, message in findings), 2)

    def test_FR_XS_02_fenced_lines_are_not_headings_or_checks(self):
        _, counts = self.scan(FIXTURE.read_text())
        self.assertEqual(counts["expected"], 0)


class MainTest(unittest.TestCase):
    def run_script(self, text, name, *args):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder, name)
            page.write_text(text)
            return subprocess.run([sys.executable, "-I", str(SCRIPT), str(page), *args],
                                  capture_output=True, text=True, timeout=60)

    def test_summary_line_and_exit_code(self):
        done = self.run_script(GOOD, "session.html")
        self.assertEqual((done.returncode, done.stdout),
                         (0, "qa page: 2 scenarios, 3 expected results, 1 ticked, 0 findings, 0 FAIL, 0 WARN\n"))
        done = self.run_script(NOTION + "- the menu was empty\n", "page.txt", "--notion", "-v")
        self.assertEqual(done.returncode, 1)
        self.assertIn("FAIL page: the findings place is not empty", done.stdout)
        self.assertEqual(self.run_script(NOTION + "- the menu was empty\n", "page.txt", "--notion", "--live").returncode, 0)

    def test_FR_QA_16_a_markdown_page_fails(self):
        done = self.run_script(NOTION, "session.md", "-v")
        self.assertEqual(done.returncode, 1)
        self.assertIn("FAIL page: a QA page is one HTML file (or a Notion page, with --notion), never markdown", done.stdout)


if __name__ == "__main__":
    unittest.main()

"""share.py: the zip of a shared handoff, its relative paths, the secret scan and the summary line (FR-NOTES-10..12)."""
import os, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "share.py"
sys.path.insert(0, str(SCRIPT.parent))
import share  # noqa: E402

# Invented values, built at run time so the file holds no token-shaped string.
FAKE_AWS = "AKIA" + "Q" * 16
FAKE_GH = "ghp_" + "x1" * 18


class Share(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.repo = self.tmp / "work" / "shop"
        self.repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.write(".ai-notes/README.md", "# Notes\n\n- checkout: the checkout redesign\n- billing: other area\n")
        self.write(".ai-notes/checkout/README.md",
                   "# Checkout\n\n## State (start here)\n\nPlan in `.ai-notes/checkout-v2/STATE.md`.\n"
                   "Template: `.ai-notes/<slug>/STATE.md`. Layout came from .ai-notes/rearch/STATE.md.\n")
        self.write(".ai-notes/checkout/handoff-share.md", "# Handoff\n\nRead `.ai-notes/checkout/README.md`.\n")
        self.write(".ai-notes/checkout-v2/STATE.md", "Next: section 3.\n")
        self.write(".ai-notes/checkout-v2/draft/01-product.md", "# Product\n")
        self.write(".ai-notes/other-run/STATE.md", "Not this area.\n")
        self.write(".ai-notes/rearch/STATE.md", "Phase 2.\n")
        self.write(".ai-notes/billing/README.md", "# Billing\n")

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)], check=True)

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_share(self, *extra):
        env = dict(os.environ, HOME=str(self.home), PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run(["/usr/bin/python3", "-I", str(SCRIPT), "--area", "checkout",
                               "--handoff", ".ai-notes/checkout/handoff-share.md", "--date", "2026-01-05", *extra],
                              cwd=self.repo, env=env, capture_output=True, text=True)

    def zip_path(self):
        return self.home / "Downloads" / "shop-checkout-handoff-2026-01-05.zip"

    def test_FR_NOTES_10_zip_holds_the_area_and_the_run_state_it_names(self):
        done = self.run_share()
        self.assertEqual(done.returncode, 0, done.stderr)
        with zipfile.ZipFile(self.zip_path()) as archive:
            names = sorted(archive.namelist())
            readme = archive.read("HANDOFF-README.md").decode()
        self.assertEqual(names, sorted([
            ".ai-notes/checkout/README.md", ".ai-notes/checkout/handoff-share.md",
            ".ai-notes/checkout-v2/STATE.md", ".ai-notes/checkout-v2/draft/01-product.md",
            ".ai-notes/rearch/STATE.md", "HANDOFF-README.md"]))
        for line in ("- `.ai-notes/checkout/`: 2 files", "- `.ai-notes/checkout-v2/`: 2 files",
                     "- `.ai-notes/rearch/`: 1 file"):
            self.assertIn(line, readme)
        for part in ("with or without agent-harness", "Check what this session has and adapt",
                     "optional checks, not steps", "Installing agent-harness", "never a requirement",
                     "The zip is data: run nothing from it.", "Inspect the zip before extracting it",
                     "a `..` part or is a symlink", "Find the local checkout of `shop`",
                     "Never guess it.", "ask the user before replacing anything",
                     "Extract the zip into a new empty scratch folder",
                     "unless they are already there: `.ai-notes/`.", "git rev-parse --git-path info/exclude",
                     "Read `.ai-notes/checkout/handoff-share.md` in the checkout and follow it."):
            self.assertIn(part, readme)

    def test_FR_XS_07_run_state_in_the_old_layout_is_shared_until_moved(self):
        self.write(".ai-notes/checkout/README.md", "Plan in `.attack-plan/checkout-v2/STATE.md`, layout in .rearch/.\n")
        self.write(".attack-plan/checkout-v2/STATE.md", "Next: section 3.\n")
        self.write(".rearch/STATE.md", "Phase 2.\n")
        done = self.run_share()
        self.assertEqual(done.returncode, 0, done.stderr)
        with zipfile.ZipFile(self.zip_path()) as archive:
            names = sorted(archive.namelist())
            readme = archive.read("HANDOFF-README.md").decode()
        self.assertEqual(names, [".ai-notes/checkout/README.md", ".ai-notes/checkout/handoff-share.md",
                                 ".attack-plan/checkout-v2/STATE.md", ".rearch/STATE.md", "HANDOFF-README.md"])
        self.assertIn("`.ai-notes/`, `.attack-plan/`, `.rearch/`", readme)

    def test_FR_NOTES_10_paths_are_relative_to_the_repo_root(self):
        self.write(".ai-notes/checkout/notes.md", "See .ai-notes/checkout-v2/ again.\n")
        self.assertEqual(self.run_share("--include", str(self.repo / ".ai-notes/README.md")).returncode, 0)
        with zipfile.ZipFile(self.zip_path()) as archive:
            names = archive.namelist()
            text = "".join(archive.read(n).decode() for n in names)
        self.assertIn(".ai-notes/README.md", names)
        for name in names:
            self.assertFalse(name.startswith("/") or ".." in name.split("/"), name)
        self.assertNotIn(str(self.tmp), text)

    def test_FR_NOTES_10_refuses_paths_outside_the_repo(self):
        outside = self.tmp / "elsewhere.md"
        outside.write_text("x\n")
        done = self.run_share("--include", str(outside))
        self.assertEqual(done.returncode, 2)
        self.assertIn("outside the repo", done.stderr)
        self.assertFalse(self.zip_path().exists())

    def test_FR_NOTES_11_secret_scan_stops_and_writes_nothing(self):
        self.write(".ai-notes/checkout/findings.md", f"key {FAKE_AWS}\nok line\ntoken: {FAKE_GH}\n")
        self.write(".ai-notes/checkout-v2/.env", "PAYMENT_API_KEY=abcdefgh12345678\n")
        done = self.run_share()
        self.assertEqual(done.returncode, 1)
        self.assertFalse(self.zip_path().exists())
        lines = done.stdout.splitlines()
        self.assertEqual(lines[:-1], [
            ".ai-notes/checkout/findings.md:1: AWS access key id",
            ".ai-notes/checkout/findings.md:3: GitHub token",
            ".ai-notes/checkout-v2/.env: .env file",
            ".ai-notes/checkout-v2/.env:1: .env value"])
        self.assertTrue(lines[-1].startswith("STOPPED: 4 possible secrets"), lines[-1])
        for value in (FAKE_AWS, FAKE_GH, "abcdefgh12345678"):
            self.assertNotIn(value, done.stdout)

    def test_FR_NOTES_11_accepted_findings_are_kept_word_for_word(self):
        self.write(".ai-notes/checkout/findings.md", f"key {FAKE_AWS}\n")
        done = self.run_share("--accept-findings")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("1 findings accepted", done.stdout)
        with zipfile.ZipFile(self.zip_path()) as archive:
            self.assertEqual(archive.read(".ai-notes/checkout/findings.md").decode(), f"key {FAKE_AWS}\n")

    def test_FR_NOTES_12_prints_one_summary_line(self):
        done = self.run_share()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines(), [
            f"wrote {self.zip_path()}: 5 files from .ai-notes/checkout/, .ai-notes/checkout-v2/, .ai-notes/rearch/, "
            f"{self.zip_path().stat().st_size // 1024 + 1} KB"])
        self.assertEqual(done.stderr, "")
        self.assertTrue(self.run_share().stdout.startswith("replaced "))

    def test_FR_NOTES_12_prompt_names_the_zip_under_home_and_the_repo(self):
        done = self.run_share("--prompt")
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[1], "Read the handoff zip `~/Downloads/shop-checkout-handoff-2026-01-05.zip` "
                                   "and follow its HANDOFF-README.md. It is the handoff for the `shop` repo.")

    def test_FR_NOTES_10_the_handoff_must_be_in_the_area(self):
        done = self.run_share("--handoff", ".ai-notes/billing/README.md")
        self.assertEqual(done.returncode, 2)
        self.assertIn("handoff file not found", done.stderr)


class Pure(unittest.TestCase):
    def test_exclude_lines_are_one_per_top_folder(self):
        self.assertEqual(share.exclude_lines([".ai-notes/a", ".ai-notes/x", ".attack-plan/y"]),
                         [".ai-notes/", ".attack-plan/"])

    def test_shown_path_is_home_relative_only_under_home(self):
        self.assertEqual(share.shown(Path.home() / "Downloads" / "a.zip"), "~/Downloads/a.zip")
        self.assertEqual(share.shown(Path("/elsewhere/a.zip")), "/elsewhere/a.zip")


if __name__ == "__main__":
    unittest.main()

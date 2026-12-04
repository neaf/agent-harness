---
name: decision-tool
description: Turns the product or behaviour decisions a discovery, exploration or attack plan leaves to a human into a small offline HTML decision tool, instead of a long text worksheet. Guided steps: an overview, questions decided once that cover many items, then each item, which inherits its question's answer and can override it. Each step has plain context, the options with their consequences, a recommended option that is only a suggestion, notes and a defer state. Evidence and screenshots come from real data. Answers persist in the browser and export to Markdown that folds back into the source notes. Use when a human must make several product or behaviour decisions, for example one per call site, page or flow. One or two questions stay in text; a UI choice with drawn options goes to storyboard.
---

# Decision tool

A decision tool is one folder the author opens with a double-click. It holds the decisions a discovery left open, each with the facts behind it, so the author decides in one sitting. The author's answers come back as text. The tool only records; it never decides.

`storyboard` draws the states of one UI behaviour so the author can compare options. This skill covers decisions over a list of items (call sites, pages, flows, config entries) and questions that apply to many of them. For a UI behaviour question that needs drawings, use [storyboard](../storyboard/SKILL.md) and do not build a decision tool for it.

`<skill>` below is the folder holding this file.

## When

Use it when a human must make several product or behaviour decisions: roughly four or more, or one decision that repeats over many items. Plain text stays right for one or two questions. Skip it for a settled spec, a conventional default, or a UI choice with drawings (`storyboard`).

## Inputs

Each input has a default. Ask for a missing one, one question at a time.

1. **Source notes:** the worksheet, discovery notes or attack plan section the decisions come from. Default: the open questions and decision sections found in the notes folder of the work.
2. **Decision set:** which decisions are asked once (groups), which are per item, and which are trivial enough for one confirm step. Default: derived from the source, confirmed in one line.
3. **Evidence:** the counts, examples and query results behind each decision, each with its source and date. Default: none; a step with no evidence says so.
4. **Screens:** the screens that show the decisions, at most five. Default: none.
5. **Tool folder:** next to the notes it reviews, for example `.ai-notes/<area>/<topic>-review/`, or where the project keeps such files. Default: that.

## Process

1. **Frame.** Count the decisions. Sort them into groups (asked once, covering items), items (each its own decision) and confirm steps (trivial items, one answer for all). Settle what the sources already settle, and write the list into the brief.
2. **Decide the screens early.** Keep the screens that show a decision. Look for the project's own screenshot or capture tool (its `AGENTS.md`, `README`, scripts). Try one screen first, with one attempt and one retry. If it works, the Builder captures the rest the same way. If it fails, the Builder leaves that screen out of the capture and records the reason; the tool still works without it. Never let a screen block the tool. Without a capture tool, skip the screens and say so on the overview.
3. **Delegate the build.** Start the Builder (Spawns below) in the background, following the delegation rule in the global instructions. Its description begins `For review: `, and its whole prompt is the brief in `references/brief.md`, filled in. The Builder copies the template, writes `build_data.py` and runs it to produce `data.js`, and writes the screenshots and their manifest.
4. **Verify** the result before handing it over, with the checks in "Verification" below.
5. **Hand over and stop.** Say what the tool is, where it lives, how to open it (`! open <tool folder>/index.html`) and what to look at first: the overview's numbers, then the group with the most items. Wait for the author's review. Build nothing on the answers yet.
6. **Fold the answers back** when the author exports, as in "Folding the answers back".

## Template

`references/template/` holds the shell: `index.html`, `app.js` and `styles.css`. The Builder copies the three files unchanged into the tool folder and writes only `data.js`, its generator and the screenshots. The template provides:

- the flow: a start page, then the steps in section order, with arrow keys and the letters `A` to `C` to choose, `D` to defer and `F` to follow the group answer;
- answers saved in `localStorage` under `decision-tool:<id>:v1` on every change, with a "Saved" indicator; answers are keyed by step id, so a content change keeps them, and answers to ids the data no longer has are kept and listed on the start page;
- inherit and override: an item whose groups are answered shows "Follow the answer to ..." as a default, not confirmed, and the author's own option overrides it;
- a defer state, and a note on every step;
- export to Markdown in source order, with a JSON block at its end, and import of that file or of the JSON;
- a check of the data at load: duplicate ids, unknown sections and bad `follows` are listed on the start page.

The template holds no project fact, no build step, no network request and no chart library. Its CSS follows the system's light and dark appearance.

The data contract is in `references/data-format.md`. The Builder reads it before writing the generator. `references/sample-data.js` is a tiny example that shows the shape; it is not copied into a tool.

## Verification

Before the hand-over, run these checks once on the built tool, with `chrome-headless-shell` only (topic doc [Chrome headless shell](../harness-common/topics/Chrome headless shell.md); never a browser app, never a window):

1. Load `index.html` from a `file://` address. Expect no console error and no failed request.
2. Choose one option on a group, write a note on one item, reload. Expect both still there and the "Saved" indicator to have shown.
3. Export. Expect the Markdown to hold the choice under its step id, the note, and the JSON block.
4. Screenshot the start page and one item at 1280 px wide. Expect no horizontal scroll and every image either shown or marked "Screenshot not available" beside its caption.

Run the checks with the Playwright library (`playwright-core` installed in a temporary folder, with `executablePath` set to the headless shell found as the topic doc describes). When the library is not available, run only check 1 with `--dump-dom`, and say in the reply that checks 2 to 4 did not run. Keep the test scripts out of the tool folder.

## Folding the answers back

The export is the author's record of the choices. The source notes stay the record of the decisions.

1. Read the `Decision` and `Note` lines step by step. Write each chosen option into the source notes where that decision belongs (for `attack-plan-create`: the section the question is in, reopened through its loop if it was approved), as a dated decision: the option chosen, each losing option with one line on why it lost, and the author's note.
2. A step that reads `Open`, `Default, not confirmed` or `None yet` stays open in the source. Do not write it as decided.
3. A deferred step stays open in the source, with the owner its note names.
4. A recommendation is never a decision. Record one only when the author chose it.
5. An item that followed a group answer is decided by the group's decision, unless its own option is set. Record the group decision once, and name the items it covers.
6. The `Machine-readable state` block is for the Import button. Do not copy it into the notes.
7. When the source changes later, run `build_data.py` again. Answers survive by id; a step that disappears is listed on the start page as an orphan answer, not lost.

## Rules

- **One folder, offline.** `index.html`, `app.js`, `styles.css`, `data.js`, `build_data.py` and `screenshots/` sit side by side. Open by `file://`. No network request, no build step, no framework.
- **Real data is fine,** because the tool stays in the private notes folder. Do not commit it, and do not publish it, unless the user asks.
- **Suggestions are not decisions.** A recommended option is labelled "Suggestion, not a decision" in the data and on the page. The start page says nothing is decided. Never write "decided" for a default.
- **No filler options.** Each option is a real alternative from the sources, with its consequence. Defer is built in: no "Other" or "Later" option. Trivial items go into one confirm step, not padded with generic choices.
- **Numbers come from the source, not from the page.** Every number on screen is produced by `build_data.py` from the data, with its date and source in the caption. Never type a figure by hand into the template.
- **Plain words.** Context, option text and consequences follow [writing-craft](../writing-craft/SKILL.md): the reader is the author, who may be new to the code.
- **Screens never block.** A screen that fails is recorded with its reason in `screenshots/manifest.json`; the step shows its caption and "Screenshot not available".
- **Stable ids.** A group keeps its `Q` id and an item keeps its source id. The storage key `decision-tool:<id>:v1` changes only when the stored answers are migrated.

## Spawns

| Spawn | Tier | Used for |
|---|---|---|
| `general` | `strong` | the decision-tool Builder |

- Models: run the tier gate in [model-tiers.md](../harness-common/references/model-tiers.md) before the spawn. On opencode, `apply-tiers` takes `--general strong`.
- The brief follows [subagents.md](../harness-common/references/subagents.md) and is in [references/brief.md](references/brief.md). Never give the Builder the conversation or your preferred answers: it derives the content from the sources.

## State

The skill keeps no resume file, the same as [storyboard](../storyboard/SKILL.md) (FR-SB-16). When the work has an ai-notes area, the `Models for this run` table and the `Next:` line go in its "State (start here)". Otherwise the gate runs in the session, and the hand-over ends with a fenced resume prompt:

```
Use the decision-tool skill. Fold the answers from <tool folder>/export.md back into the source notes.
```

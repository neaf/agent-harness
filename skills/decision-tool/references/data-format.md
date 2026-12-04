# Data format

The data is one file, `data.js`, that the template loads before `app.js`:

```
window.DECISION_DATA = { ... };
```

The object is JSON. `build_data.py` writes it from the source notes. Nobody edits `data.js` by hand, so a change to the notes is one run away.

## Top level

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Stable slug. Part of the storage key, so changing it loses the saved answers. |
| `title` | yes | Shown in the top bar and on the start page. |
| `generated` | yes | Date the data was built, `YYYY-MM-DD`. |
| `intro` | yes | Start-page paragraphs. `` `code` `` and `**bold**` work. |
| `overview` | no | HTML string for the start page: a table of the numbers, a figure. Trusted, because the generator writes it. |
| `sections` | yes | `[{key, title, note?}]`, in rail order. |
| `steps` | yes | The decisions, in flow order within each section. |

## Sections

`key` is one letter or a short slug. `title` is the rail heading, for example `Questions, answer once each` or `Call sites in code`. `note` is an optional short line after the heading.

## Steps

| Field | Meaning |
|---|---|
| `id` | Stable. A group uses `Q1`, `Q2`. An item keeps its source id. |
| `kind` | `group` (decided once, applies to the items that follow it) or `item`. |
| `section` | A `key` from `sections`. |
| `title` | A short question or name, in plain words: "Which rows count as linked?" |
| `path` | Optional. Where the thing is in the code or the product, for the author to find it. |
| `context` | Paragraphs: what this is and why the decision is needed. |
| `details` | Optional `[{label, text}]`, shown as a list. For example `What it does today`, `What changes`. |
| `tags` | Optional short strings: what applies. |
| `options` | Two or three `{letter, text, consequence}`. Letters `A`, `B`, `C`, in order. `text` is the choice; `consequence` says what happens. |
| `confirm` | Item only, instead of `options`: one sentence the author confirms for the whole `list`. |
| `list` | Confirm steps: the lines the author confirms at once. |
| `follows` | Item only: the ids of groups whose answer this item inherits. |
| `recommendation` | Optional `{letter, why}`. A suggestion, never a decision. |
| `visual` | Optional HTML string, shown under "The evidence". Built by the generator. |
| `screens` | Optional `[{file, title, caption, page}]`. `file` is relative to the tool folder. |

Every group that an item follows must be a `group` step. A group does not follow anything.

## Writing the content

- An option is a real alternative from the source, and its consequence names what changes for a real case: a count, a name, a screen. A filler option ("Other", "Decide later") is not written: defer is built in.
- Say the decision once, in the group when several items share it. An item states only what differs for it.
- A recommendation gives its reason in one sentence and names the consequence. It is labelled a suggestion on the page; write it as one, not as a verdict.
- Items that have one answer for all of them become one `confirm` step with a `list`, not many steps.
- Plain words for a reader who is new to the code. The writing-craft rules apply.

## Evidence and visuals

A visual goes in only when a number or a timeline changes the decision. Give each step at most one. Its caption says what it counts, the date and the source. Build it in `build_data.py` from the same rows the notes cite, so the page and the notes agree.

The SVG classes in `styles.css` are `svg-label`, `svg-detail`, `svg-value` and `svg-axis`. Use a horizontal bar chart for counts: one row per label, a bar whose width is the value over the largest value, the number at the end of the bar. Two or three colours at most, and a colour alone never carries the meaning: write the label next to it.

```python
def bars(name, rows, width=760, label_w=300, value_w=150, row_h=54, bar_h=18):
    top = max(value for _, value, _ in rows)
    span = width - label_w - value_w
    body = []
    for i, (label, value, colour) in enumerate(rows):
        y = i * row_h + 6
        w = max(3, span * value / top)
        body.append(f'<text class="svg-label" x="0" y="{y + 14}">{label}</text>')
        body.append(f'<rect x="{label_w}" y="{y + 2}" width="{w:.1f}" height="{bar_h}" rx="2" fill="{colour}"/>')
        body.append(f'<text class="svg-value" x="{label_w + w + 10:.1f}" y="{y + 16}">{value:,}</text>')
    height = len(rows) * row_h + 6
    return f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{name}">' + "".join(body) + "</svg>"
```

Use `html.escape` on every label and name that comes from the source. Wrap the returned SVG in a `<figure>` with a `<figcaption>` for the caption.

## Screens

Pick the screens that show a decision, at most five. Capture them with the project's own tool, one file each, `screenshots/<slug>.png`, and keep `screenshots/manifest.json`:

```
[{"slug": "invoice-list", "status": "captured", "file": "screenshots/invoice-list.png", "page": "Invoices, route /...", "feeds": ["I3"]},
 {"slug": "renewals", "status": "failed", "reason": "The list stayed empty in the test data; one retry failed the same way.", "page": "...", "feeds": ["I7"]}]
```

`build_data.py` puts every screen of a step into its `screens`, captured or not. A file that is missing shows "Screenshot not available" beside its caption, so the step still works. The `reason` stays in the manifest for the orchestrator; it is not shown to the author.

## Storage

The key is `decision-tool:<id>:v1`. Answers are stored as `{ "<step id>": {choice, note} }` with `choice` one of an option letter, `defer` or `follow`. Ids that no longer exist in the data stay stored and are listed on the start page. Changing the shape of a stored answer means a new `:v2` key and a migration, not an edit in place.

## The generator

Write `build_data.py` in the tool folder, in Python 3 standard library, reading the source notes. Its last line writes the file:

```python
import json, pathlib
data = {"id": "...", "title": "...", "generated": "2026-12-04", "intro": [...], "sections": [...], "steps": [...]}
pathlib.Path(__file__).with_name("data.js").write_text("window.DECISION_DATA = " + json.dumps(data, indent=1, ensure_ascii=False) + ";\n", encoding="utf-8")
```

It runs on every change of the notes, produces the same output for the same input, and prints one line: `data.js: <groups> groups, <items> items, <screens> screens`.

#!/usr/bin/python3
"""Writes a one-file HTML report of a project's pull requests: milestones, stacks, stage and blockers.

Usage:
  overview.py --area DIR [--label LABEL ...] [--search QUALIFIERS] [--pr N ...] [--repo OWNER/NAME]
              [--title TEXT] [--out FILE] [-v]

The PR set is the union of the PR numbers in the area README's "start here" tables, the PRs that carry a
--label or match --search, and every --pr. Structure comes from the notes table, the PR title prefix
(`[ABC M1-3]`), the PRs' base branches and an optional `<area>/prs.json`. Live data comes from gh.

Prints one line: `wrote <file>: <n> PRs, <counts by stage>; <k> need attention (<s> s)`. -v adds one line
per PR. A gh failure prints `FAIL <cause>` and exits 1; bad arguments exit 2. Reads GitHub only.
"""
import argparse, html, json, re, sys, time
from datetime import datetime, timezone
from pathlib import Path

# -I drops the script's folder from sys.path; resolve() follows the skill link (topics/macOS Python.md).
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harness-common" / "scripts"))
from github import Gh, GhError, checks  # noqa: E402
from git import Git, GitError  # noqa: E402
from markdown import headings, split  # noqa: E402

TEMPLATE = Path(__file__).resolve().parent / "page.html"
GROUPING = "prs.json"
REPORT = "prs.html"

# Stages in pipeline order. `ci` holds a non-draft PR whose checks run or fail.
STAGES = [
    ("draft", "Draft"), ("ci", "CI"), ("review", "Review"), ("ready", "Ready to queue"), ("queue", "In queue"),
    ("merged", "Merged"), ("qa", "On QA"), ("released", "Released"),
]
STAGE_LABEL = dict(STAGES, closed="Closed")
KNOWN_ONLY_FROM_NOTES = ("qa", "released")

PREFIX = re.compile(r"\bM(\d+)-([A-Za-z0-9]+)\b")
TITLE_PREFIX = re.compile(r"^\s*\[([^\]]*)\]\s*")
PR_REF = re.compile(r"#(\d{1,9})\b")
TICKET = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")  # tracker ids such as ABC-12; other notes text is not shown
SHARD = re.compile(r"^(.*?)\s*\((\d+)\)$")


# ---------- inputs: notes table, grouping file ----------

def table_rows(lines):
    """[(header cells, row cells)] of every Markdown table in `lines`, outside fences."""
    rows, header, in_fence = [], None, False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            header = None
            continue
        if in_fence or not stripped.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
        elif all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        else:
            rows.append((header, cells))
    return rows


def start_here_lines(lines):
    """The lines of every section whose heading says "start here", else every line."""
    found = headings(lines)
    picked = []
    for position, (start, level, title) in enumerate(found):
        if "start here" in title.lower():
            end = next((i for i, lvl, _ in found[position + 1:] if lvl <= level), len(lines))
            picked += lines[start:end]
    return picked or lines


def column(header, cells, *names):
    for index, name in enumerate(header):
        if index < len(cells) and any(name == n or name.startswith(n + " ") for n in names):
            return cells[index]
    return ""


def parse_notes(text):
    """{number: {prefix, ticket, base, status}} from the README tables (attack-plan-milestone-execute layout:
    prefix, PR, ticket, branch, base, status). Each row gives one PR: the first `#N` of its PR column, else of
    the first cell that holds one. The first row naming a PR wins."""
    notes = {}
    for header, cells in table_rows(start_here_lines(split(text))):
        pr_cell = column(header, cells, "pr", "pull request")
        match = PR_REF.search(pr_cell) or next((m for m in map(PR_REF.search, cells) if m), None)
        if not match:
            continue
        number = int(match.group(1))
        if number in notes:
            continue
        prefix = next((m for m in map(PREFIX.search, cells) if m), None)
        base = column(header, cells, "base")
        base_pr = PR_REF.search(base)
        notes[number] = {
            "prefix": prefix and (f"M{prefix.group(1)}", prefix.group(2)),
            "ticket": column(header, cells, "ticket").strip("` ") or None,
            "base": int(base_pr.group(1)) if base_pr else (base.strip("` ") or None),
            "status": column(header, cells, "status", "state"),
        }
    return notes


def load_grouping(path):
    """The optional grouping file: {"milestones": {"M1": [numbers]}, "stages": {"on QA": [..], "released": [..]}}.

    Returns ({number: milestone}, {number: "qa"|"released"}). A missing file is empty; a bad one raises ValueError.
    """
    if not path.exists():
        return {}, {}
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected an object")
    milestones, stages = {}, {}
    for milestone, numbers in (data.get("milestones") or {}).items():
        for n in numbers:
            milestones[int(n)] = milestone
    for key, numbers in (data.get("stages") or {}).items():
        stage = {"on qa": "qa", "qa": "qa", "released": "released"}.get(key.lower())
        if not stage:
            raise ValueError(f"{path.name}: unknown stage {key!r}, use \"on QA\" or \"released\"")
        for n in numbers:
            stages[int(n)] = stage
    return milestones, stages


def notes_stage(status):
    """"qa" or "released" when the notes status says so, else None."""
    status = (status or "").lower()
    if re.search(r"\breleased\b", status):
        return "released"
    if re.search(r"\bon qa\b", status):
        return "qa"
    return None


# ---------- the model ----------

def title_prefix(title):
    """((milestone, order) or None, title without the bracket prefix)."""
    match = TITLE_PREFIX.match(title)
    if not match:
        return None, title
    found = PREFIX.search(match.group(1))
    if not found:
        return None, title
    return (f"M{found.group(1)}", found.group(2)), title[match.end():]


def order_key(order):
    if order is None:
        return (10**6, "")
    return (int(order), "") if order.isdigit() else (10**5, order)


def is_integration(pr):
    """A QA integration PR: prefix order that is not a number (`M1-QA`), or a title that says do not merge."""
    order = pr["order"]
    return bool(order and not order.isdigit()) or "do not merge" in pr["title"].lower()


def short_checks(names):
    """Failing check names, shards folded: `Ruby tests (0)` .. `(37)` -> `Ruby tests (38 shards)`."""
    groups, plain = {}, []
    for name in names:
        match = SHARD.match(name)
        if match:
            groups.setdefault(match.group(1), []).append(name)
        else:
            plain.append(name)
    out = []
    for name in plain:
        if name in groups:
            groups[name].append(name)
        else:
            out.append(name)
    for base, members in groups.items():
        out.append(members[0] if len(members) == 1 else f"{base} ({len(members)} shards)")
    return sorted(out, key=str.lower)


def blockers(pr, detail):
    """[(level, text)] for an open PR, level "red" or "amber"."""
    found = []
    if detail:
        pending, failing = checks(detail["rollup"])
        if failing:
            names = short_checks(failing)
            shown = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
            found.append(("red", f"CI failing: {shown}"))
        elif not detail["rollup"]:
            found.append(("amber", "no checks yet"))
        if detail.get("merge_state") == "DIRTY":
            found.append(("red", "conflicts with its base"))
        if detail.get("behind"):
            found.append(("amber", f"behind its base by {detail['behind']} commit{'s' if detail['behind'] != 1 else ''}"))
    if pr["review_decision"] == "CHANGES_REQUESTED":
        found.append(("red", "changes requested"))
    last_queue = next((e for e in reversed(pr["events"]) if e["kind"] in ("queued", "unqueued")), None)
    if not pr["queue"] and last_queue and last_queue["kind"] == "unqueued" and last_queue.get("reason") != "merged":
        reason = (last_queue.get("reason") or "").replace("_", " ").lower()
        found.append(("red", "removed from the merge queue" + (f": {reason}" if reason else "")))
    open_threads = [t for t in pr["threads"] if not t["resolved"]]
    if open_threads:
        human = sum(1 for t in open_threads if not t["is_bot"])
        more = "+" if pr.get("threads_partial") else ""
        found.append(("amber", f"{len(open_threads)}{more} open review thread{'s' if len(open_threads) != 1 else ''}"
                      + (f" ({human} from people)" if human and human != len(open_threads) else
                         " (from people)" if human else " (from bots)")))
    if pr["requested"]:
        found.append(("amber", "waiting for review: " + ", ".join(pr["requested"])))
    found.sort(key=lambda b: b[0] != "red")
    return found


def stage_of(pr, detail, default, extra):
    """The PR's stage key, and for a closed PR the reason."""
    if pr["state"] == "MERGED":
        if default and pr["base"] != default:
            return "closed", f"merged into {pr['base']}, not {default}"
        return extra or "merged", None
    if pr["state"] == "CLOSED":
        return "closed", "closed without merging"
    if pr["queue"]:
        return "queue", None
    if pr["draft"]:
        return "draft", None
    pending, failing = checks(detail["rollup"]) if detail else (False, [])
    if pending or failing:
        return "ci", None
    if pr["review_decision"] == "APPROVED" or (pr["review_decision"] is None and not pr["requested"]):
        return "ready", None
    return "review", None


def build(prs, details, notes, grouping, default):
    """The report model: {"milestones": [{name, groups: [{kind, title, rows}]}], "rows": [...]}."""
    group_ms, group_stage = grouping
    rows = []
    for pr in prs:
        note = notes.get(pr["number"], {})
        prefix, title = title_prefix(pr["title"])
        prefix = prefix or note.get("prefix")
        milestone = prefix[0] if prefix else group_ms.get(pr["number"])
        row = dict(pr, title=title, milestone=milestone, order=prefix[1] if prefix else None,
                   ticket=note.get("ticket"), note_base=note.get("base"))
        extra = group_stage.get(pr["number"]) or notes_stage(note.get("status"))
        row["stage"], row["closed_reason"] = stage_of(pr, details.get(pr["number"]), default, extra)
        row["blockers"] = blockers(pr, details.get(pr["number"])) if pr["state"] == "OPEN" else []
        row["integration"] = is_integration(row)
        rows.append(row)
    link_parents(rows, default)
    milestones = {}
    for row in rows:
        milestones.setdefault(row["milestone"], []).append(row)
    ordered = sorted(milestones, key=lambda m: (m is None, int(m[1:]) if m and m[1:].isdigit() else 10**6, m or ""))
    return {"rows": rows, "default": default,
            "milestones": [{"name": m, "groups": groups(milestones[m])} for m in ordered]}


def link_parents(rows, default):
    """Sets row["parent"]: the PR whose head is this PR's base, now or before a retarget, or the notes base."""
    live = [r for r in rows if r["stage"] != "closed"]
    by_head = {}
    for row in sorted(live, key=lambda r: r["state"] != "OPEN"):
        by_head.setdefault(row["head"], row)
    by_number = {r["number"]: r for r in live}
    for row in rows:
        row["parent"] = None
        if row["stage"] == "closed":
            continue
        refs = [row["base"]] + [e["previous"] for e in reversed(row["events"]) if e["kind"] == "base"]
        candidates = [by_head.get(ref) for ref in refs if ref and ref != default]
        note_base = row["note_base"]
        candidates.append(by_number.get(note_base) if isinstance(note_base, int) else by_head.get(note_base))
        parent = next((c for c in candidates if c and c is not row), None)
        seen, walk = {row["number"]}, parent
        while walk is not None and walk["number"] not in seen:  # refuse a loop
            seen.add(walk["number"])
            walk = walk.get("parent")
        row["parent"] = parent if walk is None else None


def sort_key(row):
    return (order_key(row["order"]), row["number"])


def groups(members):
    """A milestone's groups: stacks and the not-stacked PRs in merge order, then QA integration, then closed."""
    closed = sorted((r for r in members if r["stage"] == "closed"), key=sort_key)
    integration = sorted((r for r in members if r["integration"] and r["stage"] != "closed"), key=sort_key)
    live = [r for r in members if r not in closed and r not in integration]
    inside = {id(r) for r in live}
    children = {}
    for row in live:
        parent = row["parent"]
        if parent is not None and id(parent) in inside:
            children.setdefault(id(parent), []).append(row)
    roots = [r for r in live if r["parent"] is None or id(r["parent"]) not in inside]
    stacks, singles = [], []
    for root in sorted(roots, key=sort_key):
        chain = []

        def walk(row, depth):
            row["depth"] = depth
            chain.append(row)
            kids = sorted(children.get(id(row), []), key=sort_key)
            for index, kid in enumerate(kids):
                walk(kid, depth + (1 if index else 0))

        walk(root, 0)
        if len(chain) > 1 or root["parent"] is not None:
            stacks.append(chain)
        else:
            singles.append(root)
    out = [{"kind": "stack", "rows": chain, "first": sort_key(chain[0])} for chain in stacks]
    if singles:
        out.append({"kind": "single", "rows": singles, "first": sort_key(singles[0])})
    out.sort(key=lambda g: g["first"])
    if integration:
        out.append({"kind": "integration", "rows": integration})
    if closed:
        out.append({"kind": "closed", "rows": closed})
    for group in out:
        for row in group["rows"]:
            row.setdefault("depth", 0)
    return out


def counts(rows):
    tally = {}
    for row in rows:
        if not row["integration"]:
            tally[row["stage"]] = tally.get(row["stage"], 0) + 1
    return tally


def attention(rows):
    open_rows = [r for r in rows if r["blockers"] and not r["integration"]]
    return sorted(open_rows, key=lambda r: (not any(b[0] == "red" for b in r["blockers"]),
                                            (r["milestone"] is None, r["milestone"] or ""), sort_key(r)))


# ---------- rendering ----------

def e(text):
    return html.escape(str(text), quote=True)


def ref(row):
    return f"{row['milestone']}-{row['order']}" if row["milestone"] and row["order"] else ""


def pr_link(row):
    return f'<a class="num" href="{e(row["url"])}">#{row["number"]}</a>'


def render_row(row, attention_view=False):
    stage = row["stage"]
    label = STAGE_LABEL[stage]
    if stage == "queue" and row["queue"] and row["queue"].get("position"):
        label = f"In queue, position {row['queue']['position']}"
    tip = row["closed_reason"] or ""
    blocks = "".join(f'<li class="{level}">{e(text)}</li>' for level, text in row["blockers"])
    meta = e(" + ".join(TICKET.findall(row["ticket"] or "")))
    depth = 0 if attention_view else row.get("depth", 0)
    return (
        f'<li class="pr s-{stage}" style="--depth:{depth}">'
        f'<span class="mark" aria-hidden="true"></span>'
        f'<span class="ref">{e(ref(row))}</span>'
        f'{pr_link(row)}'
        f'<span class="title">{e(row["title"])}{f" <span class=meta>{meta}</span>" if meta else ""}</span>'
        f'<span class="stage">{e(label)}{f"<small>{e(tip)}</small>" if tip else ""}</span>'
        + (f'<ul class="blockers">{blocks}</ul>' if blocks else "")
        + "</li>"
    )


def group_title(group, rows_by_id):
    rows = group["rows"]
    if group["kind"] == "stack":
        refs = [ref(r) for r in rows if ref(r)]
        span = f"{refs[0]} to {refs[-1]}" if len(refs) > 1 else (refs[0] if refs else f"#{rows[0]['number']}")
        parent = rows[0]["parent"]
        below = ""
        if parent is not None:
            below = (f' <span class="on">on top of <a href="{e(parent["url"])}">#{parent["number"]}</a>'
                     f'{" " + e(ref(parent)) if ref(parent) else ""}</span>')
        return f"Stack {e(span)}{below}"
    return {"single": "Not stacked", "integration": "QA integration, never merged",
            "closed": "Closed or replaced"}[group["kind"]]


def strip(tally, known):
    total = sum(tally.get(key, 0) for key, _ in STAGES) or 1
    bar, legend = [], []
    for key, label in STAGES:
        n = tally.get(key, 0)
        if n:
            bar.append(f'<span class="seg s-{key}" style="flex:{n}" title="{e(label)}: {n}"></span>')
        unknown = key in KNOWN_ONLY_FROM_NOTES and key not in known
        text = f"{e(label)}, not known" if unknown and not n else f"<b>{n}</b> {e(label)}"
        legend.append(f'<li class="s-{key}{" zero" if not n else ""}"><span class="mark" aria-hidden="true"></span>'
                      f'{text}</li>')
    return (f'<div class="track" role="img" aria-label="PRs by stage">{"".join(bar)}</div>'
            f'<ul class="legend">{"".join(legend)}</ul>'), total


def mini(tally):
    segs = "".join(f'<span class="seg s-{k}" style="flex:{tally[k]}"></span>' for k, _ in STAGES if tally.get(k))
    return f'<span class="mini" aria-hidden="true">{segs}</span>'


# ---------- the metro map ----------

MAP_STEP, MAP_LANE, MAP_TRUNK, MAP_LEFT, MAP_GAP, MAP_R = 62, 54, 52, 72, 26, 6
# Blocker marks beside a station: shape alone tells the kind (FR-PRO-11).
BLOCKER_KINDS = [
    ("ci", "CI failing", "red"), ("conflict", "conflicts", "red"), ("stopped", "changes requested", "red"),
    ("stopped", "removed from the merge queue", "red"), ("threads", "open review thread", "amber"),
    ("waiting", "waiting for review", "amber"), ("behind", "behind its base", "amber"),
]
MARK_LABELS = [("ci", "CI failing"), ("conflict", "conflicts with its base"),
               ("stopped", "changes requested or out of the queue"), ("threads", "open review threads"),
               ("waiting", "waiting for review"), ("behind", "behind its base")]


def blocker_kind(text):
    return next(((kind, level) for kind, start, level in BLOCKER_KINDS if text.startswith(start) or start in text),
                (None, None))


def station(stage, x, y, r=MAP_R):
    """The SVG shape of one station. Draft hollow, CI hollow square, review half filled, ready filled square,
    queue ringed, merged filled, on QA filled diamond, released ringed diamond, closed a bar."""
    c = f'class="st s-{stage}"'
    if stage == "ci":
        return f'<rect {c} x="{x - r + 1}" y="{y - r + 1}" width="{2 * r - 2}" height="{2 * r - 2}" rx="1.5"/>'
    if stage == "ready":
        return f'<rect {c} data-fill="1" x="{x - r + 1}" y="{y - r + 1}" width="{2 * r - 2}" height="{2 * r - 2}" rx="1.5"/>'
    if stage == "review":
        return (f'<circle {c} cx="{x}" cy="{y}" r="{r}"/>'
                f'<path class="st-half s-{stage}" d="M{x} {y - r} A{r} {r} 0 0 0 {x} {y + r} Z"/>')
    if stage == "queue":
        return (f'<circle {c} cx="{x}" cy="{y}" r="{r + 3}"/>'
                f'<circle class="st-dot s-{stage}" cx="{x}" cy="{y}" r="{r - 2}"/>')
    if stage in ("qa", "released"):
        d = r + 1
        shape = f'<path {c} data-fill="1" d="M{x} {y - d} L{x + d} {y} L{x} {y + d} L{x - d} {y} Z"/>'
        if stage == "released":
            o = d + 3
            shape = f'<path {c} d="M{x} {y - o} L{x + o} {y} L{x} {y + o} L{x - o} {y} Z"/>' + shape
        return shape
    if stage == "closed":
        return f'<path {c} d="M{x - r} {y} H{x + r}"/>'
    return f'<circle {c}{" data-fill=" + chr(34) + "1" + chr(34) if stage == "merged" else ""} cx="{x}" cy="{y}" r="{r}"/>'


def blocker_mark(kind, level, x, y):
    """One small mark, about 7 px, centred on (x, y)."""
    c = f'class="bm {level}"'
    if kind == "ci":
        return f'<path {c} data-fill="1" d="M{x} {y - 3.5} L{x + 4} {y + 3} L{x - 4} {y + 3} Z"/>'
    if kind == "conflict":
        return f'<path {c} d="M{x - 3} {y - 3} L{x + 3} {y + 3} M{x + 3} {y - 3} L{x - 3} {y + 3}"/>'
    if kind == "stopped":
        return f'<rect {c} data-fill="1" x="{x - 3}" y="{y - 3}" width="6" height="6"/>'
    if kind == "threads":
        return f'<path {c} d="M{x - 3.5} {y - 3} H{x + 3.5} V{y + 1.5} H{x - 0.5} L{x - 2.5} {y + 3.5} V{y + 1.5} H{x - 3.5} Z"/>'
    if kind == "waiting":
        return f'<circle {c} cx="{x}" cy="{y}" r="3.2"/><path {c} d="M{x} {y - 1.8} V{y} H{x + 1.6}"/>'
    if kind == "behind":
        return f'<path {c} d="M{x + 2} {y - 3.5} L{x - 2} {y} L{x + 2} {y + 3.5}"/>'
    return ""


def map_layout(model):
    """Positions: bands per milestone left to right; in a band one lane per stack, one for the not-stacked
    PRs, then the QA junctions on the lane below. Returns (bands, lanes, junctions, pos, width, height)."""
    bands, lanes, junctions, pos, lane_end = [], [], [], {}, {}
    cursor, deepest = MAP_LEFT, 0
    for milestone in model["milestones"]:
        groups_ = [g for g in milestone["groups"] if g["kind"] in ("stack", "single")]
        qa = [r for g in milestone["groups"] if g["kind"] == "integration" for r in g["rows"]]
        if not groups_ and not qa:
            continue
        x0 = cursor + 40
        slots = max([len(g["rows"]) for g in groups_] or [0])
        # A stack that continues the last station of an earlier lane keeps that lane, so it reads as one line.
        taken, index_of = set(), {}
        for group in groups_:
            parent = group["rows"][0]["parent"]
            wanted = lane_end.get(parent["number"]) if group["kind"] == "stack" and parent is not None else None
            if wanted is not None and wanted not in taken:
                index_of[id(group)] = wanted
                taken.add(wanted)
        for group in groups_:
            if id(group) not in index_of:
                index_of[id(group)] = next(i for i in range(len(groups_) + len(taken) + 1) if i not in taken)
                taken.add(index_of[id(group)])
        for group in groups_:
            index = index_of[id(group)]
            y = MAP_TRUNK + (index + 1) * MAP_LANE
            for i, row in enumerate(group["rows"]):
                pos[row["number"]] = (x0 + i * MAP_STEP, y)
            if group["kind"] == "stack":
                lane_end[group["rows"][-1]["number"]] = index
            lanes.append({"kind": group["kind"], "rows": group["rows"], "y": y, "milestone": milestone["name"]})
        qa_y = MAP_TRUNK + (max(taken, default=-1) + 2) * MAP_LANE
        for i, row in enumerate(qa):
            x = x0 + (slots + i) * MAP_STEP - (MAP_STEP // 2 if slots else 0)
            pos[row["number"]] = (x, qa_y)
            junctions.append({"row": row, "x": x, "y": qa_y, "milestone": milestone["name"]})
        used = max(taken, default=-1) + 1 + (1 if qa else 0)
        deepest = max(deepest, used)
        end = x0 + max(slots - 1 + len(qa), 0) * MAP_STEP + 46
        bands.append({"name": milestone["name"] or "No milestone", "x": cursor, "w": end - cursor})
        cursor = end + MAP_GAP
    width = cursor - MAP_GAP + 24
    height = MAP_TRUNK + deepest * MAP_LANE + 44
    return bands, lanes, junctions, pos, width, height


def render_map(model, default):
    """The metro map: one inline SVG, no library, no network (FR-PRO-11)."""
    bands, lanes, junctions, pos, width, height = map_layout(model)
    if not lanes and not junctions:
        return ""
    T = MAP_TRUNK
    out = [f'<svg class="metro" xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" role="img" aria-label="Map of the stacks: the {e(default or "main")} '
           f'branch on top, one line per stack below it, left to right in merge order">']
    for index, band in enumerate(bands):
        out.append(f'<rect class="band{" alt" if index % 2 else ""}" x="{band["x"]}" y="8" width="{band["w"]}" '
                   f'height="{height - 16}" rx="6"/>'
                   f'<text class="band-name" x="{band["x"] + 12}" y="28">{e(band["name"])}</text>')
    out.append(f'<path class="trunk" d="M16 {T} H{width - 8}"/>'
               f'<text class="trunk-name" x="16" y="{T - 8}">{e(default or "main")}</text>')
    lines, links = [], []
    lane_ends = {lane["rows"][-1]["number"] for lane in lanes}
    routed = {}
    for lane in lanes:
        rows, y = lane["rows"], lane["y"]
        if lane["kind"] == "single":
            for row in rows:
                x, _ = pos[row["number"]]
                path = f"M{x - 30} {T} C{x - 12} {T} {x - 14} {y} {x} {y}"
                if row["stage"] in ("merged", "qa", "released"):
                    path += f" C{x + 14} {y} {x + 12} {T} {x + 30} {T}"
                lines.append(f'<path class="line" d="{path}"/>')
            continue
        first, last = rows[0], rows[-1]
        x0, _ = pos[first["number"]]
        xl, _ = pos[last["number"]]
        parent = first["parent"]
        if parent is not None and parent["number"] in pos and pos[parent["number"]][0] < x0:
            px, py = pos[parent["number"]]
            if parent["number"] in lane_ends and py == y:
                links.append(f'<path class="line link" d="M{px} {py} H{x0}"/>')
            else:
                # Leave below the parent's lane, so the link never runs through the stations after it.
                gap = py + MAP_LANE // 2 + 5 * routed.get(py, 0)  # a second link from the same lane runs apart
                routed[py] = routed.get(py, 0) + 1
                links.append(f'<path class="line link" d="M{px} {py + MAP_R} C{px} {gap} {px} {gap} {px + 18} {gap} '
                             f'H{x0 - 40} C{x0 - 16} {gap} {x0 - 22} {y} {x0} {y}"/>')
            path = f"M{x0} {y}"
        else:
            path = f"M{x0 - 34} {T} C{x0 - 14} {T} {x0 - 18} {y} {x0} {y}"
        path += f" H{xl}"
        if last["stage"] in ("merged", "qa", "released"):
            path += f" C{xl + 18} {y} {xl + 14} {T} {xl + 34} {T}"
        lines.append(f'<path class="line" d="{path}"/>')
    for junction in junctions:
        for lane in lanes:
            if lane["milestone"] == junction["milestone"] and lane["kind"] == "stack":
                lx, ly = pos[lane["rows"][-1]["number"]]
                jx, jy = junction["x"], junction["y"]
                links.append(f'<path class="feed" d="M{lx + MAP_R} {ly} C{lx + 30} {ly} {jx - 30} {jy} {jx - 9} {jy}"/>')
    out += lines + links
    stations = [(r, *pos[r["number"]]) for lane in lanes for r in lane["rows"]]
    stations += [(j["row"], j["x"], j["y"]) for j in junctions]
    junction_numbers = {j["row"]["number"] for j in junctions}
    for row, x, y in stations:
        tip = f"#{row['number']} {ref(row)} {row['title']}: {STAGE_LABEL[row['stage']]}"
        if row["blockers"]:
            tip += "; " + "; ".join(t for _, t in row["blockers"])
        shape = station(row["stage"], x, y)
        if row["number"] in junction_numbers:
            shape = (f'<rect class="junction s-{row["stage"]}" x="{x - 9}" y="{y - 9}" width="18" height="18" rx="4"/>'
                     + station(row["stage"], x, y, r=4))
        marks, seen = [], set()
        for _, text in row["blockers"]:
            kind, level = blocker_kind(text)
            if kind and kind not in seen:
                seen.add(kind)
                marks.append(blocker_mark(kind, level, x + 19 + 9 * (len(seen) - 1), y - 13))
        out.append(f'<g class="stop"><title>{e(tip)}</title>{shape}{"".join(marks)}'
                   f'<text class="ref-label" x="{x}" y="{y - 14}">{e(ref(row))}</text>'
                   f'<a href="{e(row["url"])}"><text class="num-label" x="{x}" y="{y + 20}">#{row["number"]}</text></a></g>')
    out.append("</svg>")
    legend = []
    for key, label in STAGES + [("closed", "Closed")]:
        if key == "closed":
            continue
        legend.append(f'<li><svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">{station(key, 10, 10)}'
                      f'</svg>{e(label)}</li>')
    legend.append('<li><svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">'
                  '<rect class="junction s-draft" x="1" y="1" width="18" height="18" rx="4"/>'
                  f'{station("draft", 10, 10, r=4)}</svg>QA integration</li>')
    for kind, label in MARK_LABELS:
        level = "red" if kind in ("ci", "conflict", "stopped") else "amber"
        legend.append(f'<li><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">'
                      f'{blocker_mark(kind, level, 7, 7)}</svg>{e(label)}</li>')
    return (f'<section class="map"><h2>Map</h2><p class="lede">Each stack is a line that leaves '
            f'{e(default or "main")} at its base and runs left to right in merge order; a merged line joins it again. '
            f'Hover a station for its title and blockers.</p>'
            f'<div class="metro-scroll">{"".join(out)}</div>'
            f'<ul class="map-legend">{"".join(legend)}</ul></section>')


def render(model, meta):
    rows = model["rows"]
    tally = counts(rows)
    known = {r["stage"] for r in rows} | set(meta.get("known_stages", ()))
    track, _ = strip(tally, known)
    need = attention(rows)
    parts = [render_map(model, model.get("default"))]
    if need:
        items = "".join(render_row(r, attention_view=True) for r in need)
        parts.append(f'<section class="attention"><h2>Look at these first</h2>'
                     f'<p class="lede">Open PRs with something in the way, red first, then in merge order.</p>'
                     f'<ul class="rows">{items}</ul></section>')
    else:
        parts.append('<section class="attention calm"><h2>Nothing in the way</h2>'
                     '<p class="lede">No open PR has failing checks, open threads, pending reviewers or a stale base.</p>'
                     '</section>')
    for milestone in model["milestones"]:
        ms_rows = [r for g in milestone["groups"] for r in g["rows"]]
        ms_tally = counts(ms_rows)
        countable = sum(ms_tally.values())
        done = sum(ms_tally.get(k, 0) for k in ("merged", "qa", "released"))
        name = milestone["name"] or "No milestone"
        groups_html = []
        for group in milestone["groups"]:
            items = "".join(render_row(r) for r in group["rows"])
            groups_html.append(f'<div class="group g-{group["kind"]}"><h3>{group_title(group, None)}</h3>'
                               f'<ul class="rows">{items}</ul></div>')
        parts.append(
            f'<section class="milestone"><header><h2>{e(name)}</h2>{mini(ms_tally)}'
            f'<span class="done">{done} of {countable} merged</span></header>{"".join(groups_html)}</section>')
    unknown = [STAGE_LABEL[k] for k in KNOWN_ONLY_FROM_NOTES if k not in known]
    notes_line = (f'{" and ".join(unknown)}: GitHub does not know these. Mark them in the notes table status '
                  f'or in <code>{GROUPING}</code> beside this file.') if unknown else ""
    integration = sum(1 for r in rows if r["integration"])
    sub = (f'{len(rows) - integration} pull requests'
           + (f' and {integration} QA integration PR{"s" if integration != 1 else ""}' if integration else "")
           + f' in <a href="https://github.com/{e(meta["repo"])}">{e(meta["repo"])}</a>, read {e(meta["when"])}')
    page = TEMPLATE.read_text()
    replacements = {
        "{{title}}": e(meta["title"]), "{{sub}}": sub, "{{track}}": track, "{{body}}": "".join(parts),
        "{{command}}": e(meta["command"]), "{{unknown}}": notes_line,
    }
    for key, value in replacements.items():
        page = page.replace(key, value)
    return page


# ---------- the run ----------

def ensure_excluded(path):
    """Adds `.ai-notes/` to the repository's info/exclude when git would track `path`. Returns True when added.

    One exclude file covers every worktree (topics/git.md). Outside a repository nothing happens.
    """
    git = Git(cwd=str(path.parent))
    try:
        code, _ = git.call("check-ignore", "-q", str(path), ok=(0, 1))
        if code == 0:
            return False
        _, top = git.call("rev-parse", "--show-toplevel")
        _, exclude = git.call("rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
    except GitError:
        return False
    relative = path.resolve().relative_to(Path(top.strip()).resolve())
    pattern = ".ai-notes/" if ".ai-notes" in relative.parts else "/" + relative.as_posix()
    exclude = Path(exclude.strip())
    exclude.parent.mkdir(parents=True, exist_ok=True)
    text = exclude.read_text() if exclude.exists() else ""
    exclude.write_text(text + ("" if not text or text.endswith("\n") else "\n") + pattern + "\n")
    return True


def collect(gh, repo, numbers, labels, search):
    """(default branch, [PR], {number: detail}, [missing numbers]). Details only for open PRs."""
    found, default = {}, None
    queries = [f'label:"{label}"' for label in labels] + ([search] if search else [])
    for query in queries:
        branch, items = gh.search_prs(repo, query)
        default = default or branch
        found.update((item["number"], item) for item in items)
    rest = [n for n in numbers if n not in found]
    missing = []
    if rest:
        branch, items, missing = gh.prs_by_number(repo, rest)
        default = default or branch
        found.update((item["number"], item) for item in items)
    prs = list(found.values())
    details = gh.pr_details(repo, [(p["number"], p["head"]) for p in prs if p["state"] == "OPEN"])
    return default, prs, details, missing


def summary(model, path, seconds, missing, excluded):
    tally = counts(model["rows"])
    word = {"ci": "CI", "qa": "on QA"}
    parts = [f"{word.get(k, STAGE_LABEL[k].lower())} {tally[k]}" for k in [s for s, _ in STAGES] + ["closed"] if tally.get(k)]
    integration = sum(1 for r in model["rows"] if r["integration"])
    if integration:
        parts.append(f"QA integration {integration}")
    line = (f"wrote {path}: {sum(tally.values())} PRs, {', '.join(parts) or 'none'}; "
            f"{len(attention(model['rows']))} need attention ({seconds:.0f} s)")
    if missing:
        line += f"; not found: {', '.join('#%d' % n for n in missing)}"
    if excluded:
        line += "; added .ai-notes/ to .git/info/exclude"
    return line


def verbose_lines(model):
    for milestone in model["milestones"]:
        for group in milestone["groups"]:
            for row in group["rows"]:
                text = "; ".join(t for _, t in row["blockers"])
                yield (f"#{row['number']} {ref(row) or '-'} {group['kind']} {row['stage']}"
                       + (f" | {text}" if text else ""))


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="overview.py", description="Write the PR overview of a project.")
    parser.add_argument("--area", required=True, help="the notes area folder, .ai-notes/<area>")
    parser.add_argument("--label", action="append", default=[], help="PRs that carry this label (repeatable)")
    parser.add_argument("--search", help="more GitHub search qualifiers, for example 'author:@me head:feature-'")
    parser.add_argument("--pr", action="append", type=int, default=[], help="one more PR number (repeatable)")
    parser.add_argument("--repo", help="OWNER/NAME, default the repository of the current folder")
    parser.add_argument("--title", help="the report title, default the area README's first heading")
    parser.add_argument("--out", help=f"the report file, default <area>/{REPORT}")
    parser.add_argument("-v", "--verbose", action="store_true", help="one line per PR after the summary")
    return parser.parse_args(argv)


def main(argv=None, gh=None, now=None, clock=time.monotonic):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    started = clock()
    area = Path(args.area)
    if not area.is_dir():
        print(f"FAIL no notes area at {area}")
        return 2
    readme = area / "README.md"
    text = readme.read_text() if readme.exists() else ""
    notes = parse_notes(text)
    try:
        grouping = load_grouping(area / GROUPING)
    except ValueError as error:
        print(f"FAIL {error}")
        return 2
    numbers = sorted(set(notes) | set(args.pr) | set(grouping[0]) | set(grouping[1]))
    if not numbers and not args.label and not args.search:
        print("FAIL no PRs: keep a PR table in the area README, or pass --label, --search or --pr")
        return 2
    gh = gh or Gh()
    try:
        repo = args.repo or gh.repo()
        default, prs, details, missing = collect(gh, repo, numbers, args.label, args.search)
    except GhError as error:
        print(f"FAIL {error}")
        return 1
    model = build(prs, details, notes, grouping, default)
    title = args.title or next((t for _, level, t in headings(split(text)) if level == 1), area.name)
    when = (now or datetime.now(timezone.utc).astimezone()).strftime("%-d %b %Y, %H:%M")
    command = "overview.py " + " ".join(
        [f"--area {args.area}"] + [f"--label '{l}'" for l in args.label]
        + ([f"--search '{args.search}'"] if args.search else []) + [f"--pr {n}" for n in args.pr]
        + ([f"--repo {args.repo}"] if args.repo else []) + ([f"--title '{args.title}'"] if args.title else []))
    known = set(grouping[1].values()) | {notes_stage(n.get("status")) for n in notes.values()} - {None}
    out = Path(args.out) if args.out else area / REPORT
    out.write_text(render(model, {"title": title, "repo": repo, "when": when, "command": command,
                                  "known_stages": known}))
    excluded = ensure_excluded(out)
    print(summary(model, out, clock() - started, missing, excluded))
    if args.verbose:
        for line in verbose_lines(model):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/python3
"""Projects the harness into the global config of Claude Code and opencode.

Skills are symlinked. Agents are rendered from agents/*.md with the shared preamble
(skills/harness-common/references/preamble.md). Instructions are copied. A manifest per host
lists what this script owns, so a later run removes what is no longer planned.
Every run also renders the Claude Code agents into build/agents/ of this checkout, the files
.claude-plugin/plugin.json names, so the checkout loads as one plugin (FR-PLG-03).
For Claude Code it also installs or enables the plugins the global rules depend on, such as
frontend-design; for opencode it prints one line on how to add a missing one (FR-INST-15). For Claude Code
it also writes the way-of-working parts into ~/.claude/agent-harness/way-of-working/ (FR-GLB-26) and
merges the hooks into ~/.claude/settings.json, keeping the user's: the SessionStart hook that prints those
parts, and the ai-notes session log hook (FR-NOTES-18).
Usage: install.py [--check] [--claude 0|1] [--opencode 0|1] [--yes]
Exit: 0 done or clean, 1 drift (--check), 2 needs --yes without a terminal, 3 declined, 4 invalid source,
5 a plugin install failed (the files were applied).
"""
import argparse, json, os, shlex, shutil, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# -I leaves the script folder out of sys.path (topics/macOS Python.md).
sys.path.insert(0, str(ROOT / "skills" / "harness-common" / "scripts"))
import claude_code, opencode, way_of_working  # noqa: E402

TIERS = ("fast", "default", "strong")
AGENT_KEYS = ("name", "description", "tier", "tools")
MANIFEST = "agent-harness-manifest.json"
BACKUP = "agent-harness-backup"
PLUGIN_MANIFEST = Path(".claude-plugin") / "plugin.json"
PLUGIN_AGENTS = Path("build") / "agents"  # generated, gitignored


class InvalidSource(Exception):
    """A missing or malformed source file. The message names the file and, for agents, the key."""


def frontmatter(text):
    """(meta, body) of a file that starts with `---` lines of `key: value`. ValueError names the problem."""
    lines = text.split("\n")
    if lines[0] != "---":
        raise ValueError("no opening --- fence")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise ValueError("no closing --- fence") from None
    meta = {}
    for number, line in enumerate(lines[1:end], 2):
        key, sep, value = line.partition(": ")
        if not sep or not key.strip() or not value.strip() or key != key.strip():
            raise ValueError(f"line {number}: not a 'key: value' line: {line!r}")
        if key in meta:
            raise ValueError(f"{key}: given twice")
        meta[key] = value.strip()
    return meta, "\n".join(lines[end + 1:]).lstrip("\n")


def parse_agent(path):
    """Validated (meta, body) of one agent source. `tools` becomes a list. ValueError names the key."""
    meta, body = frontmatter(path.read_text())
    for key in AGENT_KEYS:
        if key not in meta:
            raise ValueError(f"{key}: missing")
    for key in meta:
        if key not in AGENT_KEYS:
            raise ValueError(f"{key}: unknown key (allowed: {', '.join(AGENT_KEYS)})")
    if meta["name"] != path.stem:
        raise ValueError(f"name: {meta['name']} differs from the file name {path.stem}")
    if meta["tier"] not in TIERS:
        raise ValueError(f"tier: unknown tier {meta['tier']} (allowed: {', '.join(TIERS)})")
    tools = [t.strip() for t in meta["tools"].split(",")]
    for tool in tools:
        if tool in claude_code.SPAWN_TOOLS:
            raise ValueError(f"tools: {tool} is a spawn tool; agents never spawn subagents")
        if tool not in claude_code.TOOLS:
            raise ValueError(f"tools: unknown tool {tool!r} (allowed: {', '.join(claude_code.TOOLS)})")
    if not body.strip():
        raise ValueError("body: empty")
    meta["tools"] = tools
    return meta, body


def sources():
    """(agents, instructions text, preamble text, skill folders). Raises InvalidSource with every problem."""
    errors = []
    for name in ("agents", "skills"):
        if not (ROOT / name).is_dir():
            errors.append(f"{name}/: missing folder")
    agents = []
    if (ROOT / "agents").is_dir():
        for path in sorted((ROOT / "agents").glob("*.md")):
            try:
                agents.append((path.name, *parse_agent(path)))
            except ValueError as e:
                errors.append(f"agents/{path.name}: {e}")
    texts = []
    for rel in ("instructions/global.md", "skills/harness-common/references/preamble.md"):
        if (ROOT / rel).is_file():
            texts.append((ROOT / rel).read_text())
        else:
            errors.append(f"{rel}: missing")
    if errors:
        raise InvalidSource("\n".join(errors))
    skills = sorted(d for d in (ROOT / "skills").iterdir() if d.is_dir())
    return agents, texts[0], texts[1], skills


def desired(p, adapter, agents, instructions, preamble, skills):
    """Ordered {destination: ("write", content) | ("link", source)} for one host (paths `p`)."""
    items = {}
    for filename, meta, body in agents:
        items[p["agents"] / filename] = ("write", adapter.render_agent(meta, body, preamble))
    items[p["instructions"]] = ("write", instructions)
    for d in skills:
        items[p["skills"] / d.name] = ("link", d)
    return items


def plugin_agent_paths(agents):
    """The `agents` list plugin.json must hold: one rendered file per agent source (FR-PLG-03)."""
    return [f"./{(PLUGIN_AGENTS / filename).as_posix()}" for filename, _, _ in agents]


def plugin_out():
    """build/agents/ of this checkout, where the plugin's agents are rendered."""
    return ROOT / PLUGIN_AGENTS


def plan_plugin(agents, preamble):
    """Plan entries that bring build/agents/ to one rendered Claude Code agent per source.

    The folder is generated and owned by this script, so stale files are removed and nothing asks.
    Every run plans it, whichever hosts it installs (FR-PLG-03).
    Raises InvalidSource when plugin.json is missing or its `agents` list differs from the sources.
    """
    manifest = ROOT / PLUGIN_MANIFEST
    want = plugin_agent_paths(agents)
    try:
        listed = json.loads(manifest.read_text()).get("agents")
    except (OSError, ValueError, AttributeError) as e:
        raise InvalidSource(f"{PLUGIN_MANIFEST}: {e}") from None
    if listed != want:
        raise InvalidSource(f"{PLUGIN_MANIFEST}: agents: {listed!r}, want {want!r}")
    out = plugin_out()
    items = {out / filename: claude_code.render_agent(meta, body, preamble) for filename, meta, body in agents}
    plan = []
    for dest, content in items.items():
        if dest.is_file() and not dest.is_symlink() and dest.read_text() == content:
            continue
        exists = dest.exists() or dest.is_symlink()
        plan.append(("replace" if exists else "create", dest, "write", content))
    if out.is_dir():
        plan += [("remove", d, "remove", None) for d in sorted(out.iterdir()) if d not in items and not d.is_dir()]
    return plan


def is_real_dir(path):
    return path.is_dir() and not path.is_symlink()


def points_into(link, roots):
    target = Path(os.path.normpath(link.parent / os.readlink(link)))
    return any(target == r or r in target.parents for r in roots)


def read_manifest(path):
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except ValueError:
        print(f"warning: {path} is not valid JSON, ignored", file=sys.stderr)
        return {}


def owned(base, manifest):
    """Manifest entries as absolute paths inside base. Entries that leave base are ignored."""
    out = []
    for key in ("files", "links"):
        entries = manifest.get(key)
        for rel in entries if isinstance(entries, list) else []:
            if isinstance(rel, str) and not os.path.isabs(rel):
                dest = Path(os.path.normpath(base / rel))
                if base in dest.parents:
                    out.append(dest)
    return out


def plan_host(p, items, stamp):
    """Plan entries (verb, destination, kind, payload) that bring one host (paths `p`) to `items`."""
    base = p["base"]
    plan = []
    for dest, (kind, payload) in items.items():
        if is_real_dir(dest):
            # A folder is never deleted: it moves aside (FR-INST-12, -13).
            plan.append(("backup", dest, "backup", base / BACKUP / stamp / dest.relative_to(base)))
            plan.append(("replace", dest, kind, payload))
            continue
        exists = dest.exists() or dest.is_symlink()
        if kind == "write":
            # A symlink at a file destination is replaced, never written through (FR-INST-12).
            same = exists and not dest.is_symlink() and dest.read_text() == payload
        else:
            same = dest.is_symlink() and dest.resolve() == payload.resolve()
        if not same:
            plan.append(("replace" if exists else "create", dest, kind, payload))
    manifest_path = base / MANIFEST
    manifest = read_manifest(manifest_path)
    roots = {ROOT} | ({Path(manifest["checkout"])} if isinstance(manifest.get("checkout"), str) else set())
    stale = []
    for dest in owned(base, manifest):
        if dest in items or dest in stale:
            continue
        if dest.is_symlink() and points_into(dest, roots):
            stale.append(dest)
        elif dest.is_file() and not dest.is_symlink() and dest.parent in (p["agents"], base / WAY_OF_WORKING):
            stale.append(dest)
    if p["skills"].is_dir():
        for dest in sorted(p["skills"].iterdir()):
            if (dest not in items and dest not in stale and dest.is_symlink() and not dest.exists()
                    and points_into(dest, {ROOT})):
                stale.append(dest)
    plan += [("remove", dest, "remove", None) for dest in stale]
    files = sorted(str(d.relative_to(base)) for d, (k, _) in items.items() if k == "write")
    links = sorted(str(d.relative_to(base)) for d, (k, _) in items.items() if k == "link")
    content = json.dumps({"checkout": str(ROOT), "files": files, "links": links}, indent=2) + "\n"
    if not (manifest_path.is_file() and not manifest_path.is_symlink() and manifest_path.read_text() == content):
        exists = manifest_path.exists() or manifest_path.is_symlink()
        plan.append(("replace" if exists else "create", manifest_path, "write", content))
    return plan


def plan_claude_plugins(home):
    """(plan entries, skip lines) that install or enable each plugin in claude_code.PLUGINS (FR-INST-15).

    `install` adds a plugin and asks nothing, like `create`; `enable` overrides the user's choice and asks.
    """
    if not shutil.which(claude_code.BINARY):
        return [], [f"skip    claude plugins: {claude_code.BINARY} not on PATH"]
    plan, skipped = [], []
    for name, source in claude_code.PLUGINS:
        try:
            state = claude_code.plugin_state(name, home)
        except claude_code.Failed as e:
            skipped.append(f"skip    claude plugin {name}: {e}")
            continue
        if state != "enabled":
            verb = "install" if state == "missing" else "enable"
            plan.append((verb, f"claude plugin {name}", "plugin", (name, source)))
    return plan, skipped


HOOK_SCRIPT = Path("ai-notes") / "scripts" / "sessions.py"


WAY_OF_WORKING = Path("agent-harness") / "way-of-working"  # under ~/.claude, owned by this script


def is_session_log_hook(command):
    """Whether a hook command is the harness's session log hook, wherever its checkout or home was."""
    return f"/{HOOK_SCRIPT.as_posix()}" in command and "--hook" in command


def is_harness_hook(command):
    """The session log hook, or one that prints a way-of-working part."""
    return is_session_log_hook(command) or f"/{WAY_OF_WORKING.as_posix()}/" in command


def way_of_working_items(p):
    """{destination: ("write", part)} for Claude Code: the way-of-working parts (FR-GLB-26).

    A checkout without the source files (a test's minimal one) gets none. InvalidSource when a source
    heading is missing or a section is too long for one part.
    """
    if not all((ROOT / rel).is_file() for rel, _, _ in way_of_working.SOURCES):
        return {}
    try:
        parts = way_of_working.render(ROOT)
    except way_of_working.Missing as e:
        raise InvalidSource(f"way of working: {e}") from None
    folder = p["base"] / WAY_OF_WORKING
    return {folder / f"part-{i}.md": ("write", text) for i, text in enumerate(parts, 1)}


def plan_claude_hooks(p, skills, parts, home):
    """(plan entries, skip lines) that merge the harness's hooks into ~/.claude/settings.json.

    The session log hook runs the linked skill's `sessions.py --hook` on SessionEnd and PreCompact
    (FR-NOTES-18). The way-of-working hook prints each installed part on SessionStart (FR-GLB-26). The
    user's own hooks and keys stay; only handlers `is_harness_hook` names are replaced. A settings file
    that is not a JSON object is left alone with one skip line.
    """
    wanted = {}
    if any(d.name == HOOK_SCRIPT.parts[0] for d in skills):
        log = claude_code.handler(f"/usr/bin/python3 -I {shlex.quote(str(p['skills'] / HOOK_SCRIPT))} --hook",
                                  claude_code.LOG_TIMEOUT)
        wanted.update({event: (None, [log]) for event in claude_code.LOG_EVENTS})
    if parts:
        wanted[claude_code.START_EVENT] = (claude_code.START_MATCHER, [
            claude_code.handler(f"/bin/cat {shlex.quote(str(part))} 2>/dev/null || true", claude_code.START_TIMEOUT)
            for part in parts])
    if not wanted:
        return [], []
    path = claude_code.settings_path(home)
    try:
        text = path.read_text() if path.exists() else "\n"
        settings = json.loads(text) if text.strip() else {}
        if not isinstance(settings, dict):
            raise ValueError("not a JSON object")
        merged = claude_code.merge_hooks(settings, wanted, is_harness_hook)
    except (OSError, ValueError) as e:
        return [], [f"skip    claude hooks: {path}: {e}"]
    if merged is None:
        return [], []
    verb = "merge" if path.exists() else "create"
    # Claude Code's own layout: two-space indent; the final newline kept as the file had it.
    content = json.dumps(merged, indent=2) + ("\n" if text.endswith("\n") else "")
    return [(verb, path, "settings", (content, tuple(wanted)))], []


def opencode_skill_notes(home):
    """One line per skill the global rules name that opencode cannot find, with where to copy it from."""
    skills = opencode.paths(home)["skills"]
    return [f"note    opencode has no {name} skill: copy {url} into {skills / name}/"
            for name, url in opencode.EXTERNAL_SKILLS if not opencode.has_skill(home, name)]


def apply(entry, home):
    _, dest, kind, payload = entry
    if kind == "plugin":
        claude_code.install_plugin(*payload, home)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if kind == "backup":
        payload.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dest), str(payload))
    elif kind == "remove":
        dest.unlink()
    elif kind == "settings":
        # The user's settings file: written through a symlink (a dotfiles link stays), atomically.
        target = dest.resolve()
        tmp = target.with_name(f".{target.name}.agent-harness-tmp")
        tmp.write_text(payload[0])
        os.replace(tmp, target)
    elif kind == "write":
        tmp = dest.with_name(f".{dest.name}.agent-harness-tmp")
        tmp.write_text(payload)
        os.replace(tmp, dest)  # replaces a symlink itself, not its target
    else:
        if dest.exists() or dest.is_symlink():
            dest.unlink()
        dest.symlink_to(payload)


def describe(entry):
    verb, dest, kind, payload = entry
    tail = f" -> {payload}" if kind in ("link", "backup") else ""
    if kind == "settings":
        tail = f" (hooks on {', '.join(payload[1])})"
    return f"{verb:8}{dest}{tail}"


def main(argv=None, home=None):
    home = Path(home) if home is not None else Path.home()
    ap = argparse.ArgumentParser(description="Install the harness into Claude Code and opencode.")
    ap.add_argument("--check", action="store_true", help="report drift, write nothing")
    ap.add_argument("--claude", type=int, choices=(0, 1))
    ap.add_argument("--opencode", type=int, choices=(0, 1))
    ap.add_argument("--yes", action="store_true", help="replace, move aside or remove existing items without asking")
    a = ap.parse_args(argv)
    try:
        agents, instructions, preamble, skills = sources()
        plugin_plan = plan_plugin(agents, preamble)
        way = way_of_working_items(claude_code.paths(home))
    except InvalidSource as e:
        for line in str(e).splitlines():
            print(f"install.py: {line}", file=sys.stderr)
        return 4
    stamp = time.strftime("%Y%m%d-%H%M%S")
    host_plan, notes = [], []
    for adapter, flag in ((claude_code, a.claude), (opencode, a.opencode)):
        p = adapter.paths(home)
        use = flag if flag is not None else int(p["base"].exists() or bool(shutil.which(adapter.BINARY)))
        if use:
            items = desired(p, adapter, agents, instructions, preamble, skills)
            if adapter is claude_code:
                items.update(way)
            host_plan += plan_host(p, items, stamp)
            if adapter is claude_code:
                plugins, skipped = plan_claude_plugins(home)
                host_plan += plugins
                notes += skipped
                hooks, skipped = plan_claude_hooks(p, skills, list(way), home)
                host_plan += hooks
                notes += skipped
            else:
                notes += opencode_skill_notes(home)
    plan = plugin_plan + host_plan
    for entry in plan:
        print(describe(entry))
    for line in notes:
        print(line)
    if a.check:
        print(f"{len(plan)} change(s) needed")
        return 1 if plan else 0
    # build/agents/ is generated, so only changes in the hosts' config folders ask (FR-PLG-03).
    # Installing a missing plugin adds, like `create`; enabling a disabled one asks (FR-INST-15).
    existing = [e for e in host_plan if e[0] not in ("create", "install")]
    if existing and not a.yes:
        if not sys.stdin.isatty():
            print(f"{len(existing)} existing item(s) would be replaced, moved aside or removed. "
                  "Rerun with --yes to confirm.", file=sys.stderr)
            return 2
        try:
            answer = input(f"Replace, move aside or remove {len(existing)} existing item(s)? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing changed.")
            return 3
    failed = 0
    for entry in plan:
        try:
            apply(entry, home)
        except claude_code.Failed as e:
            print(f"install.py: {entry[1]}: {e}", file=sys.stderr)
            failed += 1
    print(f"{len(plan) - failed} change(s) applied" + (f", {failed} failed" if failed else ""))
    return 5 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

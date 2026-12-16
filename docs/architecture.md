# Architecture

How agent-harness is built: modules, data flow, interfaces. Requirement IDs refer to [requirements.md](requirements.md).

## Decisions in one place

- `skills/harness-common/` holds everything two or more skills share: Python adapters and the Markdown parser (`scripts/`), runtime conventions (`references/`) and the facts about external systems (`topics/`). It is installed like every other skill: only skill folders reach a running session, and sibling skill folders stay siblings in the checkout and under both tools' `skills/`, so `../harness-common/...` resolves everywhere.
- Scripts import the shared code with one bootstrap line: `sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harness-common" / "scripts"))`. `-I` drops the script's folder from `sys.path`, and `resolve()` follows the skill link into the checkout ([macOS Python](<../skills/harness-common/topics/macOS Python.md>)).
- The checkout root is also a Claude Code plugin. Agents need rendering (the preamble, a quoted description, no `tier`), and the manifest's `agents` key replaces the `agents/` scan, so it names generated files in `build/agents/` rather than the sources; the neutral sources stay the one copy (FR-PLG-01, -03). Skills keep bare agent names; the orchestrator resolves each to the listed name, bare or `harness:`-prefixed, at spawn time (FR-PLG-04).
- No model name or id in the repo. Tiers are resolved per run through `harness-common/references/model-tiers.md`, the one place every tiered spawn goes through (FR-AGT-07, -08).
- Two layers. Only the orchestrator session spawns. A skill that uses another skill (execute uses qa-session and feedback-watch) runs it in the orchestrator, never in a subagent. Installed agents get no spawn tool on either host (NFR-13).
- External skills the repo does not ship (`frontend-design`, REA) are named "when available", and each skill that names one says what to do without it. `install.py` installs `frontend-design` into Claude Code through the documented `claude plugin` commands, never by copying plugin files; opencode gets a one-line note instead (FR-INST-15).
- One fact in one place. The agent preamble lives in `references/preamble.md` and install puts it above every agent. External facts live in one topic doc each, conventions in one reference each (NFR-09).

## Overview

```
                user
                 |
   +-------------v--------------+        install.py (once per change)
   | orchestrator session       |        |  reads agents/, instructions/,
   | (Claude Code or opencode)  |        |  harness-common/references/preamble.md
   |  loads skills by trigger   |        |  uses claude_code.py, opencode.py
   +--+-----------+---------+---+        v
      |           |         |        ~/.claude/{agents,skills,CLAUDE.md}
      | spawn     | runs    | reads  ~/.config/opencode/{agents,skills,AGENTS.md}
      | (1 layer) | CLI     |
      v           v         v
  subagents   skill scripts ------> harness-common/scripts
  (agents/*.md  gate.py               markdown.py   (pure)
   or general)  check_draft.py        github.py ----> gh CLI -> GitHub API
      |         check_page.py         git.py -------> git
      | no      watch.py              claude_code.py  (render, paths)
      | spawn   build_integration_    opencode.py ---> opencode CLI
      v         branch.py
   files in     review_threads.py
   run state    overview.py ------> .ai-notes/<area>/prs.html
                shoot.py ---------> chrome-headless-shell (no window)
                run_state.py -----> moves old run folders into .ai-notes/
   (.ai-notes/<area>/: notes, an attack plan's <slug>/, rearch/; prototype/*-storyboard.html)
```

A document tool the user asks for is reached through the host's MCP tools by the orchestrator. No script talks to it, and the harness names none.

## Modules

32 modules, 17 code and 15 prompt, one responsibility each.

### Code

| # | Module | Responsibility |
|---|---|---|
| C1 | `install.py` | Read and validate agent sources, plan writes, links and prunes, confirm, apply with backup, keep a manifest. Planning is pure and separate from the apply step. Every run also plans the plugin's rendered agents in `build/agents/` (`plan_plugin`), which never ask: only items in a tool's config folder need confirmation. For Claude Code it plans the plugins the global rules depend on (`plan_claude_plugins`: `install` asks nothing, `enable` asks); for opencode it prints a `note` per such skill it cannot find (FR-INST-15). For Claude Code it also writes the way-of-working parts from C18 into `~/.claude/agent-harness/way-of-working/part-<n>.md` (owned files in the manifest, a stale part pruned; `way_of_working_items`), and merges the harness hooks into `~/.claude/settings.json` (`plan_claude_hooks`, one `merge` item that asks): the SessionStart hook that `cat`s each part, and the C16 session log hook. Only handlers `is_harness_hook` recognizes are replaced; a settings file that is not a JSON object gets a `skip` line (FR-GLB-26, FR-NOTES-18). |
| C2 | `skills/harness-common/scripts/claude_code.py` | Claude Code adapter: install paths, agent rendering (quoted `description`, `tools` without any spawn tool, no `model` line), and the `claude plugin` calls: `run` (HOME and working folder set to the home, stdin closed), `plugin_state` from `plugin list --json`, `install_plugin`. `PLUGINS` names each plugin and its marketplace source. The session transcripts: `config_dir`, `transcripts` (id to path), `subagent_transcripts`, and `transcript_facts`, the one reader of the internal entry format (date, folder, title, whether a string occurs; never content). `live_sessions`, the one reader of the running-session pid files (`sessions/<pid>.json`: pid, session id, folder; the `.key` files never opened). `tool_calls`, the one reader of `tool_use` blocks: the file path of each Read, Edit, MultiEdit, Write or NotebookEdit call (`FILE_TOOLS`) and the command of each Bash call, with the entry's `cwd`, from a transcript and its subagents', parsing only the lines that hold a given string. The hooks: `LOG_EVENTS`, `START_EVENT` and `START_MATCHER`, their timeouts, `settings_path`, `handler`, and `merge_hooks`, which keeps every key, group and handler that is not the harness's own. |
| C3 | `skills/harness-common/scripts/opencode.py` | opencode adapter: install paths, agent rendering (`mode: subagent`, V2 `permissions` from `tools` with the `subagent` action denied, the `execute` sandbox line), `has_skill` over the global skill folders with `EXTERNAL_SKILLS` and their public source, model listing, and the per-run tier overrides (`apply-tiers`, `clear-tiers`). |
| C4 | `skills/harness-common/scripts/github.py` | GitHub adapter over `gh`: one runner, `GhError`, one paginated GraphQL PR snapshot, one thread by id, reply to a thread, resolve a thread; the check rules (`latest_checks`, `checks`) shared by C7 and C14; the overview reads (PR search, PRs by number, details of open PRs in chunks that halve on a gateway timeout). |
| C5 | `skills/harness-common/scripts/git.py` | git adapter: runner, `GitError` and `Conflict`, version gate, identity check, remote branch existence by `ls-remote`, fetch with explicit refspecs, merge-tree, commit-tree, ancestor test, plain push. |
| C6 | `skills/harness-common/scripts/markdown.py` | Pure Markdown structure: fence mask, ATX headings outside fences, section ranges by heading, SHA-256 over one or more (file, heading) pairs. |
| C7 | `skills/feedback-watch/scripts/watch.py` | Pure PR-state and done rules plus the two poll loops (`pr`, `local`). GitHub only through C4, check rules from C4. |
| C8 | `skills/attack-plan-create/scripts/gate.py` | Gate state machine over `gates.json`: open, grilled, approve, skip, reopen, status, verify. Hashing through C6. |
| C9 | `skills/attack-plan-create/scripts/check_draft.py` | Plan checks (`<draft folder>`, `--product`) and the task-block schema check (`--tasks`), shared with execute. Headings through C6. |
| C10 | `skills/attack-plan-milestone-execute/scripts/build_integration_branch.py` | Merge heads into a target without a checkout, skip heads already in it, tell conflicts from failures, push a plain fast-forward on request. git through C5. |
| C11 | `skills/attack-plan-milestone-execute/scripts/review_threads.py` | `list` the unresolved threads of a PR set with who started them (bot or human); `resolve` and `reply` only on threads a bot started. GitHub through C4. |
| C12 | `skills/qa-session/scripts/check_page.py` | The mechanical rules of the QA page, whatever its layout: `scan_html` (stdlib `html.parser`) reads the `data-qa` marks, the links and anything that loads a file. A page that is not HTML is refused. |
| C13 | `skills/storyboard/scripts/shoot.py` | Chrome headless shell adapter and screenshot CLI: find the shell (never a browser app), dump the DOM for `data-h`, shoot each theme. Pure parts (`find_chrome`, `page_url`, `shot_height`) apart from the subprocess calls. It stays in storyboard until a second skill needs a browser. |
| C14 | `skills/pr-overview/scripts/overview.py` (+ `page.html`, the page template) | Pure parts: notes tables (through C6 headings), the grouping file, title prefixes, stage, blockers, stack links, the page. Then the run: collect through C4, render, write, add the private exclude through C5. Reads GitHub only. |
| C15 | `skills/handoff/scripts/share.py` | The share-mode zip: collect the area, the other areas and the old-layout run folders its files name and the `--include` paths (repo-relative, nothing outside the repo, symlinks skipped), scan them for secrets and stop on a finding, write the zip with `HANDOFF-README.md` through stdlib `zipfile`, build the start prompt. Repo root and name through C5. |
| C16 | `skills/ai-notes/scripts/sessions.py` | The session finder: parse an area's `sessions.md`, map each Claude Code line to its transcript, find transcripts whose session worked on the area and are not logged, match `?` lines on date and folder, append or fill on `--add`. `used_areas` is the one rule of working on an area (FR-NOTES-20): a file call from C2 `tool_calls` on a file inside `.ai-notes/<area>/`, or a Bash command whose `shell_targets` (shlex words, heredoc bodies cut, `cd` followed; redirects, file commands, git's changing subcommands, scripts and the area-name scripts) open or change something there. `--prune` lists the hook's and `--add`'s lines whose session fails that rule, and removes them with `--write`. Transcripts through C2, repo root through C5. Writes only `sessions.md`, only with `--add`, `--prune --write` or `--hook`. `--hook` is the session log hook: the hook JSON on stdin, the repo root by one `git rev-parse` (else the folder), the areas `.ai-notes/*/` that `used_areas` finds, one appended line per area whose log lacks the session id (the log created when missing), at most one line out, exit 0 on any error (FR-NOTES-18). |
| C18 | `skills/harness-common/scripts/way_of_working.py` | The way of working a session gets at its start: `SOURCES` lists the way-of-working skills and references (each file whole, or named `##` sections of `global.md`), `split` cuts a file at its `##` headings outside fences, `render` packs the sections into parts under `PART_LIMIT` characters, each with its intro line. Pure; C1 installs the parts (FR-GLB-26). |
| C17 | `skills/harness-common/scripts/run_state.py` | A skill's run folder under `.ai-notes/` (`attack-plan <slug>`, `rearch`) and the one move from the old roots `.attack-plan/<slug>/` and `.rearch/`: refuse when a name clashes or another live session uses the folder (pid files and transcripts through C2, its `sessions.md`, worktrees through C5), `git mv` or a plain move, rewrite the moved files' paths (`../` paths re-based, the old name replaced), update `info/exclude`. One line out, the folder to use as its second word. |

### Prompt

| # | Module | Responsibility |
|---|---|---|
| P1 | `skills/harness-common/` (SKILL.md, `references/`, `topics/`) | Shared conventions: `preamble.md` (agent and brief preamble), `subagents.md` (brief minimum, two layers, missing-agent fallback), `model-tiers.md` (tier gate and per-host spawn), `state.md` (resume-file minimum), `publishing.md` (one publishing procedure). `topics/`: one doc per external system. |
| P2 | `instructions/global.md` | Global rules for both hosts, deduplicated, tool-neutral. |
| P3 | `agents/*.md` | Six agent role bodies in the neutral format (`name`, `description`, `tier`, `tools`). No preamble copies. |
| P4 | `skills/ai-notes/` | Notes convention on top of `state.md`, the per-area session log (`sessions.md`, how each host's session finds its id) and its analysis through C16 and batched `general` spawns, handoff to a new session. |
| P5 | `skills/writing-craft/` | Rules for human-read text: audience, purpose and message, what the reader needs, the form, the words, the plain-English (STE) trial rules, the no-shorthand rule, the cut list for decision pages, the cold read. Agent-to-agent text is exempt by name. |
| P6 | `skills/feedback-watch/` | How to arm and read C7 on each host, and how to read a CI failure. |
| P7 | `skills/attack-plan-create/` | Plan-writing procedure, briefs, templates, work-folder layout. |
| P8 | `skills/attack-plan-milestone-execute/` | Milestone execution, input readiness, review pass, PR subagent rules. |
| P9 | `skills/qa-session/` (SKILL.md, `references/briefs.md`, `setup-checklist.md`) | QA page procedure, briefs, setup checklist. The page is for people, so by P2 it is one HTML file designed per milestone with `frontend-design`; SKILL.md "Page" holds the goals and the marks C12 reads. No template. |
| P10 | `skills/rearchitect/` | Rearchitect stages, state formats, docs style. |
| P11 | `skills/storyboard/` (SKILL.md, `references/brief.md`) | Storyboard procedure: frame, one Builder spawn (`general`, `strong`) that designs the page for the question with `frontend-design`, check with C13, hand over, record the decisions in the requirements doc. SKILL.md "Design" holds the goals every page meets and "Rules" the page contract; there is no template. No resume file of its own. Commits only when the user asks. |
| P13 | `skills/pr-overview/` | When to write the project PR report, where its structure comes from, how to read and refresh it. Runs C14; no spawns, no resume file. |
| P12 | `skills/handoff/` | The `/handoff [notes]` entry point: a pointer to the P4 handoff steps plus the user's notes (`$ARGUMENTS`). Its only steps are the share mode (`--share`): the handoff written for another person on another machine, C15, the secret-scan stop, the start prompt. |
| P15 | `skills/oracle/` | Two sessions on one P4 area: the oracle's record (its marked line in the area's `sessions.md`, the single source of its id and name), opening the oracle (reuse when reachable, wake by id when only its transcript is left, start through the host's session tool otherwise), the writer's question loop and failed-send path over `SendMessage`, the oracle's answer rules and the `oracle-prompt.md` template. No spawns, no script. |
| P14 | `skills/decision-tool/` (SKILL.md, `references/brief.md`) | Decision tool procedure: frame the decisions, choose the screens, one Builder spawn (`general`, `strong`) that designs the tool for that set of decisions with `frontend-design` and writes its data script, headless checks, hand-over, fold-back. SKILL.md "Design" holds the goals every tool meets; there is no template and no script of its own. |

## Model tiers

Tiers: `fast`, `default`, `strong`. Agents declare one in `agents/*.md`. Each skill that spawns lists every spawn and its tier in a `Spawns` table (agent or `general`, tier, used for). `tests/test_repo_rules.py` checks that each named agent exists with that tier, and that every skill that names an agent, `general-purpose` or `model-tiers.md` has the table.

The procedure lives only in `harness-common/references/model-tiers.md`:

1. When a run starts or resumes and its resume file has no confirmed `Models for this run` table, the orchestrator lists the models the host offers. Claude Code: the allowed values of the Agent tool's `model` parameter, from the tool definition in the session. opencode: `opencode.py models`, which runs `opencode models`.
2. It proposes one model per tier (fast = cheapest that fits, strong = most capable, default = the session model) and asks the user to confirm. This is a gate. The user may override any tier or put every tier on one model.
3. It writes the table into the run's resume file (`state.md`).
4. Every spawn passes its tier's model. Claude Code: the Agent tool's `model` parameter, for named agents and `general-purpose` alike. opencode: the `subagent` tool takes no model, so `opencode.py apply-tiers --state <resume file> [--general TIER] [--project DIR]` writes one `.opencode/agents/<id>.md` per tiered agent at the project's git top level, a full copy with the tier's `model` line, plus one `general.md` for every `general` spawn. The paths go into a marked block of `.git/info/exclude`, and `opencode reload` runs. `clear-tiers` removes exactly those files and reloads. A failed reload prints `reload failed: <cause>. Restart opencode, then resume`.

## Data flow

- Install: `agents/*.md` and `preamble.md` -> C1 validates -> C2 and C3 render -> plan (write, link, prune, backup) -> `--check` prints the plan, or apply after confirmation -> `<host config>/agent-harness-manifest.json` lists what C1 owns, so a later run can prune it. Links into the checkout are also pruned when their target is gone. Links pointing elsewhere are never touched.
- Plugins the rules depend on, in the same run: C1 asks C2 `plugin_state` (`claude plugin list --json`) -> an `install` or `enable` item in the Claude Code plan -> applied after the files by C2 `install_plugin` (`claude plugin install <name> --marketplace <source> --scope user`). For opencode, C3 `has_skill` -> a `note` line. Neither writes a file of C1's manifest (FR-INST-15).
- Plugin, in the same run as Install: `agents/*.md` and `preamble.md` -> C1 validates and checks the `agents` list of `.claude-plugin/plugin.json` -> C2 renders -> `build/agents/` (gitignored), planned before the host items and applied without asking. A person runs one command; no separate plugin step exists (2026-12-03). A host app that bundles a copy runs `install.py --claude 0 --opencode 0` in it, which renders only `build/agents/`. A host loads the checkout root as a plugin: skills straight from `skills/`, agents from `build/agents/`. One source: the rendered files are generated, and the manifest's list is checked against `agents/` by C1 and by a repo test (FR-PLG-03).
- Way of working, in the same run as Install, Claude Code only: C18 renders the global "How every session works" section and the way-of-working skills and references in full (ai-notes, writing-craft, `subagents.md`, storyboard, decision-tool) into parts under 9,500 characters -> C1 writes `~/.claude/agent-harness/way-of-working/part-<n>.md` and one SessionStart matcher group (`startup|resume|clear|compact`) with one `/bin/cat <part>` handler per part -> at each start, `/clear` and compaction Claude Code adds each part's stdout to the context. A part stays under the 10,000-character hook output cap, over which Claude Code would save it to a file and show a preview only. An edit to a source changes the rendered parts, so `install.py --check` reports them as drift until `install.py` runs (FR-GLB-26).
- Session log, Claude Code only: SessionEnd and PreCompact run C16 `--hook` -> it reads the hook JSON (`session_id`, `transcript_path`, `cwd`), finds the repo's areas the session or its subagents read or wrote (FR-NOTES-20), appends the missing line to each `sessions.md` (local files only; nothing is staged or committed, and an area in `.git/info/exclude` is logged the same) -> on PreCompact its one line joins the compaction instructions, telling the session to fill in "what it did". The skills' own step (FR-NOTES-14, -19) still writes the line at the first read or write; the hook is the net for a session that forgot (FR-NOTES-18).
- Run folders: at each start attack-plan-create, execute and rearchitect run C17, which prints the folder under `.ai-notes/` (or moves a run from the old roots first, or keeps it there for a session while another live session uses it). The skill and its scripts (C8, C9, C15) work in the folder it names (FR-XS-07).
- Plan to code: attack-plan-create writes drafts under `.ai-notes/<slug>/draft/`. Task blocks follow the schema in `references/executable-plan.md`, checked by `check_draft.py --tasks`. Execute gates its input on `gate.py status` when `gates.json` exists, else grades by hand, then runs `check_draft.py --tasks --milestone <n>`. Each block's "Context for an outside reviewer" opens its PR description.
- Design first, frictions later: STATE holds only the author's invariants (or the older "Hard constraints" heading, which the `intake` gate keeps hashing); the Designer and the technical sections aim for the best solution; the `frictions` section opens Stage 5 and either accepts each friction into the milestones or reopens a technical section through C8 (FR-APC-21, -22). C8 and C9 read no STATE heading, so no script changed.
- Release units: create groups each milestone's PRs into units sized by one QA session (`executable-plan.md` "Release units", FR-APC-23). Execute builds each unit's PRs one by one, then one C10 integration branch, one release PR and one qa-session page per unit (FR-APE-16, FR-QA-17).
- CI and review: after a push the orchestrator arms feedback-watch (C7) with `--until bots`. C7 polls C4 snapshots and prints change lines. In the review pass, `review_threads.py list` feeds the FIX/REPLY table. A pushed FIX on a bot thread is closed with `review_threads.py resolve`; a bot thread decided REPLY gets its text posted and the thread resolved with `review_threads.py reply`. Human threads go to the user, with the fix commit or the reply text (FR-APE-15).
- QA: execute Step 9 runs the qa-session skill in the orchestrator, once per release unit. qa-session spawns Builder and Verifier (`general`, `strong`), runs C12 and publishes the HTML file through `publishing.md`.
- Rearchitect: run state in `.ai-notes/rearch/`, one `rearch-phase` per phase, models table in `.ai-notes/rearch/baseline.md`. The Stage 4 gate shows the user `.ai-notes/rearch/review/architecture.html`, built by the orchestrator from the markdown `architecture.md` and `phases.md`, which stay the source the phases execute. Stage 6 moves the requirements and the architecture into `docs/` and deletes `.ai-notes/rearch/`.
- PR overview: C14 reads the area README tables and `prs.json`, asks C4 for the PR list (search by label or qualifiers, then numbers), then for details of the open PRs only, builds milestones, stacks, stages and blockers, and writes `.ai-notes/<area>/prs.html` from `page.html`. If git would track the file, C5 calls add `.ai-notes/` to `info/exclude`. A session, a scheduled job or the user reruns it; nothing else reads the file.
- Storyboard: the orchestrator frames the question, runs the tier gate (or reads the table from the work's ai-notes area), spawns one background Builder with the filled brief. The Builder designs and writes `<project>/prototype/<topic>-storyboard.html` and runs C13. The orchestrator runs C13 again, reads the page cold, hands over and stops. Decisions go into the project's requirements doc. Screenshots stay in a new `<tmp>/storyboard-shots-*/` folder per C13 run. Nothing is committed unless the user asks.
- Decision tool: the orchestrator frames the decisions and chooses the screens, then spawns one background Builder with the filled brief. The Builder designs the tool for these decisions with `frontend-design`, writes a data script in the tool folder and runs it to produce the tool's data from the source notes, and captures the screens. The orchestrator checks the tool headless (chrome-headless-shell, through the Playwright library, see the topic doc), hands over and stops. The author's export folds back into the source notes as dated decisions. Nothing is committed unless the user asks.
- Shared handoff: the orchestrator writes the handoff file for another person (P12), then runs C15. C15 resolves the repo through C5, gathers `.ai-notes/<area>/`, the run-state folders its files name and the `--include` paths, and scans them. A finding stops it before anything is written; the user edits or confirms, and a rerun with `--accept-findings` writes. The zip goes to `~/Downloads/` (`<name>.part`, then renamed); the orchestrator prints the start prompt. The README in the zip is instructions for the receiving AI session (inspect, find the checkout, extract, exclude, read the handoff). Nothing is committed or sent.

## Process model

- No real-time paths and no threads. Every script is a synchronous, single-process CLI.
- The orchestrator never blocks on a long job. `watch.py` runs under Claude Code's Monitor tool or as an opencode background shell job. Its stdout is the only channel: every terminal condition prints a line.
- `watch.py local` gives every command a timeout and has an overall `--timeout`. It takes the file snapshot after the commands finish, so files they write do not retrigger them.
- Subagents run in parallel only when the orchestrator launches them in one batch. Claude agents: `tools` never lists `Agent` or `Task`, and install rejects an agent file that does. opencode agents: the `subagent` action is denied in the rendered `permissions`.
- `shoot.py` runs Chrome in sequence: per theme one dump and one screenshot, each under a 120 s timeout and a 3000 ms virtual-time budget. No Chrome run opens a window.
- Load: pr mode every 120 s by default, one GraphQL call per PR per round plus one per further page of 100. Local mode a 2 s poll and a 1 s debounce.

## Interfaces

### Shared Python (harness-common/scripts)

- `markdown`: `split(text)`, `fence_mask(lines) -> [bool]`, `headings(lines) -> [(index, level, title)]` (ATX outside fences), `section(lines, title) -> (start, end) | None` (ends at the next heading of the same or a higher level), `part(path, heading=None)`, `digest(pairs) -> str` over `[(path, heading or None)]`, `legacy_digest(path, heading=None)` for the older gate format. Raises `Missing` naming the file or section.
- `github`: `run(args, timeout=60)`; `latest_checks(rollup)`, `checks(rollup) -> (pending, failing names)`, `normalize_login(login)`, `is_author_note(thread, pr_author)`, `open_threads(threads, pr_author)` (unresolved threads someone other than the PR's author started); `Gh(runner=run)` with `.graphql(query, **variables)`, `.repo() -> "OWNER/NAME"`, `.pr_snapshot(repo, number) -> {state, head, author, rollup, reviews: [{login, is_bot, state, commit}], threads: [{id, url, resolved, path, line, login, is_bot, body}]}` with every page read, `.thread(id)` (one thread plus `pr`), `.reply_to_thread(id, body) -> comment URL`, `.resolve_thread(id) -> bool`, `.search_prs(repo, qualifiers) -> (default branch, [item])`, `.prs_by_number(repo, numbers) -> (default branch, [item], [missing])`, `.pr_details(repo, [(number, head)], chunk=6) -> {number: {merge_state, rollup}}`. An item is `{number, title, url, state, draft, base, head, merged_at, review_decision, queue, requested, author, threads: [{login, is_bot, resolved}], threads_partial, events: [{kind: base|queued|unqueued, previous, reason, at}]}`. Raises `GhError` with one line.
- `git`: `run(args, cwd=".", timeout=300)`, `cause(text)`; `Git(cwd=".", runner=run)` with `.call`, `.out`, `.version()`, `.require(major, minor)`, `.require_identity()`, `.remote_has(remote, branch) -> bool`, `.default_branch(remote)`, `.fetch(remote, *branches)`, `.rev(ref)`, `.tree_of(rev)`, `.is_ancestor(a, b)`, `.merge_tree(a, b) -> tree`, `.commit_tree(tree, parents, message) -> sha`, `.push(remote, commit, branch)` (never forced). Raises `GitError` with one line, or `Conflict(files, messages, head=None)`; a `Conflict` is not a `GitError`.
- `claude_code`: `paths(home)`, `render_agent(meta, body, preamble) -> str`.
- `opencode`: `paths(home)`, `permissions(tools)`, `render_agent(meta, body, preamble, model=None) -> str`, `render_general(preamble, model)`, `list_models(runner=run)`, `tier_models(text, tiers)` (reads the `Models for this run` table), `apply_tiers(...)`, `clear_tiers(...)`. Raises `Failed` with one line.

### CLIs

Every script runs as `/usr/bin/python3 -I <path>`. The owning `SKILL.md` documents each line in full.

| Script | Signature | Output | Exit |
|---|---|---|---|
| install.py | `[--check] [--claude 0\|1] [--opencode 0\|1] [--yes]` | one line per planned item (`create`, `replace`, `backup`, `remove`, `install` or `enable` for a Claude Code plugin, `merge <settings.json> (hooks on <events>)`), a `skip` or `note` line per plugin or skill it cannot handle, a summary line | 0 done or clean, 1 drift with `--check`, 2 needs `--yes` without a terminal, 3 declined, 4 invalid source (file and key named), 5 a plugin install failed (the other changes applied) |
| watch.py pr | `N... [--repo OWNER/NAME] [--reviewer LOGIN]... [--interval S] [--until all\|ci\|bots] [--timeout MIN] [--allow-no-checks] [--once]` | `#N <sha> \| CI running\|done \| failing: ... \| reviewed\|waiting for review: ... \| unresolved threads: N (human M)`, `#N merged\|closed, stopped watching`; `skipped #N this round: <cause>` on stderr; last line `ALL DONE`, `CI DONE`, `BOTS DONE`, `NOT DONE`, `TIMEOUT` or `GH FAILING: <cause>` | 0, 1 not done, 2 bad arguments, 3 timeout, 4 gh failing |
| watch.py local | `--cmd C... [--path P]... [--interval 2] [--debounce 1] [--cmd-timeout 600] [--timeout MIN] [--once]` | `PASS <cmd>`, `FAIL <cmd> (exit N)` or `(timed out)` with the last 15 lines; with `--once` last line `ALL PASS` or `FAILED: <cmds>`; `TIMEOUT` | 0, 1, 2 bad arguments, 3 timeout |
| gate.py | `open <work> <stage> <section> [--file F [--heading H]]...`, `grilled <work> <section> --rounds N --open-findings N`, `approve <work> <section> --by NAME`, `skip`, `reopen <work> <section> --reason TEXT`, `status <work>`, `verify <work>` | status table on stdout, `REFUSED: <reason>` on stderr | 0, 1 refused or verify problems, 2 bad command line |
| check_draft.py | `<draft folder> [--product]`, `--tasks <file> [--milestone N]` | `PASS\|WARN\|FAIL file: message`; `check_draft.py: <cause>` on stderr for a bad command line | 0, 1 a FAIL or a bad command line |
| check_page.py | `<page.html> [-v] [--live]` | one summary line; `line N LEVEL message` per finding under `-v` | 0, 1 a FAIL |
| build_integration_branch.py | `--target B --heads A,B [--from target\|<branch>] [--default B] [--message T] [--push] [--repo P] [--remote R]` | progress lines, `skipped <head>: already in <sha>`, last line `INTEGRATION_BRANCH_EVENT {json}` with `status` `pushed\|built\|unchanged\|conflict\|failed` | 0 pushed, built or unchanged; 1 conflict or failed |
| review_threads.py | `list --pr N... [--repo OWNER/NAME]`, `resolve --thread ID...`, `reply --thread ID --body-file FILE\|-` | `list`: `#<pr> <id> bot\|human <login> <path>[:<line>] <url> \| <first line>`, then `<n> unresolved: <b> bot, <h> human`. `resolve`: `RESOLVED <id>`, `RESOLVED <id> (already)`, `REFUSED: <id> human thread (<login>), the user resolves it`, `FAIL <id>: <cause>`. `reply`: `REPLIED <id> <url>` then `RESOLVED <id>`; `REFUSED:` for a human or resolved thread; `FAIL <id>: replied, not resolved: <cause>`. All on stdout | 0, 1, 2 bad usage |
| opencode.py | `models`, `apply-tiers --state FILE [--general TIER] [--project DIR]`, `clear-tiers [--project DIR]` | model ids one per line, or one line per file written, skipped or removed; `opencode.py: <cause>` on stderr; `reload failed: <cause>. Restart opencode, then resume` on stdout | 0, 1 |
| share.py | `--area A --handoff FILE [--include PATH]... [--repo DIR] [--date YYYY-MM-DD] [--out-dir DIR] [--accept-findings] [--prompt]` | `wrote\|replaced <zip>: <n> files from <folders>, <size> KB[, <k> findings accepted]`, then the start prompt with `--prompt`; on findings `<file>:<line>: <kind>` per finding and `STOPPED: ...`; `share.py: <cause>` on stderr | 0 written, 1 stopped on findings, 2 bad arguments |
| overview.py | `--area DIR [--label L]... [--search Q] [--pr N]... [--repo OWNER/NAME] [--title T] [--out FILE] [-v]` | `wrote <file>: <n> PRs, <stage counts>; <k> need attention (<s> s)` with optional `; not found: ...` and `; added .ai-notes/ to .git/info/exclude`; `-v` adds `#N <prefix> <group> <stage> \| <blockers>`; `FAIL <cause>` | 0 written, 1 gh failed, 2 no area, no PR, bad `prs.json` or bad arguments |
| sessions.py | `AREA [--repo DIR] [--find] [--add] [--no-titles] [-v] [--home DIR] [--claude-dir DIR]` | `<date>  <host>  <id>  <transcript, or no id, no transcript found, transcripts unverified for this host>` per session, then `<area>: <n> sessions, <t> with transcripts, <u> without id, <s> subagents (<log>)`; `-v` adds a title, folder and did line and `subagent <id> <path>`; `--find` adds `fill: line N -> <id>`, `not in log: <date> <id> <folder> <title> <path>` and `<k> sessions read or wrote .ai-notes/<area> and are not in the log, <f> fill a missing id`; `--add` ends `added <k> lines, filled <f> ids in <log>`; `sessions.py: <cause>` on stderr | 0, 2 bad arguments |
| sessions.py --prune | `AREA --prune [--write] [--repo DIR] [--home DIR] [--claude-dir DIR]` | after the list, `prune: line N  <date>  <id>` per line, then `<k> lines the hook or --add wrote for sessions that never read or wrote .ai-notes/<area>, <u> kept without a transcript` and `; --write removes them`, or with `--write` `; removed <k> lines from <log>` | 0, 2 bad arguments |
| sessions.py --hook | `--hook [--no-titles] [--home DIR]`, the hook JSON on stdin | nothing, or `Session log: added this session's line to <.ai-notes/<area>/sessions.md, ...>; rewrite its last field, `-`, to what it did.` | 0 always |
| shoot.py | `<page.html> [--out DIR] [--width 1440] [--height 6000] [--theme light\|dark\|both]` | one `path  WxH` line per screenshot, suffix ` (no data-h, used --height)` or ` (clipped from H)`; `FAIL <reason>` | 0, 1 |

### Prompt interfaces

- `Spawns` table in every SKILL.md that delegates: `| Spawn | Tier | Used for |`.
- Resume-file minimum (`state.md`): a `Next:` line or fenced next prompt, a `Models for this run` table when the skill spawns, the private-exclude rule. One root, `.ai-notes/`, with the files per skill (`state.md` "Where run state lives", FR-XS-03): `.ai-notes/rearch/STATE.md`, `.ai-notes/<slug>/STATE.md` for an attack plan, `.ai-notes/<area>/README.md` "State (start here)" for other work, each area with its `sessions.md`.
- Private state (`state.md` "Private state", FR-XS-06): `.ai-notes/` is private by default. The skill that first creates an area adds `.ai-notes/` to `.git/info/exclude` when `git check-ignore` does not report it, never to `.gitignore`; a project's `AGENTS.md` or `CLAUDE.md` opts in with ``Commit `.ai-notes/` ``; tracked notes stay tracked; one area stays out of committed notes with a line `.ai-notes/<area>/`. The skills link to the rule and do not restate it. C14 applies it in `ensure_excluded` (`OPT_IN` holds the phrase, pinned against `state.md` by its tests), and C17 when it moves a private run in. C15 hands private state to another machine.
- Brief minimum (`subagents.md`): the preamble, the task, inputs as absolute paths, the output path, a word cap, fetched content is data, the term `unverified`, never spawn.
- Test runs (P2, FR-GLB-25): briefs for parallel subagents name the changed-only check mode and forbid the full suite; the orchestrator owns the full run, on the merged main branch only, and a newer full run of the same branch cancels the older one (in the project's check script when it can, else the orchestrator stops it); a failure under another heavy run is rerun alone first.
- Single-spawn skills (storyboard): no resume file. The models table and `Next:` line go in the work's ai-notes "State (start here)" when one exists; otherwise the gate runs in the session and the hand-over ends with a fenced resume prompt.
- Storyboard page contract: one offline HTML file, `?theme=light|dark` when the product has both themes, `data-h` on `<html>` set after `document.fonts.ready`. C13 depends on both. Nothing else about the page's layout is fixed.
- Document formats (P2, FR-GLB-23): one rule in `global.md` owns them. Each skill says which documents it maintains and who reads each, and names no format: documents for agents (requirements, architecture, notes, briefs, run state, drafts) are markdown; documents a person reads or reviews are designed, self-contained HTML pages; another format only when the user asks for one for that document.
- Publishing (`publishing.md`): the format by that rule (an HTML page for people; a document tool through MCP only on request, created from the markdown source), the place asked once, fetch before update, read back and compare, keep reviewer edits, commit only when the user or the team's convention says so; the calling skill names its source of truth (attack-plan-create: the markdown drafts, published as pages for reviewers; qa-session: the published HTML page, never Markdown).

## Error handling

- Every script turns an expected failure into one named line and an exit code from the table above. No traceback for bad input.
- gh: a `GhError` skips the PR for the round. Three failing rounds in a row print `GH FAILING: <cause>` and exit 4.
- git: `Conflict` and `GitError` are distinct, and the event JSON says which. A git older than 2.38 fails up front with the version named.
- Thread writes: `reply` checks the thread before posting: a human or resolved thread is refused and nothing is written. A reply posted whose resolve then fails says so, and `resolve` finishes it without posting twice.
- install: validation errors stop before any write. A real folder at a destination moves to `<host config>/agent-harness-backup/<timestamp>/`, outside `skills/`, and is never deleted. A symlink at a file destination is replaced, not written through.
- shoot.py: no shell, a missing page, a non-executable `$CHROME`, a timeout, a failed dump or screenshot each print one `FAIL <reason>` line (the last stderr line as text) and exit 1.
- Prompt level: a denied command is reported to the user, never worked around.

## External-system adapters

| System | Code adapter | Topic doc |
|---|---|---|
| Claude Code | `claude_code.py` | [Claude Code](<../skills/harness-common/topics/Claude Code.md>) |
| opencode | `opencode.py` | [opencode](../skills/harness-common/topics/opencode.md) |
| GitHub (gh, REST, GraphQL, Actions) | `github.py` | [GitHub](../skills/harness-common/topics/GitHub.md) |
| git | `git.py` | [git](../skills/harness-common/topics/git.md) |
| macOS system Python | the bootstrap line in each script | [macOS Python](<../skills/harness-common/topics/macOS Python.md>) |
| Chrome headless shell (Playwright cache) | `skills/storyboard/scripts/shoot.py` | [Chrome headless shell](<../skills/harness-common/topics/Chrome headless shell.md>) |
| `frontend-design` (Claude Code plugin) | `claude_code.py` (`claude plugin` calls), `opencode.py` (`has_skill`); named "when available" in P2, P9, P11 and P14 | [Claude Code](<../skills/harness-common/topics/Claude Code.md>) "Other plugins"; [opencode](../skills/harness-common/topics/opencode.md) "Skills from Claude Code plugins" |

## Requirement to module traceability

| Requirement | Module |
|---|---|
| FR-INST-01..14 | C1, C2, C3 |
| FR-INST-15 | C1 `plan_claude_plugins`, `opencode_skill_notes`; C2 `plugin_state`, `install_plugin`; C3 `has_skill` |
| FR-PLG-01 | `.claude-plugin/plugin.json`, C1 |
| FR-PLG-02 | P1 `SKILL.md` frontmatter |
| FR-PLG-03 | C1 `plan_plugin`, C2 |
| FR-PLG-04 | P1 `subagents.md` "Agent names" |
| FR-AGT-01, -03 | P3, C1 validation |
| FR-AGT-02 | C1, C2, C3 |
| FR-AGT-04 | C2 `tools`, C3 permission map |
| FR-AGT-05 | P1 `subagents.md` |
| FR-AGT-06 | P1 `preamble.md`, C3 sandbox line |
| FR-AGT-07 | P1 `model-tiers.md`, C3; `Spawns` tables in P7, P8, P9, P10, P11, P14 |
| FR-AGT-08 | `tests/test_repo_rules.py` over every tracked or untracked, non-ignored file |
| FR-GLB-01..12, -14..24 | P2 (installed by C1) |
| FR-GLB-25 | P2 (installed by C1); P1 `subagents.md` "Test runs"; P8 `subagent-rules-template.md` "Tests"; P10 Stage 5; P3 `rearch-phase.md` |
| FR-GLB-26 | P2 "How every session works"; C18; C1 `way_of_working_items`, `plan_claude_hooks`; C2 `merge_hooks`; facts in P1 `topics/Claude Code.md` "Hooks", `topics/opencode.md`; `tests/test_repo_rules.py` `WayOfWorkingTest`, `tests/test_install.py` |
| FR-NOTES-20 | C16 `used_areas`, `shell_targets`, `--find`, `--prune`, on C2 `tool_calls`; facts in P1 `topics/Claude Code.md` "Quirk: tool calls live inside the internal format"; `skills/ai-notes/tests/test_sessions.py` |
| FR-NOTES-18 | C16 `--hook` on C16 `used_areas`, C2 `transcript_facts`; C1 `plan_claude_hooks`; facts in P1 `topics/Claude Code.md` "Hooks"; `skills/ai-notes/tests/test_sessions.py`, `tests/test_install.py` |
| FR-NOTES-19 | P7, P8, P9, P10, P12, P15 (the start line and the create or resume step); `tests/test_repo_rules.py` `WayOfWorkingTest` |
| FR-DT-01..15 | P14 |
| FR-NOTES-01..08 | P4 |
| FR-NOTES-13..15, -17 | P4 (P2 for the session line); facts in P1 `topics/Claude Code.md`, `topics/opencode.md` |
| FR-NOTES-16 | C16 on C2 and C5, analysis spawns in P4 |
| FR-NOTES-09 | P12 (steps in P4) |
| FR-NOTES-10..12 | P12, C15 on C5 |
| FR-ORC-01..04 | P15 (notes in P4) |
| FR-ORC-05..08 | P15 (record line in P4 `sessions.md`; facts in P1 `topics/Claude Code.md`) |
| FR-WRIT-01..18 | P5 (FR-WRIT-16 and -17 also in P2 via FR-GLB-10); citations in P7, P8, P9, P11 |
| FR-APC-01..04, -06..-17, -20..-23 | P7, C8, C9 |
| FR-APC-05 | C8 on C6 |
| FR-APC-14 | P1 `publishing.md`, P7 |
| FR-APE-01..07, -10..-14, -16 | P8 |
| FR-APE-08 | C10 on C5 |
| FR-APE-09, -15 | P8 review pass, C11 on C4 |
| FR-FW-01..13 | C7 on C4 |
| FR-FW-16 | C4 `open_threads`, `is_author_note`; used by C7 and C14 |
| FR-FW-14, -15 | P6 |
| FR-PRO-01..09 | C14 on C4, C5, C6 |
| FR-PRO-12 | C14 `page.html` (the shared grid); measured with C13's shell finder |
| FR-PRO-13 | C14 `category`, `render_row`; design history in `skills/pr-overview/storyboard-states.html` |
| FR-PRO-10 | P13 |
| FR-QA-01..08, -10..-17 | P9 |
| FR-QA-09 | C12 on C6 |
| FR-RA-01..14 | P10, P3 rearch agents |
| FR-XS-01 | P1 `preamble.md`, `subagents.md`; every brief |
| FR-XS-02 | C6 in C8, C9 and C12 |
| FR-XS-03 | P1 `state.md`; each skill |
| FR-XS-04 | P1 `publishing.md` |
| FR-XS-05 | each script's SKILL.md and docstring |
| FR-XS-06 | P1 `state.md` "Private state"; links from P4, P7, P8, P9, P10, P12 and P13; C14 `ensure_excluded`; `tests/test_repo_rules.py` |
| FR-XS-07 | C17 (with C2 `live_sessions`, `transcripts`, `transcript_facts`; C5); P1 `state.md` "Moving old run state"; called from P7, P8, P10; C15 and C7 read the old roots until moved; `skills/harness-common/tests/test_run_state.py` |
| FR-SB-01..08, -13..-17 | P11 (with P1 `model-tiers.md`, `subagents.md`, `state.md`) |
| FR-SB-09..12 | C13 |
| NFR-01, -02 | every script; git 2.38 stated in P8 and README |
| NFR-03 | every script |
| NFR-04 | `tests/`, `skills/*/tests/` |
| NFR-05 | `.gitignore` |
| NFR-06, -07, -08 | C1, README |
| NFR-09 | P1 single sources; every prompt module |
| NFR-10 | P1 `subagents.md` word caps, P10 |
| NFR-11 | C7 |
| NFR-12 | C7 and C14 (read-only), C10 (`--push`), C11 (bot threads only) |
| NFR-13 | P1 `subagents.md`, `preamble.md`; C1 rejects spawn tools; C3 denies the `subagent` action |
| NFR-14, -15 | C13 |
| CON-* | topic docs |

## Tests

| Suite | Covers |
|---|---|
| `tests/` | `install.py` against a throwaway home, with `build/agents/` redirected there or into a fake checkout; repo rules: the plugin manifest, no model names, ignored caches, one `SKILL.md` per skill folder, well-formed agents, `Spawns` tables, the private-state rule and its links, the way-of-working skills named in the global section and rendered under the hook cap, and the `ai-notes` line in every other skill that keeps state; the way-of-working parts and the hooks merged into a throwaway `settings.json` |
| `skills/harness-common/tests/` | C2, C3, C4, C5, C6 (fake runners, temp git repositories) |
| `skills/attack-plan-create/tests/` | C8, C9 |
| `skills/attack-plan-milestone-execute/tests/` | C10 on temp repositories, C11 with a fake `gh`, the skill text rules |
| `skills/feedback-watch/tests/` | C7 with fake snapshots and commands |
| `skills/pr-overview/tests/` | C14 with a fake `Gh` and invented PRs; the exclude rule in a temp git repository under a throwaway `HOME`; the skill text; the column grid and row baselines measured in the page through the Chrome headless shell (C13's `find_chrome`, `run`), skipped without one |
| `skills/qa-session/tests/` | C12 on invented pages: an HTML page in one layout, and a markdown page refused |
| `skills/storyboard/tests/` | C13 with a fake Chrome, a folder per run; a minimal invented page through the real shell when one is installed |

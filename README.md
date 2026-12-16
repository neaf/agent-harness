# agent-harness

One source for the skills, subagents and global instructions used by Claude Code and opencode.

| Path | Role |
|---|---|
| `skills/` | `SKILL.md` folders, symlinked into both tools |
| `agents/` | Neutral subagent files (format below), rendered for each tool |
| `instructions/global.md` | Copied to `~/.claude/CLAUDE.md` and `~/.config/opencode/AGENTS.md` |
| `install.py` | Writes the global config of each tool found. `--check` lists drift and exits 1 |
| `.claude-plugin/plugin.json` | Makes the checkout one Claude Code plugin, `harness`, for apps that load it (last section) |

| Skill | What it does |
|---|---|
| [ai-notes](skills/ai-notes/SKILL.md) | Keeps markdown notes per area in `.ai-notes/` when work spans more than one session, subagent or PR, private by default (listed in `.git/info/exclude`; a project commits them with a line ``Commit `.ai-notes/` `` in its `AGENTS.md` or `CLAUDE.md`). Every skill keeps its run state here too: an attack plan is the area `.ai-notes/<slug>/`, a rearchitecture `.ai-notes/rearch/`, and a run from the older `.attack-plan/` or `.rearch/` folders moves in at the skill's next start unless another live session uses it. Each area README has a "State (start here)" section, so one orchestrator session can hand work to fresh subagents and later sessions, and a handoff file starts a new session on request. Each area's `sessions.md` logs every AI session that worked on it, and `scripts/sessions.py <area> [--find]` lists their transcripts (and the ones the log misses), so you can later ask for an analysis of all sessions on a topic. In Claude Code a hook logs a session that forgot to, when it ends or compacts. Tests: `PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -I -m unittest discover -s skills/ai-notes/tests`. |
| [handoff](skills/handoff/SKILL.md) | `/handoff [notes]`: hands the work off to a new session through the ai-notes handoff steps, with your notes copied word for word into the handoff file. `/handoff --share [notes]` hands it to a colleague on another machine: a handoff written for them, the notes and run state zipped into `~/Downloads` after a secret scan, and the prompt that starts from the zip. Tests: `PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -I -m unittest discover -s skills/handoff/tests`. |
| [oracle](skills/oracle/SKILL.md) | "Open oracle": starts a side session from `.ai-notes/<area>/oracle-prompt.md` (template in the skill) that reads the whole area and answers short tagged questions (`code`, `assumption`, `unknown`), logging them in the area. The current session stays a clean writer that asks by cross-session message and leaves placeholders until the replies arrive. The oracle records its session id and name in the area's `sessions.md`, so later sessions and restarts reuse or wake the same oracle instead of opening another. |
| [rearchitect](skills/rearchitect/SKILL.md) | Refactors a working but patched-together project in committed phases. Parallel audits, consolidated requirements, a new architecture, then one fresh subagent per phase. At the start you confirm a model per tier and the number of manual checks (default zero: phases verify automatically and report what they could not check). Every gate offers recommended defaults. |
| [attack-plan-create](skills/attack-plan-create/SKILL.md) | Writes an attack plan (tech exploration) one section at a time: product solution first, then the best technical solution, then a frictions pass (reviews, release, shared code, other teams' work) that accepts each friction or changes the design, then milestones grouped into release units of one QA session each, and tasks an agent can turn into pull requests. Fresh subagents attack each section, the author answers one question at a time and reviews each section. Tests: `PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -I -m unittest discover -s skills/attack-plan-create/tests`. |
| [attack-plan-milestone-execute](skills/attack-plan-milestone-execute/SKILL.md) | Builds one milestone of an attack plan as stacked draft PRs, one fresh subagent per PR: checks the input, audits the tickets against the code, follows CI and reviews until green, keeps the stacks in sync, then ships each release unit as one integration branch after one QA session. Fixes or replies to the review threads a bot started and resolves them; threads a person started are never replied to or resolved, they stay for the user. `build_integration_branch.py` needs git 2.38 or later. Tests: `PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -I -m unittest discover -s skills/attack-plan-milestone-execute/tests`. |
| [feedback-watch](skills/feedback-watch/SKILL.md) | Watches a session's work in the background: CI, review and unresolved threads on GitHub pull requests (stops on merge or close; `--until bots` leaves human threads to the user), or local checks rerun on file changes with a timeout per command, one line per real change. Reads GitHub through `harness-common/scripts/github.py`. Tests: `PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -I -m unittest discover -s skills/feedback-watch/tests`. |
| [pr-overview](skills/pr-overview/SKILL.md) | Writes one HTML report of a project's pull requests to `.ai-notes/<area>/prs.html`: milestones, stacks and PRs in merge order, each PR's stage and what blocks it (failing checks by name, open threads, pending reviewers, out of the merge queue, a conflict with its base). Structure from the notes PR table, the title prefixes and the base branches; live data from a few batched `gh` calls, no model. A session, a scheduled job or the user reruns it. Tests: `PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -I -m unittest discover -s skills/pr-overview/tests`. |
| [writing-craft](skills/writing-craft/SKILL.md) | Craft rules for text a human reads and acts on: the form that mirrors the reader's task, the exact word, plain-English (STE) sentences on trial, layout, and revision from the reader's failure point. Agent-to-agent text (briefs, audit reports, run state) is exempt. |
| [qa-session](skills/qa-session/SKILL.md) | Builds, reworks and checks the script for a live QA session on a test environment, as one self-contained HTML page designed for the milestone with `frontend-design`; never markdown. It holds the setup for the lead developer, the scenarios with all the context the driver needs and an expected result for each step that shows one, and an empty place for findings. `check_page.py` checks those parts whatever the layout, plus links, placeholders and that the page loads nothing. Fresh subagents re-derive it from the sources, a verifier checks every expected result, and a session's ticks and findings survive a rework. Tests: `PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -I -m unittest discover -s skills/qa-session/tests`. |
| [storyboard](skills/storyboard/SKILL.md) | Defines a user experience before it is built: one self-contained HTML page per experience question. There is no template: each page is designed for its question with `frontend-design`, and shows the scenarios as states, options side by side where the choice is real, one recommended, the requirement changes and the open questions, with the product drawn in its own look. The author decides, the requirements doc records why each option lost. `shoot.py` checks the page in each theme through the Chrome headless shell, without a window; the page is committed only when the user asks. Tests: `PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -I -m unittest discover -s skills/storyboard/tests`. |
| [decision-tool](skills/decision-tool/SKILL.md) | Turns the product or behaviour decisions a discovery or attack plan leaves to a human into a small offline HTML app, instead of a long text worksheet. There is no template: each tool is designed for its own decisions with `frontend-design`, so the author gets the message at first glance and answers smoothly. A question that covers many items is answered once, and each item can override it. Each decision has its context, options with consequences, a suggestion that is never a decision, notes and a way to defer. Answers persist in the browser and export to Markdown that folds back into the source notes. |
| [harness-common](skills/harness-common/SKILL.md) | Shared library for the other skills, never invoked on its own. Holds one topic doc per external system the skills depend on, the agent preamble, the shared conventions ([subagents](skills/harness-common/references/subagents.md), [model tiers](skills/harness-common/references/model-tiers.md), [run state](skills/harness-common/references/state.md), [publishing](skills/harness-common/references/publishing.md)), the host adapters `install.py` uses, the GitHub and git adapters, the Markdown parser the skill scripts share, and `run_state.py`, which finds a skill's run folder under `.ai-notes/` and moves an older run there. Tests: `PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -I -m unittest discover -s skills/harness-common/tests`. |

## Design docs

- [AGENTS.md](AGENTS.md): layout, checks and rules for agents working on this repo. `CLAUDE.md` imports it.
- [Requirements](docs/requirements.md): what the harness does, one ID per requirement. Code, tests and topic docs cite these IDs.
- [Architecture](docs/architecture.md): modules, data flow, interfaces, and which module holds each requirement.

## Topic docs

Facts about the external systems, each with its source or marked `unverified`. They live in `skills/harness-common/topics/`, so running skills can read them.

- [Claude Code](<skills/harness-common/topics/Claude Code.md>): agent files, the spawn `model` parameter, nested spawns, Monitor, task tools, skill and `CLAUDE.md` paths, skill arguments, plugins and their namespacing, `!` shell commands.
- [opencode](skills/harness-common/topics/opencode.md): agent files and permissions, the `subagent` tool, model per spawn, background shell jobs, skills and `AGENTS.md`, skill arguments and `!` shell commands (both unverified).
- [GitHub](skills/harness-common/topics/GitHub.md): check rollups, reviews and threads, pagination, PR order, stacked-branch CI, job logs.
- [git](skills/harness-common/topics/git.md): `merge-tree --write-tree`, `commit-tree` identity, fetch refspecs, signed tags, `info/exclude`.- [macOS Python](<skills/harness-common/topics/macOS Python.md>): `/usr/bin/python3` 3.9, `-I`, bytecode files.
- [Chrome headless shell](<skills/harness-common/topics/Chrome headless shell.md>): which binary, the Playwright cache, tall screenshots, fonts from `file://`.

## Install

```sh
git clone https://github.com/neaf/agent-harness ~/dev/agent-harness
/usr/bin/python3 ~/dev/agent-harness/install.py
```

The second line puts the skills, subagents and global rules into Claude Code and opencode, whichever you have. Run it again after every `git pull`; when nothing changed it prints `0 change(s) applied`.

Needs only `git` and `/usr/bin/python3` (Python 3.9+, standard library only). On a new Mac both come with the Command Line Tools (`xcode-select --install`, or the prompt shown by the first `git` call). The milestone-execute integration script needs git 2.38 or later (`git --version`); it names the version it found when it is older. The script uses `/usr/bin/python3` directly, so asdf, pyenv or Homebrew Python don't change anything. Install Claude Code or opencode first: tools with no config folder and no binary on the `PATH` are skipped.

The script lists every item it will `create`, `replace`, `backup` or `remove`, one line each. Changing anything that already exists (a `CLAUDE.md` you edited, a skill folder copied by hand) needs a `y` at the prompt, or `--yes`. Without a terminal and without `--yes` it stops and changes nothing. `--check` lists the changes and writes nothing.

The global rules use the `frontend-design` skill for visual work. In Claude Code the script installs it from Anthropic's official plugin marketplace (`install claude plugin frontend-design`), and enables it if you turned it off, after the same confirmation. opencode has no way to load a Claude Code plugin, so when it can't find the skill the script prints one `note` line with the folder to copy into `~/.config/opencode/skills/frontend-design/`.

In Claude Code the script also adds two hooks to `~/.claude/settings.json` (`merge ... (hooks on SessionEnd, PreCompact, SessionStart)`, after the same confirmation). Your own hooks and settings stay as they are; only the harness's own hooks are replaced when they change.

- At each start, `/clear`, resume and compaction, the session gets the whole way of working in its context: the "How every session works" rules and the ai-notes, writing-craft, storyboard and decision-tool skills and the delegation rules, in full (about 56,000 characters, roughly 14,000 tokens). The script writes them in parts to `~/.claude/agent-harness/way-of-working/`, each under Claude Code's 10,000-character limit for one hook's output. After you edit one of those skills, run the script again: `--check` lists the parts as changes until you do.
- When a session ends or compacts, the ai-notes session log hook adds the session to the `sessions.md` of each `.ai-notes/` area its transcript names, if the session did not log itself. It only writes those local files, and never commits.

opencode gets neither hook: a session there loads the way-of-working skills itself.

- A real folder where a skill link or a file goes is never deleted. It moves to `agent-harness-backup/<timestamp>/` in the tool's config folder (`~/.claude/` or `~/.config/opencode/`).
- A symlink where a file goes is replaced by the file, never written through.
- `agent-harness-manifest.json` in each config folder lists what the script installed. A later run removes listed agents and skill links whose source is gone, and any skill link into this checkout whose target is gone. Links to other folders, such as your own skills, are never touched.

| Exit | Meaning |
|---|---|
| 0 | Done, or nothing to change |
| 1 | `--check` found changes |
| 2 | Changes need `--yes`: no terminal to ask |
| 3 | You declined at the prompt |
| 4 | Invalid source: a missing folder or file, or a bad agent file (the file and the key are named) |
| 5 | Installing a Claude Code plugin failed; everything else was applied |

Force or skip a tool with `--claude 0|1` and `--opencode 0|1`.

## Agent format

Each `agents/<name>.md` starts with four `key: value` lines between `---` fences, then the role prompt:

| Key | Value |
|---|---|
| `name` | The file name without `.md` |
| `description` | One line. Install quotes it. |
| `tier` | `fast` (cheap), `default` (the session model) or `strong` (most capable) |
| `tools` | Comma-separated Claude Code tool names: `Read`, `Glob`, `Grep`, `Edit`, `Write`, `Bash`, `WebFetch`, `WebSearch`, `Skill`. Never `Agent` or `Task`: agents never spawn subagents. |

Install puts the shared preamble (`skills/harness-common/references/preamble.md`) above the role prompt, so agent files leave it out. Claude Code gets `name`, `description` and `tools`. opencode gets `description`, `mode: subagent` and `permissions` that deny the tools not listed and the spawn tool, plus the `execute` sandbox line ([opencode topic](skills/harness-common/topics/opencode.md), "Permissions"). Neither gets a `model` line: a run picks a model per tier when it starts, and the user confirms it ([model tiers](skills/harness-common/references/model-tiers.md)). On opencode, `opencode.py apply-tiers` writes run-scoped copies of the agents with a `model` line into the project's `.opencode/agents/`, listed in `.git/info/exclude`, and `clear-tiers` removes them.

## Tests

`tests/` covers `install.py` (against a throwaway home) and the repo-wide rules: no model names in tracked files, ignored bytecode caches, a `SKILL.md` named after each skill folder, well-formed agent files, a `Spawns` table in every skill that spawns, and `Spawns` rows that name existing agents with their tier. Each skill with scripts has its own `tests/` folder. Run every suite, one line each:

```sh
for s in tests skills/*/tests; do printf '%s: ' "$s"; PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -I -m unittest discover -s "$s" 2>&1 | tail -1; done
```

A test whose name carries a requirement ID (`test_FR_APE_08_...`) checks that requirement in [docs/requirements.md](docs/requirements.md).

## For app developers loading the plugin

You need this only if you build an app that loads the harness as a Claude Code plugin, as Synopia does. Installing the harness for yourself needs nothing from this section.

The checkout root is a plugin named `harness`, and `install.py` keeps its agents up to date in `build/agents/`. An Agent SDK app loads it with `plugins: [{type: 'local', path: '<checkout>'}]`. To prepare a copy you bundle without touching your own config, run `install.py --claude 0 --opencode 0` in that copy.

- Names carry the plugin name: `/harness:handoff`, agent `harness:rearch-auditor`. A personal skill named `handoff` still answers to `/handoff`.
- `harness-common` is not in the `/` menu.
- `instructions/global.md` is not in the plugin; the app passes the global rules itself.

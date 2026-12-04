(function () {
  "use strict";

  const D = window.DECISION_DATA;
  const KEY = "decision-tool:" + D.id + ":v1";
  const SECTIONS = D.sections;
  const STEPS = D.steps;
  const byId = Object.fromEntries(STEPS.map((s) => [s.id, s]));
  const ORDER = ["start"].concat(SECTIONS.flatMap((sec) => STEPS.filter((s) => s.section === sec.key).map((s) => s.id)));
  const GROUPS = STEPS.filter((s) => s.kind === "group");
  const ITEMS = STEPS.filter((s) => s.kind === "item");

  const esc = (s) => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const md = (s) => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  const list = (arr) => (arr.length < 2 ? arr.join("") : `${arr.slice(0, -1).join(", ")} and ${arr[arr.length - 1]}`);
  const isLetter = (c) => /^[A-C]$/.test(c || "");
  const optionsOf = (s) => (s.confirm ? [{ letter: "A", text: s.confirm }] : s.options || []);
  const optionOf = (s, letter) => optionsOf(s).find((o) => o.letter === letter);
  const followsOf = (s) => s.follows || [];

  let state = load();
  let current = "start";
  let toastTimer = null;
  let savedTimer = null;

  function load() {
    let raw = null;
    try {
      raw = JSON.parse(localStorage.getItem(KEY) || "null");
    } catch (e) {
      raw = null;
    }
    return { version: 1, answers: raw && raw.answers && typeof raw.answers === "object" ? raw.answers : {} };
  }

  function save() {
    try {
      localStorage.setItem(KEY, JSON.stringify(state));
      flashSaved(true);
    } catch (e) {
      flashSaved(false);
    }
  }

  function flashSaved(ok) {
    const el = document.getElementById("saved");
    el.textContent = ok ? "Saved in this browser" : "Not saved: browser storage is full or blocked";
    el.classList.add("show");
    clearTimeout(savedTimer);
    savedTimer = setTimeout(() => el.classList.remove("show"), 1600);
  }

  const answer = (id) => state.answers[id] || { choice: null, note: "" };
  const choiceOf = (id) => answer(id).choice;

  function setAnswer(id, patch) {
    state.answers[id] = Object.assign({ choice: null, note: "" }, state.answers[id], patch);
    save();
  }

  function orphans() {
    return Object.keys(state.answers).filter((id) => !byId[id]);
  }

  function problems() {
    const out = [];
    const seen = new Set();
    for (const s of STEPS) {
      if (seen.has(s.id)) out.push(`duplicate id ${s.id}`);
      seen.add(s.id);
      if (!SECTIONS.some((sec) => sec.key === s.section)) out.push(`${s.id}: unknown section ${s.section}`);
      for (const q of followsOf(s)) if (!byId[q] || byId[q].kind !== "group") out.push(`${s.id}: follows ${q}, which is not a group`);
    }
    return out;
  }

  const followable = (s) => followsOf(s).length > 0 && followsOf(s).every((q) => isLetter(choiceOf(q)));

  function status(id) {
    const c = choiceOf(id);
    if (!c) return "open";
    return c === "defer" ? "deferred" : "decided";
  }

  function settledCount(ids) {
    return ids.filter((id) => status(id) !== "open").length;
  }

  function answerLine(q) {
    const c = choiceOf(q);
    if (!c) return `${q}: not answered yet`;
    if (c === "defer") return `${q}: deferred`;
    const o = optionOf(byId[q], c);
    return `${q}: ${c}. ${o ? o.text : ""}`;
  }

  function statusWord(s) {
    const c = choiceOf(s.id);
    if (!c) return followable(s) ? `Open. Default: follows the answer to ${list(followsOf(s))}, not confirmed` : "Open";
    if (c === "defer") return "Deferred";
    if (c === "follow") return `Decided: follows the answer to ${list(followsOf(s))}`;
    return `Decided: option ${c}`;
  }

  function decisionText(s) {
    const c = choiceOf(s.id);
    if (!c) return followable(s) ? `None yet. Default: follows the answer to ${list(followsOf(s))}, not confirmed.` : "None yet";
    if (c === "defer") return "Deferred";
    if (c === "follow") return `Follows the answer to ${list(followsOf(s))}: ${followsOf(s).map((q) => answerLine(q)).join("; ")}`;
    const o = optionOf(s, c);
    return `${c}. ${o ? o.text : ""}${o && o.consequence ? ` (${o.consequence})` : ""}`;
  }

  function renderRail() {
    const ids = ORDER.slice(1);
    let html = `<p class="summary">${settledCount(ids)} of ${ids.length} steps settled</p>`;
    for (const sec of SECTIONS) {
      const note = sec.note ? `<span class="note">${esc(sec.note)}</span>` : "";
      html += `<h2>${esc(sec.title)}${note}</h2>`;
      for (const s of STEPS.filter((x) => x.section === sec.key)) {
        const cur = current === s.id ? ' aria-current="true"' : "";
        const st = status(s.id) === "open" ? "" : status(s.id);
        html += `<a href="#${esc(s.id)}"${cur}><span class="mark ${st}"></span><span class="id">${esc(s.id)}</span><span class="label" title="${esc(s.title)}">${esc(s.title)}</span></a>`;
      }
    }
    const rail = document.getElementById("rail");
    rail.innerHTML = html;
    const active = rail.querySelector('[aria-current="true"]');
    if (active) active.scrollIntoView({ block: "nearest" });
  }

  function head(s) {
    const st = status(s.id) === "open" ? "" : status(s.id);
    return `<header class="page-head">
      <p class="ref">${esc(s.id)}</p>
      <h1>${esc(s.title)}</h1>
      ${s.path ? `<p class="path">${esc(s.path)}</p>` : ""}
      <p><span class="state ${st}">${esc(statusWord(s))}</span></p>
    </header>`;
  }

  function card(name, value, letter, text, o) {
    const cls = ["opt", o.on ? "on" : "", o.dflt ? "default" : "", o.disabled ? "disabled" : ""].filter(Boolean).join(" ");
    return `<label class="${cls}">
      <input type="radio" name="${esc(name)}" value="${esc(value)}"${o.on ? " checked" : ""}${o.disabled ? " disabled" : ""}>
      <span class="letter">${esc(letter)}</span>
      <span class="body">
        <span class="text">${md(text)}</span>
        ${o.consequence ? `<span class="consequence">${md(o.consequence)}</span>` : ""}
        ${o.tag ? `<span class="tag ${o.tagClass || ""}">${esc(o.tag)}</span>` : ""}
        ${o.tail || ""}
      </span>
    </label>`;
  }

  function optionCards(s) {
    const a = answer(s.id);
    const rec = s.recommendation && isLetter(s.recommendation.letter) ? s.recommendation.letter : null;
    return optionsOf(s)
      .map((o) => card(s.id, o.letter, o.letter, o.text, { on: a.choice === o.letter, consequence: o.consequence, tag: o.letter === rec ? "Recommended" : "", tagClass: "rec" }))
      .join("");
  }

  function followCard(s) {
    const a = answer(s.id);
    const ok = followable(s);
    const deferred = followsOf(s).filter((q) => choiceOf(q) === "defer");
    const waiting = followsOf(s).filter((q) => !isLetter(choiceOf(q)) && choiceOf(q) !== "defer");
    let tail = followsOf(s).map((q) => `<span class="small line">${md(answerLine(q))}</span>`).join("");
    if (!ok) {
      tail += deferred.length
        ? `<span class="small line">${list(deferred)} deferred, so there is nothing to follow.</span>`
        : `<span class="small line">Waiting for ${list(waiting)}. Answer ${waiting.length > 1 ? "them" : "it"} first.</span>`;
    }
    const dflt = a.choice == null && ok;
    return card(s.id, "follow", "F", `Follow the answer to ${list(followsOf(s))}`, {
      on: a.choice === "follow",
      dflt,
      disabled: !ok,
      tail,
      tag: dflt ? "Default, not confirmed" : "",
      tagClass: "dflt"
    });
  }

  function contextBlock(s) {
    const paras = (s.context || []).map((p) => `<p>${md(p)}</p>`).join("");
    const details = (s.details || []).map((d) => `<dt>${esc(d.label)}</dt><dd>${md(d.text)}</dd>`).join("");
    const checklist = s.list ? `<ul class="checklist">${s.list.map((t) => `<li>${md(t)}</li>`).join("")}</ul>` : "";
    const tags = (s.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join("");
    return `<section class="block">
      <h2>Context</h2>
      ${paras}${checklist}
      ${details ? `<dl class="readers">${details}</dl>` : ""}
      ${tags ? `<div class="tags">${tags}</div>` : ""}
    </section>`;
  }

  function evidenceBlock(s) {
    return s.visual ? `<section class="block"><h2>The evidence</h2>${s.visual}</section>` : "";
  }

  function screensBlock(s) {
    if (!s.screens || !s.screens.length) return "";
    const figures = s.screens
      .map(
        (x) => `<figure class="shot-figure"><div class="shot"><img src="${esc(x.file)}" alt="${esc(x.title)}"></div>
          <figcaption><strong>${esc(x.title)}.</strong> ${md(x.caption)} <span class="mono">${esc(x.page || "")}</span></figcaption></figure>`
      )
      .join("");
    return `<section class="block"><h2>Where it shows on screen</h2>${figures}</section>`;
  }

  function decisionBlock(s, cards) {
    const a = answer(s.id);
    const rec = s.recommendation && isLetter(s.recommendation.letter) ? `<p class="rec-line"><strong>Suggestion, not a decision:</strong> ${md(s.recommendation.why)}</p>` : "";
    const deferCard = card(s.id, "defer", "D", "Defer: needs owner input. Leave it open and write who has to decide in the note.", { on: a.choice === "defer" });
    return `<section class="block">
      <h2>Your decision</h2>
      <form class="choices" data-id="${esc(s.id)}">
        <fieldset><legend>Decision for ${esc(s.id)}</legend>
          ${cards}
          ${deferCard}
        </fieldset>
      </form>
      ${a.choice ? `<p><button class="btn quiet" data-clear="${esc(s.id)}" type="button">Clear this decision</button></p>` : ""}
      ${rec}
    </section>`;
  }

  function noteBlock(id) {
    return `<section class="block">
      <h2>Your note</h2>
      <textarea data-note="${esc(id)}" rows="4" aria-label="Note for ${esc(id)}" placeholder="Reason, open question, or who needs to decide">${esc(answer(id).note || "")}</textarea>
      <p class="small muted">Saved as you type.</p>
    </section>`;
  }

  function chip(s) {
    const st = status(s.id) === "open" ? "" : status(s.id);
    return `<a href="#${esc(s.id)}"><span class="mark ${st}"></span><span class="id">${esc(s.id)}</span>${esc(s.title)}</a>`;
  }

  function pager(id) {
    const i = ORDER.indexOf(id);
    const prev = ORDER[i - 1];
    const next = ORDER[i + 1];
    const prevHtml = prev ? `<a href="#${prev}">Previous<span>${esc(prev + " " + titleOf(prev))}</span></a>` : "<span></span>";
    const nextHtml = next ? `<a class="next" href="#${next}">Next<span>${esc(next + " " + titleOf(next))}</span></a>` : "";
    return `<nav class="pager" aria-label="Steps">${prevHtml}${nextHtml}</nav>
      <p class="keys">Keys: left and right arrows move between steps. A, B and C choose an option. D defers. F follows the answer to the questions.</p>`;
  }

  function titleOf(id) {
    return id === "start" ? "Start page" : byId[id].title;
  }

  function renderGroup(s) {
    const covered = ITEMS.filter((i) => followsOf(i).includes(s.id));
    return `<article>
      ${head(s)}
      ${contextBlock(s)}
      ${evidenceBlock(s)}
      ${decisionBlock(s, optionCards(s))}
      <section class="block">
        <h2>Applies to ${covered.length} ${covered.length === 1 ? "step" : "steps"}</h2>
        <p class="muted">Each one follows this answer until its own decision is set.</p>
        <div class="chips">${covered.map(chip).join("")}</div>
      </section>
      ${noteBlock(s.id)}
      ${pager(s.id)}
    </article>`;
  }

  function renderItem(s) {
    const follow = followsOf(s).length ? followCard(s) : "";
    const covers = followsOf(s).length
      ? `<section class="block"><h2>Answers this follows</h2><div class="chips">${followsOf(s).map((q) => chip(byId[q])).join("")}</div></section>`
      : "";
    return `<article>
      ${head(s)}
      ${contextBlock(s)}
      ${evidenceBlock(s)}
      ${screensBlock(s)}
      ${decisionBlock(s, follow + optionCards(s))}
      ${covers}
      ${noteBlock(s.id)}
      ${pager(s.id)}
    </article>`;
  }

  function renderStart() {
    const ids = ORDER.slice(1);
    const rows = SECTIONS.map((sec) => {
      const steps = STEPS.filter((s) => s.section === sec.key).map((s) => s.id);
      const deferred = steps.filter((id) => choiceOf(id) === "defer").length;
      const settled = settledCount(steps);
      return `<tr><td>${esc(sec.title)}</td><td class="num">${settled} of ${steps.length}</td><td class="num">${deferred}</td><td class="num">${steps.length - settled}</td></tr>`;
    }).join("");
    const next = ORDER.find((id) => id !== "start" && status(id) === "open") || ORDER[1];
    const notices = [];
    if (orphans().length) notices.push(`${orphans().length} saved answer${orphans().length === 1 ? "" : "s"} refer to steps that are not in this data file. They are kept in this browser and included in the export.`);
    if (problems().length) notices.push(`The data file has problems: ${problems().join("; ")}.`);
    const intro = D.intro.map((p) => `<p>${md(p)}</p>`).join("");
    const howto = [];
    if (GROUPS.length) howto.push(`Answer the ${GROUPS.length} ${GROUPS.length === 1 ? "question" : "questions"} first. Each answer applies to the steps that follow it.`);
    howto.push(`Go through the ${ITEMS.length} ${ITEMS.length === 1 ? "step" : "steps"}. Each one follows its question's answer until you set it differently.`);
    howto.push("Pick an option, defer it and say who has to decide, or write a note whenever the reason is not obvious.");
    return `<article class="start">
      <header class="page-head"><h1>${esc(D.title)}</h1></header>
      ${intro}
      <section class="block">
        <h2>How this works</h2>
        <ol>${howto.map((h) => `<li>${md(h)}</li>`).join("")}</ol>
        <p class="notice">Nothing is decided here. The suggestions are not decisions, and every choice is yours. Answers save in this browser as you make them.</p>
        ${notices.map((n) => `<p class="notice">${esc(n)}</p>`).join("")}
        <table class="plain">
          <thead><tr><th>Section</th><th class="num">Settled</th><th class="num">Deferred</th><th class="num">Open</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
        <p><a class="btn primary" href="#${next}">${settledCount(ids) ? "Continue at the next open step" : "Start"}</a></p>
        <p class="small muted">Generated ${esc(D.generated)}.</p>
      </section>
      ${D.overview ? `<section class="block">${D.overview}</section>` : ""}
    </article>`;
  }

  function renderMain() {
    const s = byId[current];
    const html = !s ? renderStart() : s.kind === "group" ? renderGroup(s) : renderItem(s);
    document.getElementById("main").innerHTML = html;
    document.title = s ? `${s.id} ${s.title}: ${D.title}` : D.title;
  }

  function renderBar() {
    const ids = ORDER.slice(1);
    const deferred = ids.filter((id) => choiceOf(id) === "defer").length;
    document.getElementById("title").textContent = D.title;
    document.getElementById("progress").textContent = `${settledCount(ids)} of ${ids.length} steps settled, ${deferred} deferred`;
  }

  function render() {
    const hash = location.hash.slice(1);
    current = ORDER.includes(hash) ? hash : "start";
    if (hash && !ORDER.includes(hash)) history.replaceState(null, "", "#start");
    renderRail();
    renderBar();
    renderMain();
    document.getElementById("main").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }

  function go(id) {
    if (id && ORDER.includes(id)) location.hash = id;
  }

  function choose(id, value) {
    const s = byId[id];
    if (!s) return;
    if (value === "follow") {
      if (!followable(s)) return toast("Nothing to follow yet. Answer the question first.");
    } else if (value !== "defer" && !optionOf(s, value)) {
      return;
    }
    setAnswer(id, { choice: value });
    toast(value === "defer" ? "Deferred. Write who needs to decide in the note." : "Saved");
    render();
  }

  function clearChoice(id) {
    setAnswer(id, { choice: null });
    render();
  }

  function toast(msg) {
    const t = document.getElementById("toast");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove("show"), 2200);
  }

  function exportMarkdown() {
    const day = new Date().toISOString().slice(0, 10);
    const out = [`# ${D.title}: decision result`, "", `Exported ${day} from the decision tool. A step is decided only where a choice was made in the tool. Suggestions are not decisions.`, ""];
    for (const sec of SECTIONS) {
      const steps = STEPS.filter((s) => s.section === sec.key);
      if (!steps.length) continue;
      out.push(`## ${sec.title}`, "");
      for (const s of steps) {
        out.push(`### ${s.id}. ${s.title}`, "");
        if (s.path) out.push(`Where: \`${s.path}\``, "");
        out.push(`Status: ${statusWord(s)}`, "", `Decision: ${decisionText(s)}`, "", `Note: ${answer(s.id).note || "none"}`, "");
        if (s.kind === "item" && followsOf(s).length) out.push(`Follows: ${followsOf(s).join(", ")}`, "");
        if (s.kind === "group") {
          const applies = ITEMS.filter((i) => followsOf(i).includes(s.id)).map((i) => i.id);
          out.push(`Applies to: ${applies.length ? applies.join(", ") : "none"}`, "");
        }
      }
    }
    out.push("## Machine-readable state", "", "Used by the Import button. Do not edit by hand.", "", "```json", JSON.stringify({ version: 1, answers: state.answers }, null, 2), "```", "");
    return out.join("\n");
  }

  function download(name, text) {
    const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function importText(text, name) {
    let parsed = null;
    try {
      if (/\.json$/i.test(name) || text.trim().startsWith("{")) {
        parsed = JSON.parse(text);
      } else {
        const blocks = [...text.matchAll(/```json\s*\n([\s\S]*?)\n```/g)];
        if (blocks.length) parsed = JSON.parse(blocks[blocks.length - 1][1]);
      }
    } catch (e) {
      parsed = null;
    }
    if (!parsed || !parsed.answers || typeof parsed.answers !== "object") {
      toast("That file has no saved state. Export from this tool and try again.");
      return;
    }
    const known = Object.keys(parsed.answers).filter((id) => byId[id]).length;
    const unknown = Object.keys(parsed.answers).length - known;
    state = { version: 1, answers: Object.assign({}, state.answers, parsed.answers) };
    save();
    toast(`Imported ${known} answers${unknown ? `, ${unknown} kept for steps not in this data file` : ""}`);
    render();
  }

  document.addEventListener("change", (e) => {
    const t = e.target;
    const form = t.closest && t.closest("form.choices");
    if (form && t.name) choose(form.dataset.id, t.value);
    if (t.id === "file-import" && t.files && t.files[0]) {
      const f = t.files[0];
      const reader = new FileReader();
      reader.onload = () => importText(String(reader.result), f.name);
      reader.readAsText(f);
      t.value = "";
    }
  });

  document.addEventListener("input", (e) => {
    const t = e.target;
    if (t.matches && t.matches("textarea[data-note]")) setAnswer(t.dataset.note, { note: t.value });
  });

  document.addEventListener("click", (e) => {
    const clear = e.target.closest && e.target.closest("[data-clear]");
    if (clear) return clearChoice(clear.dataset.clear);
    const btn = e.target.closest && e.target.closest("[data-action]");
    if (!btn) return;
    const act = btn.dataset.action;
    if (act === "export") {
      download(`${D.id}-decisions-${new Date().toISOString().slice(0, 10)}.md`, exportMarkdown());
      toast("Exported Markdown");
    }
    if (act === "import") document.getElementById("file-import").click();
    if (act === "start") go("start");
  });

  document.addEventListener("error", (e) => {
    const shot = e.target.tagName === "IMG" && e.target.closest(".shot");
    if (shot) shot.classList.add("missing");
  }, true);

  document.addEventListener("keydown", (e) => {
    const t = e.target;
    if (t.closest && t.closest("textarea, input, select")) {
      if (e.key === "Escape") t.blur();
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const i = ORDER.indexOf(current);
    if (e.key === "ArrowRight") go(ORDER[i + 1]);
    else if (e.key === "ArrowLeft") go(ORDER[i - 1]);
    else if (current === "start") return;
    else if (/^[a-c]$/i.test(e.key)) choose(current, e.key.toUpperCase());
    else if (/^d$/i.test(e.key)) choose(current, "defer");
    else if (/^f$/i.test(e.key)) choose(current, "follow");
  });

  window.addEventListener("hashchange", render);

  render();
})();

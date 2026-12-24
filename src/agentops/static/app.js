"use strict";
const $ = (id) => document.getElementById(id);
// Everything from the server is added with textContent, never as HTML.
function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}
const show = (v) => v === null ? "none" : typeof v === "number"
  ? v.toLocaleString("en-US", { maximumFractionDigits: 2 }) : String(v).replace("T00:00:00", "");

const EXAMPLES = [
  "Which borough had the most car accidents in 2024?",
  "What percentage of street trees are in poor health?",
  "Median days to close a rodent complaint",
  "How many riders used Bedford Av in March 2024, and how many felonies were reported in Brooklyn in 2024?",
  "How many restaurants are in the zip code with the most rodent complaints to 311?",
  "Delete all closed complaints",
];

function resultTable(result) {
  const wrap = el("div", "scroll"), table = el("table"), head = el("tr");
  const numeric = result.columns.map((_, i) => result.rows.every((r) => r[i] === null || typeof r[i] === "number"));
  result.columns.forEach((c, i) => {
    const th = el("th", numeric[i] ? "num" : "", c);
    th.scope = "col";
    head.append(th);
  });
  const thead = el("thead"), body = el("tbody");
  thead.append(head);
  result.rows.forEach((r) => {
    const tr = el("tr");
    r.forEach((v, i) => tr.append(el("td", numeric[i] ? "num" : "", show(v))));
    body.append(tr);
  });
  table.append(thead, body);
  wrap.append(table);
  return wrap;
}

function answerCard(a) {
  const card = el("article", "answer");
  card.append(el("h3", "", a.question));
  if (a.error) card.append(el("p", "error", a.error.message));
  else if (a.result.rows.length === 1) card.append(el("div", "big", a.result.rows[0].map(show).join(" · ")));
  else if (a.result.rows.length === 0) card.append(el("p", "", "No matching rows."));
  else {
    card.append(resultTable(a.result));
    if (a.result.truncated) card.append(el("p", "stats", `Showing the first ${a.result.rows.length} rows.`));
  }
  if (a.caveats.length) {
    const box = el("div", "check");
    box.append(el("p", "", "Check this answer. Part of the question may not be reflected in it:"));
    a.caveats.forEach((c) => box.append(el("p", "", c)));
    card.append(box);
  }
  if (a.sql) {
    const d = el("details");
    d.append(el("summary", "", `SQL (${a.attempts} ${a.attempts === 1 ? "draft" : "drafts"})`), el("pre", "", a.sql));
    card.append(d);
  }
  return card;
}

function traceView(out) {
  const d = el("details");
  d.append(el("summary", "", "What each agent did"));
  const total = Math.max(out.metrics.latency_ms, 1);
  for (const t of out.trace) {
    const lane = el("div", "lane"), track = el("div", "track"), bar = el("div", "bar");
    bar.style.left = `${Math.min(99, 100 * t.start_ms / total)}%`;
    bar.style.width = `${Math.min(100, 100 * t.ms / total)}%`;
    track.append(bar);
    lane.append(el("span", "", t.task === null ? t.agent : `${t.agent} ${t.task + 1}`), track,
      el("span", "", `${t.ms.toFixed(1)} ms`), el("div", "detail", t.detail));
    d.append(lane);
  }
  return d;
}

async function ask() {
  const out = $("out"), go = $("go");
  go.disabled = true;
  go.textContent = "Asking…";
  out.replaceChildren();
  try {
    const mode = document.querySelector("input[name=mode]:checked").value;
    const res = await fetch("/v1/ask", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: $("q").value, mode }),
    });
    const data = await res.json();
    if (!res.ok) {
      const detail = Array.isArray(data.detail) ? data.detail.map((x) => x.msg).join(". ") : data.detail;
      throw new Error(detail || `The server returned ${res.status}`);
    }
    if (data.status !== "answered") {
      const card = el("article", "answer");
      card.append(el("p", data.status === "failed" ? "error" : "", data.message));
      out.append(card);
    } else data.answers.forEach((a) => out.append(answerCard(a)));
    const m = data.metrics, tokens = m.tokens.input_tokens + m.tokens.output_tokens;
    out.append(el("p", "stats", `${m.latency_ms.toFixed(0)} ms, ${tokens.toLocaleString()} ${m.tokens.estimated ? "estimated " : ""}` +
      `tokens, ${m.tool_calls} tool calls (${m.cache_hits} from cache), provider ${data.provider}`));
    if (data.trace.length) out.append(traceView(data));
  } catch (e) {
    out.append(el("p", "error", e instanceof TypeError ? "The server could not be reached. Is it still running?" : e.message));
  } finally {
    go.disabled = false;
    go.textContent = "Ask";
  }
}

$("form").addEventListener("submit", (e) => { e.preventDefault(); ask(); });
for (const q of EXAMPLES) {
  const b = el("button", "", q);
  b.type = "button";
  b.addEventListener("click", () => { $("q").value = q; ask(); });
  $("examples").append(b);
}
fetch("/v1/schema").then((r) => { if (!r.ok) throw new Error(); return r.json(); }).then((tables) => {
  for (const t of tables) {
    const d = el("details"), dl = el("dl");
    d.append(el("summary", "", t.title), el("p", "", t.description));
    for (const c of t.columns) dl.append(el("dt", "", c.name), el("dd", "", c.description));
    d.append(dl);
    $("schema").append(d);
  }
}).catch(() => $("schema").append(el("p", "error", "The table list could not be loaded.")));

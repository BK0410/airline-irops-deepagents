const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const hm = (m) => m == null ? "–" : `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}${m >= 1440 ? " +1" : ""}`;
const num = (n) => Number(n).toLocaleString("en-IN");

const STAGES = [
  ["Leads the team and writes the brief", ["duty-manager"]],
  ["Read the raw messages", ["weather-analyst", "fleet-crew-analyst"]],
  ["Trace the consequences", ["aircraft-analyst", "crew-analyst", "passenger-analyst", "challenger"]],
  ["Tests options and ranks flights", ["recovery-strategist"]],
];
const NAMES = { "duty-manager": "Duty manager", "weather-analyst": "Weather and airspace", "fleet-crew-analyst": "Fleet and crew messages", "aircraft-analyst": "Aircraft rotations",
  "crew-analyst": "Crew duty", "passenger-analyst": "Passengers and cargo", challenger: "Challenger", "recovery-strategist": "Recovery strategist" };
const TOOLS = { get_picture: "Reading the projected day", simulate_options: "Testing", submit_disruptions: "Submitting disruptions", submit_assessment: "Submitting findings",
  submit_review: "Submitting audit", submit_priorities: "Ranking flights", publish_brief: "Writing the brief", read_messages: "Checking the source messages", read_schedule: "Reading the schedule" };
const EXAMPLES = {
  signal: ["MAA line station: good news, found an actuator on another carrier's shelf. MZK fixed, leak checked and signed off, back in service 0830.",
    "BLR ramp: baggage tug has just hit VT-MZH on stand while loading for BOM. Dent near aft cargo door, engineers want 4 hours minimum from 0610 before they'll say yes or no.",
    "Crew control: whole cabin crew of C18 down with food poisoning from the hotel. Replacements can be at DEL ready to depart by 1430.",
    "MAA stores: that actuator for MZK won't make the 0700 from BLR, paperwork issue. It's on the next ATR out, so add about 3 hours to everything."],
  question: ["If I can only fix one thing in the next hour, what should it be and why?", "Which crew will run out of hours first, and where will they be?", "What are you least sure about in this picture?"],
};
let net, F, S, source, timer, exampleAt = 0, pending = false;

// The board as posted: no knock-on effects worked out.
function boardOnly() {
  const flights = Object.fromEntries(net.flights.map((f) => {
    const off = f.board_status === "cancelled", d = f.board_delay;
    return [f.id, { id: f.id, tail: f.tail, crew: f.crew, status: f.board_status, delay: off ? null : d, dep: off ? null : f.std + d, arr: off ? null : f.sta + d, why: f.board_status === "on_time" ? "" : "Posted on the status board", parent: null, roots: [] }];
  }));
  return { flights, missed: [], totals: net.baseline.totals };
}
function fresh() {
  return { id: null, live: false, busy: false, disruptions: [], cascade: boardOnly(), analysed: false, dismissed: {}, assessments: {}, review: null, priorities: [], brief: null, plans: {},
    score: null, agents: {}, log: [], signals: net.signals.slice(), selected: null, preview: null, t: 0, seen: 0, calls: 0, tokens: 0 };
}

// ---------- events
function apply(e) {
  if (e.i < S.seen) return;
  S.seen = e.i + 1; S.t = e.t;
  const a = e.agent && (S.agents[e.agent] ??= { calls: 0, tokens: 0 });
  const log = (html, cls = "") => S.log.unshift({ t: e.t, html, cls });
  const who = `<b>${esc(NAMES[e.agent] ?? e.agent)}</b>`;
  switch (e.type) {
    case "agent":
      if (e.state === "thinking") { if (a.state !== "working") a.since = e.t; a.state = "working"; if (a.calls || !a.doing) a.doing = "Thinking"; }
      else { a.state = "done"; a.doing = ""; a.took = e.t - (a.since ?? e.t); }
      break;
    case "model_call":
      a.calls++; a.tokens += e.tokens_in + e.tokens_out; S.calls++; S.tokens += e.tokens_in + e.tokens_out;
      if (e.notes) log(`${who} <details><summary>Reasoning summary, ${e.seconds}s</summary>${esc(e.notes.replaceAll("**", ""))}</details>`);
      break;
    case "tool":
      a.doing = `${TOOLS[e.tool] ?? e.tool}${e.label ? ": " + e.label : ""}`;
      if (e.tool === "simulate_options") log(`${who} is testing: ${esc(e.label)}`);
      break;
    case "delegate": {
      const t = (S.agents[e.to] ??= { calls: 0, tokens: 0 });
      Object.assign(t, { state: "working", since: e.t, doing: e.task });
      a.doing = "Waiting for the team";
      log(`${who} briefed <b>${esc(NAMES[e.to] ?? e.to)}</b>`);
      break;
    }
    case "rejected": log(`${who} submitted something invalid and was asked to fix it. ${esc(e.why)}`); break;
    case "picture": {
      const known = new Set(S.disruptions.map((d) => d.id));
      e.disruptions.filter((d) => !known.has(d.id)).forEach((d) => log(`<b>${esc(NAMES[d.found_by])}</b> found: ${esc(d.title)}`));
      S.disruptions = e.disruptions; S.cascade = e.cascade; S.analysed = true; break;
    }
    case "dismissed": e.items.forEach((d) => (S.dismissed[d.signal] = d.why)); if (e.items.length) log(`${who} ruled out ${e.items.length} messages that change nothing`); break;
    case "changed": log(`${who} ${e.action === "withdraw" ? "closed" : "updated"}: ${esc(e.title)}. ${esc(e.why)}`); break;
    case "assessment": S.assessments[e.agent] = e; log(`${who}: ${esc(e.headline)}`); break;
    case "review": S.review = e; log(`${who}: ${esc(e.verdict)}`); break;
    case "plan": S.plans[e.plan.id] = e.plan; break;
    case "priorities": S.priorities = e.priorities; log(`${who} ranked ${e.priorities.length} flights`); break;
    case "brief": S.brief = e; break;
    case "score": S.score = e; break;
    case "signal": S.signals.unshift(e.signal); S.busy = true; S.brief = S.brief && { ...S.brief, stale: true }; log(`New message ${esc(e.signal.id)}: ${esc(e.signal.text)}`, "qa"); break;
    case "question": S.busy = true; log(`You asked: ${esc(e.text)}`, "qa"); break;
    case "answer": log(esc(e.text.replaceAll("**", "")), "qa"); break;
    case "complete": if (S.brief) S.brief = { ...S.brief, stale: false }; log(e.kind === "full" ? "Analysis complete" : `Update complete. Affected flights ${e.before.affected} → ${e.after.affected}`); break;
    case "error": notice(`The run stopped: ${e.message}`, true); log(`Stopped: ${esc(e.message)}`); break;
    case "idle": S.busy = false; Object.values(S.agents).forEach((x) => { if (x.state === "working") { x.state = "done"; x.doing = ""; x.took = e.t - x.since; } }); if (S.live) loadRecordings(); break;
  }
  if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; render(); }); }
}

function stop() { source?.close(); source = null; clearTimeout(timer); }
function notice(text, error = false, action) {
  const n = $("#notice"); n.hidden = !text; n.className = error ? "error" : ""; n.textContent = text || "";
  if (action) { const b = document.createElement("button"); b.className = "link"; b.textContent = action[0]; b.onclick = action[1]; n.append(b); }
}
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `The server answered ${r.status}`);
  return r.json();
}
function follow(id) {
  S.id = id; S.live = true; S.busy = true;
  source = new EventSource(`/api/runs/${id}/events`);
  source.onmessage = (m) => { S.clock = Date.now(); apply(JSON.parse(m.data)); };
}
$("#run").onclick = async () => {
  if (at >= 0) endTour();
  stop(); notice("");
  try { const { id } = await api("/api/runs", { method: "POST" }); S = fresh(); follow(id); show("agents"); render(); }
  catch (e) { notice(e.message, true); }
};
async function loadRecordings() {
  const list = await api("/api/runs");
  $("#recordings").innerHTML = `<option value="">Recorded runs</option>` + list.map((r) => `<option value="${esc(r.id)}">${esc(r.saved)}</option>`).join("");
}
$("#recordings").onchange = async (ev) => {
  const id = ev.target.value; ev.target.value = ""; if (!id) return;
  try {
    const rec = await api(`/api/runs/${id}/recording`);
    stop(); S = fresh(); S.id = id; S.busy = true; show("agents"); render();
    const evs = rec.events; let i = 0;
    const end = () => { clearTimeout(timer); while (i < evs.length) apply(evs[i++]); notice(`Recorded run from ${rec.saved}. Start a new analysis to talk to the agents.`); };
    notice(`Playing a recorded run from ${rec.saved}, sped up 8 times.`, false, ["Skip to the result", end]);
    const step = () => { if (i >= evs.length) return end(); const e = evs[i++]; apply(e); timer = setTimeout(step, i < evs.length ? Math.max(0, evs[i].t - e.t) * 125 : 0); };
    step();
  } catch (e) { notice(e.message, true); }
};

// ---------- guided tour, on a real recorded run
const TOUR = [
  ["header", "What this is", "It is 06:10 at an airline's control centre. 66 flights are planned today. This tool finds the ones heading for trouble before anyone has reported them. You are seeing a real recorded result."],
  ["#tab-messages", "The raw material", "These 24 messages came in overnight: weather codes, runway notices, mechanics' notes, crew calls. Nobody has connected them to flights. Under each one you can see whether the agents used it or ruled it out, and why.", () => show("messages")],
  ["#tab-agents", "Eight AI agents share the work", "Two read the messages. Three trace the effect on aircraft, crews and passengers while a challenger looks for mistakes. One tests fixes. The duty manager agent runs the team.", () => show("agents")],
  ["#figures", "The gap", "The airline's own status board shows 4 problem flights. The agents found 41, because one late aircraft delays every flight it does next."],
  ["#chart", "The day, one row per aircraft", "Each bar is a flight. Darker orange means later. Dashed outlines are the original times. Dark red means the crew would exceed their legal working hours."],
  ["#chart", "Follow one chain", "This is MZ243, which looks like a minor 35 minute delay. The line shows why it is late: fog holds up the same aircraft's two earlier flights.", () => { S.selected = "MZ243"; show("flight"); }],
  ["#priorities .prio", "Why it is ranked first", "MZ243 carries a human organ that must reach surgery by 13:00. It has only 61 passengers, so sorting by size would bury it. The agents read the cargo note and did the reasoning."],
  ["#priorities .choices", "Tested options, human decision", "Each option shows what it improves and what it costs, from a simulation. The agents never cancel anything. A person chooses."],
  ["#chart", "Preview a fix", "The highlighted flights are the ones that would change under the first tested option. Nothing real has been altered.", () => { S.preview = S.priorities[0].choices.find((c) => S.plans[c.plan_id])?.plan_id ?? null; }],
  ["#disruptions .dis", "Check the evidence", "Every problem is shown next to the exact message it came from, so you can verify it yourself."],
  ["#run", "Your turn", "Click Analyse the day to run it live, which takes about 3 minutes. Then use the box on the right to report a new problem or ask a question, and watch the agents respond."],
];
let at = -1;
function endTour() { at = -1; $("#guide").hidden = true; document.querySelectorAll(".toured").forEach((e) => e.classList.remove("toured")); if (S) { S.selected = S.preview = null; render(); } }
function step(i) {
  at = i; S.selected = S.preview = null;
  const [target, title, text, before] = TOUR[i];
  before?.(); render();
  document.querySelectorAll(".toured").forEach((e) => e.classList.remove("toured"));
  const el = $(target);
  $("#guide-count").textContent = `Step ${i + 1} of ${TOUR.length}`; $("#guide-title").textContent = title; $("#guide-text").textContent = text;
  $("#guide-back").hidden = i === 0; $("#guide-next").textContent = i === TOUR.length - 1 ? "Finish" : "Next"; $("#guide").hidden = false; $("#guide-next").focus({ preventScroll: true });
  if (!el) return;
  el.classList.add("toured");
  if (!el.closest(".left")) return scrollTo({ top: 0, behavior: "smooth" });
  // keep the highlighted part clear of the tour card; the chart's story is at its bottom, everything else starts at the top
  const r = el.getBoundingClientRect(), above = r.bottom - ($("#guide").getBoundingClientRect().top - 24);
  scrollBy({ top: target === "#chart" ? above : Math.min(above, r.top - 24), behavior: "smooth" });
}
$("#tour").onclick = async () => {
  try { const rec = await api("/api/tour"); stop(); S = fresh(); rec.events.forEach(apply); notice(`Recorded run from ${rec.saved}, shown for the tour.`); step(0); }
  catch (e) { notice(e.message, true); }
};
$("#guide-next").onclick = () => (at === TOUR.length - 1 ? endTour() : step(at + 1));
$("#guide-back").onclick = () => step(at - 1);
$("#guide-close").onclick = endTour;

// ---------- composer
const kind = () => $("input[name=kind]:checked").value;
document.querySelectorAll("input[name=kind]").forEach((r) => (r.onchange = () => { exampleAt = 0; renderComposer(); }));
$("#example").onclick = () => { const x = EXAMPLES[kind()]; $("#text").value = x[exampleAt++ % x.length]; $("#text").focus(); };
$("#composer").onsubmit = async (ev) => {
  ev.preventDefault(); const text = $("#text").value.trim(); if (text.length < 3) return;
  try { await api(`/api/runs/${S.id}/messages`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ kind: kind(), text }) }); S.busy = true; $("#text").value = ""; show("agents"); render(); }
  catch (e) { notice(e.message, true); }
};
function renderComposer() {
  $("#text").placeholder = kind() === "signal" ? "Type it the way a station would send it" : "Ask about any flight, crew or option";
  $("#send").disabled = $("#text").disabled = !S.live || S.busy;
  $("#composer-note").textContent = !S.live ? "Available once a live analysis has finished." : S.busy ? "The agents are working." : "";
}

// ---------- selection and tabs
function show(tab) { document.querySelectorAll("nav button").forEach((b) => { const on = b.dataset.tab === tab; b.setAttribute("aria-selected", on); $("#tab-" + b.dataset.tab).hidden = !on; }); }
document.querySelectorAll("nav button").forEach((b) => (b.onclick = () => show(b.dataset.tab)));
function select(id) { S.selected = S.selected === id ? null : id; if (S.selected) show("flight"); render(); }
document.addEventListener("click", (ev) => {
  const f = ev.target.closest("[data-flight]"), p = ev.target.closest("[data-plan]");
  if (p) { S.preview = S.preview === p.dataset.plan ? null : p.dataset.plan; S.selected = null; render(); if (S.preview) $("#chart").parentElement.scrollIntoView({ behavior: "smooth", block: "start" }); }
  else if (f) { const again = !f.closest("#chart"); if (again) S.selected = null; select(f.dataset.flight); if (again && f.closest(".left")) $("#chart").parentElement.scrollIntoView({ behavior: "smooth", block: "start" }); }
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && at >= 0) endTour();
  else if (ev.key === "Escape") { S.selected = S.preview = null; render(); }
  if ((ev.key === "Enter" || ev.key === " ") && ev.target.matches?.("#chart [data-flight]")) { ev.preventDefault(); select(ev.target.dataset.flight); }
});

// ---------- chart
const view = () => (S.preview && S.plans[S.preview] ? { flights: S.plans[S.preview].flights, totals: S.plans[S.preview].after } : S.cascade);
const look = (r) => ["crew_timeout", "no_aircraft", "no_crew"].includes(r.status) ? "stop" : r.status === "cancelled" ? "cancelled" : r.delay >= 90 ? "d3" : r.delay >= 45 ? "d2" : r.delay >= 15 ? "d1" : "ontime";
function chain(id, fl) {
  const set = new Set([id]); let p = id;
  while ((p = fl[p]?.parent) && !set.has(p)) set.add(p);
  for (let grew = true; grew;) { grew = false; for (const r of Object.values(fl)) if (r.parent && !set.has(r.id) && set.has(r.parent) && (r.parent === id || down.has(r.parent))) { set.add(r.id); down.add(r.id); grew = true; } }
  return set;
}
const down = new Set();
function chart() {
  const W = Math.max(820, $("#chart").clientWidth - 16), L = 74, R = 10, T0 = 330, T1 = 1470, RH = 31, BH = 19;
  const x = (m) => L + ((m - T0) / (T1 - T0)) * (W - L - R);
  const fl = view().flights;
  const windows = {};
  for (const d of S.disruptions) for (const e of d.effects) if (["airport_delay", "airport_closed", "cat3_only"].includes(e.type) && e.end) (windows[e.target] ??= []).push({ ...e, title: d.title });
  const places = Object.keys(windows), top = 26, wh = places.length * 20 + (places.length ? 8 : 0), H = top + wh + net.aircraft.length * RH + 6;
  let s = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="group" aria-label="Flights by aircraft over the day">`;
  for (let h = 6; h <= 24; h += 2) s += `<line class="grid" x1="${x(h * 60)}" x2="${x(h * 60)}" y1="${top - 6}" y2="${H}"/><text class="axis" x="${x(h * 60)}" y="13" text-anchor="middle">${String(h % 24).padStart(2, "0")}:00</text>`;
  places.forEach((p, i) => {
    const y = top + i * 20, from = Math.max(T0, Math.min(...windows[p].map((e) => e.start))), to = Math.max(...windows[p].map((e) => e.end));
    s += `<text x="4" y="${y + 11}">${esc(p)}</text><g data-tip="${esc(windows[p].map((e) => `${e.title}: ${hm(e.start)}–${hm(e.end)}`).filter((v, k, a) => a.indexOf(v) === k).join(" · "))}"><rect class="window" x="${x(from)}" y="${y}" width="${x(to) - x(from)}" height="15" rx="2"/><text x="${x(from) + 5}" y="${y + 11}">${windows[p].some((e) => e.type === "airport_closed") ? "closed" : "restricted"}</text></g>`;
  });
  const row = Object.fromEntries(net.aircraft.map((a, i) => [a.id, top + wh + i * RH]));
  for (const a of net.aircraft) s += `<text x="4" y="${row[a.id] + 17}">${a.id}</text>${a.spare ? `<text class="axis" x="${x(a.spare ? 370 : 0) + 8}" y="${row[a.id] + 17}">spare at ${a.start}</text>` : ""}`;
  down.clear();
  const plan = S.preview && S.plans[S.preview];
  const lit = S.selected ? chain(S.selected, fl) : plan ? new Set(plan.changed.map((c) => c.flight)) : null;
  let links = "";
  for (const f of net.flights) {
    const r = fl[f.id], y = row[r.tail] + 5, c = look(r), dep = r.dep ?? f.std, arr = r.arr ?? f.sta, w = Math.max(6, x(arr) - x(dep) - 2);
    if (r.dep != null && r.delay >= 15) s += `<rect class="ghost" x="${x(f.std)}" y="${y - 2.5}" width="${x(f.sta) - x(f.std) - 2}" height="${BH + 5}" rx="3" ${lit && !lit.has(f.id) ? 'opacity=".2"' : ""}/>`;
    const label = c === "stop" ? "! " + f.id.slice(2) : f.id.slice(2);
    s += `<g class="bar ${lit && !lit.has(f.id) ? "dim" : ""} ${S.selected === f.id ? "sel" : ""}" data-flight="${f.id}" tabindex="0" role="button" aria-label="${f.id} ${f.origin} to ${f.dest}, ${esc(r.status.replace("_", " "))}${r.delay ? `, ${r.delay} minutes late` : ""}"><rect class="b-${c}" x="${x(dep)}" y="${y}" width="${w}" height="${BH}" rx="3"/>${w > 24 ? `<text class="${c === "stop" || c === "d3" ? "on-dark" : ""}" x="${x(dep) + 5}" y="${y + 13}">${w > 62 ? `${label} ${f.dest}` : label}</text>` : ""}<rect class="hit" x="${x(dep)}" y="${y - 5}" width="${w}" height="${RH}"/></g>`;
    if (S.selected && lit.has(f.id) && r.parent && lit.has(r.parent)) {
      const p = fl[r.parent], x1 = x(p.arr) - 2, y1 = row[p.tail] + 5 + BH / 2, x2 = x(dep), y2 = y + BH / 2;
      links += `<path class="chain" d="M${x1} ${y1} C${x1 + 14} ${y1} ${x2 - 14} ${y2} ${x2} ${y2}"/><circle cx="${x2}" cy="${y2}" r="3"/>`;
    }
  }
  s += links + `<line class="now" x1="${x(net.now)}" x2="${x(net.now)}" y1="${top - 6}" y2="${H}"/></svg>`;
  const keep = $("#chart").scrollLeft; $("#chart").innerHTML = s; $("#chart").scrollLeft = keep;
  const pl = plan;
  $("#chart-title").textContent = pl ? `Previewing ${pl.id}: ${pl.label}` : "Today by aircraft";
  $("#chart-foot").innerHTML = pl ? `Highlighted flights differ from today's projection. This is a test; nothing has been changed. <button class="link" data-plan="${pl.id}">Close the preview</button>`
    : S.selected ? `Showing what makes ${S.selected} late and what it makes late in turn. Press Esc to clear.`
    : S.analysed ? "Dashed outlines show the original schedule. Select a flight to trace its chain." : "This is what the status board knows. Select a flight for details.";
}
const tip = $("#tip");
$("#chart").onmousemove = (ev) => {
  const g = ev.target.closest("[data-flight]"), w = ev.target.closest("[data-tip]");
  if (!g && !w) { tip.hidden = true; return; }
  if (w) tip.textContent = w.dataset.tip;
  else { const f = F[g.dataset.flight], r = view().flights[f.id]; tip.innerHTML = `<b>${f.id}</b> ${f.origin} to ${f.dest}, ${f.pax} passengers<br>Scheduled ${hm(f.std)}–${hm(f.sta)}${r.delay ? `<br>Projected ${hm(r.dep)}–${hm(r.arr)}, ${r.delay} min late` : ""}${r.why ? `<br>${esc(r.why)}` : ""}`; }
  tip.hidden = false; tip.style.left = Math.min(ev.clientX + 14, innerWidth - 316) + "px"; tip.style.top = Math.min(ev.clientY + 16, innerHeight - tip.offsetHeight - 8) + "px";
};
$("#chart").onmouseleave = () => (tip.hidden = true);

// ---------- panels
const chips = (ids) => ids.map((i) => `<button class="chip" data-flight="${esc(i)}">${esc(i)}</button>`).join("");
function render() {
  // The board only knows what has been posted to it; knock-ons are ours.
  const board = net.flights.filter((f) => f.board_status !== "on_time").length, t = S.cascade.totals;
  $("#run").disabled = S.busy && S.live; $("#run").textContent = S.busy && S.live ? "Agents working" : S.analysed ? "Analyse again" : "Analyse the day";
  $("#headline").textContent = S.brief && !S.brief.stale ? S.brief.headline : S.analysed ? `The status board shows ${board} problem flights. The agents have found ${t.affected} so far.` : `The status board shows ${board} problem flights out of ${net.flights.length}.`;
  $("#situation").textContent = S.brief ? S.brief.situation : S.analysed ? "Still working. The chart updates as each problem is confirmed."
    : `${net.signals.length} overnight messages from weather, engineering, crew control and stations have not been read against the schedule yet.`;
  $("#figures").innerHTML = S.analysed ? [["Flights affected", num(t.affected), `board: ${board}, ${net.baseline.totals.affected} with knock-ons`], ["Passengers on them", num(t.pax_affected), ""], ["Crews over duty limit", new Set(Object.values(S.cascade.flights).filter((r) => r.status === "crew_timeout").map((r) => r.crew)).size, ""], ["Missed connections", num(t.missed_connections), ""]]
    .map(([k, v, n]) => `<div><dt>${k}</dt><dd>${v}${n ? `<small>${n}</small>` : ""}</dd></div>`).join("") : "";
  chart(); team(); messages(); flight(); priorities(); findings(); disruptions(); renderComposer();
}
function team() {
  $("#team").innerHTML = STAGES.map(([label, ids]) => `<div class="stage"><span>${label}</span>${ids.map((id) => {
    const a = S.agents[id] ?? {}; return `<div class="agent ${a.state ?? ""}"><i class="dot"></i><span class="name">${NAMES[id]}</span><span class="meta" ${a.state === "working" ? `data-since="${a.since}"` : ""}>${a.state === "done" ? Math.round(a.took ?? 0) + "s" : ""}</span>${a.state === "working" ? `<span class="doing">${esc(a.doing)}</span>` : ""}</div>`; }).join("")}</div>`).join("")
    + (S.calls ? `<p class="sub" style="margin:4px 0 14px;font-size:12px">${S.calls} model calls, ${num(S.tokens)} tokens, ${esc(net.model)}</p>` : "");
  const open = document.querySelector("#log details[open]");
  if (!open || S.log.length !== team.n) { $("#log").innerHTML = S.log.map((l) => `<li class="${l.cls}"><time>${Math.floor(l.t / 60)}:${String(Math.floor(l.t % 60)).padStart(2, "0")}</time>${l.html}</li>`).join("") || `<li>Nothing yet. Start an analysis to see the agents work.</li>`; team.n = S.log.length; }
}
setInterval(() => { if (!S?.live || !S.busy) return; const now = S.t + (Date.now() - (S.clock ?? Date.now())) / 1000; document.querySelectorAll("[data-since]").forEach((e) => (e.textContent = Math.max(0, Math.round(now - e.dataset.since)) + "s")); }, 1000);
function messages() {
  const use = {}; S.disruptions.forEach((d) => d.evidence.forEach((i) => (use[i] ??= []).push(d.title)));
  $("#tab-messages").innerHTML = S.signals.map((m) => `<div class="msg"><div class="src"><span>${esc(m.source)}</span><span>${esc(m.id)}, ${esc(m.time)}</span></div><div class="body">${esc(m.text)}</div>${use[m.id] ? `<div class="use"><b>Used:</b> ${esc(use[m.id].join("; "))}</div>` : S.dismissed[m.id] ? `<div class="use no">Ruled out: ${esc(S.dismissed[m.id])}</div>` : ""}</div>`).join("");
}
function flight() {
  const el = $("#tab-flight"); if (!S.selected) { el.innerHTML = `<p class="sub">Select a flight on the chart to see why it is late and what depends on it.</p>`; return; }
  const v = view(), f = F[S.selected], r = v.flights[f.id], up = []; let p = r;
  while ((p = v.flights[p?.parent])) up.unshift(p.id);
  const kids = [...down], conn = net.connections.filter((c) => c.to === f.id || c.from === f.id), missed = S.cascade.missed.filter((c) => c.to === f.id || c.from === f.id);
  el.innerHTML = `<h3>${f.id}, ${esc(net.airports[f.origin].name)} to ${esc(net.airports[f.dest].name)}</h3><p>${esc(r.why || "Running to schedule.")}</p>
  <table><tr><td>Scheduled</td><td>${hm(f.std)} to ${hm(f.sta)}</td></tr><tr><td>Projected</td><td>${r.dep == null ? "Not flying" : `${hm(r.dep)} to ${hm(r.arr)}${r.delay ? `, ${r.delay} min late` : ""}`}</td></tr>
  <tr><td>Status board says</td><td>${f.board_status.replace("_", " ")}${f.board_delay ? `, ${f.board_delay} min` : ""}</td></tr><tr><td>Aircraft</td><td>${r.tail}, ${f.type}</td></tr>
  <tr><td>Crew</td><td>${esc(r.crew)}${r.duty ? `, on duty ${Math.floor(r.duty / 60)}h ${r.duty % 60}m of ${r.duty_limit / 60}h` : ""}</td></tr><tr><td>Passengers</td><td>${f.pax} of ${f.seats} seats</td></tr>
  <tr><td>Connecting</td><td>${conn.reduce((n, c) => n + c.pax, 0)}${missed.length ? `, ${missed.reduce((n, c) => n + c.pax, 0)} miss their connection` : ""}</td></tr></table>
  ${r.roots.length ? `<h4>Root cause</h4><ol>${r.roots.map((i) => `<li>${esc(S.disruptions.find((d) => d.id === i)?.title ?? i)}</li>`).join("")}</ol>` : ""}
  ${up.length ? `<h4>Late because of</h4>${chips(up)}` : ""}${kids.length ? `<h4>Makes late</h4>${chips(kids)}` : ""}`;
}
function delta(p) {
  const d = (k, label) => { const n = p.after[k] - p.before[k]; return n ? `<span>${label} ${num(p.before[k])} → ${num(p.after[k])}</span>` : ""; };
  return d("delay_minutes", "Total delay min") + d("affected", "Flights affected") + d("crew_timeouts", "Flights over crew limit") + d("blocked", "Flights that cannot operate") + d("missed_connections", "Missed connections") || "<span>No measurable change</span>";
}
function priorities() {
  $("#priorities-section").hidden = !S.priorities.length;
  const byPax = net.flights.filter((f) => S.cascade.flights[f.id].status !== "on_time").sort((a, b) => b.pax - a.pax).map((f) => f.id);
  $("#priorities").innerHTML = S.priorities.map((p, i) => {
    const f = F[p.flight], r = S.cascade.flights[p.flight], n = byPax.indexOf(p.flight) + 1;
    return `<article class="prio"><div class="rank">${i + 1}</div><div><button class="fl" data-flight="${f.id}">${f.id}</button><div class="facts">${f.origin} to ${f.dest}, ${hm(f.std)}<br>${r.delay ? `${r.delay} min late` : esc(r.status.replace("_", " "))}, ${f.pax} pax<br>${n ? `${n} of ${byPax.length} by passenger count<br>` : ""}<span class="tier ${p.tier}">${p.tier}</span></div></div>
    <div><h3>${esc(p.decision)}</h3><p><b>Decide by ${esc(p.decide_by)}.</b> ${esc(p.why)}</p><ul class="choices">${p.choices.map((c) => { const pl = S.plans[c.plan_id]; return `<li><b>${esc(c.action)}</b> <span class="cost">${esc(c.tradeoff)}</span>${pl ? `<div class="sim">${delta(pl)}<button class="link" data-plan="${pl.id}">${S.preview === pl.id ? "Close preview" : "Preview on chart"}</button></div>` : `<div class="untested">Not simulated</div>`}</li>`; }).join("")}</ul></div></article>`; }).join("");
}
function findings() {
  const e = Object.values(S.assessments); $("#findings-section").hidden = !e.length;
  $("#findings").innerHTML = e.map((a) => `<div><h3>${NAMES[a.agent]}</h3><p>${esc(a.headline)}</p>${a.findings.map((x) => `<div class="finding"><b>${esc(x.headline)}</b><p>${esc(x.detail)}</p>${chips(x.flights)}</div>`).join("")}</div>`).join("");
}
function disruptions() {
  $("#disruptions-section").hidden = !S.disruptions.length;
  const sig = Object.fromEntries(S.signals.map((m) => [m.id, m]));
  const hits = (id) => Object.values(S.cascade.flights).filter((r) => r.roots.includes(id)).length;
  $("#disruptions").innerHTML = S.disruptions.map((d) => `<div class="dis"><div><h3>${esc(d.title)}</h3><p>${hits(d.id)} flights affected. Confidence ${Math.round(d.confidence * 100)}%.</p><p>${esc(d.reasoning)}</p></div><div>${d.evidence.map((i) => `<div class="quote"><span>${esc(sig[i]?.source)}:</span> ${esc(sig[i]?.text)}</div>`).join("")}</div></div>`).join("");
  $("#score").innerHTML = S.score ? `<h3>Checked against the scenario's answer key: ${S.score.found} of ${S.score.total} problems found, ${S.score.false_alarms.length} false alarms</h3><ul>${S.score.expected.map((x) => `<li>${x.found ? "✓" : "✗ Missed:"} ${esc(x.label)}</li>`).join("")}${S.score.false_alarms.map((x) => `<li>False alarm: ${esc(x)}</li>`).join("")}</ul>` : "";
}

(async () => {
  try {
    net = await api("/api/network"); F = Object.fromEntries(net.flights.map((f) => [f.id, f])); S = fresh();
    render(); loadRecordings();
    const { id } = await api("/api/live"); if (id) { follow(id); render(); }
    addEventListener("resize", () => chart());
  } catch (e) { notice(`Could not load the operation: ${e.message}`, true); }
})();

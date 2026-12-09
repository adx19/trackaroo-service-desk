// Service desk cockpit: polls the agent's in-memory queue, shows one ticket at a time.
// User text is only ever inserted with textContent.

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const POLL_MS = 3000;
const METER_N = 20;
const TZ = "Asia/Kolkata";

const fmtTime = new Intl.DateTimeFormat("en-IN", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const fmtDay = new Intl.DateTimeFormat("en-IN", { timeZone: TZ, weekday: "short", day: "numeric", month: "short" });
const fmtNum = new Intl.NumberFormat("en-IN");
const fmtSec = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1, minimumFractionDigits: 1 });

// every value the ticket can hold, in words a service advisor uses
const WORDS = {
  service_booking: "Book a service", reschedule: "Change a booking", cancel: "Cancel a booking",
  pickup_drop: "Pickup or drop-off", status_query: "Asking for an update", payment_query: "Bill or payment question",
  insurance_renewal: "Insurance renewal", complaint: "Complaint", other: "Other",
  periodic_service: "Regular service", brakes: "Brakes", ac: "AC", engine: "Engine", electrical: "Electrical",
  battery: "Battery", tyres: "Tyres", body_paint: "Body or paint", noise_vibration: "Noise or vibration", none: "None",
  positive: "Happy", neutral: "Calm", frustrated: "Annoyed", angry: "Angry",
  low: "Low", medium: "Medium", high: "High",
  new_car: "New car", exchange: "Trade in their car", accessories: "Accessories", extended_warranty: "Extended warranty",
  awaiting_customer: "Waiting on customer", not_needed: "No booking needed", booked: "Booked",
  morning: "morning", afternoon: "afternoon", evening: "evening",
};
// why the agent left a ticket to a person (trace.needs_human_because), in plain words
const HUMAN = [
  [/^LLM unavailable/, "the AI could not be reached, so some details are missing"],
  [/^slot asked/, "the customer wants a visit, but the day or time is unclear"],
  [/^vehicle ambiguous/, "the customer has more than one car and did not say which"],
  [/^customer lookup/, "the customer records did not answer"],
  [/^booking tool failed/, "the booking calendar did not answer"],
  [/^low confidence/, "the AI was not sure it understood the chat"],
];
const humanWords = (x) => HUMAN.find(([re]) => re.test(x))?.[1] ?? x;
const TOOLS = { "/customer_lookup": "Find the customer", "/slot_availability": "Check the calendar", "/create_ticket": "Save the ticket" };
const result = (st) => (st === 200 ? "OK" : st === 404 ? "Not found" : st === 409 ? "Slot taken" : typeof st === "number" && st < 500 ? `Refused (${st})` : `Failed (${st}), tried again`);
const ESC = { angry: "Angry customer", legal_threat: "Legal threat", safety_risk: "Safety risk" };
const escWord = (v) => ESC[v] ?? word(v);
const word = (v) => (v == null ? "" : WORDS[v] ?? String(v).replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase()));
const HL = {
  slot: { tag: "date", field: "Date and time" },
  esc: { tag: "urgent", field: "Urgent problem" },
  lead: { tag: "wants to buy", field: "Wants to buy" },
  inj: { tag: "suspicious", field: "Suspicious text" },
  veh: { tag: "car", field: "Car" },
};
const FILTERS = {
  all: () => true,
  needs: (r) => !r.handover?.on && (r.ticket.needs_human || r.ticket.escalation?.escalate),
  booked: (r) => r.ticket.booking?.status === "booked",
  awaiting: (r) => r.ticket.booking?.status === "awaiting_customer",
  mine: (r) => !!r.handover?.on,
};

const state = { rows: [], sig: "", selected: null, detail: null, filter: "all", q: "", samples: null, seen: new Set(), first: true };

/* ---------- data ---------- */
async function api(path, opts) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j); } catch {}
    const e = new Error(msg);
    e.status = r.status;
    throw e;
  }
  return r.json();
}

async function poll() {
  try {
    const rows = await api("/api/tickets");
    const sig = JSON.stringify(rows.map((r) => [r.ticket.thread_id, r.handover?.on, r.received_at]));
    if (sig !== state.sig) {
      const fresh = rows.filter((r) => !state.seen.has(r.ticket.thread_id));
      rows.forEach((r) => state.seen.add(r.ticket.thread_id));
      if (!state.first && fresh.length) announce(`${fresh.length} new ticket${fresh.length > 1 ? "s" : ""}: ${fresh.map((r) => r.ticket.thread_id).join(", ")}`);
      state.rows = rows;
      state.sig = sig;
      renderQueue();
      renderMeter();
      if (state.first && state.selected) select(state.selected, { push: false });
      state.first = false;
    }
  } catch {
    /* the agent restarted or the network dropped: keep the last view, try again next tick */
  }
}

/* ---------- queue ---------- */
function visibleRows() {
  const q = state.q.trim().toLowerCase();
  return state.rows.filter(FILTERS[state.filter]).filter((r) => {
    if (!q) return true;
    const t = r.ticket;
    return [t.thread_id, t.customer_id, word(t.intent), t.vehicle?.model, t.vehicle?.reg_number, t.booking?.slot_id]
      .filter(Boolean).join(" ").toLowerCase().includes(q);
  });
}

function tag(text, cls = "") {
  const s = document.createElement("span");
  s.className = `tag ${cls}`;
  s.textContent = text;
  return s;
}

function ticketTags(t, handover) {
  const out = [];
  if (handover?.on) out.push(tag("Yours", "tag-accent"));
  if (t.escalation?.escalate) out.push(tag(escWord(t.escalation.reason), "tag-crit"));
  else if (t.needs_human) out.push(tag("Needs you", "tag-warn"));
  const u = t.urgency;
  if (u) out.push(tag(`${word(u)} urgency`, u === "high" ? "tag-crit" : u === "medium" ? "tag-warn" : ""));
  const b = t.booking?.status;
  if (b === "booked") out.push(tag(t.requested_slot ? `Booked ${slotWords(t.requested_slot)}` : "Booked", "tag-good"));
  if (b === "awaiting_customer") out.push(tag("Waiting on customer", "tag-warn"));
  if (t.sales_lead?.is_lead) out.push(tag(`Wants: ${word(t.sales_lead.interest).toLowerCase()}`, "tag-lead"));
  if (t.injection_detected) out.push(tag("Suspicious text ignored", "tag-inj"));
  return out;
}

function renderQueue() {
  const list = $("#queue");
  const rows = visibleRows();
  list.replaceChildren(...rows.map((r) => {
    const t = r.ticket;
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button";
    b.className = "row";
    b.dataset.id = t.thread_id;
    if (t.thread_id === state.selected) b.setAttribute("aria-current", "true");
    const top = document.createElement("span");
    top.className = "row-top";
    const id = document.createElement("span"); id.className = "row-id"; id.translate = false; id.textContent = t.thread_id;
    const intent = document.createElement("span"); intent.className = "row-intent"; intent.textContent = word(t.intent);
    const time = document.createElement("span"); time.className = "row-time";
    time.textContent = r.received_at ? fmtTime.format(new Date(r.received_at)) : "";
    top.append(id, intent, time);
    const sub = document.createElement("span");
    sub.className = "row-sub";
    sub.textContent = [t.vehicle?.model, t.vehicle?.reg_number, t.customer_id ? null : "New customer"].filter(Boolean).join(" · ") || "Car not named";
    const tags = document.createElement("span");
    tags.className = "tags";
    tags.append(...ticketTags(t, r.handover));
    b.append(top, sub, tags);
    b.addEventListener("click", () => select(t.thread_id));
    li.append(b);
    return li;
  }));
  $("#queue-count").textContent = fmtNum.format(state.rows.length);
  $("#queue-empty").hidden = rows.length > 0;
  // no tickets at all: the getting-started steps; tickets hidden by a filter or search: say how to see them
  $("#start-steps").hidden = state.rows.length > 0;
  $("#filter-empty").hidden = state.rows.length === 0;
  $("#thread-empty-title").textContent = state.rows.length ? "Open a ticket from the list" : "No tickets yet: start with Add a customer chat";
  for (const btn of $$(".filters [data-filter]")) {
    const n = btn.querySelector("[data-n]");
    if (n) n.textContent = fmtNum.format(state.rows.filter(FILTERS[btn.dataset.filter]).length);
  }
}

/* ---------- meter ---------- */
function renderMeter() {
  const rows = state.rows.slice(0, METER_N);
  const avg = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
  const calls = avg(rows.map((r) => r.ticket.usage?.llm_calls ?? 0));
  const tokens = avg(rows.map((r) => (r.ticket.usage?.prompt_tokens ?? 0) + (r.ticket.usage?.completion_tokens ?? 0)));
  const lat = rows.map((r) => r.latency_ms).filter((x) => typeof x === "number");
  const med = lat.length ? [...lat].sort((a, b) => a - b)[Math.floor((lat.length - 1) / 2)] : null;
  setStat("#stat-calls", calls == null ? "–" : calls.toFixed(2), calls, 3, 4);
  setStat("#stat-tokens", tokens == null ? "–" : fmtNum.format(Math.round(tokens)), tokens, 4000, 5000);
  $("#stat-latency [data-v]").textContent = med == null ? "–" : `${fmtSec.format(med / 1000)} s`;
  const cached = rows.filter((r) => r.from_cache).length;
  const note = $("#cache-note");
  note.hidden = !cached;
  note.textContent = `${cached} of ${rows.length} reused a saved answer (no AI call)`;
  drawSpark(rows.slice().reverse());
}

function setStat(sel, text, value, target, scale) {
  const el = $(sel);
  $("[data-v]", el).textContent = text;
  const bar = $(".bar", el);
  $("[data-bar]", el).style.width = `${Math.min(100, ((value ?? 0) / scale) * 100)}%`;
  $(".bar-limit", el).style.cssText = `position:absolute;top:0;bottom:0;left:${(target / scale) * 100}%;width:2px;background:var(--bg)`;
  bar.toggleAttribute("data-over", value != null && value > target);
}

function drawSpark(rows) {
  const svg = $(".spark");
  const pts = rows.filter((r) => typeof r.latency_ms === "number");
  const path = $("[data-line]", svg);
  if (pts.length < 2) { path.setAttribute("d", ""); return; }
  const max = Math.max(...pts.map((r) => r.latency_ms), 1000);
  const xy = pts.map((r, i) => [(i / (pts.length - 1)) * 160, 26 - (r.latency_ms / max) * 24]);
  path.setAttribute("d", xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(""));
  svg.onpointermove = (e) => {
    const box = svg.getBoundingClientRect();
    const i = Math.round(((e.clientX - box.left) / box.width) * (pts.length - 1));
    const p = pts[Math.max(0, Math.min(pts.length - 1, i))];
    const [x, y] = xy[pts.indexOf(p)];
    const dot = $("[data-dot]", svg);
    dot.setAttribute("cx", x); dot.setAttribute("cy", y);
    const tip = $(".spark-tip");
    tip.hidden = false;
    tip.textContent = `${p.ticket.thread_id} · ${fmtSec.format(p.latency_ms / 1000)} s${p.from_cache ? " · saved answer" : ""}`;
  };
  svg.onpointerleave = () => { $(".spark-tip").hidden = true; $("[data-dot]", svg).setAttribute("cx", -10); };
}

/* ---------- one ticket ---------- */
async function select(id, { push = true } = {}) {
  state.selected = id;
  $$(".row").forEach((b) => (b.dataset.id === id ? b.setAttribute("aria-current", "true") : b.removeAttribute("aria-current")));
  document.querySelector(`.row[data-id="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "nearest" });
  if (push) syncUrl();
  try {
    state.detail = await api(`/api/tickets/${encodeURIComponent(id)}`);
  } catch {
    state.detail = null;
  }
  renderDetail();
}

function quotesFor(d) {
  const ev = d.trace?.evidence ?? {};
  const list = (v) => (Array.isArray(v) ? v : v ? [v] : []).filter((s) => typeof s === "string" && s.trim().length >= 3);
  const t = d.ticket;
  const all = [
    ...list(ev.slot).map((q) => ({ type: "slot", q })),
    ...list(ev.escalation).concat(list(ev.rules)).map((q) => ({ type: "esc", q })),
    ...list(ev.lead).map((q) => ({ type: "lead", q })),
    ...list(ev.injection).map((q) => ({ type: "inj", q })),
    ...list(t.vehicle?.model).flatMap((q) => [q, q.split(" ").slice(1).join(" ")]).filter(Boolean).map((q) => ({ type: "veh", q })),
    ...list(t.vehicle?.reg_number).map((q) => ({ type: "veh", q, reg: true })),
  ];
  // a rule hit inside the model's own quote is the same evidence: keep the longer one
  const low = (x) => x.q.toLowerCase();
  return all.filter((a, i) => a.type === "veh" || !all.some((b, j) => j !== i && b.type === a.type &&
    (low(b) === low(a) ? j < i : low(b).includes(low(a)))));
}

function quoteRegex(q, reg) {
  const clean = q.trim().replace(/^["'“”‘’]+|["'“”‘’.…]+$/g, "");
  if (reg) return new RegExp(clean.replace(/\s|-/g, "").split("").map((c) => c.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("[\\s-]?"), "iu");
  const esc = clean.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+");
  return new RegExp(esc, "iu");
}

function markText(text, quotes) {
  const ranges = [];
  for (const { type, q, reg } of quotes) {
    let m;
    try { m = quoteRegex(q, reg).exec(text); } catch { m = null; }
    if (!m) continue;
    const r = { start: m.index, end: m.index + m[0].length, type };
    if (!ranges.some((o) => r.start < o.end && o.start < r.end)) ranges.push(r);
  }
  ranges.sort((a, b) => a.start - b.start);
  const frag = document.createDocumentFragment();
  let at = 0;
  for (const r of ranges) {
    frag.append(text.slice(at, r.start));
    const mk = document.createElement("mark");
    mk.className = `hl hl-${r.type}`;
    mk.dataset.tag = HL[r.type].tag;
    mk.dataset.type = r.type;
    mk.title = `${HL[r.type].field}: AutoConnect used these words`;
    mk.textContent = text.slice(r.start, r.end);
    frag.append(mk);
    at = r.end;
  }
  frag.append(text.slice(at));
  return frag;
}

function renderDetail() {
  const d = state.detail;
  $("#thread-empty").hidden = !!d;
  $("#thread-body").hidden = !d;
  $("#ticket-empty").hidden = !!d;
  $("#ticket-body").hidden = !d;
  if (!d) return;
  const t = d.ticket;
  const th = d.thread;

  $("#thread-title").textContent = `${t.thread_id} · ${word(t.intent)}`;
  const channels = [...new Set(th.messages.map((m) => (m.channel === "whatsapp" ? "WhatsApp" : m.channel.toUpperCase())))];
  $("#thread-meta").textContent = [
    `${th.messages.length} message${th.messages.length === 1 ? "" : "s"}`,
    channels.join(" and "),
    th.now ? `last read ${fmtDay.format(new Date(th.now))}, ${fmtTime.format(new Date(th.now))}` : "",
  ].filter(Boolean).join(" · ");

  const quotes = quotesFor(d);
  $("#messages").replaceChildren(...th.messages.map((m) => {
    const li = document.createElement("li");
    li.className = `msg msg-${m.sender === "customer" ? "customer" : "dealer"}`;
    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const who = document.createElement("span");
    who.className = "msg-kind";
    who.textContent = m.sender === "customer" ? "Customer" : m.sender === "dealer" ? "Sharma Motors" : word(m.sender);
    const when = document.createElement("span");
    when.textContent = m.ts ? `${fmtDay.format(new Date(m.ts))}, ${fmtTime.format(new Date(m.ts))}` : "";
    const via = document.createElement("span");
    via.textContent = [m.channel === "whatsapp" ? "WhatsApp" : String(m.channel ?? "").toUpperCase(),
      m.type === "voice_note_transcript" ? "voice note" : m.type === "forwarded" ? "forwarded" : ""].filter(Boolean).join(", ");
    meta.append(who, when, via);
    const body = document.createElement("p");
    body.className = "msg-text";
    body.append(m.sender === "customer" ? markText(m.text, quotes) :markText(m.text, quotes.filter((q) => q.type === "veh")));
    li.append(meta, body);
    return li;
  }));
  applyLegend();

  renderVerdict(d);
  const ho = $("#handover");
  const on = !!d.handover?.on;
  ho.setAttribute("aria-pressed", String(on));
  ho.firstChild.textContent = on ? "Give back to AutoConnect " : "Take over this ticket ";
  renderFields(t);
  renderWhy(d, quotes);
}

function renderVerdict(d) {
  const t = d.ticket;
  const v = $("#verdict");
  // what happened, and the one thing the advisor should do next
  let tone = "", title = "", sub = "", next = "";
  const slot = t.requested_slot ? slotWords(t.requested_slot) : "";
  if (d.handover?.on) { title = "You are handling this"; sub = "AutoConnect stepped back."; next = "Reply to the customer yourself. Press Give back when you are done."; }
  else if (t.escalation?.escalate) { tone = "crit"; title = `Urgent: ${escWord(t.escalation.reason).toLowerCase()}`; sub = "Nothing else on this ticket matters until this is handled."; next = "Call the customer now."; }
  else if (t.needs_human) { tone = "warn"; title = "Needs you"; sub = `Why: ${(d.trace?.needs_human_because ?? []).map(humanWords).join("; ") || "the AI was not sure"}.`; next = "Read the chat and ask the customer for what is missing."; }
  else if (t.booking?.status === "booked") { tone = "good"; title = `Booked: ${slot}`; sub = `Booking ${t.booking.slot_id}.`; next = "Send the customer a confirmation."; }
  else if (t.booking?.status === "awaiting_customer") { tone = "warn"; title = "Waiting on the customer"; sub = slot ? `They asked for ${slot}, but ${noteWords(d.trace?.booking_note)}.` : "They did not give a day and time."; next = slot ? "Ask the customer for another day or time." : "Ask the customer when they want to come in."; }
  else { title = word(t.intent); sub = "No booking needed."; next = "Reply to the customer."; }
  const a = document.createElement("span"); a.className = "verdict-title"; a.textContent = title;
  const b = document.createElement("span"); b.className = "verdict-sub"; b.textContent = sub;
  const c = document.createElement("span"); c.className = "verdict-next";
  const k = document.createElement("b"); k.textContent = "Next: ";
  c.append(k, next);
  v.dataset.tone = tone;
  v.replaceChildren(a, b, c);
}

function slotWords(s) {
  return `${fmtDay.format(new Date(`${s.date}T12:00:00+05:30`))}, ${word(s.window)}`;
}

function noteWords(note) {
  if (note?.startsWith("create_ticket")) return "saving the booking failed";
  return ({ slot_full: "that time is full", closed_or_out_of_range: "the workshop is closed that day or it is outside the booking calendar", no_slots: "there is no free time that day", slot_full_conflict: "that time filled up while booking", "slot_availability unavailable": "the booking calendar did not answer" })[note] ?? (note ? word(note).toLowerCase() : "it is not booked");
}

function renderFields(t) {
  const rows = [
    ["What they want", word(t.intent)],
    ["Car problem", t.issue_category === "none" ? "None mentioned" : word(t.issue_category)],
    ["How urgent", t.urgency ? tag(word(t.urgency), t.urgency === "high" ? "tag-crit" : t.urgency === "medium" ? "tag-warn" : "") : "–"],
    ["Mood", word(t.mood), "esc"],
    ["Customer", t.customer_id ? labelled("Known customer ", t.customer_id) : "New customer (not in our records)"],
    ["Car", [t.vehicle?.model, t.vehicle?.reg_number].filter(Boolean).join(" · ") || "Not named", "veh"],
    ["Day and time", t.requested_slot ? slotWords(t.requested_slot) : "None given", "slot"],
    ["Booking", [word(t.booking?.status), t.booking?.slot_id ? `booking ${t.booking.slot_id}` : "", t.booking?.ticket_id ? `ticket ${t.booking.ticket_id}` : ""].filter(Boolean).join(" · ")],
    ["Urgent problem", t.escalation?.escalate ? tag(escWord(t.escalation.reason), "tag-crit") : "No", "esc"],
    ["Wants to buy", t.sales_lead?.is_lead ? tag(word(t.sales_lead.interest), "tag-lead") : "No", "lead"],
    ["Suspicious text", t.injection_detected ? tag("Found and ignored", "tag-inj") : "None", "inj"],
  ];
  $("#fields").replaceChildren(...rows.flatMap(([k, v, hl]) => {
    const dt = document.createElement("dt"); dt.textContent = k;
    const dd = document.createElement("dd");
    dd.append(v);
    if (hl && document.querySelector(`#messages .hl-${hl}`)) {
      const w = document.createElement("button");
      w.type = "button"; w.className = "why-link"; w.textContent = "Why?";
      w.setAttribute("aria-label", `Why? ${k}: show the words in the chat`);
      w.addEventListener("click", () => flash(hl));
      dd.append(w);
    }
    return [dt, dd];
  }));
}

function labelled(label, code) {
  const s = document.createElement("span"); s.append(label, mono(code)); return s;
}

function mono(text) {
  const s = document.createElement("span"); s.className = "mono"; s.textContent = text; s.translate = false; return s;
}

function renderWhy(d, quotes) {
  const body = $("#why-body");
  const groups = [];
  const t = d.trace ?? {};

  const used = quotes.filter((q) => q.type !== "veh" && $(`#messages .hl-${q.type}`));
  if (used.length) {
    const ul = document.createElement("ul"); ul.className = "quotes";
    for (const q of used) {
      const li = document.createElement("li");
      const b = document.createElement("button");
      b.type = "button"; b.className = "quote"; b.style.setProperty("--c", `var(--hl-${q.type})`);
      const small = document.createElement("small"); small.textContent = HL[q.type].field;
      b.append(small, `“${q.q}”`);
      b.addEventListener("click", () => flash(q.type));
      li.append(b); ul.append(li);
    }
    groups.push(group("The customer’s own words", ul));
  }

  const r = t.rules ?? {};
  const fired = [
    ...(r.legal ?? []).map((x) => `Legal words: “${x}”`),
    ...(r.safety ?? []).map((x) => `Safety words: “${x}”`),
    ...(r.injection ?? []).map((x) => `Text giving orders to the AI, ignored: “${x}”`),
    r.caps ? "Typed in capital letters (shouting)" : "",
    r.prior_booking ? "The customer already had a booking" : "",
  ].filter(Boolean);
  if (fired.length) groups.push(group("Warning words found", plainList(fired)));

  const notes = (t.needs_human_because ?? []).map((x) => `${humanWords(x).replace(/^./, (c) => c.toUpperCase())}.`);
  if (t.booking_note) notes.push(`Not booked: ${noteWords(t.booking_note)}.`);
  if (notes.length) groups.push(group("Why it was not finished", plainList(notes)));

  const calls = t.tool_calls ?? [];
  if (calls.length) {
    const table = document.createElement("table"); table.className = "calls";
    const head = document.createElement("tr");
    for (const h of ["Step", "Result", "Try", "Time"]) { const th = document.createElement("th"); th.textContent = h; th.scope = "col"; head.append(th); }
    const thead = document.createElement("thead"); thead.append(head);
    const tb = document.createElement("tbody");
    for (const c of calls) {
      const tr = document.createElement("tr");
      if (typeof c.status !== "number" || c.status >= 500) tr.className = "retry";
      for (const v of [TOOLS[c.path] ?? c.path, result(c.status), String(c.attempt), `${fmtSec.format(c.ms / 1000)} s`]) {
        const td = document.createElement("td"); td.textContent = v; tr.append(td);
      }
      tr.firstChild.title = `${c.method} ${c.path}`;
      tb.append(tr);
    }
    table.append(thead, tb);
    groups.push(group("What AutoConnect checked, in order", table));
  }

  const u = d.ticket.usage ?? {};
  const usage = document.createElement("div"); usage.className = "usage";
  for (const [v, k] of [
    [fmtNum.format(u.llm_calls ?? 0), t.llm?.from_cache ? "AI calls (saved answer reused)" : "AI calls"],
    [fmtNum.format((u.prompt_tokens ?? 0) + (u.completion_tokens ?? 0)), "tokens (AI text)"],
    [`${fmtSec.format((t.latency_ms ?? 0) / 1000)} s`, "time taken"],
  ]) { const box = document.createElement("div"); const b = document.createElement("b"); b.textContent = v; const s = document.createElement("span"); s.textContent = k; box.append(b, s); usage.append(box); }
  groups.push(group("Cost of this ticket", usage));

  // the agent's own notes are for developers: folded away
  if (t.flags?.length) {
    const det = document.createElement("details"); det.className = "tech";
    const sum = document.createElement("summary"); sum.textContent = "Technical notes (for developers)";
    det.append(sum, plainList(t.flags));
    groups.push(det);
  }

  body.replaceChildren(...groups);
}

function group(title, content) {
  const s = document.createElement("div"); s.className = "why-group";
  const h = document.createElement("h4"); h.textContent = title;
  s.append(h, content);
  return s;
}

function plainList(items) {
  const ul = document.createElement("ul"); ul.className = "plain-list";
  ul.append(...items.map((x) => { const li = document.createElement("li"); li.textContent = x; return li; }));
  return ul;
}

function flash(type) {
  const box = $(`.legend [data-hl="${type}"]`);
  if (box && !box.checked) { box.checked = true; applyLegend(); }
  const marks = $$(`#messages .hl-${type}`);
  if (!marks.length) return;
  marks[0].scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  for (const m of marks) m.classList.remove("flash");
  requestAnimationFrame(() => requestAnimationFrame(() => marks.forEach((m) => m.classList.add("flash"))));
}

function applyLegend() {
  const msgs = $("#messages");
  for (const box of $$(".legend input")) msgs.classList.toggle(`hide-${box.dataset.hl}`, !box.checked);
}

/* ---------- handover ---------- */
async function toggleHandover() {
  const d = state.detail;
  if (!d) return;
  const on = !d.handover?.on;
  const btn = $("#handover");
  btn.disabled = true;
  try {
    const res = await api(`/api/tickets/${encodeURIComponent(d.ticket.thread_id)}/handover`, { method: "POST", body: JSON.stringify({ on }) });
    d.handover = res.handover;
    const row = state.rows.find((r) => r.ticket.thread_id === d.ticket.thread_id);
    if (row) row.handover = res.handover;
    announce(on ? `You are handling ${d.ticket.thread_id}. Press H to give it back.` : `${d.ticket.thread_id} is back with AutoConnect.`);
    renderDetail();
    renderQueue();
  } catch (e) {
    announce(`That did not work (${e.message}). Try again.`);
  } finally {
    btn.disabled = false;
  }
}

/* ---------- process dialog ---------- */
async function openProcess() {
  const dlg = $("#process");
  $("#process-error").hidden = true;
  dlg.showModal();
  showDemoQuota();
  if (!state.samples) {
    const sel = $("#sample");
    sel.replaceChildren(new Option("Loading sample chats…", ""));
    try {
      state.samples = await api("/api/samples");
      sel.replaceChildren(...state.samples.map((s) => new Option(`Chat ${s.thread_id} · ${s.messages} message${s.messages === 1 ? "" : "s"}`, s.thread_id)));
      sel.value = state.samples.find((s) => s.thread_id === "D044")?.thread_id ?? state.samples[0]?.thread_id ?? "";
    } catch (e) {
      sel.replaceChildren(new Option("No sample chats available", ""));
    }
  }
  showPreview();
  $("#sample").focus();
}

async function showDemoQuota() {
  const el = $("#demo-quota");
  try {
    const d = await api("/api/demo");
    el.hidden = !d.public_demo;
    if (d.public_demo) {
      el.textContent = `This is a public demo: chats already in the list open at once. New chats left today: ${d.left_today} of ${d.day_limit} (up to ${d.hour_limit} an hour each).`;
    }
  } catch { el.hidden = true; }
}

function showPreview() {
  const s = state.samples?.find((x) => x.thread_id === $("#sample").value);
  $("#sample-preview").textContent = s ? `“${s.preview}${s.preview.length >= 90 ? "…" : ""}”` : "";
}

async function submitProcess(e) {
  e.preventDefault();
  const err = $("#process-error");
  err.hidden = true;
  const go = $("#process-go");
  let thread;
  const pasted = $("#paste").value.trim();
  try {
    if (pasted) {
      try { thread = JSON.parse(pasted); } catch (x) { throw new Error(`That is not valid JSON (${x.message}). Fix it, or clear the box to use a sample chat.`); }
    } else {
      const id = $("#sample").value;
      if (!id) throw new Error("Pick a sample chat, or paste one.");
      thread = await api(`/api/samples/${encodeURIComponent(id)}`);
    }
    go.disabled = true;
    go.textContent = "Reading the chat…";
    const ticket = await api("/process", { method: "POST", body: JSON.stringify(thread) });
    $("#process").close();
    await poll();
    state.filter = "all";
    setFilterButtons();
    renderQueue();
    await select(ticket.thread_id);
    announce(`Ticket ready for chat ${ticket.thread_id}: ${word(ticket.intent)}.`);
  } catch (x) {
    const plain = x.message.startsWith("That") || x.message.startsWith("Pick") || x.status === 429 || x.status === 413;
    err.textContent = plain ? x.message : `AutoConnect could not read this chat (${x.message}). Check it and try again.`;
    err.hidden = false;
  } finally {
    go.disabled = false;
    go.textContent = "Make the ticket";
    showDemoQuota();
  }
}

/* ---------- state in the URL, filters, keys ---------- */
function syncUrl() {
  const u = new URL(location.href);
  state.selected ? u.searchParams.set("t", state.selected) : u.searchParams.delete("t");
  state.filter !== "all" ? u.searchParams.set("f", state.filter) : u.searchParams.delete("f");
  state.q ? u.searchParams.set("q", state.q) : u.searchParams.delete("q");
  history.replaceState(null, "", u);
}

function setFilterButtons() {
  for (const b of $$(".filters [data-filter]")) b.setAttribute("aria-selected", String(b.dataset.filter === state.filter));
}

function setFilter(f) {
  state.filter = f;
  setFilterButtons();
  renderQueue();
  syncUrl();
}

function move(step) {
  const rows = visibleRows();
  if (!rows.length) return;
  const i = rows.findIndex((r) => r.ticket.thread_id === state.selected);
  const next = rows[Math.max(0, Math.min(rows.length - 1, i === -1 ? 0 : i + step))];
  select(next.ticket.thread_id);
}

function announce(text) {
  const a = $("#announce");
  a.textContent = "";
  requestAnimationFrame(() => (a.textContent = text));
}

function onKey(e) {
  if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
  const typing = e.target.closest("input, textarea, select");
  if (e.key === "Escape" && e.target.id === "search") { e.target.blur(); return; }
  if (typing || document.querySelector("dialog[open]")) return;
  const k = e.key;
  if (k === "j" || k === "ArrowDown") { e.preventDefault(); move(1); }
  else if (k === "k" || k === "ArrowUp") { e.preventDefault(); move(-1); }
  else if (k === "h" || k === "H") toggleHandover();
  else if (k === "n" || k === "N") { e.preventDefault(); openProcess(); }
  else if (k === "/") { e.preventDefault(); $("#search").focus(); }
  else if (k === "w" || k === "W") $("#why")?.focus();
  else if (k === "?") $("#help").showModal();
  else if (/^[1-5]$/.test(k)) setFilter(Object.keys(FILTERS)[Number(k) - 1]);
}

function init() {
  const u = new URL(location.href);
  state.selected = u.searchParams.get("t");
  state.filter = FILTERS[u.searchParams.get("f")] ? u.searchParams.get("f") : "all";
  state.q = u.searchParams.get("q") ?? "";
  $("#search").value = state.q;
  setFilterButtons();

  $$(".filters [data-filter]").forEach((b) => b.addEventListener("click", () => setFilter(b.dataset.filter)));
  $("#search").addEventListener("input", (e) => { state.q = e.target.value; renderQueue(); syncUrl(); });
  $("#handover").addEventListener("click", toggleHandover);
  $("#open-process").addEventListener("click", openProcess);
  $$("[data-open-process]").forEach((b) => b.addEventListener("click", openProcess));
  $("#open-help").addEventListener("click", () => $("#help").showModal());
  $$("dialog [data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));
  $("#sample").addEventListener("change", showPreview);
  $("#process-form").addEventListener("submit", submitProcess);
  $$(".legend input").forEach((b) => b.addEventListener("change", applyLegend));
  document.addEventListener("keydown", onKey);

  api("/health").then((h) => { $("#model").textContent = h.model; $("#model").title = `AI model: ${h.provider} ${h.model}`; }).catch(() => {});
  poll();
  setInterval(() => { if (!document.hidden) poll(); }, POLL_MS);
}

init();

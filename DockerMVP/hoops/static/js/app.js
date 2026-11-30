// Hoops to Pitch frontend: vanilla JS + fetch (AJAX) against the Flask REST API.
// All user/AI text is inserted with textContent, never innerHTML, to prevent XSS.
(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    Object.entries(props).forEach(([k, v]) => {
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    });
    children.flat().forEach((c) => c != null && node.append(c));
    return node;
  };

  const form = $("#scout-form");
  const nameInput = $("#nba_player");
  const nameError = $("#nba_player-error");
  const submitBtn = $("#submit-btn");
  const resultBox = $("#result");
  const historyBox = $("#history");
  const searchInput = $("#search");
  const favOnly = $("#fav-only");
  const traits = $("#traits");

  let items = [];
  let activeId = null;
  let aiNote = "";  // shown under the loading skeleton

  // ------------------------------------------------------------ API helper
  async function api(path, options = {}) {
    const opts = { headers: { "Content-Type": "application/json" }, ...options };
    if (opts.body && typeof opts.body !== "string") opts.body = JSON.stringify(opts.body);
    let res;
    try {
      res = await fetch(`/api${path}`, opts);
    } catch {
      throw new Error("Network error: is the server running?");
    }
    if (res.status === 204) return null;
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  // --------------------------------------------------------------- toasts
  function toast(message, type = "ok") {
    const t = el("div", { class: `toast ${type === "error" ? "error" : ""}`, role: "status", text: message });
    $("#toasts").append(t);
    setTimeout(() => { t.classList.add("hide"); setTimeout(() => t.remove(), 300); }, type === "error" ? 5000 : 2800);
  }

  // -------------------------------------------------------------- confirm
  function confirmDialog(text) {
    const dialog = $("#confirm-dialog");
    $("#confirm-text").textContent = text;
    return new Promise((resolve) => {
      dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), { once: true });
      dialog.showModal();
    });
  }

  // ----------------------------------------------------------- validation
  function validateName() {
    const v = nameInput.value.trim();
    let msg = "";
    if (!v) msg = "Enter an NBA player's name.";
    else if (v.length < 2) msg = "Name must be at least 2 characters.";
    else if (v.length > 60) msg = "Name must be 60 characters or fewer.";
    nameError.textContent = msg;
    nameInput.classList.toggle("invalid", !!msg);
    return !msg;
  }
  nameInput.addEventListener("input", () => { if (nameInput.classList.contains("invalid")) validateName(); });
  traits.addEventListener("input", () => { $("#traits-count").textContent = traits.value.length; });

  // ------------------------------------------------------------ rendering
  const LOADING_LINES = ["Reviewing the tactics board…", "Studying the game film…", "Checking the engine for 90 minutes…",
    "Measuring the first step…", "Finding the closest pro match…"];

  // Where each soccer position sits on the pitch SVG (105 x 68, attacking to the right).
  // Order matters: more specific phrases are checked first.
  const PITCH_SPOTS = [
    [/goal ?keeper|keeper|\bgk\b/, [6, 34], "Goalkeeper"],
    [/wing[- ]?back|full[- ]?back|left[- ]?back|right[- ]?back/, [27, 58], "Full-back"],
    [/defensive mid|holding|anchor|\bcdm\b|\bdm\b/, [40, 34], "Defensive midfield"],
    [/attacking mid|playmaker|number 10|no\. ?10|\bcam\b|\bam\b/, [68, 34], "Attacking midfield"],
    [/wing|wide/, [80, 10], "Wing"],
    [/striker|forward|\bst\b|\bcf\b|target/, [90, 34], "Striker"],
    [/cent(er|re)[- ]?back|defender|sweeper|\bcb\b/, [22, 34], "Centre of defence"],
    [/mid/, [52.5, 34], "Central midfield"],
  ];

  function pitchSpot(position) {
    const p = (position || "").toLowerCase();
    const hit = PITCH_SPOTS.find(([re]) => re.test(p));
    if (!hit) return { x: 52.5, y: 34, label: position || "Unknown" };
    let [x, y] = hit[1];
    if (/left/.test(p) && y !== 34) y = 10;   // left side of the pitch is the top edge here
    if (/right/.test(p) && y !== 34) y = 58;
    return { x, y, label: hit[2] };
  }

  function placeOnPitch(node, position) {
    const spot = pitchSpot(position);
    const marker = $(".pitch-marker", node);
    $('[data-f="pitch_label"]', node).textContent = spot.label;
    // start at kick-off spot, then glide to the position
    requestAnimationFrame(() => requestAnimationFrame(() => {
      marker.style.transform = `translate(${spot.x}px, ${spot.y}px)`;
    }));
  }

  function starBurst(node) {
    const burst = el("div", { class: "burst", "aria-hidden": "true" });
    for (let i = 0; i < 10; i++) {
      const s = el("span", { style: `--a:${i * 36}deg; animation-delay:${i * 15}ms` });
      s.innerHTML = '<svg viewBox="-10 -10 20 20"><use href="#star"/></svg>';  // static markup, no user text
      burst.append(s);
    }
    node.append(burst);
    setTimeout(() => burst.remove(), 1400);
  }

  function renderSkeleton(name) {
    let i = 0;
    const line = el("p", { text: `Scouting ${name}… ${LOADING_LINES[0]}` });
    const box = el("div", { class: "skeleton", "aria-busy": "true" }, line,
      aiNote ? el("p", { class: "small", text: aiNote }) : null,
      el("div", { class: "sk", style: "width:55%;height:22px" }), el("div", { class: "sk", style: "width:100%;height:24px" }),
      el("div", { class: "sk" }), el("div", { class: "sk", style: "width:80%" }), el("div", { class: "sk", style: "width:65%" }));
    const timer = setInterval(() => { i = (i + 1) % LOADING_LINES.length; line.textContent = `Scouting ${name}… ${LOADING_LINES[i]}`; }, 1800);
    resultBox.replaceChildren(box);
    return () => clearInterval(timer);
  }

  function renderReport(doc, { celebrate = false } = {}) {
    const r = doc.result;
    const node = $("#report-tpl").content.firstElementChild.cloneNode(true);
    const set = (f, v) => { $(`[data-f="${f}"]`, node).textContent = v; };
    set("from", `${doc.nba_player} plays like…${doc.ai_mode === "mock" ? " (demo data)" : ""}`);
    set("comparison_player", r.comparison_player);
    set("comparison_club", `Best known at ${r.comparison_club}`);
    set("soccer_position", r.soccer_position);
    set("summary", r.summary);

    const meter = $(".meter", node);
    meter.setAttribute("aria-valuenow", r.similarity_score);
    $(".meter-label", node).textContent = `${r.similarity_score}% similarity`;
    requestAnimationFrame(() => requestAnimationFrame(() => { $(".meter-fill", node).style.width = `${r.similarity_score}%`; }));

    $("tbody", node).append(...r.attribute_map.map((a) => el("tr", {},
      el("td", { text: a.nba_skill }),
      el("td", { text: a.soccer_skill }),
      el("td", {}, el("div", { class: "bar", title: `${a.rating}/10` },
        el("div", { class: "bar-track" }, el("div", { class: "bar-fill", style: `width:${a.rating * 10}%` })),
        el("span", { class: "small", text: `${a.rating}/10` }))))));

    ["strengths", "challenges", "training_tips"].forEach((k) => {
      $(`[data-list="${k}"]`, node).append(...(r[k] || []).map((t) => el("li", { text: t })));
    });
    resultBox.replaceChildren(node);
    placeOnPitch(node, r.soccer_position);
    if (celebrate) starBurst(node);
    activeId = doc.id;
    highlightActive();
  }

  function highlightActive() {
    historyBox.querySelectorAll(".card").forEach((c) => c.classList.toggle("active", c.dataset.id === activeId));
  }

  function renderHistory() {
    $("#history-count").textContent = items.length;
    if (!items.length) {
      const filtered = searchInput.value.trim() || favOnly.checked;
      historyBox.replaceChildren(el("div", { class: "empty" },
        el("span", { class: "big", text: "★" }),
        el("p", { text: filtered ? "No players in your squad match that search." : "Your squad is empty. Scout your first signing!" })));
      return;
    }
    historyBox.replaceChildren(...items.map(renderCard));
    highlightActive();
  }

  function renderCard(doc) {
    const r = doc.result;
    const card = el("article", { class: "card", "data-id": doc.id });

    const favBtn = el("button", { class: `icon-btn ${doc.favorite ? "on" : ""}`, title: doc.favorite ? "Drop from Starting XI" : "Add to Starting XI",
      "aria-label": doc.favorite ? "Drop from Starting XI" : "Add to Starting XI", "aria-pressed": String(doc.favorite),
      text: doc.favorite ? "★" : "☆", onclick: () => patch(doc, { favorite: !doc.favorite }) });

    const title = el("p", { class: "card-title", tabindex: "0", role: "button", text: doc.nba_player, onclick: () => renderReport(doc),
      onkeydown: (e) => { if (e.key === "Enter") renderReport(doc); } });
    if (doc.ai_mode === "mock") title.append(el("span", { class: "tag", text: "demo" }));

    const stars = el("div", { class: "stars", role: "group", "aria-label": "Rating" },
      [1, 2, 3, 4, 5].map((n) => el("button", { class: `icon-btn ${doc.rating >= n ? "on" : ""}`, "aria-label": `Rate ${n} of 5`,
        text: doc.rating >= n ? "★" : "☆", onclick: () => patch(doc, { rating: doc.rating === n ? null : n }) })));

    const notesPreview = doc.notes ? el("p", { class: "note-preview", text: `“${doc.notes}”` }) : null;
    const notesSlot = el("div");

    const regenBtn = el("button", { class: "btn small", text: "↻ Second opinion", onclick: () => regenerate(doc, regenBtn) });

    card.append(
      el("div", { class: "card-top" },
        el("div", {}, title, el("p", { class: "card-sub", text: `${r.soccer_position} · like ${r.comparison_player} (${r.similarity_score}%)` })),
        favBtn),
      stars, notesPreview || "", notesSlot,
      el("div", { class: "card-actions" },
        el("button", { class: "btn small", text: "Report", onclick: () => renderReport(doc) }),
        el("button", { class: "btn small", text: doc.notes ? "Edit notes" : "Add notes", onclick: () => openNotes(doc, notesSlot, notesPreview) }),
        regenBtn,
        el("button", { class: "btn small ghost", text: "Release", onclick: () => remove(doc) })));
    return card;
  }

  function openNotes(doc, slot, preview) {
    if (slot.childElementCount) return;
    if (preview) preview.hidden = true;
    const ta = el("textarea", { rows: "3", maxlength: "1000", placeholder: "Your scouting notes…", "aria-label": "Notes" });
    ta.value = doc.notes || "";
    const close = () => { slot.replaceChildren(); if (preview) preview.hidden = false; };
    slot.replaceChildren(el("div", { class: "notes" }, ta, el("div", { class: "notes-actions" },
      el("button", { class: "btn small ghost", text: "Cancel", onclick: close }),
      el("button", { class: "btn small", text: "Save", onclick: async (e) => { e.target.disabled = true; await patch(doc, { notes: ta.value }); } }))));
    ta.focus();
  }

  // -------------------------------------------------------------- actions
  async function loadHistory() {
    const params = new URLSearchParams();
    if (searchInput.value.trim()) params.set("q", searchInput.value.trim());
    if (favOnly.checked) params.set("favorite", "true");
    try {
      const data = await api(`/comparisons?${params}`);
      items = data.items;
      renderHistory();
    } catch (err) {
      historyBox.replaceChildren(el("div", { class: "empty" }, el("p", { text: `Could not load history: ${err.message}` })));
    }
  }

  function upsert(doc) {
    const i = items.findIndex((d) => d.id === doc.id);
    if (i >= 0) items[i] = doc; else items.unshift(doc);
    renderHistory();
  }

  async function patch(doc, changes) {
    try {
      const updated = await api(`/comparisons/${doc.id}`, { method: "PATCH", body: changes });
      if (favOnly.checked && !updated.favorite) { items = items.filter((d) => d.id !== doc.id); renderHistory(); }
      else upsert(updated);
      if ("notes" in changes) toast("Notes saved");
      if (activeId === doc.id) highlightActive();
    } catch (err) { toast(err.message, "error"); }
  }

  async function regenerate(doc, btn) {
    btn.disabled = true; btn.textContent = "Scouting…";
    const stop = renderSkeleton(doc.nba_player);
    try {
      const updated = await api(`/comparisons/${doc.id}/regenerate`, { method: "POST" });
      upsert(updated);
      renderReport(updated, { celebrate: true });
      toast(`Second opinion in for ${updated.nba_player}`);
    } catch (err) {
      toast(err.message, "error");
      resultBox.replaceChildren();
      btn.disabled = false; btn.textContent = "↻ Second opinion";
    } finally { stop(); }
  }

  async function remove(doc) {
    if (!(await confirmDialog(`Release ${doc.nba_player} from your squad? This deletes the report.`))) return;
    try {
      await api(`/comparisons/${doc.id}`, { method: "DELETE" });
      items = items.filter((d) => d.id !== doc.id);
      renderHistory();
      if (activeId === doc.id) { resultBox.replaceChildren(); activeId = null; }
      toast(`${doc.nba_player} released`);
    } catch (err) { toast(err.message, "error"); }
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!validateName()) { nameInput.focus(); return; }
    const body = Object.fromEntries(new FormData(form).entries());
    form.querySelectorAll("input, select, textarea").forEach((f) => (f.disabled = true));
    submitBtn.disabled = true;
    submitBtn.classList.add("loading");
    $(".btn-label", submitBtn).textContent = "Scouting…";
    const stop = renderSkeleton(body.nba_player.trim());
    try {
      const doc = await api("/comparisons", { method: "POST", body });
      if (!favOnly.checked) upsert(doc);
      renderReport(doc, { celebrate: true });
      toast(`Signed! ${doc.nba_player} → ${doc.result.soccer_position}`);
      form.reset();
      $("#traits-count").textContent = "0";
    } catch (err) {
      resultBox.replaceChildren();
      toast(err.message, "error");
      if (/nba_player/.test(err.message)) { nameError.textContent = err.message; nameInput.classList.add("invalid"); }
    } finally {
      stop();
      form.querySelectorAll("input, select, textarea").forEach((f) => (f.disabled = false));
      submitBtn.disabled = false;
      submitBtn.classList.remove("loading");
      $(".btn-label", submitBtn).textContent = "Kick off scouting";
    }
  });

  let searchTimer;
  searchInput.addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadHistory, 300); });
  favOnly.addEventListener("change", loadHistory);

  // ----------------------------------------------------------------- init
  api("/health").then((h) => {
    $("#demo-banner").hidden = h.ai_mode !== "mock";
    if (h.provider === "ollama") aiNote = `Running ${h.model} locally on your machine, so this can take up to a minute.`;
  })
    .catch(() => toast("Server health check failed. Is MongoDB running?", "error"));
  loadHistory();
})();

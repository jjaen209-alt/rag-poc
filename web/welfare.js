(() => {
  const API = (window.APP_CONFIG && window.APP_CONFIG.API_BASE) || "";
  const $ = (id) => document.getElementById(id);
  const EXAMPLES = [
    "34세 한부모이고 초등학생 자녀 1명을 키우고 있어요",
    "임신 5개월이고 출산 준비 중이에요",
    "만 28세 취업준비생이고 월세가 부담돼요",
  ];
  // 입력은 이 변수(브라우저 메모리)에만 둔다. localStorage·쿠키·주소창에 쓰지 않는다.
  let history = []; // [{role, content}]
  let busy = false;

  function el(tag, props = {}, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (k === "class") n.className = v; else n.setAttribute(k, v);
    }
    for (const k of kids) n.append(k);
    return n; // 서버가 준 문자열은 항상 텍스트 노드로만 넣는다 (innerHTML 금지)
  }
  const safeUrl = (u) => (/^https?:\/\//i.test(u) ? u : null);

  async function loadRegions() {
    const r = await fetch(`${API}/api/regions`);
    if (!r.ok) { $("status").textContent = "지역 정보를 불러오지 못했습니다."; return; }
    const { regions } = await r.json();
    const ctpv = $("ctpv");
    for (const name of Object.keys(regions)) ctpv.append(el("option", { value: name }, name));
    const fillSgg = () => {
      const sgg = $("sgg"); sgg.replaceChildren(el("option", { value: "" }, "전체"));
      for (const g of regions[ctpv.value] || []) sgg.append(el("option", { value: g }, g));
    };
    ctpv.addEventListener("change", fillSgg); fillSgg();
  }

  function counter(input, out) { const f = () => (out.textContent = `${input.value.length} / 300`); input.addEventListener("input", f); f(); }

  function setBusy(b) { busy = b; $("go").disabled = b; $("send").disabled = b; }

  async function ask(messages) {
    setBusy(true);
    $("results").replaceChildren(); $("steps").replaceChildren(); $("steps-wrap").hidden = true; $("ask").hidden = true;
    $("status").className = "empty"; $("status").textContent = "서비스를 찾는 중입니다… (최대 30초 정도 걸릴 수 있어요)";
    let res;
    try {
      res = await fetch(`${API}/api/find`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ region: { ctpv: $("ctpv").value, sgg: $("sgg").value || null }, messages }),
      });
    } catch { return fail("네트워크 오류가 발생했습니다."); }
    if (!res.ok) {
      let msg = "요청을 처리하지 못했습니다.";
      if (res.status === 429) msg = "요청이 너무 많습니다. 잠시 후 다시 시도하세요.";
      else if (res.status === 422) msg = "입력을 확인해 주세요. (상황 설명은 1~300자)";
      else if (res.status === 503) msg = "서비스 준비 중입니다. 잠시 후 다시 시도하세요.";
      return fail(msg);
    }
    const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "", ended = false;
    while (true) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let i; while ((i = buf.indexOf("\n")) >= 0) { const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1); if (line) ended = handle(JSON.parse(line), messages) || ended; }
    }
    if (!ended) fail("응답이 중간에 끊겼습니다. 다시 시도해 주세요.");
    setBusy(false);
  }

  function fail(msg) { $("status").className = "err"; $("status").textContent = msg; setBusy(false); }

  function handle(ev, messages) {
    if (ev.type === "step") {
      $("steps-wrap").hidden = false;
      const text = ev.tool === "search_services" ? `검색: ${ev.query} (${ev.results.length}건)` : `상세 확인: ${ev.name}`;
      $("steps").append(el("div", { class: "step" }, text)); return false;
    }
    if (ev.type === "need_info") {
      history = [...messages, { role: "assistant", content: ev.question }];
      $("status").textContent = ""; $("ask-q").textContent = ev.question; $("answer").value = ""; $("count2").textContent = "0 / 300";
      $("ask").hidden = false; $("answer").focus(); return true;
    }
    if (ev.type === "result") { $("status").textContent = ""; renderResult(ev); return true; }
    if (ev.type === "error") { fail(ev.message || "오류가 발생했습니다."); return true; }
    return false;
  }

  const LABEL = { likely: "해당 가능", check: "확인 필요", unlikely: "해당 안 됨" };

  function renderResult(ev) {
    const root = $("results");
    if (ev.summary) root.append(el("p", { class: "summary" }, ev.summary));
    if (!ev.cards.length) { root.append(el("p", { class: "empty" }, "조건에 맞는 서비스를 찾지 못했습니다. 상황을 조금 더 자세히 적어보세요.")); return; }
    for (const v of ["likely", "check", "unlikely"]) {
      const cards = ev.cards.filter((c) => c.verdict === v); if (!cards.length) continue;
      const body = el("div");
      for (const c of cards) body.append(card(c));
      if (v === "unlikely") {
        const d = el("details", { class: "fold" }, el("summary", {}, `${LABEL[v]} (${cards.length}) 펼치기`), body);
        root.append(d);
      } else {
        root.append(el("h2", {}, LABEL[v], el("span", { class: `badge b-${v}` }, String(cards.length))), body);
      }
    }
  }

  function section(label, body) { return el("div", { class: "sec" }, el("div", { class: "sec-label" }, label), body); }

  function card(c) {
    const n = el("div", { class: `card v-${c.verdict}` });
    n.append(el("div", { class: "head" },
      el("div", { class: "t" }, c.name),
      el("div", { class: "tags" },
        el("span", { class: `badge b-${c.verdict}` }, LABEL[c.verdict]),
        el("span", { class: "where" }, `${c.ctpv} ${c.sgg || "(서울 전역)"}`.trim()))));
    if (c.reason) n.append(el("div", { class: "reason" }, c.reason));
    if (c.evidence) n.append(section("원문 근거", el("blockquote", {}, c.evidence)));
    if (c.missing && c.missing.length) {
      const ul = el("ul", { class: "missing" });
      for (const m of c.missing) ul.append(el("li", {}, m));
      n.append(section("더 확인할 것", ul));
    }
    const info = el("dl", { class: "info" });
    if (c.apply_method) info.append(el("dt", {}, "신청방법"), el("dd", {}, c.apply_method));
    if (c.contacts && c.contacts.length) info.append(el("dt", {}, "문의처"), el("dd", {}, c.contacts.join(" / ")));
    if (info.children.length) n.append(info);
    for (const u of c.links || []) {
      const h = safeUrl(u);
      if (h) n.append(el("a", { class: "btn", href: h, target: "_blank", rel: "noopener noreferrer" }, "복지로에서 자세히 보기 ↗"));
    }
    if (c.target || c.criteria) n.append(el("details", {}, el("summary", {}, "지원대상·선정기준 원문"),
      el("blockquote", {}, [c.target, c.criteria].filter(Boolean).join("\n\n"))));
    return n;
  }

  function start() {
    const text = $("situation").value.trim();
    if (!text || busy) { if (!text) $("situation").focus(); return; }
    history = [{ role: "user", content: text }];
    ask(history);
  }
  function answer() {
    const text = $("answer").value.trim();
    if (!text || busy) return;
    history = [...history, { role: "user", content: text }];
    ask(history);
  }

  for (const t of EXAMPLES) {
    const b = el("button", { type: "button", class: "chip" }, t);
    b.addEventListener("click", () => { $("situation").value = t; $("situation").dispatchEvent(new Event("input")); });
    $("chips").append(b);
  }
  counter($("situation"), $("count")); counter($("answer"), $("count2"));
  $("go").addEventListener("click", start); $("send").addEventListener("click", answer);
  loadRegions();
})();

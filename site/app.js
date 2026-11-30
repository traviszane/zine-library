/* Zine Room: a tiny, dependency-free reader for data/catalog.json + data/zines/<id>.json.
   No tracking, no cookies. localStorage only remembers your language and reading mode.
   Courtesy to the Internet Archive: only the pages on screen and the next spread are requested,
   at screen-sized IIIF resolutions (smaller on phones), and the browser caches them. */
(function () {
  "use strict";
  const view = document.getElementById("view");
  const LANGS = ["en", "es", "pt", "fr", "de", "it", "ja", "zh", "ko", "ar"];
  const SIZES = [400, 600, 800, 1000, 1200, 1600]; // fixed buckets so cached images are reused
  const store = {
    get(k) { try { return localStorage.getItem("zbr:" + k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem("zbr:" + k, v); } catch (e) { /* private mode */ } },
  };
  let catalog = null;
  const zineCache = new Map();
  let reader = null; // active reader state
  let lang = store.get("lang") || guessLang();
  let filters = { topic: "", vibe: "" };

  function guessLang() {
    const nav = (navigator.languages || [navigator.language || "en"]).map((l) => l.slice(0, 2).toLowerCase());
    return nav.find((l) => LANGS.includes(l)) || "en";
  }
  function t(key, vars) {
    const s = (window.I18N[lang] || {})[key] || window.I18N.en[key] || key;
    return vars ? s.replace(/\{(\w+)\}/g, (_, k) => vars[k]) : s;
  }
  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) n.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return n;
  }
  function setLang(l) {
    lang = l;
    store.set("lang", l);
    document.documentElement.lang = l;
    document.documentElement.dir = l === "ar" ? "rtl" : "ltr";
    document.querySelectorAll("[data-i18n]").forEach((n) => { n.textContent = t(n.dataset.i18n); });
    document.title = t("title");
  }
  function iiif(service, px) {
    const w = SIZES.find((s) => s >= px) || SIZES[SIZES.length - 1];
    return `${service}/full/${w},/0/default.jpg`;
  }
  function targetPx(cssWidth) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    return Math.ceil(cssWidth * dpr);
  }
  function iaPageUrl(z, n) { return `${z.source_url}/page/n${n - 1}`; }
  function langName(code) {
    const row = catalog && catalog.languages.find((r) => r.code === code);
    if (row) return row.name;
    return (catalog && catalog.language_names && catalog.language_names[code]) || code || "—";
  }

  async function loadCatalog() {
    if (catalog) return catalog;
    const r = await fetch("data/catalog.json", { credentials: "omit" });
    catalog = await r.json();
    return catalog;
  }
  async function loadZine(id) {
    if (zineCache.has(id)) return zineCache.get(id);
    const r = await fetch(`data/zines/${encodeURIComponent(id)}.json`, { credentials: "omit" });
    if (!r.ok) throw new Error("not found");
    const z = await r.json();
    zineCache.set(id, z);
    return z;
  }

  // ---- matching (same rules as zines.library.matches) ----
  function matches(z, l, topic, vibe) {
    if (!(z.languages.includes(l) || z.original_language === l)) return false;
    if (topic && !z.topics.map((x) => x.toLowerCase()).includes(topic.toLowerCase())) return false;
    if (vibe && !z.vibes.map((x) => x.toLowerCase()).includes(vibe.toLowerCase())) return false;
    return true;
  }
  function pool() { return catalog.zines.filter((z) => matches(z, lang, filters.topic, filters.vibe)); }
  function shuffle(excludeId) {
    let p = pool();
    if (p.length > 1 && excludeId) p = p.filter((z) => z.id !== excludeId);
    if (!p.length) return null;
    const buf = new Uint32Array(1);
    crypto.getRandomValues(buf);
    return p[buf[0] % p.length];
  }

  // ---- home ----
  function renderHome() {
    reader = null;
    const langList = el("div", { class: "langs", role: "radiogroup", "aria-label": t("pick") },
      catalog.languages.map((row) => el("button", {
        class: "lang" + (row.code === lang ? " on" : ""), role: "radio", "aria-checked": String(row.code === lang),
        lang: row.code, dir: row.code === "ar" ? "rtl" : "ltr",
        onclick: () => { setLang(row.code); renderHome(); },
      }, el("span", { class: "lang-name" }, row.name), el("span", { class: "lang-count" }, ` · ${row.count} ${row.count === 1 ? "zine" : "zines"}`))));

    const counts = (key) => {
      const c = {};
      catalog.zines.filter((z) => matches(z, lang)).forEach((z) => z[key].forEach((x) => { c[x] = (c[x] || 0) + 1; }));
      return c;
    };
    const select = (key, label, options) => {
      const c = counts(key === "topic" ? "topics" : "vibes");
      return el("label", { class: "pick" }, el("span", {}, label),
        el("select", { onchange: (e) => { filters[key] = e.target.value; renderHome(); } },
          el("option", { value: "" }, t("any")),
          options.map((o) => el("option", { value: o, selected: filters[key] === o, disabled: !c[o] }, `${o}${c[o] ? ` (${c[o]})` : ""}`))));
    };
    const n = pool().length;
    const empty = catalog.count === 0;
    view.replaceChildren(el("section", { class: "home" },
      el("div", { class: "hero" },
        el("h1", { class: "riso" }, t("title")),
        el("p", { class: "tagline" }, t("tagline"))),
      el("div", { class: "card paper picker" },
        el("h2", { class: "step" }, t("pick")),
        langList,
        el("div", { class: "filters" }, select("topic", t("topic"), catalog.topics), select("vibe", t("vibe"), catalog.vibes)),
        el("p", { class: "count" }, empty ? t("empty") : n ? t("matches", { n }) : t("none")),
        el("button", { class: "shuffle", disabled: !n, onclick: () => { const z = shuffle(); if (z) go(z.id); } },
          el("span", { "aria-hidden": "true" }, "✦ "), t("shuffle")))));
  }

  // ---- zine page ----
  function go(id) { location.hash = `#/z/${encodeURIComponent(id)}/${lang}`; }

  async function renderZine(id) {
    view.replaceChildren(el("p", { class: "loading" }, t("loading")));
    let z;
    try { z = await loadZine(id); } catch (e) { location.hash = "#/"; return; }
    const isOriginal = z.original_language === lang;
    const hasText = !!(z.text[lang] || (isOriginal && z.text[z.original_language]));
    const textLang = z.text[lang] ? lang : z.original_language;
    const about = z.about[lang] || z.about.en || "";
    const aboutFallback = !z.about[lang] && z.about.en;
    const place = [z.city, z.country].filter(Boolean).join(", ");
    const who = [z.publisher, z.collective].filter(Boolean).join(" · ") || z.maker;
    const meta = [
      who && ["by", who], place && ["place", place], z.year && ["year", z.year],
      ["orig_lang", langName(z.original_language)], ["pages", `${z.page_count} ${t("pages")}`],
    ].filter(Boolean);

    const coverImg = el("img", {
      class: "cover", alt: z.title, loading: "eager", decoding: "async",
      src: iiif(z.pages[0].image, targetPx(220)),
      onerror: (e) => e.target.replaceWith(fallback(z, 1)),
    });
    const header = el("header", { class: "zine-head" },
      el("div", { class: "cover-wrap tape" }, coverImg),
      el("div", { class: "zine-meta" },
        el("h1", { class: "zine-title", lang: z.original_language }, z.title),
        el("p", { class: "desc" }, z.description[lang] || z.description.en || ""),
        el("dl", { class: "facts" }, meta.map(([k, v]) => [el("dt", {}, k === "place" ? "📍" : k === "year" ? "⌛" : t(k)), el("dd", {}, v)])),
        el("p", { class: "tags" },
          z.topics.map((x) => el("span", { class: "tag topic" }, x)),
          z.vibes.map((x) => el("span", { class: "tag vibe" }, x)))));
    const aboutCard = el("aside", { class: "about-card paper" },
      el("h2", {}, t("about_zine")),
      el("p", { lang: z.about[lang] ? lang : "en" }, about),
      aboutFallback ? el("p", { class: "small" }, t("about_fallback")) : null);
    const lic = z.license;
    const credit = el("p", { class: "credit" },
      z.credit.by ? [el("strong", {}, z.credit.by), ". "] : null,
      el("a", { href: lic.url, rel: "license noopener", target: "_blank" }, lic.name), ". ",
      el("a", { href: z.source_url, rel: "noopener", target: "_blank" }, t("view_ia")), ". ",
      z.digitized_by ? `Scanned by ${z.digitized_by}. ` : null,
      el("em", {}, "Translated by AI; may contain errors."),
      lang !== "en" ? [" ", el("span", { lang }, t("ai"))] : null,
      lic.share_alike ? " Translations are shared under the same license." : null);

    const nav = el("div", { class: "zine-nav" },
      el("a", { href: "#/", class: "btn ghost" }, "← ", t("back")),
      el("button", { class: "btn", onclick: () => { const n = shuffle(z.id); if (n) go(n.id); } }, "✦ ", t("again")));

    const stage = el("div", { class: "reader" });
    const held = z.held ? el("p", { class: "held paper" }, el("strong", {}, "Local preview: held for review. "),
      z.held.flags.join(" · ")) : null;
    view.replaceChildren(el("article", { class: "zine" }, nav, held, header, aboutCard, stage, credit));
    startReader(stage, z, { textLang, hasText, isOriginal });
    window.scrollTo({ top: 0 });
  }

  function fallback(z, n) {
    return el("div", { class: "page-fallback" },
      el("p", {}, t("page_failed")),
      el("a", { href: iaPageUrl(z, n), target: "_blank", rel: "noopener" }, t("view_page_ia"), " ↗"));
  }

  // ---- reader ----
  function startReader(stage, z, opts) {
    const wide = window.matchMedia("(min-width: 900px)");
    const savedMode = store.get("mode");
    const modes = ["scan", "text", "side", "overlay"];
    reader = { z, stage, opts, view: 0, mode: modes.includes(savedMode) ? savedMode : "scan", wide: wide.matches };
    wide.addEventListener("change", (e) => { if (!reader) return; const first = currentPages()[0]; reader.wide = e.matches; reader.view = viewOf(first); draw(); });
    draw();
  }
  function spreadMode() { return reader.wide && (reader.mode === "scan" || reader.mode === "text" || reader.mode === "overlay"); }
  function views() {
    const n = reader.z.pages.length;
    if (!spreadMode()) return Array.from({ length: n }, (_, i) => [i + 1]);
    const v = [[1]]; // cover alone on the right
    for (let p = 2; p <= n; p += 2) v.push(p + 1 <= n ? [p, p + 1] : [p]);
    return v;
  }
  function viewOf(page) { return Math.max(0, views().findIndex((v) => v.includes(page))); }
  function currentPages() { return views()[reader.view] || [1]; }
  function step(d) {
    const max = views().length - 1;
    const next = Math.min(max, Math.max(0, reader.view + d));
    if (next === reader.view) return;
    reader.view = next;
    draw(d);
  }

  function pageImg(z, n, cssWidth) {
    const p = z.pages[n - 1];
    const img = el("img", {
      class: "scan", alt: `${t("page")} ${n}`, decoding: "async", draggable: "false",
      src: iiif(p.image, targetPx(cssWidth)),
      width: p.width || null, height: p.height || null,
      onerror: (e) => e.target.replaceWith(fallback(z, n)),
    });
    return img;
  }
  function pageText(n) {
    const arr = reader.z.text[reader.opts.textLang] || [];
    return el("div", { class: "typed", lang: reader.opts.textLang, dir: reader.opts.textLang === "ar" ? "rtl" : "auto" }, arr[n - 1] || "");
  }

  function draw(dir) {
    const { z, stage } = reader;
    const pages = currentPages();
    const all = views();
    const stageW = Math.min(stage.clientWidth || window.innerWidth, 1200);
    const perPage = reader.mode === "side" && reader.wide ? stageW / 2 - 24 : spreadMode() ? stageW / 2 - 16 : stageW - 8;

    const modeLabel = { scan: t("scan"), text: reader.opts.isOriginal ? t("transcription") : t("translation"), side: t("side"), overlay: t("overlay") };
    const toolbar = el("div", { class: "toolbar", role: "toolbar" },
      el("div", { class: "modes", role: "group" }, Object.entries(modeLabel).map(([m, label]) =>
        el("button", { class: "mode" + (reader.mode === m ? " on" : ""), "aria-pressed": String(reader.mode === m),
          disabled: m !== "scan" && !reader.opts.hasText,
          onclick: () => { const first = currentPages()[0]; reader.mode = m; store.set("mode", m); reader.view = viewOf(first); draw(); } }, label))),
      el("span", { class: "where" }, `${pages.join("–")} / ${z.pages.length}`));

    const leaves = pages.map((n) => {
      const leaf = el("div", { class: "leaf" + (pages.length === 1 && spreadMode() && n === 1 ? " right" : "") });
      if (reader.mode === "scan") leaf.append(pageImg(z, n, perPage));
      else if (reader.mode === "text") leaf.append(el("div", { class: "paper text-page" }, pageText(n), el("span", { class: "folio" }, n)));
      else if (reader.mode === "side") leaf.append(el("div", { class: "side" }, pageImg(z, n, perPage), el("div", { class: "paper text-page" }, pageText(n))));
      else {
        const ov = el("div", { class: "overlay-text paper" }, pageText(n));
        leaf.append(el("div", { class: "overlay" }, pageImg(z, n, perPage), ov));
        leaf.addEventListener("click", () => ov.classList.toggle("hide"));
      }
      return leaf;
    });
    const book = el("div", { class: "book" + (spreadMode() ? " spread" : " single") + (dir ? (dir > 0 ? " turn-next" : " turn-prev") : "") }, leaves);
    const controls = el("div", { class: "controls" },
      el("button", { class: "btn arrow", "aria-label": t("prev"), disabled: reader.view === 0, onclick: () => step(-1) }, "‹"),
      el("input", { type: "range", min: 0, max: all.length - 1, value: reader.view, "aria-label": t("page"),
        oninput: (e) => { reader.view = Number(e.target.value); draw(); } }),
      el("button", { class: "btn arrow", "aria-label": t("next"), disabled: reader.view === all.length - 1, onclick: () => step(1) }, "›"));
    stage.replaceChildren(toolbar, book, controls, el("p", { class: "hint small" }, t("keys")));
    attachSwipe(book);
    prefetchNext(perPage);
  }

  // Only the next spread is fetched ahead of time; never the whole zine.
  function prefetchNext(cssWidth) {
    if (reader.mode === "text") return;
    const next = views()[reader.view + 1];
    if (!next) return;
    next.forEach((n) => { const img = new Image(); img.decoding = "async"; img.src = iiif(reader.z.pages[n - 1].image, targetPx(cssWidth)); });
  }
  function attachSwipe(node) {
    let x0 = null, y0 = null;
    node.addEventListener("touchstart", (e) => { x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; }, { passive: true });
    node.addEventListener("touchend", (e) => {
      if (x0 === null) return;
      const dx = e.changedTouches[0].clientX - x0, dy = e.changedTouches[0].clientY - y0;
      if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.3) step(dx < 0 ? 1 : -1);
      x0 = null;
    }, { passive: true });
  }
  document.addEventListener("keydown", (e) => {
    if (!reader || e.altKey || e.ctrlKey || e.metaKey) return;
    if (["INPUT", "SELECT", "TEXTAREA"].includes((e.target.tagName || "")) && e.target.type !== "range") return;
    if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
  });

  // ---- router ----
  async function route() {
    await loadCatalog();
    const m = location.hash.match(/^#\/z\/([^/]+)(?:\/([a-z]{2,3}))?/);
    if (m) {
      if (m[2] && LANGS.includes(m[2]) && m[2] !== lang) setLang(m[2]);
      return renderZine(decodeURIComponent(m[1]));
    }
    renderHome();
  }
  window.addEventListener("hashchange", route);
  setLang(LANGS.includes(lang) ? lang : "en");
  route().catch(() => view.replaceChildren(el("p", { class: "card paper" }, "The catalog could not be loaded.")));
})();

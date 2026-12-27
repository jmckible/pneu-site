// Edit mode, added to every page by dev/edit.py and never published.
// e turns it on. Click words to change them; leaving a block saves it.
(() => {
  const KEY = "pneu:edit";
  // The home page's wipe clones the hero, marks and all: skip its copies.
  const blocks = () => [...document.querySelectorAll("[data-e]")].filter(b => !b.closest("[inert]"));
  let on = false, leaving = false;

  const style = document.createElement("style");
  style.textContent = `
    .editing [data-e] { outline: 1px dashed color-mix(in srgb, var(--accent) 45%, transparent); outline-offset: 4px; cursor: text; min-height: 1lh; }
    .editing [data-e]:hover { outline-color: var(--accent); }
    .editing [data-e]:focus { outline: 2px solid var(--accent); }
    .editing [data-e].unsaved { outline: 2px solid var(--red); }
    #edit-bar { position: fixed; z-index: 9999; left: 50%; bottom: 16px; transform: translateX(-50%); padding: 8px 14px;
      font: 13px/1.4 monospace; white-space: nowrap; background: var(--bg); color: var(--fg); border: 2px solid var(--accent); }
    #edit-bar.bad { border-color: var(--red); }
    #edit-bar[hidden] { display: none; }`;
  document.head.append(style);
  const bar = document.createElement("div");
  bar.id = "edit-bar"; bar.hidden = true;
  document.body.append(bar);

  const HELP = "edit · click to change · Enter new paragraph · Esc done · z undo · e exit";
  function say(text, bad = false) { bar.textContent = text; bar.classList.toggle("bad", bad); }

  function set(want) {
    on = want;
    document.documentElement.classList.toggle("editing", on);
    bar.hidden = !on;
    say(HELP);
    for (const b of blocks()) {
      if (on) { b.contentEditable = "plaintext-only"; b.spellcheck = true; }
      else { b.removeAttribute("contenteditable"); b.removeAttribute("spellcheck"); }
    }
    // Hold the home page's theme cycle still while the words are changing.
    const pause = document.querySelector('.pause[aria-pressed="false"]');
    if (on && pause) pause.click();
  }

  async function post(url, body) {
    try {
      const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const got = await r.json();
      return r.ok ? got : { error: got.error || "Not saved" };
    } catch { return { error: "Not saved: dev/edit.py isn't answering" }; }
  }

  // Blocks are numbered by the server, so adding or removing one reloads.
  function reload(focus) {
    leaving = true;
    sessionStorage.setItem(KEY, JSON.stringify({ focus }));
    location.reload();
  }

  async function save(b, parts) {
    const i = +b.dataset.e;
    const got = await post("/__save", { page: location.pathname, block: i, hash: b.dataset.h, parts });
    if (got.error) {
      b.classList.add("unsaved");
      say(got.error + " · your words are still here, copy them before reloading", true);
      return false;
    }
    b.classList.remove("unsaved");
    if (parts.length === 1) {
      b.dataset.h = got.hash;
      if (document.activeElement !== b) b.innerHTML = got.html;
      b.was = b.innerHTML;
      say("saved " + got.file);
    }
    return true;
  }

  document.addEventListener("focusin", e => {
    const b = e.target.closest?.("[data-e]");
    if (on && b && !b.classList.contains("unsaved")) b.was = b.innerHTML;
  });

  document.addEventListener("focusout", async e => {
    const b = e.target.closest?.("[data-e]");
    // Switching windows blurs the page but leaves the block active.
    if (!on || leaving || !b || document.activeElement === b) return;
    if (!b.textContent.trim()) {
      if (!("free" in b.dataset)) { b.innerHTML = b.was; say("That one can't be removed here", true); return; }
      const next = e.relatedTarget?.closest?.("[data-e]");
      if (await save(b, [])) {
        const n = next ? +next.dataset.e : null;
        reload(n === null ? null : n > +b.dataset.e ? n - 1 : n);
      }
    } else if (b.innerHTML !== b.was) save(b, [b.innerHTML]);
  });

  function html(range) {
    const d = document.createElement("div");
    d.append(range.cloneContents());
    return d.innerHTML;
  }

  async function split(b) {
    const sel = getSelection().getRangeAt(0);
    const head = document.createRange(), tail = document.createRange();
    head.selectNodeContents(b); head.setEnd(sel.startContainer, sel.startOffset);
    tail.selectNodeContents(b); tail.setStart(sel.endContainer, sel.endOffset);
    if (!head.toString().trim()) return;
    leaving = true;
    if (await save(b, [html(head), html(tail)])) reload(+b.dataset.e + 1);
    else leaving = false;
  }

  document.addEventListener("keydown", async e => {
    if (e.isComposing || leaving) return;
    const b = on && document.activeElement?.closest("[data-e]");
    if (b) {
      if (e.key === "Escape") { e.preventDefault(); b.blur(); }
      else if (e.key === "Enter") {
        e.preventDefault();
        if ("free" in b.dataset && !e.ctrlKey && !e.metaKey) split(b); else b.blur();
      }
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select")) return;
    if (e.key === "e") { e.preventDefault(); set(!on); }
    else if (on && e.key === "Escape") set(false);
    else if (on && e.key === "z") {
      const got = await post("/__undo", {});
      if (got.error) say(got.error, true); else reload(null);
    }
  });

  addEventListener("beforeunload", e => {
    const b = document.activeElement?.closest("[data-e]");
    if (!leaving && on && (document.querySelector(".unsaved") || (b && b.innerHTML !== b.was))) e.preventDefault();
  });

  const back = sessionStorage.getItem(KEY);
  if (back) {
    sessionStorage.removeItem(KEY);
    set(true);
    const { focus } = JSON.parse(back);
    if (focus !== null) blocks().find(b => +b.dataset.e === focus)?.focus();
  }
})();

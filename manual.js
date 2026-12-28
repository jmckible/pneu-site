// The manual's two lists. On the left, the topic being read is marked; on the
// right are that topic's headings, the one being read marked too.
(() => {
  const nav = document.querySelector(".doc-nav");
  const toc = document.querySelector(".doc-toc");
  const strip = matchMedia("(max-width: 860px)");
  const topics = [...nav.querySelectorAll("a")].map(a => {
    const el = document.getElementById(a.hash.slice(1));
    return { a, el, heads: [...el.querySelectorAll("h3[id]")] };
  });

  let on = null, at = null, links = [];
  const spy = () => {
    // The reading line sits a little under the header. The last heading above
    // it is what's being read; at the very end of the page, the last topic.
    const line = document.querySelector(".doc-top").offsetHeight + 90;
    const above = el => el.getBoundingClientRect().top <= line;
    let t = topics.findLast(x => above(x.el)) || topics[0];
    if (innerHeight + scrollY >= document.documentElement.scrollHeight - 2) t = topics.at(-1);
    const h = t.heads.findLast(above) || null;

    if (t !== on) {
      on?.a.removeAttribute("aria-current");
      t.a.setAttribute("aria-current", "true");
      on = t; at = undefined;
      const cap = document.createElement("p"), list = document.createElement("ol");
      cap.className = "toc-cap";
      cap.textContent = "On this page";
      links = t.heads.map(head => {
        const item = document.createElement("li"), link = document.createElement("a");
        link.href = "#" + head.id;
        link.textContent = head.textContent;
        item.append(link);
        list.append(item);
        return link;
      });
      toc.replaceChildren(cap, list);
      toc.hidden = !links.length;
      if (strip.matches) nav.scrollTo({ left: t.a.offsetLeft - (nav.clientWidth - t.a.offsetWidth) / 2 });
    }
    if (h !== at) {
      at = h;
      links.forEach((l, i) => l.classList.toggle("at", t.heads[i] === h));
    }
  };

  let queued = false;
  const later = () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; spy(); }); } };
  addEventListener("scroll", later, { passive: true });
  addEventListener("resize", later);
  spy();

  // The install prompt's copy button, as on the home page.
  for (const btn of document.querySelectorAll(".copy")) btn.addEventListener("click", async () => {
    const cmd = btn.closest(".prompt").querySelector(".cmd");
    let ok = false;
    try { await navigator.clipboard.writeText(cmd.textContent.trim()); ok = true; } catch {}
    if (!ok) {
      const r = document.createRange(); r.selectNodeContents(cmd);
      const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r);
      try { ok = document.execCommand("copy"); } catch {}
    }
    btn.textContent = ok ? "copied" : "⌃C";
    btn.classList.toggle("done", ok);
    setTimeout(() => { btn.textContent = "copy"; btn.classList.remove("done"); }, 2200);
  });
})();

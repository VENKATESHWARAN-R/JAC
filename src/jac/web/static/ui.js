// JAC web UI — chrome behavior shared by every page (the Console + the Control
// Panel). Three concerns, all vanilla so there's no build step:
//   1. left-rail collapse (persisted)
//   2. the management drawer (open on a nav click, close on scrim/✕/Esc, expand)
//   3. marking the active nav item
// HTMX does the actual fragment loading (hx-get on the nav buttons → #drawer-body);
// this file only drives the show/hide chrome around it.
(() => {
  "use strict";

  // ----- left rail collapse -----
  const RAIL_KEY = "jac.rail.collapsed";
  const railToggle = document.getElementById("rail-toggle");
  const setRail = (on) => {
    document.body.classList.toggle("rail-collapsed", on);
    try { localStorage.setItem(RAIL_KEY, on ? "1" : "0"); } catch (e) {}
  };
  try { if (localStorage.getItem(RAIL_KEY) === "1") document.body.classList.add("rail-collapsed"); } catch (e) {}
  if (railToggle) railToggle.addEventListener("click", () => setRail(!document.body.classList.contains("rail-collapsed")));

  // ----- drawer -----
  const body = document.body;
  const title = document.getElementById("drawer-title");
  const drawerBody = document.getElementById("drawer-body");
  const expandBtn = document.getElementById("drawer-expand");
  let activeOpener = null;

  function openDrawer(opener) {
    if (opener) {
      activeOpener = opener;
      if (opener.dataset.title && title) title.textContent = opener.dataset.title;
      markActive(opener);
    }
    body.classList.add("drawer-open");
  }
  function closeDrawer() {
    body.classList.remove("drawer-open", "drawer-wide");
    markActive(null);
    activeOpener = null;
  }
  function markActive(el) {
    document.querySelectorAll(".nav-item.on").forEach((n) => n.classList.remove("on"));
    if (el && el.classList.contains("nav-item")) el.classList.add("on");
  }

  // Open on any element that asked to (nav items, the doctor button, …). The
  // hx-get on the same element loads the fragment into #drawer-body.
  document.addEventListener("click", (e) => {
    const opener = e.target.closest("[data-drawer-open]");
    if (opener) { openDrawer(opener); return; }
    if (e.target.closest("[data-drawer-close]")) closeDrawer();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && body.classList.contains("drawer-open")) closeDrawer();
  });
  if (expandBtn) expandBtn.addEventListener("click", () => body.classList.toggle("drawer-wide"));

  // A fragment can ask to reuse the drawer chrome after an htmx swap (e.g. set a
  // fresh title, or signal "I'm a wide editor"). It does so via data-attrs on the
  // swapped-in root, read here.
  document.body.addEventListener("htmx:afterSwap", (e) => {
    if (e.target !== drawerBody) return;
    const root = drawerBody.firstElementChild;
    if (root && root.dataset && root.dataset.drawerTitle && title) {
      title.textContent = root.dataset.drawerTitle;
    }
    if (root && root.dataset && root.dataset.drawerWide !== undefined) {
      body.classList.add("drawer-wide");
    }
  });

  // ----- top-bar profile / model switcher -----
  // Switches the live agent: posts to /chat/switch-* which rebuilds Gru with a
  // snapshot/rollback guard, so a missing key leaves the running agent untouched.
  const esc = (s) =>
    String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]
    );
  const jget = async (u) => (await fetch(u)).json();
  const jpost = async (u, b) =>
    (await fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) })).json();

  const pBtn = document.getElementById("tb-profile-btn");
  const pMenu = document.getElementById("tb-profile-menu");
  const mBtn = document.getElementById("tb-model-btn");
  const mMenu = document.getElementById("tb-model-menu");
  const tBtn = document.getElementById("tb-thinking-btn");
  const tMenu = document.getElementById("tb-thinking-menu");
  const tWrap = document.getElementById("tb-thinking-wrap");
  const pName = document.getElementById("tb-profile-name");
  const mName = document.getElementById("tb-model-name");
  const tName = document.getElementById("tb-thinking-name");

  const closeMenus = () => {
    if (pMenu) pMenu.hidden = true;
    if (mMenu) mMenu.hidden = true;
    if (tMenu) tMenu.hidden = true;
  };
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".tb-switch")) closeMenus();
  });

  const applyThinkingChrome = (d) => {
    if (!tWrap) return;
    if (d && d.supports_thinking && (d.thinking_efforts || []).length) {
      tWrap.hidden = false;
      if (tName) tName.textContent = d.current_thinking_label || d.label || "default";
    } else {
      tWrap.hidden = true;
    }
  };

  const applyOk = (r) => {
    if (mName && r.model) mName.textContent = r.model;
    if (pName && r.profile) pName.textContent = r.profile;
    if (r.label != null && tName) tName.textContent = r.label;
  };
  const menuError = (menu, msg) => {
    menu.innerHTML = `<div class="tb-menu-empty" style="color:var(--danger)">${esc(msg)}</div>`;
  };
  const onResult = (menu, r) => {
    if (r && r.ok) {
      applyOk(r);
      closeMenus();
    } else {
      menuError(menu, (r && r.reason) || "switch failed");
    }
  };

  // ----- "Use in chat" from the Skills drawer -----
  // Mirrors the CLI's `/skill use NAME`: seed a turn with the skill's body.
  // On success close the drawer so the turn is visible in the console behind it.
  document.addEventListener("click", async (e) => {
    const el = e.target.closest("[data-use-skill]");
    if (!el) return;
    e.preventDefault();
    const r = await jpost("/chat/use-skill", { name: el.dataset.useSkill });
    if (r && r.ok) closeDrawer();
    else alert((r && r.reason) || "could not use skill");
  });

  async function openProfileMenu() {
    if (!pMenu) return;
    closeMenus();
    const d = await jget("/chat/switcher");
    applyThinkingChrome(d);
    pMenu.innerHTML = (d.profiles || []).length
      ? d.profiles
          .map(
            (p) =>
              `<button class="tb-opt ${p === d.current_profile ? "on" : ""}" data-p="${esc(p)}">${esc(p)}</button>`
          )
          .join("")
      : `<div class="tb-menu-empty">No profiles — add one under Profiles.</div>`;
    pMenu.hidden = false;
    pMenu.querySelectorAll(".tb-opt").forEach((b) => {
      b.onclick = async () => {
        const r = await jpost("/chat/switch-profile", { profile: b.dataset.p });
        onResult(pMenu, r);
        if (r && r.ok) applyThinkingChrome(await jget("/chat/switcher"));
      };
    });
  }

  async function openModelMenu() {
    if (!mMenu) return;
    closeMenus();
    const d = await jget("/chat/switcher");
    applyThinkingChrome(d);
    let html = "";
    const models = d.models || [];
    if (models.length) {
      const tiers = {};
      models.forEach((m) => (tiers[m.tier] = tiers[m.tier] || []).push(m.model));
      for (const t of Object.keys(tiers)) {
        html += `<div class="tb-group">${esc(t)}</div>`;
        html += tiers[t]
          .map(
            (m) =>
              `<button class="tb-opt ${m === d.current_model ? "on" : ""}" data-m="${esc(m)}">${esc(m)}</button>`
          )
          .join("");
      }
    } else {
      html = `<div class="tb-menu-empty">No profile models — pick a profile first.</div>`;
    }
    html += `<div class="tb-adhoc"><input type="text" id="tb-adhoc-input" placeholder="provider:model-id"><button class="small" id="tb-adhoc-go">Use</button></div>`;
    mMenu.innerHTML = html;
    mMenu.hidden = false;
    mMenu.querySelectorAll(".tb-opt").forEach((b) => {
      b.onclick = async () => {
        const r = await jpost("/chat/switch-model", { model: b.dataset.m });
        onResult(mMenu, r);
        if (r && r.ok) applyThinkingChrome(await jget("/chat/switcher"));
      };
    });
    const inp = document.getElementById("tb-adhoc-input");
    const go = document.getElementById("tb-adhoc-go");
    const submit = async () => {
      const v = inp.value.trim();
      if (v) {
        const r = await jpost("/chat/switch-model", { model: v });
        onResult(mMenu, r);
        if (r && r.ok) applyThinkingChrome(await jget("/chat/switcher"));
      }
    };
    if (go) go.onclick = submit;
    if (inp)
      inp.onkeydown = (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          submit();
        }
      };
  }

  async function openThinkingMenu() {
    if (!tMenu) return;
    closeMenus();
    const d = await jget("/chat/switcher");
    applyThinkingChrome(d);
    const levels = d.thinking_efforts || [];
    if (!d.supports_thinking || !levels.length) {
      tMenu.innerHTML = `<div class="tb-menu-empty">This model has no thinking control.</div>`;
      tMenu.hidden = false;
      return;
    }
    let html = `<div class="tb-group">effort</div>`;
    const current = d.current_thinking == null ? "default" : d.current_thinking;
    html += levels
      .map(
        (lv) =>
          `<button class="tb-opt ${lv === current ? "on" : ""}" data-t="${esc(lv)}">${esc(lv)}</button>`
      )
      .join("");
    html += `<div class="tb-group">session</div>`;
    html += `<button class="tb-opt" data-t="reset">reset to default</button>`;
    if (d.thinking_always_on) {
      html += `<div class="tb-menu-empty">Always-on model — off lowers effort.</div>`;
    }
    tMenu.innerHTML = html;
    tMenu.hidden = false;
    tMenu.querySelectorAll(".tb-opt").forEach((b) => {
      b.onclick = async () => onResult(tMenu, await jpost("/chat/thinking", { effort: b.dataset.t }));
    });
  }

  if (pBtn)
    pBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      pMenu.hidden ? openProfileMenu() : closeMenus();
    });
  if (mBtn)
    mBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      mMenu.hidden ? openModelMenu() : closeMenus();
    });
  if (tBtn)
    tBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      tMenu.hidden ? openThinkingMenu() : closeMenus();
    });

  // ----- readiness dot (top bar) + thinking chrome -----
  (async () => {
    const dot = document.getElementById("tb-dot");
    try {
      const d = await jget("/chat/switcher");
      applyThinkingChrome(d);
    } catch (e) {
      /* leave hidden */
    }
    if (!dot) return;
    try {
      const { status } = await jget("/doctor.json");
      dot.classList.add(status === "bad" ? "bad" : status === "warn" ? "warn" : "ok");
    } catch (e) {
      /* leave neutral */
    }
  })();
})();

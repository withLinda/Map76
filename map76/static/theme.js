// Run in the head, before the first paint, on both the map and feedback pages.
(() => {
  const key = "map76:theme";
  const device = matchMedia("(prefers-color-scheme: dark)");
  const root = document.documentElement;
  let choice;
  let toggle;

  function apply() {
    const theme = choice ?? (device.matches ? "dark" : "light");
    root.dataset.theme = theme;
    if (!toggle) return;
    toggle.setAttribute("aria-checked", String(theme === "dark"));
    toggle.title = theme === "dark" ? "Switch to light mode" : "Switch to dark mode";
    document.querySelector('meta[name="theme-color"]').content =
      getComputedStyle(document.querySelector(".masthead")).backgroundColor;
  }

  function restore() {
    try {
      const saved = localStorage.getItem(key);
      choice = saved === "light" || saved === "dark" ? saved : null;
    } catch { /* Storage may be blocked. Keep the current page's choice. */ }
    apply();
  }

  restore();
  // The first change is to "interactive", before deferred map or board scripts run.
  document.addEventListener("readystatechange", () => {
    toggle = document.getElementById("theme-toggle");
    toggle.addEventListener("click", () => {
      choice = root.dataset.theme === "dark" ? "light" : "dark";
      apply();
      try { localStorage.setItem(key, choice); } catch { /* In-memory only. */ }
    });
    apply();
  }, {once: true});
  device.addEventListener("change", () => { if (!choice) apply(); });
  window.addEventListener("storage", event => {
    if (event.key === key || event.key === null) restore();
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) restore();
    else apply(); // The header stylesheet may have finished after the HTML.
  });
})();

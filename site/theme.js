// Light/dark mode. Follows the system setting until the visitor picks one; the choice is kept
// in localStorage (this browser only). Loaded in <head> so the page never flashes the wrong mode.
(function () {
  var KEY = "zbr:theme", root = document.documentElement;
  function saved() { try { return localStorage.getItem(KEY); } catch (e) { return null; } }
  function system() { return window.matchMedia && matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark"; }
  function current() { return root.dataset.theme || system(); }
  var s = saved();
  if (s === "light" || s === "dark") root.dataset.theme = s;
  function label(btn) {
    var next = current() === "dark" ? "light" : "dark";
    btn.textContent = next === "light" ? "☀" : "☾";
    btn.setAttribute("aria-label", "Switch to " + next + " mode");
    btn.title = "Switch to " + next + " mode";
  }
  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".theme-toggle").forEach(function (btn) {
      label(btn);
      btn.addEventListener("click", function () {
        var next = current() === "dark" ? "light" : "dark";
        root.dataset.theme = next;
        try { localStorage.setItem(KEY, next); } catch (e) { /* private mode */ }
        label(btn);
      });
    });
  });
})();

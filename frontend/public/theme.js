// Sets <html data-theme> before the page draws, so there is no flash of the wrong theme.
// The choice ("system", "dark" or "light") lives in this browser; src/theme.ts changes it.
(function () {
  var choice = "system";
  try {
    choice = localStorage.getItem("clipmaker-theme") || "system";
  } catch (e) {}
  var dark = choice === "dark" || (choice !== "light" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
})();

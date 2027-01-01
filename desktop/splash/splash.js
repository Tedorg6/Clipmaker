// The desktop app shows this page while the back end starts, and again if it can't start. It switches the
// page with the part after "#": #problem=crashed or #installing=0.3.1, for example. The buttons are plain links that the desktop
// app catches (/do/retry, /do/logs), so this page needs no access to the desktop app at all.
(function () {
  var problems = {
    crashed: ["ClipMaker stopped unexpectedly",
      "It stopped twice in a row, so it wasn't started again. Nothing you made is lost."],
    timeout: ["ClipMaker is taking too long to start",
      "It didn't answer within three minutes. A very busy or slow disk can cause this. Nothing you made is lost."],
    missing: ["Part of ClipMaker is missing",
      "The program that does the work wasn't found or couldn't run. Installing ClipMaker again should fix it; your projects are kept."],
    already_running: ["ClipMaker is still closing",
      "The last session hasn't finished closing yet. Try again in a few seconds."],
    display: ["The window stopped showing ClipMaker",
      "The part of the window that draws pages stopped twice in a row. ClipMaker itself kept running, and anything it was making carries on.",
      "/do/reload"]
  };

  function show() {
    var match = /problem=([a-z_]+)/.exec(location.hash);
    var problem = match && problems[match[1]] ? match[1] : null;
    var installing = !problem && /^#installing=([0-9][0-9A-Za-z.+-]{0,40})(&password)?$/.exec(location.hash);
    document.getElementById("starting").hidden = !!(problem || installing);
    document.getElementById("installing").hidden = !installing;
    document.getElementById("problem").hidden = !problem;
    if (installing) {
      document.getElementById("installing-title").textContent = "Installing ClipMaker " + installing[1];
      document.getElementById("installing-password").hidden = !installing[2];
    }
    if (problem) {
      document.getElementById("problem-title").textContent = problems[problem][0];
      document.getElementById("problem-body").textContent = problems[problem][1];
      // "Try again" restarts the back end, except where only the page needs loading again.
      document.querySelector(".button.primary").setAttribute("href", problems[problem][2] || "/do/retry");
      document.querySelector(".button.primary").focus();
    }
  }

  window.addEventListener("hashchange", show);
  show();
  setTimeout(function () { document.getElementById("slow").hidden = false; }, 8000);
})();

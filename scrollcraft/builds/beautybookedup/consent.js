(function () {
  var script = document.currentScript;
  var gtmId = script ? script.getAttribute("data-gtm-id") : "";
  var KEY = "bbu_analytics_consent";
  if (!gtmId) { return; }

  function read() { try { return window.localStorage.getItem(KEY); } catch (e) { return null; } }
  function write(v) { try { window.localStorage.setItem(KEY, v); } catch (e) { /* ignore */ } }

  function loadTagManager() {
    if (window.__gtmLoaded) { return; }
    window.__gtmLoaded = true;
    window.dataLayer = window.dataLayer || [];
    window.dataLayer.push({ "gtm.start": new Date().getTime(), event: "gtm.js" });
    var tag = document.createElement("script");
    tag.async = true;
    tag.src = "https://www.googletagmanager.com/gtm.js?id=" + encodeURIComponent(gtmId);
    document.head.appendChild(tag);
  }

  function build() {
    var style = document.createElement("style");
    style.textContent =
      ".bbu-consent{position:fixed;left:1rem;right:1rem;bottom:1rem;max-width:34rem;z-index:2147483000;" +
      "background:#fff;color:#222;border:1px solid #ddd;border-radius:.5rem;padding:1rem;" +
      "box-shadow:0 .5rem 1.5rem rgba(0,0,0,.18);font:15px/1.45 system-ui,sans-serif}" +
      ".bbu-consent[hidden]{display:none}.bbu-consent p{margin:0 0 .75rem}.bbu-consent a{color:inherit;text-decoration:underline}" +
      ".bbu-consent button{font:inherit;padding:.45rem .9rem;border-radius:.4rem;border:1px solid #C4325B;cursor:pointer;margin-right:.5rem}" +
      ".bbu-consent .bbu-yes{background:#C4325B;color:#fff}.bbu-consent .bbu-no{background:#fff;color:#C4325B}";
    document.head.appendChild(style);

    var box = document.createElement("div");
    box.className = "bbu-consent";
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-label", "Cookie choice");
    box.hidden = true;
    box.innerHTML =
      '<p>We would like to use analytics cookies to count visits and see which pages help. ' +
      'We only do this if you say yes. See our <a href="cookies.html">cookie policy</a>.</p>' +
      '<button type="button" class="bbu-yes">Accept</button>' +
      '<button type="button" class="bbu-no">Decline</button>';
    document.body.appendChild(box);

    box.querySelector(".bbu-yes").addEventListener("click", function () {
      write("granted"); box.hidden = true; loadTagManager();
    });
    box.querySelector(".bbu-no").addEventListener("click", function () {
      var was = read() === "granted";
      write("denied"); box.hidden = true;
      if (was) { window.location.reload(); }
    });

    var footer = document.querySelector("footer");
    if (footer) {
      var link = document.createElement("a");
      link.href = "#";
      link.textContent = "Cookie choice";
      link.className = "bbu-cookie-choice";
      link.addEventListener("click", function (e) { e.preventDefault(); box.hidden = false; });
      var holder = footer.querySelector("p") || footer;
      holder.appendChild(document.createTextNode(" · "));
      holder.appendChild(link);
    }

    var choice = read();
    if (choice === "granted") { loadTagManager(); }
    else if (choice !== "denied") { box.hidden = false; }
  }

  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", build); }
  else { build(); }
})();

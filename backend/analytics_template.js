// analytics.js: cookie choice + visitor statistics for the public pages of domailit.com
//
// Google Analytics and Microsoft Clarity are loaded ONLY after the visitor clicks
// "Accept" on the cookie banner. "Reject" keeps them off. The choice is remembered
// for a year, and "Cookie settings" links (data-cookie-settings) open the banner again.
// The inbox never loads this file.
(function () {
  var GA = "__GA__", CLARITY = "__CLARITY__";
  if (!GA && !CLARITY) return;                                   // no statistics → no banner needed
  if (!/(^|\.)domailit\.com$/.test(location.hostname)) return;   // never count local testing

  var KEY = "dm_cookie_consent";
  var YEAR = 365 * 24 * 3600 * 1000;
  // "Do Not Track" / "Global Privacy Control": treated as Reject, no banner
  var optedOut = navigator.globalPrivacyControl === true || navigator.doNotTrack === "1";

  function readChoice() {
    try {
      var saved = JSON.parse(localStorage.getItem(KEY) || "null");
      if (saved && (saved.choice === "granted" || saved.choice === "denied") && Date.now() - saved.at < YEAR) {
        return saved.choice;
      }
    } catch (e) { /* storage blocked: ask again */ }
    return null;
  }

  function saveChoice(choice) {
    try { localStorage.setItem(KEY, JSON.stringify({ choice: choice, at: Date.now(), v: 1 })); } catch (e) { /* ignore */ }
  }

  var loaded = false;
  function loadStatistics() {
    if (loaded) return;
    loaded = true;
    if (GA) {
      window.dataLayer = window.dataLayer || [];
      window.gtag = function () { window.dataLayer.push(arguments); };
      // Statistics only: nothing for advertising
      window.gtag("consent", "default", {
        analytics_storage: "granted", ad_storage: "denied", ad_user_data: "denied", ad_personalization: "denied"
      });
      window.gtag("js", new Date());
      window.gtag("config", GA);
      var g = document.createElement("script");
      g.async = true;
      g.src = "https://www.googletagmanager.com/gtag/js?id=" + encodeURIComponent(GA);
      document.head.appendChild(g);
    }
    if (CLARITY) {
      window.clarity = window.clarity || function () { (window.clarity.q = window.clarity.q || []).push(arguments); };
      window.clarity("consentv2", { ad_Storage: "denied", analytics_Storage: "granted" });
      var c = document.createElement("script");
      c.async = true;
      c.src = "https://www.clarity.ms/tag/" + encodeURIComponent(CLARITY);
      document.head.appendChild(c);
    }
  }

  // After "Reject" (when statistics already ran): remove their cookies on this site
  function removeStatisticsCookies() {
    var names = document.cookie.split(";").map(function (c) { return c.split("=")[0].trim(); })
      .filter(function (n) { return /^(_ga|_gid|_gat|_clck|_clsk|CLID|MUID)/.test(n); });
    var host = location.hostname, parts = host.split(".");
    var domains = ["", host, "." + host, "." + parts.slice(-2).join(".")];
    names.forEach(function (name) {
      domains.forEach(function (d) {
        document.cookie = name + "=; Max-Age=0; path=/" + (d ? "; domain=" + d : "");
      });
    });
  }

  // ---------- The banner ----------
  var CSS = [
    ".dm-cookie{position:fixed;left:24px;bottom:24px;z-index:2147483000;max-width:420px;box-sizing:border-box;",
    "padding:20px 20px 18px;border-radius:18px;border:1px solid var(--border,#E3E9F2);",
    "background:var(--surface,#fff);color:var(--text,#172B4D);font:400 14px/1.5 Inter,system-ui,-apple-system,'Segoe UI',sans-serif;",
    "box-shadow:0 18px 50px rgba(15,30,60,.18),0 2px 6px rgba(15,30,60,.06);",
    "transform:translateY(16px);opacity:0;transition:transform .35s cubic-bezier(.2,.8,.2,1),opacity .35s}",
    ".dm-cookie.show{transform:none;opacity:1}",
    ".dm-cookie h2{display:flex;align-items:center;gap:8px;margin:0 0 6px;font-size:16px;font-weight:700;letter-spacing:-.01em;color:inherit}",
    ".dm-cookie p{margin:0;color:var(--text-2,#64748B)}",
    ".dm-cookie a{color:var(--primary,#2459D6);font-weight:600;text-decoration:underline;text-underline-offset:2px}",
    ".dm-cookie .dm-row{display:flex;gap:10px;margin-top:16px}",
    ".dm-cookie button{flex:1;min-height:42px;border-radius:999px;font-weight:600;font-size:14px;line-height:1;font-family:inherit;cursor:pointer;",
    "transition:background .15s,border-color .15s,filter .15s}",
    ".dm-cookie .dm-no{background:transparent;color:var(--text,#172B4D);border:1.5px solid var(--border-strong,#D2DBE9)}",
    ".dm-cookie .dm-no:hover{border-color:var(--text-3,#8592A6)}",
    ".dm-cookie .dm-yes{background:var(--primary-btn,#2459D6);color:#fff;border:1.5px solid var(--primary-btn,#2459D6)}",
    ".dm-cookie .dm-yes:hover{filter:brightness(1.08)}",
    ".dm-cookie button:focus-visible{outline:3px solid var(--primary-ring,rgba(36,89,214,.35));outline-offset:2px}",
    ".dm-cookie .dm-x{position:absolute;top:10px;right:10px;flex:none;width:32px;min-height:32px;height:32px;padding:0;border:0;",
    "background:transparent;color:var(--text-3,#8592A6);font-size:20px;line-height:1;border-radius:50%}",
    ".dm-cookie .dm-x:hover{background:var(--surface-hover,#F2F6FE)}",
    "@media (max-width:560px){.dm-cookie{left:12px;right:12px;bottom:12px;max-width:none;padding:18px 16px 16px}}",
    "@media (prefers-reduced-motion:reduce){.dm-cookie{transition:none}}"
  ].join("");

  var banner = null;
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  }

  function closeBanner() {
    if (!banner) return;
    var b = banner;
    banner = null;
    b.classList.remove("show");
    setTimeout(function () { if (b.parentNode) b.parentNode.removeChild(b); }, 350);
  }

  function choose(choice) {
    var before = readChoice();
    saveChoice(choice);
    closeBanner();
    if (choice === "granted") loadStatistics();
    else if (loaded || before === "granted") { removeStatisticsCookies(); location.reload(); }
  }

  function openBanner(fromSettings) {
    if (banner || !document.body) return;
    if (!document.getElementById("dm-cookie-css")) {
      var style = el("style");
      style.id = "dm-cookie-css";
      style.textContent = CSS;
      document.head.appendChild(style);
    }
    banner = el("div", "dm-cookie");
    banner.setAttribute("role", "dialog");
    banner.setAttribute("aria-live", "polite");
    banner.setAttribute("aria-labelledby", "dm-cookie-title");

    var title = el("h2", null, "We value your privacy");
    title.id = "dm-cookie-title";
    var text = el("p", null, "We use essential cookies to keep you signed in. With your OK, we'd also use " +
      "Google Analytics and Microsoft Clarity to see how visitors use our public pages. Never inside your inbox, never for ads. ");
    var link = el("a", null, "Privacy policy");
    link.href = "/privacy.html#cookies";
    text.appendChild(link);

    var row = el("div", "dm-row");
    var no = el("button", "dm-no", "Reject");
    var yes = el("button", "dm-yes", "Accept");
    no.type = yes.type = "button";
    no.addEventListener("click", function () { choose("denied"); });
    yes.addEventListener("click", function () { choose("granted"); });
    row.appendChild(no);
    row.appendChild(yes);

    banner.appendChild(title);
    banner.appendChild(text);
    banner.appendChild(row);

    if (fromSettings) {  // reopened from "Cookie settings": can be closed without changing anything
      var x = el("button", "dm-x", "×");
      x.type = "button";
      x.setAttribute("aria-label", "Close");
      x.addEventListener("click", closeBanner);
      banner.appendChild(x);
      var now = readChoice();
      if (now) text.insertBefore(document.createTextNode(
        "Statistics are now " + (now === "granted" ? "on" : "off") + ". "), text.firstChild);
    }

    document.body.appendChild(banner);
    requestAnimationFrame(function () { requestAnimationFrame(function () { if (banner) banner.classList.add("show"); }); });
  }

  // "Cookie settings" links anywhere on the page
  document.addEventListener("click", function (event) {
    var t = event.target;
    var link = t && t.closest ? t.closest("[data-cookie-settings]") : null;
    if (!link) return;
    event.preventDefault();
    openBanner(true);
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && banner && banner.querySelector(".dm-x")) closeBanner();
  });

  var choice = readChoice();
  if (choice === "granted") loadStatistics();
  else if (choice === null && !optedOut) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { openBanner(false); });
    else openBanner(false);
  }
})();

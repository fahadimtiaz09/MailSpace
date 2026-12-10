// ============================================================
// oauth-consent.js — the "Allow" screen for "Continue with DoMailit"
// Another website asked to know who the person is. They choose Allow or Cancel.
// ============================================================
(async () => {
  const box = document.getElementById("consent");
  const requestId = new URLSearchParams(location.search).get("request") || "";

  function showProblem(message) {
    box.replaceChildren(
      el("h1", null, "This sign-in has expired"),
      el("p", "muted", message),
      Object.assign(el("a", "btn btn-primary btn-block", "Go to DoMailit"), { href: "/inbox" }),
    );
  }

  function appBadge(name) {
    const badge = el("span", "consent-app", (name.trim()[0] || "?").toUpperCase());
    badge.setAttribute("aria-hidden", "true");
    return badge;
  }

  let info;
  try {
    info = await api("/api/oauth/requests/" + encodeURIComponent(requestId));
  } catch (err) {
    if (err.status === 401) {
      location.href = "/login.html";
      return;
    }
    showProblem(err.message);
    return;
  }

  const appName = info.app.name;
  document.title = "Continue to " + appName + " · DoMailit";

  // DoMailit ⇄ app
  const pair = el("div", "consent-pair");
  const ours = el("span", "consent-ours");
  ours.innerHTML = document.querySelector(".consent-top .logo").outerHTML; // our own static logo
  const link = el("span", "consent-link");
  link.append(icon("arrow-circle", "i-sm"));
  pair.append(ours, link, appBadge(appName));

  const title = el("h1");
  title.append(el("strong", null, appName), document.createTextNode(" wants to use your DoMailit account"));

  const site = el("p", "muted consent-site");
  site.append(icon("globe", "i-sm"));
  const siteLink = el("a", null, info.app.website_host);
  siteLink.href = info.app.website;
  siteLink.target = "_blank";
  siteLink.rel = "noopener noreferrer";
  site.append(siteLink);

  // Which account
  const account = el("div", "consent-account");
  account.append(avatar(info.account.email, "", info.account.name));
  const who = el("div", "grow");
  who.append(el("strong", "truncate", info.account.name), el("span", "truncate", info.account.email));
  const switchLink = el("a", "consent-switch", "Switch");
  switchLink.href = info.switch_url;
  account.append(who, switchLink);

  // What they will see
  const listTitle = el("p", "consent-label", appName + " will be able to:");
  const list = el("ul", "consent-scopes");
  info.scopes.forEach((scope) => {
    const li = el("li");
    li.append(icon("check-circle", "i-sm"), el("span", null, scope.text));
    list.append(li);
  });

  const never = el("div", "consent-never");
  never.append(icon("lock", "i-sm"),
    el("span", null, appName + " can't read your emails, see your password or send email as you."));

  const warn = el("p", "consent-note");
  warn.textContent = info.app.official
    ? "This app is made by DoMailit."
    : "This app is made by its own developer, not by DoMailit. Only continue if you trust " +
      info.app.website_host + ". You'll be sent to " + info.app.redirect_host + ".";

  const message = el("div", "alert hidden");
  message.setAttribute("role", "alert");

  const actions = el("div", "consent-actions");
  const cancel = el("button", "btn btn-lg", "Cancel");
  const allow = el("button", "btn btn-primary btn-lg", "Allow");
  cancel.type = allow.type = "button";
  actions.append(cancel, allow);

  async function decide(isAllowed, button) {
    setBusy(button, true, isAllowed ? "Continuing…" : "Cancelling…");
    cancel.disabled = allow.disabled = true;
    try {
      const data = await api("/api/oauth/requests/" + encodeURIComponent(requestId), {
        method: "POST", body: { allow: isAllowed },
      });
      location.href = data.redirect; // back to the app (an address its developer registered)
    } catch (err) {
      setBusy(button, false);
      message.textContent = err.message;
      message.classList.remove("hidden");
    }
  }
  allow.addEventListener("click", () => decide(true, allow));
  cancel.addEventListener("click", () => decide(false, cancel));

  const foot = el("p", "hint consent-foot");
  foot.append(document.createTextNode("You can remove " + appName + "'s access any time in "));
  const settings = el("a", null, "Settings → Connected apps");
  settings.href = "/settings.html#connected-apps";
  settings.target = "_blank";
  foot.append(settings, document.createTextNode("."));

  box.replaceChildren(pair, title, site, account, listTitle, list, never, warn, message, actions, foot);
  allow.focus();
})();

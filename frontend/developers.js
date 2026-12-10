// ============================================================
// developers.js — Developer portal: register apps for "Continue with DoMailit"
// ============================================================
const appsBox = document.getElementById("dev-apps");
const newAppBtn = document.getElementById("new-app-btn");
let canCreate = true;

// ---------- Endpoints ----------
(function showEndpoints() {
  const base = location.origin;
  const rows = [
    ["Discovery", base + "/.well-known/openid-configuration"],
    ["Authorize", base + "/oauth/authorize"],
    ["Token", base + "/oauth/token"],
    ["User info", base + "/oauth/userinfo"],
    ["Scopes", "openid profile email"],
  ];
  const list = document.getElementById("endpoints");
  rows.forEach(([name, value]) => {
    const dd = el("dd");
    dd.append(el("code", null, value), copyButton(value));
    list.append(el("dt", null, name), dd);
  });
})();

// ---------- Apps ----------
function secretBox(secret) {
  const box = el("div", "dev-secret");
  box.append(el("p", null, "Your client secret. Copy it now: for your safety it won't be shown again. " +
    "Keep it on your server (an environment variable), never in browser or app code."));
  const row = el("div", "row");
  row.append(el("code", null, secret), copyButton(secret));
  box.append(row);
  return box;
}

function kv(list, name, value, copy = true) {
  const dd = el("dd");
  if (Array.isArray(value)) {
    dd.classList.add("stack");
    value.forEach((v) => dd.append(el("code", null, v)));
  } else {
    dd.append(el("code", null, value));
    if (copy) dd.append(copyButton(value));
  }
  list.append(el("dt", null, name), dd);
}

function appCard(app, secret) {
  const card = el("article", "dev-app");
  const head = el("div", "dev-app-head");
  const badge = el("span", "consent-app", (app.name.trim()[0] || "?").toUpperCase());
  badge.setAttribute("aria-hidden", "true");
  const text = el("div", "grow");
  text.append(el("h3", "truncate", app.name),
    el("p", null, (app.type === "public" ? "Public app (PKCE, no secret)" : "Web app with a server") +
      " · " + app.users + (app.users === 1 ? " person signed in" : " people signed in")));
  head.append(badge, text);

  const list = el("dl", "dev-kv");
  kv(list, "Client ID", app.client_id);
  if (app.type === "confidential") {
    const dd = el("dd");
    dd.append(el("code", null, "•••• •••• " + (app.secret_hint || "")));
    list.append(el("dt", null, "Client secret"), dd);
  }
  kv(list, "Website", app.website, false);
  kv(list, "Redirect URIs", app.redirect_uris);

  const actions = el("div", "dev-app-actions");
  const edit = el("button", "btn btn-sm", "Edit");
  edit.type = "button";
  edit.addEventListener("click", () => appForm(app));
  actions.append(edit);
  if (app.type === "confidential") {
    const rotate = el("button", "btn btn-sm", "New client secret");
    rotate.type = "button";
    rotate.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "Make a new client secret?",
        message: "The old secret stops working right away. Update it on your server straight after.",
        confirmText: "Make new secret", iconName: "key",
      });
      if (!ok) return;
      try {
        const data = await api("/api/developers/apps/" + app.client_id + "/secret", { method: "POST" });
        card.replaceWith(appCard(data.app, data.app.client_secret));
        toast("New client secret made. Copy it now.", "success");
      } catch (err) { toast(err.message, "error"); }
    });
    actions.append(rotate);
  }
  const del = el("button", "btn btn-sm btn-danger", "Delete");
  del.type = "button";
  del.addEventListener("click", async () => {
    const ok = await confirmDialog({
      title: "Delete " + app.name + "?",
      message: "\"Continue with DoMailit\" stops working for this app, and everyone who used it is signed out of it. This can't be undone.",
      confirmText: "Delete app", danger: true,
    });
    if (!ok) return;
    try {
      await api("/api/developers/apps/" + app.client_id, { method: "DELETE" });
      toast(app.name + " was deleted.", "success");
      loadApps();
    } catch (err) { toast(err.message, "error"); }
  });
  actions.append(del);

  card.append(head, list);
  if (secret) card.append(secretBox(secret));
  card.append(actions);
  return card;
}

async function loadApps() {
  try {
    const data = await api("/api/developers/apps");
    canCreate = data.can_create;
    newAppBtn.disabled = !canCreate || data.apps.length >= data.max;
    if (!canCreate) document.getElementById("apps-note").textContent =
      "Temporary accounts can't register apps. Use a regular DoMailit account.";
    appsBox.replaceChildren();
    if (!data.apps.length) {
      const empty = el("div", "dev-empty");
      empty.append(el("p", null, "No apps yet. Press \"New app\" to get your client ID."));
      appsBox.append(empty);
      return;
    }
    data.apps.forEach((app) => appsBox.append(appCard(app)));
  } catch (err) {
    appsBox.replaceChildren(el("p", null, err.message));
  }
}

// ---------- New / edit app ----------
function field(labelText, input, hintText) {
  const wrap = el("div", "field");
  const label = el("label", null, labelText);
  input.id = "f-" + Math.random().toString(36).slice(2);
  label.htmlFor = input.id;
  wrap.append(label, input);
  if (hintText) wrap.append(el("p", "hint", hintText));
  return wrap;
}

function appForm(app) {
  const editing = Boolean(app);
  const box = el("div", "modal");
  const head = el("div", "modal-head");
  const headText = el("div");
  headText.append(el("h2", null, editing ? "Edit " + app.name : "New app"),
    el("p", null, "People see the name and website on the Allow screen."));
  head.append(headText);

  const body = el("div", "modal-body dev-form");
  const msg = el("div", "alert alert-error hidden");
  msg.setAttribute("role", "alert");

  const name = el("input", "input");
  name.maxLength = 40;
  name.value = app?.name || "";
  name.placeholder = "My Notes App";
  const website = el("input", "input");
  website.type = "url";
  website.value = app?.website || "";
  website.placeholder = "https://mynotes.com";
  const redirects = el("textarea", "textarea");
  redirects.value = (app?.redirect_uris || []).join("\n");
  redirects.placeholder = "https://mynotes.com/auth/domailit/callback\nhttp://localhost:3000/auth/domailit/callback";
  redirects.spellcheck = false;

  body.append(msg, field("App name", name),
    field("Website", website, "Must start with https://"),
    field("Redirect URIs", redirects,
      "One per line. DoMailit only sends people back to these exact addresses. http:// works only for localhost while testing."));

  let typeRadios = [];
  if (!editing) {
    const types = el("div", "dev-type");
    types.setAttribute("role", "radiogroup");
    types.setAttribute("aria-label", "App type");
    [["confidential", "Web app with a server", "Node, PHP, Python, Laravel, Django… Gets a client secret."],
     ["public", "Browser or mobile app only", "React, Vue, Flutter… No secret; must use PKCE."]].forEach(([value, title, note], i) => {
      const label = el("label");
      const radio = el("input");
      radio.type = "radio";
      radio.name = "dev-type";
      radio.value = value;
      radio.checked = i === 0;
      typeRadios.push(radio);
      const text = el("span");
      text.append(el("strong", null, title), el("small", null, note));
      label.append(radio, text);
      types.append(label);
    });
    body.append(types);
  }

  const foot = el("div", "modal-foot");
  const cancel = el("button", "btn", "Cancel");
  const save = el("button", "btn btn-primary", editing ? "Save" : "Create app");
  cancel.type = save.type = "button";
  foot.append(cancel, save);
  box.append(head, body, foot);

  const close = openModal(box);
  name.focus();
  cancel.addEventListener("click", close);
  save.addEventListener("click", async () => {
    msg.classList.add("hidden");
    const payload = {
      name: name.value.trim(),
      website: website.value.trim(),
      redirect_uris: redirects.value.split(/\s+/).filter(Boolean),
    };
    if (!editing) payload.type = typeRadios.find((r) => r.checked).value;
    setBusy(save, true, editing ? "Saving…" : "Creating…");
    try {
      const data = editing
        ? await api("/api/developers/apps/" + app.client_id, { method: "PATCH", body: payload })
        : await api("/api/developers/apps", { method: "POST", body: payload });
      close();
      if (editing) {
        toast("Saved.", "success");
        loadApps();
      } else {
        await loadApps();
        appsBox.querySelector(".dev-empty")?.remove();
        appsBox.firstElementChild?.replaceWith(appCard(data.app, data.app.client_secret));
        toast(data.app.name + " is ready.", "success");
      }
    } catch (err) {
      setBusy(save, false);
      msg.textContent = err.message;
      msg.classList.remove("hidden");
    }
  });
}

newAppBtn.addEventListener("click", () => appForm(null));
Shell.userReady.then(loadApps).catch(() => {});

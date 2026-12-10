// ============================================================
// settings.js — profile, appearance, sending addresses, security.
// Needs api.js, ui.js and shell.js.
// ============================================================

const ACCOUNT_LABELS = {
  regular: "Regular — doesn't expire",
  temp15: "Temporary — 15 days",
  temp30: "Temporary — 30 days",
};

function settingRow(label, value, note) {
  const row = el("div", "setting-row");
  const text = el("div", "grow");
  text.append(el("strong", null, label));
  if (note) text.append(el("p", null, note));
  const cell = el("div", "value");
  if (value instanceof Node) cell.append(value); else cell.textContent = value;
  row.append(text, cell);
  return row;
}

function renderProfile(u) {
  const hero = document.getElementById("profile-hero");
  const text = el("div", "grow");
  text.style.minWidth = "0";
  text.append(el("h3", null, u.display_name || u.username), el("p", null, u.email));

  // Profile picture: change / remove
  const photoBox = el("div", "profile-photo");
  photoBox.append(avatar(u.email, "profile", u.display_name));
  const actions = el("div", "profile-photo-actions");
  const change = el("button", "btn btn-sm", u.avatar ? "Change photo" : "Upload photo");
  change.type = "button";
  change.prepend(icon("image", "i-sm"));
  change.addEventListener("click", () => pickPhoto(change));
  actions.append(change);
  if (u.avatar) {
    const remove = el("button", "btn btn-sm btn-ghost", "Remove");
    remove.type = "button";
    remove.addEventListener("click", () => removePhoto(remove));
    actions.append(remove);
  }
  text.append(actions);
  hero.replaceChildren(photoBox, text);

  const rows = document.getElementById("profile-rows");
  const nameRow = settingRow("Name", u.display_name || "Not set",
    "Shown to people you email — in DoMailit and in Gmail, Outlook and others.");
  const editName = el("button", "btn btn-sm", u.display_name ? "Change" : "Add name");
  editName.type = "button";
  editName.addEventListener("click", () => nameModal(u));
  nameRow.append(editName);
  rows.replaceChildren(
    nameRow,
    settingRow("DoMailit address", u.email, "Your main address. It can't be changed."),
    settingRow("Account type", ACCOUNT_LABELS[u.account_type] || u.account_type),
    settingRow("Member since", new Date(u.created_at).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" }))
  );
  if (u.expires_at) {
    rows.append(settingRow("Expires", formatFullDate(u.expires_at),
      "Temporary accounts and their messages are deleted when they expire. Download anything you want to keep."));
  }
}

// Show the new name / photo everywhere on the page
async function reloadProfile() {
  const { user } = await api("/api/auth/me");
  Shell.refreshUser(user);
  renderProfile(user);
}

function nameModal(u) {
  recoveryModal({
    title: "Your name",
    intro: "People see this next to your address, e.g. \u201cEmma Clarke\u201d. Leave it empty to show only your address.",
    fields: [{ key: "name", label: "Name", placeholder: "Your full name", value: u.display_name || "" }],
    onSave: async (inputs) => {
      const name = inputs.name.value.trim();
      if (name.length > 50) throw new Error("Use 50 characters or fewer.");
      await api("/api/auth/profile", { method: "PATCH", body: { display_name: name } });
      await reloadProfile();
    },
  });
}

// Shrink the picture to a 256 × 256 square in the browser before uploading
function squarePhoto(file, size = 256) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const side = Math.min(img.naturalWidth, img.naturalHeight);
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = size;
      canvas.getContext("2d").drawImage(img,
        (img.naturalWidth - side) / 2, (img.naturalHeight - side) / 2, side, side, 0, 0, size, size);
      URL.revokeObjectURL(url);
      canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("Could not read that picture."))), "image/jpeg", 0.88);
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("That file isn't a picture we can read.")); };
    img.src = url;
  });
}

function pickPhoto(button) {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/png,image/jpeg,image/webp,image/gif";
  input.addEventListener("change", async () => {
    const file = input.files && input.files[0];
    if (!file) return;
    if (file.size > 15 * 1024 * 1024) { toast("That picture is too big.", "error"); return; }
    setBusy(button, true, "Uploading…");
    try {
      const form = new FormData();
      form.append("avatar", await squarePhoto(file), "avatar.jpg");
      await api("/api/auth/avatar", { method: "POST", body: form });
      await reloadProfile();
      toast("Profile picture updated.", "success");
    } catch (err) {
      toast(err.message, "error");
      setBusy(button, false);
    }
  });
  input.click();
}

async function removePhoto(button) {
  setBusy(button, true, "Removing…");
  try {
    await api("/api/auth/avatar", { method: "DELETE" });
    await reloadProfile();
    toast("Profile picture removed.");
  } catch (err) {
    toast(err.message, "error");
    setBusy(button, false);
  }
}

async function renderFromAddresses() {
  const list = document.getElementById("from-list");
  try {
    const data = await api("/api/domains/from-addresses");
    list.replaceChildren();
    data.addresses.forEach((email, i) => {
      const li = el("li");
      li.append(icon("at", "i-sm"), el("span", "truncate", email));
      if (i === 0) li.append(el("span", "badge badge-info no-dot", "Main"));
      list.append(li);
    });
  } catch (err) {
    list.replaceChildren(el("li", null, err.message));
  }
}

// Theme radios
function syncThemeRadios() {
  const pref = window.DoMailitTheme.get();
  document.querySelectorAll('input[name="theme"]').forEach((r) => (r.checked = r.value === pref));
}
document.querySelectorAll('input[name="theme"]').forEach((radio) => {
  radio.addEventListener("change", () => {
    window.DoMailitTheme.set(radio.value);
    toast("Theme set to " + radio.value, "success");
  });
});
document.addEventListener("themechange", syncThemeRadios);
syncThemeRadios();

// Section nav: highlight the section in view
const navLinks = [...document.querySelectorAll(".settings-nav a")];
const scroller = document.getElementById("main");
const sections = [...document.querySelectorAll(".settings-sections > section")];
function highlightSection() {
  const line = scroller.getBoundingClientRect().top + scroller.clientHeight * 0.3;
  let current = sections[0];
  sections.forEach((s) => { if (s.getBoundingClientRect().top <= line) current = s; });
  // At the very bottom, the last section wins
  if (scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 4) current = sections[sections.length - 1];
  navLinks.forEach((a) => a.classList.toggle("active", a.getAttribute("href") === "#" + current.id));
}
scroller.addEventListener("scroll", highlightSection, { passive: true });
navLinks.forEach((a) => a.addEventListener("click", (event) => {
  event.preventDefault();
  const target = document.querySelector(a.getAttribute("href"));
  target.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}));
// ---------- Change password ----------
document.getElementById("change-pw-btn").addEventListener("click", () => {
  const box = el("div", "modal");

  const head = el("div", "modal-head");
  const headText = el("div");
  headText.append(el("h2", null, "Change password"), el("p", null, "Enter your current password, then choose a new one."));
  head.append(headText);

  const body = el("div", "modal-body");
  const msg = el("div", "alert alert-error hidden");
  msg.setAttribute("role", "alert");
  body.append(msg);

  function pwField(labelText, autodata) {
    const field = el("div", "field");
    const label = el("label", null, labelText);
    const group = el("div", "input-group");
    const input = el("input", "input");
    input.type = "password";
    input.autocomplete = autodata;
    const toggle = iconButton("eye", "Show password", "icon-btn icon-btn-sm pw-toggle");
    toggle.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      toggle.querySelector("use").setAttribute("href", "/icons.svg#" + (show ? "eye-off" : "eye"));
    });
    group.append(input, toggle);
    field.append(label, group);
    return { field, input };
  }
  const cur = pwField("Current password", "current-password");
  const nw = pwField("New password", "new-password");
  const cf = pwField("Confirm new password", "new-password");
  nw.field.style.marginBottom = "16px";
  body.append(cur.field, nw.field, cf.field);

  const foot = el("div", "modal-foot");
  const cancel = el("button", "btn", "Cancel");
  const save = el("button", "btn btn-primary", "Update password");
  cancel.type = save.type = "button";
  foot.append(cancel, save);

  box.append(head, body, foot);

  function showErr(text) { msg.textContent = text; msg.classList.remove("hidden"); }

  const close = openModal(box);
  cancel.addEventListener("click", close);
  save.addEventListener("click", async () => {
    msg.classList.add("hidden");
    if (nw.input.value.length < 8) return showErr("New password must be at least 8 characters.");
    if (nw.input.value !== cf.input.value) return showErr("The new passwords don't match.");
    setBusy(save, true, "Saving…");
    try {
      await api("/api/auth/change-password", {
        method: "POST",
        body: { current_password: cur.input.value, new_password: nw.input.value },
      });
      close();
      toast("Password updated.", "success");
    } catch (err) {
      setBusy(save, false);
      showErr(err.message);
    }
  });
});
// ---------- Recovery email & security question ----------
function recoveryModal({ title, intro, fields, onSave }) {
  const box = el("div", "modal");
  const head = el("div", "modal-head");
  const headText = el("div");
  headText.append(el("h2", null, title), el("p", null, intro));
  head.append(headText);

  const body = el("div", "modal-body");
  const msg = el("div", "alert alert-error hidden");
  msg.setAttribute("role", "alert");
  body.append(msg);

  const inputs = {};
  fields.forEach((f) => {
    const field = el("div", "field");
    field.append(el("label", null, f.label));
    const input = el("input", "input");
    input.type = f.type || "text";
    if (f.placeholder) input.placeholder = f.placeholder;
    if (f.value) input.value = f.value;
    field.append(input);
    body.append(field);
    inputs[f.key] = input;
  });

  const foot = el("div", "modal-foot");
  const cancel = el("button", "btn", "Cancel");
  const save = el("button", "btn btn-primary", "Save");
  cancel.type = save.type = "button";
  foot.append(cancel, save);
  box.append(head, body, foot);

  function showErr(t) { msg.textContent = t; msg.classList.remove("hidden"); }
  const close = openModal(box);
  cancel.addEventListener("click", close);
  save.addEventListener("click", async () => {
    msg.classList.add("hidden");
    setBusy(save, true, "Saving…");
    try {
      await onSave(inputs);
      close();
      toast("Saved.", "success");
      Shell.userReady; // refresh note text
      refreshRecoveryNotes();
    } catch (err) {
      setBusy(save, false);
      showErr(err.message);
    }
  });
}

async function refreshRecoveryNotes() {
  try {
    const data = await api("/api/auth/me");
    const u = data.user;
    const emailNote = document.getElementById("recovery-email-note");
    const emailBtn = document.getElementById("recovery-email-btn");
    if (u.recovery_email) {
      emailNote.textContent = "Reset codes go to " + u.recovery_email;
      emailBtn.lastChild.textContent = "Change";
    } else {
      emailNote.textContent = "Where we can send a reset code if you forget your password.";
      emailBtn.lastChild.textContent = "Set up";
    }
    const qNote = document.getElementById("security-q-note");
    const qBtn = document.getElementById("security-q-btn");
    if (u.security_question) {
      qNote.textContent = "Question: " + u.security_question;
      qBtn.lastChild.textContent = "Change";
    } else {
      qNote.textContent = "A question only you can answer, as a backup way to reset.";
      qBtn.lastChild.textContent = "Set up";
    }
  } catch { /* ignore */ }
}

document.getElementById("recovery-email-btn").addEventListener("click", () => {
  recoveryModal({
    title: "Recovery email",
    intro: "A reset code can be emailed here if you forget your password. Confirm your current password to save.",
    fields: [
      { key: "email", label: "Recovery email", type: "email", placeholder: "you@gmail.com" },
      { key: "current", label: "Current password", type: "password" },
    ],
    onSave: (inputs) => api("/api/auth/recovery", {
      method: "POST",
      body: { recovery_email: inputs.email.value.trim(), current_password: inputs.current.value },
    }),
  });
});

document.getElementById("security-q-btn").addEventListener("click", () => {
  recoveryModal({
    title: "Security question",
    intro: "Pick a question only you can answer. Confirm your current password to save.",
    fields: [
      { key: "q", label: "Question", placeholder: "e.g. What was your first school?" },
      { key: "a", label: "Answer", placeholder: "Something only you know" },
      { key: "current", label: "Current password", type: "password" },
    ],
    onSave: (inputs) => {
      if (!inputs.q.value.trim() || inputs.a.value.trim().length < 2) {
        return Promise.reject(new Error("Fill in both the question and an answer."));
      }
      return api("/api/auth/recovery", {
        method: "POST",
        body: {
          security_question: inputs.q.value.trim(),
          security_answer: inputs.a.value.trim(),
          current_password: inputs.current.value,
        },
      });
    },
  });
});
document.getElementById("logout-here").addEventListener("click", () => Shell.signOut(false));

// ---------- Two-step verification ----------
function twofaModal(title, intro) {
  const box = el("div", "modal");
  const head = el("div", "modal-head");
  const headText = el("div");
  const p = el("p", null, intro);
  headText.append(el("h2", null, title), p);
  head.append(headText);
  const body = el("div", "modal-body");
  const msg = el("div", "alert alert-error hidden");
  msg.setAttribute("role", "alert");
  body.append(msg);
  const foot = el("div", "modal-foot");
  box.append(head, body, foot);
  return {
    box, body, foot, intro: p,
    error(text) { msg.textContent = text; msg.classList.remove("hidden"); },
    clearError() { msg.classList.add("hidden"); },
  };
}

function inputField(label, { type = "text", placeholder = "", numeric = false } = {}) {
  const field = el("div", "field");
  const id = "f" + Math.random().toString(36).slice(2);
  const lab = el("label", null, label);
  lab.htmlFor = id;
  const input = el("input", "input" + (numeric ? " twofa-input" : ""));
  input.id = id;
  input.type = type;
  if (placeholder) input.placeholder = placeholder;
  if (numeric) {
    input.inputMode = "numeric";
    input.autocomplete = "one-time-code";
    input.maxLength = 12;
  }
  if (type === "password") input.autocomplete = "current-password";
  field.append(lab, input);
  return { field, input };
}

function footButtons(m, cancelText, okText, okClass = "btn btn-primary") {
  const cancel = el("button", "btn", cancelText);
  const ok = el("button", okClass, okText);
  cancel.type = ok.type = "button";
  m.foot.replaceChildren(cancel, ok);
  return { cancel, ok };
}

function showBackupCodes(m, codes, close) {
  m.clearError();
  m.body.replaceChildren(m.body.firstChild);  // keep the (hidden) error box
  m.box.querySelector("h2").textContent = "Save your backup codes";
  m.intro.textContent = "If you lose your phone, each code lets you log in once. Keep them somewhere safe, like a password manager. They won't be shown again.";
  const grid = el("div", "backup-grid");
  codes.forEach((c) => grid.append(el("code", null, c)));
  const tools = el("div");
  tools.style.cssText = "display:flex; gap:8px; flex-wrap:wrap";
  const text = "DoMailit backup codes (" + (Shell.user?.email || "") + ")\n" +
    "Each code works once.\n\n" + codes.join("\n") + "\n";
  const download = el("button", "btn btn-sm");
  download.type = "button";
  download.append(icon("download", "i-sm"), el("span", null, "Download"));
  download.addEventListener("click", () => {
    const a = el("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    a.download = "domailit-backup-codes.txt";
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
  tools.append(copyButton(codes.join("\n"), "Copy all"), download);
  m.body.append(grid, tools);
  const done = el("button", "btn btn-primary", "I've saved them");
  done.type = "button";
  done.addEventListener("click", close);
  m.foot.replaceChildren(done);
}

async function refreshTwoFactor() {
  let st;
  try { st = await api("/api/auth/2fa"); } catch { return; }
  const pill = document.getElementById("twofa-pill");
  const note = document.getElementById("twofa-note");
  const actions = document.getElementById("twofa-actions");
  pill.textContent = st.enabled ? "On" : "Off";
  pill.classList.toggle("on", st.enabled);
  if (st.enabled) {
    const left = st.backup_codes_left;
    note.textContent = "Logging in needs your password and a code from your authenticator app. " +
      (left ? `${left} backup code${left === 1 ? "" : "s"} left.` : "No backup codes left — make new ones.");
    const codes = el("button", "btn btn-sm");
    codes.type = "button";
    codes.append(icon("key", "i-sm"), el("span", null, "Backup codes"));
    codes.addEventListener("click", newBackupCodesDialog);
    const off = el("button", "btn btn-sm btn-danger");
    off.type = "button";
    off.append(el("span", null, "Turn off"));
    off.addEventListener("click", turnOffDialog);
    actions.replaceChildren(codes, off);
  } else {
    note.textContent = "Ask for a code from an authenticator app (like Google Authenticator) every time you log in, so a stolen password isn't enough.";
    const on = el("button", "btn btn-sm btn-primary");
    on.type = "button";
    on.append(icon("shield", "i-sm"), el("span", null, "Turn on"));
    on.addEventListener("click", turnOnDialog);
    actions.replaceChildren(on);
  }
}

function turnOnDialog() {
  const m = twofaModal("Turn on two-step verification",
    "You'll need an authenticator app on your phone, like Google Authenticator or Microsoft Authenticator. First, confirm your password.");
  const pw = inputField("Current password", { type: "password" });
  m.body.append(pw.field);
  const close = openModal(m.box, { dismissible: true });
  let { cancel, ok } = footButtons(m, "Cancel", "Continue");
  cancel.addEventListener("click", close);
  pw.input.addEventListener("keydown", (e) => { if (e.key === "Enter") ok.click(); });

  ok.addEventListener("click", async () => {
    m.clearError();
    setBusy(ok, true, "Checking…");
    let setup;
    try {
      setup = await api("/api/auth/2fa/setup", { method: "POST", body: { password: pw.input.value } });
    } catch (err) {
      setBusy(ok, false);
      return m.error(err.message);
    }
    // Step 2: scan the QR code, then type the code
    m.intro.textContent = "Scan this code with your authenticator app, then type the 6-digit code it shows.";
    const qrRow = el("div", "twofa-qr");
    const qrBox = el("div", "qr-box");
    qrBox.innerHTML = setup.qr_svg;  // made by our own server (backend/qr.py)
    const steps = el("ol");
    steps.append(el("li", null, "Open your authenticator app and tap + (Add account)."),
      el("li", null, "Choose “Scan a QR code” and point your camera here."),
      el("li", null, "Can't scan? Choose “Enter a setup key” and type the key below."));
    qrRow.append(qrBox, steps);
    const secret = el("div", "twofa-secret");
    secret.append(el("code", null, setup.secret), copyButton(setup.secret.replace(/\s/g, ""), "Copy"));
    const code = inputField("6-digit code from the app", { placeholder: "123456", numeric: true });
    m.body.replaceChildren(m.body.firstChild, qrRow, secret, code.field);
    ({ cancel, ok } = footButtons(m, "Cancel", "Turn on"));
    cancel.addEventListener("click", close);
    code.input.focus();
    const submit = async () => {
      m.clearError();
      setBusy(ok, true, "Turning on…");
      try {
        const res = await api("/api/auth/2fa/enable", { method: "POST", body: { code: code.input.value } });
        toast("Two-step verification is on.", "success");
        refreshTwoFactor();
        showBackupCodes(m, res.backup_codes, close);
      } catch (err) {
        setBusy(ok, false);
        m.error(err.message);
        code.input.select();
      }
    };
    ok.addEventListener("click", submit);
    code.input.addEventListener("keydown", (e) => { if (e.key === "Enter") submit(); });
  });
}

function turnOffDialog() {
  const m = twofaModal("Turn off two-step verification",
    "Logging in will need only your password again. Confirm with your password and a code from your app (or a backup code).");
  const pw = inputField("Current password", { type: "password" });
  const code = inputField("Code from your app", { placeholder: "123456", numeric: true });
  m.body.append(pw.field, code.field);
  const close = openModal(m.box);
  const { cancel, ok } = footButtons(m, "Cancel", "Turn off", "btn btn-danger-solid");
  cancel.addEventListener("click", close);
  ok.addEventListener("click", async () => {
    m.clearError();
    setBusy(ok, true, "Turning off…");
    try {
      await api("/api/auth/2fa/disable", { method: "POST", body: { password: pw.input.value, code: code.input.value } });
      close();
      toast("Two-step verification is off.", "success");
      refreshTwoFactor();
    } catch (err) {
      setBusy(ok, false);
      m.error(err.message);
    }
  });
}

function newBackupCodesDialog() {
  const m = twofaModal("New backup codes",
    "Making new codes turns off your old ones. Confirm your password.");
  const pw = inputField("Current password", { type: "password" });
  m.body.append(pw.field);
  const close = openModal(m.box);
  const { cancel, ok } = footButtons(m, "Cancel", "Make new codes");
  cancel.addEventListener("click", close);
  ok.addEventListener("click", async () => {
    m.clearError();
    setBusy(ok, true, "Making codes…");
    try {
      const res = await api("/api/auth/2fa/backup-codes", { method: "POST", body: { password: pw.input.value } });
      refreshTwoFactor();
      showBackupCodes(m, res.backup_codes, close);
    } catch (err) {
      setBusy(ok, false);
      m.error(err.message);
    }
  });
}

document.getElementById("twofa-on-btn").addEventListener("click", turnOnDialog);
refreshTwoFactor();

// ---------- Notifications on this browser ----------
async function renderPush() {
  const box = document.getElementById("push-switch");
  const note = document.getElementById("push-note");
  if (!Push.supported) {
    note.textContent = "This browser can't show notifications. Use Chrome, Edge or Firefox, or the DoMailit Android app.";
    return;
  }
  if (Push.permission() === "denied") {
    note.textContent = "Notifications are blocked for DoMailit in this browser. Click the lock icon next to the address bar, allow Notifications, then reload this page.";
  }
  box.checked = await Push.isOn();
  box.disabled = Push.permission() === "denied";
}
document.getElementById("push-switch").addEventListener("change", async (e) => {
  const box = e.target;
  const wanted = box.checked;
  box.disabled = true;
  try {
    if (wanted) {
      await Push.enable();
      toast("Notifications are on for this browser.", "success");
    } else {
      await Push.disable();
      toast("Notifications are off for this browser.", "success");
    }
  } catch (err) {
    toast(err.message, "error");
  }
  await renderPush();
});
document.getElementById("push-test").addEventListener("click", async (e) => {
  const button = e.currentTarget;
  setBusy(button, true, "Sending…");
  try {
    await api("/api/push/test", { method: "POST" });
    toast("Sent. It should pop up in a few seconds.", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    setBusy(button, false);
  }
});

// ---------- Privacy: show when I'm online ----------
function renderPrivacy(u) {
  const box = document.getElementById("show-online");
  box.checked = u.show_online !== false;
  box.disabled = false;
}
document.getElementById("show-online").addEventListener("change", async (e) => {
  const box = e.target;
  const wanted = box.checked;
  box.disabled = true;
  try {
    await api("/api/auth/profile", { method: "PATCH", body: { show_online: wanted } });
    toast(wanted ? "People can now see when you're online." : "You now appear offline to everyone.", "success");
  } catch (err) {
    box.checked = !wanted;
    toast(err.message, "error");
  } finally {
    box.disabled = false;
  }
});

// ---------- Delete account ----------
document.getElementById("delete-account-btn").addEventListener("click", () => {
  const box = el("div", "modal");
  const head = el("div", "modal-head");
  const headText = el("div");
  headText.append(el("h2", null, "Delete your account?"),
    el("p", null, "This can't be undone. All your emails, attachments, domains, addresses and your photo will be deleted, and your address can't be used again."));
  head.append(headText);

  const body = el("div", "modal-body");
  const msg = el("div", "alert alert-error hidden");
  msg.setAttribute("role", "alert");
  body.append(msg);

  const pwField = el("div", "field");
  const pwLabel = el("label", null, "Your password");
  const pw = el("input", "input");
  pw.type = "password";
  pw.autocomplete = "current-password";
  pw.id = "delete-pw";
  pwLabel.htmlFor = "delete-pw";
  pwField.append(pwLabel, pw);

  const cfField = el("div", "field");
  const cfLabel = el("label", null, "Type DELETE to confirm");
  const cf = el("input", "input");
  cf.id = "delete-confirm";
  cf.autocomplete = "off";
  cf.spellcheck = false;
  cfLabel.htmlFor = "delete-confirm";
  cfField.append(cfLabel, cf);
  body.append(pwField, cfField);

  const foot = el("div", "modal-foot");
  const cancel = el("button", "btn", "Cancel");
  const confirm = el("button", "btn btn-danger-solid", "Delete account forever");
  cancel.type = confirm.type = "button";
  confirm.disabled = true;
  foot.append(cancel, confirm);
  box.append(head, body, foot);

  const ready = () => { confirm.disabled = !(pw.value && cf.value.trim().toUpperCase() === "DELETE"); };
  pw.addEventListener("input", ready);
  cf.addEventListener("input", ready);

  const close = openModal(box);
  cancel.addEventListener("click", close);
  confirm.addEventListener("click", async () => {
    msg.classList.add("hidden");
    setBusy(confirm, true, "Deleting…");
    try {
      const res = await api("/api/auth/delete-account", { method: "POST", body: { password: pw.value, confirm: cf.value } });
      // Other accounts signed in here stay signed in — open the next one
      window.location.href = res.remaining ? "/inbox" : "/?deleted=1";
    } catch (err) {
      setBusy(confirm, false);
      ready();
      msg.textContent = err.message;
      msg.classList.remove("hidden");
    }
  });
});

Shell.userReady.then((u) => {
  renderProfile(u);
  renderPrivacy(u);
  renderPush();
  renderFromAddresses();
  refreshRecoveryNotes();
  highlightSection();
}).catch(() => {});


// ---------- Blocked addresses ----------
async function renderBlocked() {
  const list = document.getElementById("blocked-list");
  try {
    const data = await api("/api/blocked");
    list.replaceChildren();
    if (!data.blocked.length) {
      list.append(el("li", "sub", "You haven't blocked anyone."));
      return;
    }
    data.blocked.forEach((email) => {
      const li = el("li");
      const unblock = el("button", "btn btn-sm", "Unblock");
      unblock.type = "button";
      unblock.addEventListener("click", async () => {
        setBusy(unblock, true, "…");
        try {
          await api("/api/blocked/remove", { method: "POST", body: { email } });
          toast(email + " is unblocked.", "success");
          renderBlocked();
        } catch (err) {
          setBusy(unblock, false);
          toast(err.message, "error");
        }
      });
      li.append(icon("block", "i-sm"), el("span", "truncate", email), unblock);
      list.append(li);
    });
  } catch (err) {
    list.replaceChildren(el("li", null, err.message));
  }
}

document.getElementById("blocked-add").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = document.getElementById("blocked-email");
  const email = input.value.trim().toLowerCase();
  if (!email) { input.focus(); return; }
  const button = event.target.querySelector("button");
  setBusy(button, true, "Blocking…");
  try {
    await api("/api/blocked", { method: "POST", body: { email } });
    input.value = "";
    toast(email + " is blocked.", "success");
    renderBlocked();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    setBusy(button, false);
  }
});

Shell.userReady.then(renderBlocked).catch(() => {});


// ---------- Plan: Free / Premium (paid through Binance Pay) ----------
function formatBytes(n) {
  if (n >= 1024 ** 3) return (n / 1024 ** 3).toFixed(n >= 10 * 1024 ** 3 ? 0 : 1) + " GB";
  if (n >= 1024 ** 2) return Math.round(n / 1024 ** 2) + " MB";
  return Math.max(1, Math.round(n / 1024)) + " KB";
}

async function startCheckout(period, button) {
  setBusy(button, true, "Opening Binance Pay…");
  try {
    const { checkout_url } = await api("/api/premium/checkout", { method: "POST", body: { period } });
    window.location.href = checkout_url;
  } catch (err) {
    toast(err.message, "error");
    setBusy(button, false);
  }
}

async function renderPlan() {
  const box = document.getElementById("plan-body");
  let p;
  try {
    p = await api("/api/premium");
  } catch (err) {
    box.replaceChildren(el("p", "hint", err.message));
    return;
  }
  const premium = p.plan === "premium";
  const rows = el("div");
  const trial = premium && p.trial;
  const until = p.premium_until
    ? new Date(p.premium_until).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" }) : "";
  const planName = el("span", "plan-name", trial ? "Premium · free trial" : premium ? "Premium" : "Free");
  if (premium && !trial) planName.append(verifiedBadge("premium"));
  rows.append(settingRow("Current plan", planName,
    trial ? "Your free month ends on " + until + ". Nothing is charged: after that you go back to Free unless you pay below. Paying adds your time after the trial and gives you the verified badge."
      : premium && until ? "Renews only when you pay again. Active until " + until + "." : null));

  // Storage bar
  const pct = Math.min(100, Math.round((p.storage.used / p.storage.limit) * 100));
  const bar = el("div", "storage-bar");
  const fill = el("span");
  fill.style.width = Math.max(pct, 1) + "%";
  if (pct >= 90) bar.classList.add("full");
  bar.append(fill);
  const usage = el("div", "storage");
  usage.append(bar, el("span", "hint", formatBytes(p.storage.used) + " of " + formatBytes(p.storage.limit) + " used"));
  rows.append(settingRow("Storage", usage));

  if (!premium) {
    const offer = el("div", "plan-offer");
    const list = el("ul", "plan-list");
    ["Your own domains (up to 3, 10 addresses each)", "25 MB per attachment", "10 GB storage",
     "Up to 5 accounts signed in at once", "Premium badge next to your name"].forEach((t) => {
      const li = el("li"); li.append(icon("check", "i-sm"), el("span", null, t)); list.append(li);
    });
    const buttons = el("div", "plan-buttons");
    const month = el("button", "btn btn-primary", "Upgrade · $1 / month (launch offer, regular $15)");
    const year = el("button", "btn", "$10 / year");
    month.type = year.type = "button";
    month.addEventListener("click", () => startCheckout("month", month));
    year.addEventListener("click", () => startCheckout("year", year));
    buttons.append(month, year);
    if (p.payments_ready) {
      offer.append(list, buttons,
        el("p", "hint", "You pay with your Binance account (USDT). No card needed, and nothing renews by itself."));
    } else if (p.manual && p.manual.ready) {
      offer.append(list, manualPay(p, false));
    } else {
      month.disabled = year.disabled = true;
      offer.append(list, buttons, el("p", "hint", "Payments open soon."));
    }
    rows.append(offer);
  } else if (p.premium_until && !p.payments_ready && p.manual && p.manual.ready) {
    const more = el("div", "plan-offer");
    more.append(el("strong", "pay-title", "Add more time"), manualPay(p, true));
    rows.append(more);
  } else if (p.premium_until) {
    const extend = el("div", "plan-buttons");
    const month = el("button", "btn", "Add 1 month · $1");
    const year = el("button", "btn", "Add 1 year · $10");
    month.type = year.type = "button";
    month.addEventListener("click", () => startCheckout("month", month));
    year.addEventListener("click", () => startCheckout("year", year));
    extend.append(month, year);
    if (!p.payments_ready) { month.disabled = year.disabled = true; }
    rows.append(extend);
  }
  box.replaceChildren(rows);
}

// Manual payment: send USDT to our Binance ID (Binance Pay), then paste the Order ID.
// The team checks it and turns Premium on (Admin console → Payments).
function manualPay(p, extending) {
  if (p.pending) {
    const box = el("div", "pay-pending");
    const text = el("div");
    const sent = p.pending.created_at
      ? new Date(p.pending.created_at).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
    text.append(
      el("strong", null, "We're checking your payment"),
      el("p", null, p.pending.amount + " USDT · Order ID " + p.pending.order_id + (sent ? " · sent " + sent : "")),
      el("p", null, (extending ? "Your extra time" : "Premium") + " starts as soon as we confirm it, usually within a few hours. You'll get an email in your DoMailit inbox.")
    );
    box.append(icon("clock"), text);
    return box;
  }

  const wrap = el("div", "manual-pay");
  if (p.last_rejected) {
    wrap.append(el("p", "pay-rejected", "We couldn't confirm your last payment (Order ID " + p.last_rejected.order_id + "): "
      + (p.last_rejected.reason || "no reason given") + ". Check the Order ID and send it again, or reply to our email."));
  }

  let period = "month";
  const amount = el("strong", null, p.prices.month.amount.replace(".00", ""));
  const choose = el("div", "pay-choose");
  [["month", "1 month · $1"], ["year", "1 year · $10"]].forEach(([key, label]) => {
    const b = el("button", "pay-opt" + (key === period ? " active" : ""), label);
    b.type = "button";
    b.setAttribute("aria-pressed", key === period ? "true" : "false");
    b.addEventListener("click", () => {
      period = key;
      choose.querySelectorAll(".pay-opt").forEach((x) => {
        const on = x === b;
        x.classList.toggle("active", on);
        x.setAttribute("aria-pressed", on ? "true" : "false");
      });
      amount.textContent = p.prices[key].amount.replace(".00", "");
    });
    choose.append(b);
  });

  const steps = el("ol", "pay-steps");
  const s1 = el("li");
  s1.append("Open the Binance app and go to ", el("strong", null, "Pay → Send"), ".");
  const s2 = el("li");
  const idRow = el("span", "pay-id");
  idRow.append(el("code", null, p.manual.pay_id), copyButton(p.manual.pay_id));
  s2.append("Choose ", el("strong", null, "Binance ID"), " and send to ", idRow, " (the name shown is DoMailit).");
  const s3 = el("li");
  s3.append("Amount: ", amount, " USDT. In the note, write your username: ", el("strong", null, Shell.user.username), ".");
  const s4 = el("li");
  s4.append("After paying, open the payment in ", el("strong", null, "Pay → History"), " and copy its ", el("strong", null, "Order ID"), ".");
  steps.append(s1, s2, s3, s4);

  const form = el("form", "pay-form");
  const input = el("input", "input");
  input.placeholder = "Paste the Binance Order ID";
  input.autocomplete = "off";
  input.maxLength = 60;
  input.setAttribute("aria-label", "Binance Order ID");
  const send = el("button", "btn btn-primary", "I've paid · send for checking");
  send.type = "submit";
  form.append(input, send);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const orderId = input.value.replace(/\s+/g, "");
    if (!orderId) { input.focus(); return; }
    send.disabled = true;
    try {
      await api("/api/premium/manual", { method: "POST", body: { period, order_id: orderId } });
      toast("Thanks! We're checking your payment and will email you soon.", "success");
      renderPlan();
    } catch (err) {
      toast(err.message, "error");
      send.disabled = false;
    }
  });

  // Our Binance Pay QR code (frontend/binance-qr.svg): scan it in the Binance app instead of typing the ID
  let how = steps;
  if (p.manual.qr) {
    how = el("div", "pay-how");
    const qr = el("figure", "pay-qr");
    const img = el("img");
    img.src = p.manual.qr;
    img.alt = "Binance Pay QR code for DoMailit";
    img.width = img.height = 148;
    qr.append(img, el("figcaption", null, "Or scan in the Binance app"));
    how.append(steps, qr);
  }
  wrap.append(el("p", "pay-title", extending ? "Pay with Binance to add more time" : "Pay with Binance (USDT)"),
    choose, how, form,
    el("p", "hint", "We check every payment by hand, usually within a few hours. Nothing renews by itself."));
  return wrap;
}

// Back from Binance Pay: settings.html?premium=<order no> (or =cancelled)
async function checkPaymentReturn() {
  const params = new URLSearchParams(location.search);
  const trade = params.get("premium");
  if (!trade) return;
  history.replaceState(null, "", location.pathname + "#plan");
  if (trade === "cancelled") { toast("Payment cancelled. You were not charged."); return; }
  // Binance may need a few seconds to confirm, so ask a few times
  for (let i = 0; i < 6; i++) {
    try {
      const r = await api("/api/premium/confirm", { method: "POST", body: { trade_no: trade } });
      if (r.status === "paid") {
        toast("Welcome to DoMailit Premium! Thank you.", "success");
        const { user } = await api("/api/auth/me");
        Shell.refreshUser(user);
        return;
      }
      if (r.status === "failed") { toast("The payment didn't go through. You were not charged.", "error"); return; }
    } catch (err) {
      toast(err.message, "error");
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, 3000));
  }
  toast("We're still waiting for Binance to confirm your payment. Refresh this page in a minute.");
}

Shell.userReady.then(async () => { await checkPaymentReturn(); renderPlan(); }).catch(() => {});

// ---------- Connected apps ("Continue with DoMailit") ----------
async function renderConnectedApps() {
  const list = document.getElementById("connected-list");
  try {
    const data = await api("/api/oauth/grants");
    list.replaceChildren();
    if (!data.apps.length) {
      list.append(el("li", "sub", "You haven't signed in to any apps with DoMailit."));
      return;
    }
    data.apps.forEach((app) => {
      const li = el("li");
      const badge = el("span", "consent-app", (app.name.trim()[0] || "?").toUpperCase());
      badge.style.cssText = "width:30px;height:30px;border-radius:9px;font-size:.85rem;flex:none";
      const text = el("span", "grow truncate");
      text.style.cssText = "display:grid;min-width:0";
      const sees = app.scopes.map((s) => ({ openid: "ID", profile: "name and picture", email: "email address" })[s.name] || s.name);
      text.append(el("strong", "truncate", app.name),
        el("small", "truncate", new URL(app.website).hostname + " · " + (sees.filter((s) => s !== "ID").length ? "sees your " + sees.filter((s) => s !== "ID").join(" and ") : "knows it's you") +
          (app.last_used_at ? " · last used " + formatDate(app.last_used_at) : "")));
      const remove = el("button", "btn btn-sm", "Remove access");
      remove.type = "button";
      remove.addEventListener("click", async () => {
        const ok = await confirmDialog({
          title: "Remove " + app.name + "?",
          message: app.name + " will no longer get your details. Next time you use it, it will ask you again.",
          confirmText: "Remove access", danger: true,
        });
        if (!ok) return;
        try {
          await api("/api/oauth/grants/" + encodeURIComponent(app.client_id), { method: "DELETE" });
          toast(app.name + " can no longer use your account.", "success");
          renderConnectedApps();
        } catch (err) { toast(err.message, "error"); }
      });
      li.append(badge, text, remove);
      list.append(li);
    });
  } catch (err) {
    list.replaceChildren(el("li", null, err.message));
  }
}
Shell.userReady.then(renderConnectedApps).catch(() => {});

// ============================================================
// app.js — the inbox page: folders, message list, reading pane,
// reply / forward and the compose window.
// Needs api.js, ui.js and shell.js.
// ============================================================

const FOLDERS = {
  inbox:   { title: "Inbox",   icon: "inbox",  emptyTitle: "You're all caught up",   emptyText: "New messages sent to your address will show up here.", action: "compose" },
  sent:    { title: "Sent",    icon: "send",   emptyTitle: "Nothing sent yet",       emptyText: "Messages you send will be kept here.", action: "compose" },
  drafts:  { title: "Drafts",  icon: "draft",  emptyTitle: "No drafts",              emptyText: "Use “Save draft” in the compose window to finish a message later." },
  scheduled: { title: "Scheduled", icon: "clock", emptyTitle: "Nothing scheduled",  emptyText: "Write an email and use the arrow next to Send to pick when it goes out.", action: "compose" },
  starred: { title: "Starred", icon: "star",   emptyTitle: "No starred messages",    emptyText: "Star important messages to find them here quickly." },
  spam:    { title: "Spam",    icon: "spam",   emptyTitle: "No spam",                emptyText: "Messages you report as spam are moved here." },
  trash:   { title: "Trash",   icon: "trash",  emptyTitle: "Trash is empty",         emptyText: "Deleted messages stay here until you delete them forever." },
};

const MAX_FILES = 5;
// 10 MB per file on the Free plan, 25 MB on Premium
const maxFileMb = () => (Shell.user && Shell.user.plan === "premium" ? 25 : 10);
const ALLOWED_EXTENSIONS = ["jpg", "jpeg", "png", "gif", "pdf", "doc", "docx", "txt"];
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const state = {
  folder: "inbox",
  page: 1,
  totalPages: 1,
  total: 0,
  query: "",
  items: [],        // messages in the current list
  selectedId: null, // the open message's id
  picked: new Set(), // ids ticked with the checkboxes
  current: null,    // the open message (full)
  draftId: null,    // set when editing an existing draft
  files: [],        // files chosen in compose
  composeSnapshot: "",
};

const $ = (id) => document.getElementById(id);
let listRequest = 0; // ignore out-of-date responses

// ---------- Folders ----------
function folderFromHash() {
  const name = location.hash.replace("#", "");
  return FOLDERS[name] ? name : "inbox";
}

function updateHeading() {
  Shell.setActiveFolder(state.query ? null : state.folder);
  $("folder-title").textContent = state.query ? "Search results" : FOLDERS[state.folder].title;
  const titleBase = state.query ? "Search" : FOLDERS[state.folder].title;
  document.title = titleBase + " · DoMailit";
}

function updateMeta() {
  let text;
  if (state.query) text = state.total + (state.total === 1 ? " match" : " matches") + " for “" + state.query + "”";
  else text = state.total === 0 ? "No messages" : state.total + (state.total === 1 ? " message" : " messages");
  $("folder-meta").textContent = text;
}

// ---------- Message list ----------
function showSkeleton() {
  const list = $("message-list");
  list.replaceChildren();
  for (let i = 0; i < 7; i++) {
    const row = el("li", "skeleton-row");
    row.setAttribute("aria-hidden", "true");
    const lines = el("div", "lines");
    const a = el("span", "skeleton"); a.style.width = (40 + (i * 13) % 35) + "%";
    const b = el("span", "skeleton"); b.style.width = (70 + (i * 7) % 25) + "%";
    const c = el("span", "skeleton"); c.style.width = (50 + (i * 11) % 30) + "%";
    lines.append(a, b, c);
    row.append(el("span", "skeleton avatar-s"), lines);
    list.append(row);
  }
}

async function loadMessages({ quiet = false } = {}) {
  updateHeading();
  state.picked.clear();
  updateBulk();
  const requestId = ++listRequest;
  if (!quiet) {
    showSkeleton();
    $("pager").classList.add("hidden");
  }

  const params = new URLSearchParams({ folder: state.query ? "all" : state.folder, page: state.page });
  if (state.query) params.set("q", state.query);

  try {
    const data = await api("/api/messages?" + params.toString());
    if (requestId !== listRequest) return;
    state.totalPages = data.total_pages || 1;
    state.total = data.total || 0;
    state.items = data.messages;
    renderList();
    updateMeta();
    updatePager();
  } catch (err) {
    if (requestId !== listRequest) return;
    renderListError(err.message);
  }
  Shell.refreshCounts();
}

function renderList() {
  const list = $("message-list");
  list.replaceChildren();
  updateBulk();
  if (state.items.length === 0) {
    list.append(state.query ? searchEmpty() : folderEmpty());
    return;
  }
  state.items.forEach((m, index) => {
    const row = renderRow(m);
    row.style.animationDelay = Math.min(index, 12) * 18 + "ms";
    list.append(row);
  });
}

function folderEmpty() {
  const f = FOLDERS[state.folder];
  const li = el("li", "empty");
  const art = el("div", "empty-art");
  art.append(icon(f.icon));
  li.append(art, el("h3", null, f.emptyTitle), el("p", null, f.emptyText));
  if (f.action === "compose") {
    const b = el("button", "btn btn-soft btn-sm");
    b.type = "button";
    b.append(icon("pencil", "i-sm"), el("span", null, "Write a message"));
    b.addEventListener("click", () => openCompose());
    li.append(b);
  }
  return li;
}

function searchEmpty() {
  const li = el("li", "empty");
  const art = el("div", "empty-art");
  art.append(icon("search"));
  const b = el("button", "btn btn-sm", "Clear search");
  b.type = "button";
  b.addEventListener("click", () => setSearch(""));
  li.append(art, el("h3", null, "No matches"), el("p", null, "Nothing in your mail matches “" + state.query + "”. Try a name, address or word from the subject."), b);
  return li;
}

function renderListError(message) {
  const list = $("message-list");
  const li = el("li", "empty");
  const art = el("div", "empty-art");
  art.style.background = "var(--error-soft)";
  art.style.color = "var(--error-text)";
  art.append(icon("alert"));
  const b = el("button", "btn btn-sm", "Try again");
  b.type = "button";
  b.addEventListener("click", () => loadMessages());
  li.append(art, el("h3", null, "Couldn't load messages"), el("p", null, message), b);
  list.replaceChildren(li);
  $("folder-meta").textContent = " ";
}

function isOutgoing(m) {
  return m.folder === "sent" || m.folder === "drafts" || m.folder === "scheduled";
}

function renderRow(m) {
  const li = el("li", "msg" + (m.is_read ? "" : " unread") + (m.id === state.selectedId ? " selected" : ""));
  li.dataset.id = m.id;
  li.tabIndex = 0;

  const outgoing = isOutgoing(m);
  const who = outgoing
    ? (m.to && m.to.length ? "To: " + m.to.join(", ") : "(no recipients)")
    : (m.from_name || nameFromEmail(m.from));
  const avatarEmail = outgoing ? (m.to && m.to[0]) || "?" : m.from;
  li.setAttribute("aria-label",
    (m.is_read ? "" : "Unread, ") + (outgoing ? who : "From " + m.from) + ", " + (m.subject || "no subject"));

  const top = el("div", "msg-top");
  const from = el("span", "msg-from truncate", who);
  if (!outgoing) { from.title = m.from; from.append(verifiedBadge(m.from_verified)); }
  const flags = el("span", "msg-flags");
  if (m.folder === "drafts") flags.append(el("span", "badge badge-warning no-dot", "Draft"));
  if (m.folder === "scheduled") flags.append(el("span", "badge badge-primary no-dot", "Scheduled"));
  if (m.has_attachments) flags.append(icon("paperclip"));
  if (m.is_starred) flags.append(icon("star-fill", "is-starred"));
  const when = m.folder === "scheduled" && m.scheduled_at
    ? el("span", "msg-date msg-date-scheduled", formatDate(m.scheduled_at))
    : el("span", "msg-date", formatDate(m.created_at));
  if (m.folder === "scheduled" && m.scheduled_at) when.title = "Sends " + formatFullDate(m.scheduled_at);
  top.append(from, flags, when);

  const lines = el("div", "msg-lines");
  lines.append(
    el("div", "msg-subject truncate", m.subject || "(no subject)"),
    el("div", "msg-snippet truncate", m.snippet || " ")
  );

  // Quick actions
  const actions = el("div", "msg-actions");
  if (m.folder === "trash") {
    actions.append(quickAction("restore", "Restore", () => rowAction(m, "restore", "Restored")));
  } else {
    const star = quickAction(m.is_starred ? "star-fill" : "star", m.is_starred ? "Unstar" : "Star", () => toggleStar(m));
    if (m.is_starred) star.classList.add("starred");
    actions.append(star);
    if (m.folder !== "drafts") {
      actions.append(quickAction(m.is_read ? "mail" : "mail-open", m.is_read ? "Mark as unread" : "Mark as read",
        () => toggleRead(m)));
    }
    actions.append(quickAction("trash", "Move to trash", () => rowAction(m, "trash", "Moved to trash")));
  }

  // Avatar doubles as a checkbox for selecting several messages
  const av = el("span", "msg-av");
  const pick = el("input", "pick");
  pick.type = "checkbox";
  pick.checked = state.picked.has(m.id);
  pick.setAttribute("aria-label", "Select “" + (m.subject || "no subject") + "”");
  pick.addEventListener("click", (event) => event.stopPropagation());
  pick.addEventListener("change", () => {
    if (pick.checked) state.picked.add(m.id);
    else state.picked.delete(m.id);
    li.classList.toggle("picked", pick.checked);
    updateBulk();
  });
  av.append(avatar(avatarEmail, "", outgoing ? null : m.from_name), pick);
  if (pick.checked) li.classList.add("picked");

  li.append(av, top, lines, actions);

  const open = () => (m.folder === "drafts" ? openDraft(m.id) : openMessage(m.id));
  li.addEventListener("click", open);
  li.addEventListener("keydown", (event) => {
    if (event.target !== li) return;
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); }
    if (event.key === "ArrowDown" && li.nextElementSibling) { event.preventDefault(); li.nextElementSibling.focus(); }
    if (event.key === "ArrowUp" && li.previousElementSibling) { event.preventDefault(); li.previousElementSibling.focus(); }
  });
  return li;
}

function quickAction(iconName, label, handler) {
  const b = iconButton(iconName, label, "icon-btn");
  b.dataset.tip = label;
  b.addEventListener("click", (event) => {
    event.stopPropagation();
    handler();
  });
  return b;
}

function rowFor(id) {
  return document.querySelector('.msg[data-id="' + CSS.escape(id) + '"]');
}

function replaceRow(m) {
  const row = rowFor(m.id);
  if (row) {
    const fresh = renderRow(m);
    fresh.style.animation = "none";
    row.replaceWith(fresh);
  }
}

function removeRow(id) {
  const row = rowFor(id);
  state.items = state.items.filter((m) => m.id !== id);
  state.total = Math.max(0, state.total - 1);
  updateMeta();
  if (!row) return;
  row.classList.add("removing");
  setTimeout(() => {
    row.remove();
    if (state.items.length === 0) loadMessages({ quiet: true });
  }, 210);
}

function messageAction(id, action) {
  return api("/api/messages/" + encodeURIComponent(id), { method: "PATCH", body: { action } });
}

async function toggleStar(m) {
  const action = m.is_starred ? "unstar" : "star";
  try {
    await messageAction(m.id, action);
    m.is_starred = !m.is_starred;
    if (state.current && state.current.id === m.id) {
      state.current.is_starred = m.is_starred;
      updateToolbar(state.current);
    }
    if (state.folder === "starred" && !state.query && !m.is_starred) removeRow(m.id);
    else replaceRow(m);
    toast(m.is_starred ? "Starred" : "Star removed", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function toggleRead(m) {
  const action = m.is_read ? "unread" : "read";
  try {
    await messageAction(m.id, action);
    m.is_read = !m.is_read;
    replaceRow(m);
    Shell.refreshCounts();
    toast(m.is_read ? "Marked as read" : "Marked as unread", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function rowAction(m, action, doneText) {
  try {
    await messageAction(m.id, action);
    if (state.selectedId === m.id) closeReader();
    removeRow(m.id);
    Shell.refreshCounts();
    toast(doneText, "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

function updatePager() {
  const show = state.totalPages > 1;
  $("pager").classList.toggle("hidden", !show);
  if (!show) return;
  const start = (state.page - 1) * 20 + 1;
  const end = Math.min(state.total, state.page * 20);
  $("page-info").textContent = start + "–" + end + " of " + state.total;
  $("prev-btn").disabled = state.page <= 1;
  $("next-btn").disabled = state.page >= state.totalPages;
}

// ---------- Selecting several messages ----------
const BULK_ACTIONS = {
  read: "Marked as read",
  unread: "Marked as unread",
  star: "Starred",
  not_spam: "Moved to inbox",
  restore: "Restored",
  trash: "Moved to trash",
  delete_forever: "Deleted forever",
};

function bulkAllowed(action) {
  const f = state.query ? "all" : state.folder;
  if (action === "restore" || action === "delete_forever") return f === "trash";
  if (action === "not_spam") return f === "spam";
  if (action === "trash") return f !== "trash";
  if (action === "star") return f !== "trash";
  return f !== "trash" && f !== "drafts";
}

function updateBulk() {
  const n = state.picked.size;
  const total = state.items.length;
  const all = $("pick-all");
  all.checked = n > 0 && n === total;
  all.indeterminate = n > 0 && n < total;
  all.disabled = total === 0;
  $("bulk").classList.toggle("hidden", n === 0);
  document.querySelector(".list-pane").classList.toggle("picking", n > 0);
  document.querySelectorAll("[data-bulk]").forEach((b) => b.classList.toggle("hidden", !bulkAllowed(b.dataset.bulk)));
  $("tools-label").textContent = n > 0 ? n + " selected" : (state.query ? "All folders" : "Newest first");
}

$("pick-all").addEventListener("change", (event) => {
  state.picked = event.target.checked ? new Set(state.items.map((m) => m.id)) : new Set();
  document.querySelectorAll(".msg").forEach((row) => {
    const on = state.picked.has(row.dataset.id);
    row.classList.toggle("picked", on);
    const box = row.querySelector(".pick");
    if (box) box.checked = on;
  });
  updateBulk();
});

document.querySelectorAll("[data-bulk]").forEach((button) => {
  button.addEventListener("click", async () => {
    const action = button.dataset.bulk;
    const ids = [...state.picked];
    if (ids.length === 0) return;
    if (action === "delete_forever") {
      const ok = await confirmDialog({
        title: "Delete " + ids.length + (ids.length === 1 ? " message" : " messages") + " forever?",
        message: "They'll be removed from your mailbox and can't be recovered.",
        confirmText: "Delete forever",
        danger: true,
      });
      if (!ok) return;
    }
    document.querySelectorAll("[data-bulk]").forEach((b) => (b.disabled = true));
    const results = await Promise.allSettled(ids.map((id) => messageAction(id, action)));
    document.querySelectorAll("[data-bulk]").forEach((b) => (b.disabled = false));
    const done = results.filter((r) => r.status === "fulfilled").length;
    const failed = results.length - done;
    if (state.selectedId && ids.includes(state.selectedId) && !["read", "star"].includes(action)) closeReader();
    if (done) toast(BULK_ACTIONS[action] + " · " + done + (done === 1 ? " message" : " messages"), "success");
    if (failed) toast(failed + (failed === 1 ? " message" : " messages") + " couldn't be changed: " + results.find((r) => r.status === "rejected").reason.message, "error");
    loadMessages({ quiet: true });
  });
});

// ---------- Reading pane ----------
async function openMessage(id) {
  state.selectedId = id;
  document.querySelectorAll(".msg.selected").forEach((r) => r.classList.remove("selected"));
  const row = rowFor(id);
  if (row) row.classList.add("selected");

  showReader();
  const article = $("read-article");
  article.replaceChildren(readerSkeleton());

  try {
    const data = await api("/api/messages/" + encodeURIComponent(id));
    if (state.selectedId !== id) return;
    state.current = data.message;
    renderReader(data.message);
    $("read-scroll").scrollTop = 0;

    // The server marks it as read
    const item = state.items.find((m) => m.id === id);
    if (item && !item.is_read) {
      item.is_read = true;
      replaceRow(item);
      const fresh = rowFor(id);
      if (fresh) fresh.classList.add("selected");
    }
    Shell.refreshCounts();
  } catch (err) {
    article.replaceChildren(el("div", "alert alert-error", err.message));
  }
}

function readerSkeleton() {
  const box = el("div", "read-loading");
  [["60%", 26], ["35%", 14], ["100%", 12], ["94%", 12], ["88%", 12], ["40%", 12]].forEach(([w, h]) => {
    const s = el("span", "skeleton");
    s.style.width = w;
    s.style.height = h + "px";
    box.append(s);
  });
  return box;
}

function showReader() {
  $("read-empty").classList.add("hidden");
  $("read-view").classList.remove("hidden");
  const mail = $("mail");
  document.body.classList.add("mail-reading");
  if (!mail.classList.contains("reading")) {
    mail.classList.add("reading");
    if (window.matchMedia("(max-width: 900px)").matches) history.pushState({ reading: true }, "");
  }
}

function closeReader({ fromHistory = false } = {}) {
  clearInterval(dialTimer);
  const mail = $("mail");
  const wasReading = mail.classList.contains("reading");
  state.current = null;
  state.selectedId = null;
  mail.classList.remove("reading");
  document.body.classList.remove("mail-reading");
  document.querySelectorAll(".msg.selected").forEach((r) => r.classList.remove("selected"));
  $("read-view").classList.add("hidden");
  $("read-empty").classList.remove("hidden");
  if (wasReading && !fromHistory && history.state && history.state.reading) history.back();
}

window.addEventListener("popstate", () => {
  if ($("mail").classList.contains("reading") && !(history.state && history.state.reading)) {
    closeReader({ fromHistory: true });
  }
});

// ---- Email design (HTML) ----
// The server has already cleaned the HTML (no scripts, no forms...). On top of
// that it is shown inside a sandboxed iframe: no scripts can run, links open in
// a new tab, and a Content-Security-Policy decides which images may load.
// Pictures from other websites can tell the sender you opened the email, so
// they stay hidden until the user clicks "Show images" (like Gmail).
function hasRemoteImages(html, css) {
  return /<img[^>]+src="https?:|background="https?:|url\(\s*(&quot;|["'])?https?:/i.test(html) ||
    /url\(\s*["']?https?:/i.test(css || "");
}

// Senders whose pictures you chose to always show ("Always show from …"), on this browser
const IMG_OK_KEY = "dm_images_ok";
function imagesAlwaysOk(sender) {
  try { return JSON.parse(localStorage.getItem(IMG_OK_KEY) || "[]").includes(String(sender).toLowerCase()); }
  catch { return false; }
}
function rememberImagesOk(sender) {
  try {
    const list = JSON.parse(localStorage.getItem(IMG_OK_KEY) || "[]").filter((s) => s !== sender);
    list.unshift(String(sender).toLowerCase());
    localStorage.setItem(IMG_OK_KEY, JSON.stringify(list.slice(0, 500)));
  } catch { /* storage blocked: only this time */ }
}

// ---------- Dark mode for emails ----------
// Emails are designed for a white page. In the dark theme we keep the design
// exactly as it is (layout, pictures, brand colours) and only swap the light
// parts for dark ones, like the Gmail and Outlook apps do:
//   light backgrounds → dark,  dark text → light,  light borders → subtle.
// Strong colours (blue buttons, a navy header) stay as they are.
// "Original colors" shows the untouched email.
function cssRGB(value) {
  const m = /rgba?\(([^)]+)\)/.exec(value || "");
  if (!m) return null;
  const p = m[1].split(/[\s,/]+/).filter(Boolean).map(Number);
  return { r: p[0] / 255, g: p[1] / 255, b: p[2] / 255, a: p.length > 3 ? p[3] : 1 };
}
function toHSL({ r, g, b }) {
  const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2;
  if (max === min) return { h: 0, s: 0, l };
  const d = max - min, s = l > .5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return { h: h * 60, s, l };
}
const hslText = (h, s, l) => "hsl(" + h.toFixed(0) + " " + (s * 100).toFixed(0) + "% " + (l * 100).toFixed(0) + "%)";

function darkenEmail(doc) {
  if (!doc || !doc.body) return;
  const win = doc.defaultView;
  const info = new Map();           // element → lightness of the background behind it
  const page = { l: .14, root: true };
  const sides = ["Top", "Right", "Bottom", "Left"];
  [doc.body, ...doc.body.querySelectorAll("*")].forEach((node) => {
    const parent = info.get(node.parentElement) || page;
    const cs = win.getComputedStyle(node);
    let mine = parent;

    const bg = cssRGB(cs.backgroundColor);
    if (bg && bg.a > .05) {
      const c = toHSL(bg);
      const logoPlate = node.children.length && !node.textContent.trim() &&
        [...node.children].every((child) => child.tagName === "IMG");
      if (logoPlate) {
        mine = { l: c.l };  // the light square behind a logo stays, so the logo is still readable
      } else if (c.l > .55) {
        if (parent.root && c.l > .85) {
          // the email's outer "page" colour: let DoMailit's background show through
          node.style.setProperty("background-color", "transparent", "important");
          mine = { l: page.l };
        } else {
          // each light layer becomes a slightly lighter dark layer, so cards and boxes still stand out
          const l = Math.min(.32, parent.l + .035 + (1 - c.l) * .35);
          // white/grey layers take DoMailit's navy tint; coloured ones keep their own colour
          const grey = c.s < .12;
          node.style.setProperty("background-color", hslText(grey ? 216 : c.h, grey ? .38 : c.s * .6, l), "important");
          mine = { l };
        }
      } else {
        mine = { l: c.l };
      }
    }

    if (mine.l < .45) {
      const fg = cssRGB(cs.color);
      if (fg) {
        const c = toHSL(fg);
        if (c.l < .6) {
          const l = c.s > .35 && c.l > .25 ? Math.max(.7, c.l) : .95 - c.l * .45;  // links stay coloured
          node.style.setProperty("color", hslText(c.h, c.s, l), "important");
        }
      }
      sides.forEach((side) => {
        if (parseFloat(cs["border" + side + "Width"]) > 0) {
          const bc = cssRGB(cs["border" + side + "Color"]);
          if (bc && toHSL(bc).l > .7) node.style.setProperty("border-" + side.toLowerCase() + "-color", "rgba(148,163,184,.28)", "important");
        }
      });
    }
    info.set(node, mine);
  });
}

// Does the email paint its own backgrounds (a newsletter / template), or is it just text?
function hasOwnBackground(html, css) {
  const plain = /^(#fff(fff)?|white|transparent|none|inherit|initial)$/i;
  const values = [];
  (html + " " + (css || "")).replace(/bgcolor\s*=\s*["']?([^"'\s>]+)/gi, (_, v) => values.push(v));
  (html + " " + (css || "")).replace(/background(?:-color)?\s*:\s*([^;"'}]+)/gi, (_, v) => values.push(v.trim()));
  return values.some((v) => !plain.test(v.replace(/\s*!important/i, "").trim()) || /url\(|gradient/i.test(v));
}

function htmlBody(html, css = "", sender = "") {
  const wrap = el("div", "read-body read-html");
  css = (css || "").replace(/</g, " ");  // already cleaned on the server; can never close <style>
  const remote = hasRemoteImages(html, css);
  const designed = hasOwnBackground(html, css);
  if (!designed) wrap.classList.add("read-html-simple");

  const frame = document.createElement("iframe");
  frame.className = "mail-html";
  frame.title = "Message";
  frame.setAttribute("sandbox", "allow-same-origin allow-popups allow-popups-to-escape-sandbox");
  frame.setAttribute("referrerpolicy", "no-referrer");

  const isDark = () => document.documentElement.getAttribute("data-theme") === "dark";
  let original = false;   // "Original colors" chosen for this email

  const fit = () => {
    try {
      const doc = frame.contentDocument;
      if (doc && doc.body) {
        // the email's full height, so there's never a second scrollbar inside it
        const h = Math.max(doc.body.scrollHeight, doc.documentElement.scrollHeight,
          Math.ceil(doc.body.getBoundingClientRect().height));
        frame.style.height = Math.max(h, 40) + "px";
      }
    } catch (_) { /* ignore */ }
  };
  let sizeWatch = null;
  frame.addEventListener("load", () => {
    const doc = frame.contentDocument;
    try { if (isDark() && !original) darkenEmail(doc); } catch (_) { /* show it as it is */ }
    fit();
    try { guardDocument(doc); } catch (_) { /* ignore */ }
    try {
      doc.querySelectorAll("img").forEach((img) => { if (!img.complete) img.addEventListener("load", fit); });
      if (sizeWatch) sizeWatch.disconnect();
      sizeWatch = new ResizeObserver(fit);
      sizeWatch.observe(doc.body);
    } catch (_) { /* ignore */ }
    setTimeout(fit, 400);
  });

  let remoteShown = false;
  const show = (allowRemote) => {
    remoteShown = allowRemote;
    const dark = isDark() && !original;
    wrap.classList.toggle("read-html-original", isDark() && original);
    const imgSrc = allowRemote ? "data: https: http:" : "data:";
    const fontSrc = allowRemote ? "data: https:" : "data:";
    const page = getComputedStyle(document.body);
    const primary = getComputedStyle(document.documentElement).getPropertyValue("--primary").trim();
    const theme = !designed
      // plain emails: DoMailit's font and colours
      ? "html,body{margin:0;padding:0;background:transparent;color:" + page.color + "}" +
        "body{display:flow-root;font:15px/1.7 " + page.fontFamily.replace(/[<>]/g, "") + ";overflow-wrap:anywhere}" +
        "a{color:" + primary + "}" +
        "blockquote{margin:8px 0;padding-left:12px;border-left:3px solid rgba(128,128,128,.4);opacity:.85}"
      // designed emails: exactly as sent (on white when "Original colors" is chosen in the dark theme)
      : "html,body{margin:0;padding:0;background:" + (isDark() && original ? "#fff" : "transparent") +
        ";color:" + (dark ? "#E2E8F0" : "#202124") + "}" +
        "body{display:flow-root;font:14px/1.5 Arial,Helvetica,sans-serif;overflow-wrap:anywhere}" +
        "a{color:" + (dark ? "#7CB1FF" : "#1a73e8") + "}";
    frame.srcdoc =
      '<!doctype html><html><head><meta charset="utf-8">' +
      '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src ' + imgSrc +
      '; style-src \'unsafe-inline\'; font-src ' + fontSrc + '">' +
      '<meta name="viewport" content="width=device-width, initial-scale=1">' +
      '<base target="_blank">' +
      "<style>" + theme + "html{overflow-y:hidden}img{max-width:100%;height:auto}table{max-width:100%}</style>" +
      (css ? "<style>" + css + "</style>" : "") +  // the email's own design rules
      "</head><body>" + html + "</body></html>";
  };

  const trusted = remote && sender && imagesAlwaysOk(sender);
  if (remote && !trusted) {
    const bar = el("div", "images-bar");
    const note = el("span", "images-bar-note");
    note.append(icon("image", "i-sm"), el("span", null, "Pictures in this email are hidden to protect your privacy."));
    const actions = el("div", "images-bar-actions");
    const btn = el("button", "btn btn-sm btn-primary", "Show images");
    btn.type = "button";
    btn.addEventListener("click", () => { show(true); bar.remove(); });
    actions.append(btn);
    if (sender) {
      const always = el("button", "btn btn-ghost btn-sm", "Always show from " + sender);
      always.type = "button";
      always.addEventListener("click", () => { rememberImagesOk(sender); show(true); bar.remove(); });
      actions.append(always);
    }
    bar.append(note, actions);
    wrap.append(bar);
  }

  // Dark theme: a small switch between "dark colours" and the email's original colours
  let colorsBtn = null;
  if (designed) {
    colorsBtn = el("button", "mail-colors-btn");
    colorsBtn.type = "button";
    const label = () => {
      colorsBtn.textContent = original ? "Dark colors" : "Original colors";
      colorsBtn.title = original ? "Show this email in dark colours" : "Show this email exactly as it was sent";
      colorsBtn.hidden = !isDark();
    };
    colorsBtn.addEventListener("click", () => { original = !original; label(); show(remoteShown); });
    label();
    wrap.append(colorsBtn);
    wrap._label = label;
  }
  wrap.append(frame);
  show(Boolean(trusted));
  // Light/dark switched while reading → redraw the email in the new colours
  const watch = new MutationObserver(() => {
    if (!wrap.isConnected) { watch.disconnect(); if (sizeWatch) sizeWatch.disconnect(); return; }
    if (wrap._label) wrap._label();
    show(remoteShown);
  });
  watch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return wrap;
}

function renderReader(m) {
  const article = $("read-article");
  const outgoing = isOutgoing(m);

  const subject = el("h2", "read-subject", m.subject || "(no subject)");
  const tags = el("div", "read-tags");
  tags.append(el("span", "badge no-dot", FOLDERS[m.folder] ? FOLDERS[m.folder].title : m.folder));
  if (m.is_starred) tags.append(el("span", "badge badge-warning no-dot", "Starred"));

  const from = el("div", "read-from");
  const text = el("div", "read-from-text");
  const name = el("div", "read-from-name", m.from_name || nameFromEmail(m.from));
  name.append(verifiedBadge(m.from_verified));
  name.append(el("span", null, "<" + m.from + ">"));
  text.append(name, el("div", "read-to", "To: " + ((m.to || []).join(", ") || "(no recipients)")));
  const date = el("time", "read-date", formatFullDate(m.created_at));
  date.dateTime = m.created_at;
  from.append(avatar(m.from, "lg", m.from_name), text, date);

  // Email design (Gmail templates: logos, header, footer) is shown in a locked
  // frame; otherwise the plain text is shown.
  const body = m.body_html ? htmlBody(m.body_html, m.body_css, m.from) : el("div", "read-body", m.body || "");

  article.replaceChildren(subject, tags, from);
  if (m.folder === "scheduled" && m.scheduled_at) article.append(scheduledBar(m));
  article.append(body);

  if (m.attachments && m.attachments.length) {
    const box = el("div", "attachments");
    const title = el("div", "attachments-title");
    title.append(icon("paperclip", "i-sm"), el("span", null, m.attachments.length + (m.attachments.length === 1 ? " attachment" : " attachments")));
    const grid = el("div", "attachment-grid");
    m.attachments.forEach((a) => {
      const ext = (a.filename.split(".").pop() || "").toLowerCase();
      const link = el("a", "attachment");
      link.href = "/api/attachments/" + encodeURIComponent(a.id);
      link.setAttribute("download", a.filename);
      link.setAttribute("aria-label", "Download " + a.filename);
      const kind = ext === "pdf" ? "pdf" : ["jpg", "jpeg", "png", "gif"].includes(ext) ? "img" : "";
      const badge = el("span", "attachment-icon " + kind);
      badge.append(icon(kind === "img" ? "image" : "file"));
      const t = el("span", "attachment-text");
      t.append(el("strong", null, a.filename), el("span", null, ext.toUpperCase() + " · " + formatSize(a.size)));
      link.append(badge, t, icon("download", "i-sm"));
      grid.append(link);
    });
    box.append(title, grid);
    article.append(box);
  }

  if (m.folder !== "trash" && m.folder !== "scheduled") {
    const bar = el("div", "reply-bar");
    const reply = el("button", "btn");
    reply.type = "button";
    reply.append(icon("reply", "i-sm"), el("span", null, outgoing ? "Write again" : "Reply"));
    reply.addEventListener("click", () => replyTo(m));
    const forward = el("button", "btn");
    forward.type = "button";
    forward.append(icon("forward", "i-sm"), el("span", null, "Forward"));
    if (m.can_forward === false) {
      forward.classList.add("is-locked");
      forward.setAttribute("aria-disabled", "true");
      forward.title = "Forwarding has been disabled by the mail owner.";
    }
    forward.addEventListener("click", () => forwardMessage(m));
    bar.append(reply);
    if (canReplyAll(m)) {
      const all = el("button", "btn");
      all.type = "button";
      all.append(icon("reply-all", "i-sm"), el("span", null, "Reply all"));
      all.addEventListener("click", () => replyAll(m));
      bar.append(all);
    }
    bar.append(forward);
    article.append(bar);
  }

  updateToolbar(m);
  updateDialButtons(m);
}

function setIcon(button, name) {
  button.querySelector("use").setAttribute("href", "/icons.svg#" + name);
}

function updateToolbar(m) {
  const inTrash = m.folder === "trash";
  const inSpam = m.folder === "spam";
  const star = $("star-btn");
  setIcon(star, m.is_starred ? "star-fill" : "star");
  star.style.color = m.is_starred ? "#E9A23B" : "";
  star.setAttribute("aria-pressed", String(m.is_starred));
  star.setAttribute("aria-label", m.is_starred ? "Unstar" : "Star");
  star.dataset.tip = m.is_starred ? "Unstar" : "Star";

  star.classList.toggle("hidden", inTrash);
  $("unread-btn").classList.toggle("hidden", inTrash);
  $("spam-btn").classList.toggle("hidden", m.folder !== "inbox");
  $("trash-btn").classList.toggle("hidden", inTrash);
  $("restore-btn").classList.toggle("hidden", !(inTrash || inSpam));
  $("restore-btn").querySelector("span").textContent = inSpam ? "Not spam" : "Restore";
  $("delete-forever-btn").classList.toggle("hidden", !inTrash);
  $("reply-btn-top").classList.toggle("hidden", inTrash);
  $("forward-btn-top").classList.toggle("hidden", inTrash);
  $("forward-btn-top").classList.toggle("is-locked", m.can_forward === false);
  $("forward-btn-top").dataset.tip = m.can_forward === false ? "Forwarding disabled by the owner" : "Forward";
  $("reply-all-btn-top").classList.toggle("hidden", !canReplyAll(m));
  // Block sender / Report (only for mail someone else sent you)
  $("more-wrap").classList.toggle("hidden", !m.can_report);
  $("block-btn").querySelector("span").textContent = (m.sender_blocked ? "Unblock " : "Block ") + m.from;
  setIcon($("block-btn"), m.sender_blocked ? "check-circle" : "block");
}

async function toolbarAction(action, successText) {
  const m = state.current;
  if (!m) return;
  try {
    await messageAction(m.id, action);
    toast(successText, "success");
    const id = m.id;
    closeReader();
    removeRow(id);
    Shell.refreshCounts();
  } catch (err) {
    toast(err.message, "error");
  }
}

// ---------- Reply and forward (prefill compose; sending uses the normal send) ----------
function quoteBody(m) {
  if (m.can_forward === false) return "";
  const lines = (m.body || "").split("\n").map((line) => "> " + line).join("\n");
  return "\n\nOn " + formatFullDate(m.created_at) + ", " + m.from + " wrote:\n" + lines;
}

function withPrefix(prefix, subject) {
  const s = subject || "";
  return new RegExp("^" + prefix + ":\\s", "i").test(s) ? s : prefix + ": " + s;
}

function myAddressIn(list) {
  const mine = [...composeForm.elements.from.options].map((o) => o.value);
  return (list || []).find((email) => mine.includes(email));
}

function replyTo(m) {
  const outgoing = isOutgoing(m);
  const to = outgoing ? m.to || [] : [m.from];
  const from = outgoing ? m.from : myAddressIn(m.to);
  openCompose({ to, from, subject: withPrefix("Re", m.subject), body: quoteBody(m), focus: "body", title: "Reply" });
}

// Everyone on the message except you
function replyAllRecipients(m) {
  const mine = [...composeForm.elements.from.options].map((o) => o.value);
  const list = [m.from, ...(m.to || [])].filter((email) => !mine.includes(email));
  return [...new Set(list)];
}

function canReplyAll(m) {
  return !isOutgoing(m) && m.folder !== "trash" && replyAllRecipients(m).length > 1;
}

function replyAll(m) {
  openCompose({
    to: replyAllRecipients(m),
    from: myAddressIn(m.to),
    subject: withPrefix("Re", m.subject),
    body: quoteBody(m),
    focus: "body",
    title: "Reply all",
  });
}

function forwardMessage(m) {
  if (m.can_forward === false) {
    toast("Forwarding has been disabled by the mail owner.", "error");
    return;
  }
  const header = "\n\n---------- Forwarded message ----------\n" +
    "From: " + m.from + "\n" +
    "Date: " + formatFullDate(m.created_at) + "\n" +
    "Subject: " + (m.subject || "(no subject)") + "\n" +
    "To: " + (m.to || []).join(", ") + "\n\n" + (m.body || "");
  openCompose({
    from: isOutgoing(m) ? m.from : myAddressIn(m.to),
    subject: withPrefix("Fwd", m.subject),
    body: header,
    title: "Forward",
    forwardOf: m.id,
    notice: m.attachments && m.attachments.length
      ? "Attachments from the original message aren't included when forwarding. Attach them again if needed."
      : "",
  });
}

// ---------- Compose ----------
const compose = $("compose");
const composeForm = $("compose-form");

function composeSnapshot() {
  return [composeForm.elements.to.value, composeForm.elements.subject.value, composeForm.elements.body.value, state.files.length].join("\u0000");
}

function showComposeMessage(text, type = "error") {
  const box = $("compose-message");
  box.className = "alert alert-" + type;
  box.replaceChildren(icon(type === "error" ? "alert" : "info", "i-sm"), el("span", null, text));
}

function hideComposeMessage() {
  $("compose-message").className = "alert hidden";
}

function openCompose(prefill = {}) {
  contactList = null; // reload "To" suggestions (new people since last time)
  hideSuggestions();
  if (compose.classList.contains("open") && isComposeDirty()) {
    // Don't throw away what's being written: bring the window back instead
    compose.classList.remove("minimized");
    toast("Finish or close the message you're writing first.");
    composeForm.elements.body.focus();
    return;
  }
  composeForm.reset();
  if (prefill.from && [...composeForm.elements.from.options].some((o) => o.value === prefill.from)) {
    composeForm.elements.from.value = prefill.from;
  }
  state.files = [];
  renderFileList();
  state.draftId = prefill.id || null;
  composeForm.elements.to.value = (prefill.to || []).join(", ");
  composeForm.elements.subject.value = prefill.subject || "";
  composeForm.elements.body.value = prefill.body || "";
  $("compose-allow-forward").checked = true;
  state.forwardOf = prefill.forwardOf || null;
  $("compose-title").textContent = prefill.title || (state.draftId ? "Edit draft" : "New message");
  if (prefill.notice) showComposeMessage(prefill.notice, "info");
  else hideComposeMessage();

  compose.classList.remove("minimized");
  compose.classList.add("open");
  compose.setAttribute("aria-hidden", "false");
  document.body.classList.add("compose-open");
  state.composeSnapshot = composeSnapshot();

  requestAnimationFrame(() => {
    const target = prefill.focus === "body" ? composeForm.elements.body
      : composeForm.elements.to.value ? composeForm.elements.subject : composeForm.elements.to;
    target.focus();
    if (prefill.focus === "body") target.setSelectionRange(0, 0);
  });
}

function isComposeDirty() {
  return composeSnapshot() !== state.composeSnapshot;
}

function hideCompose() {
  compose.classList.remove("open", "expanded");
  compose.setAttribute("aria-hidden", "true");
  document.body.classList.remove("compose-open");
  state.draftId = null;
  const button = $("compose-btn");
  if (button && window.matchMedia("(min-width: 1181px)").matches) button.focus();
}

// Closing with unsaved changes asks what to do
function closeCompose() {
  if (!compose.classList.contains("open")) return;
  if (!isComposeDirty()) {
    hideCompose();
    return;
  }
  const box = el("div", "modal");
  const head = el("div", "modal-head");
  const text = el("div");
  const h = el("h2", null, "Save this message as a draft?");
  h.id = "discard-title";
  box.setAttribute("aria-labelledby", "discard-title");
  text.append(h, el("p", null, state.files.length
    ? "Your text will be saved. Attachments aren't stored in drafts."
    : "You can finish it later from Drafts."));
  head.append(text);
  const foot = el("div", "modal-foot");
  foot.style.paddingTop = "22px";
  const discard = el("button", "btn btn-danger", "Discard");
  const keep = el("button", "btn", "Keep editing");
  const save = el("button", "btn btn-primary", "Save draft");
  [discard, keep, save].forEach((b) => (b.type = "button"));
  foot.append(discard, keep, save);
  box.append(head, foot);
  const close = openModal(box);
  keep.addEventListener("click", close);
  discard.addEventListener("click", () => {
    close();
    hideCompose();
    toast("Message discarded");
  });
  save.addEventListener("click", async () => {
    close();
    if (await saveDraft()) hideCompose();
  });
}

function renderFileList() {
  const list = $("file-list");
  list.replaceChildren();
  state.files.forEach((file, index) => {
    const item = el("li", "file-chip");
    const remove = iconButton("x", "Remove " + file.name, "icon-btn");
    remove.addEventListener("click", () => {
      state.files.splice(index, 1);
      renderFileList();
    });
    item.append(icon("paperclip", "i-sm"), el("span", null, file.name), el("small", null, formatSize(file.size)), remove);
    list.append(item);
  });
  const total = state.files.reduce((sum, f) => sum + f.size, 0);
  $("compose-hint").textContent = state.files.length
    ? state.files.length + " of " + MAX_FILES + " files · " + formatSize(total)
    : "Up to 5 files, " + maxFileMb() + " MB each";
}

// ---------- "To" suggestions (people you emailed before) ----------
// Click the To box → the addresses you emailed recently appear under it
// (newest first, like Gmail). Typing narrows the list.
// Click one (or use ↑ ↓ and Enter / Tab) to add it.
let contactList = null;
let suggestIndex = -1;
const toInput = composeForm.elements.to;
const suggestBox = el("ul", "to-suggest hidden");
suggestBox.setAttribute("role", "listbox");
suggestBox.id = "to-suggest";
toInput.setAttribute("aria-controls", "to-suggest");
toInput.closest(".compose-row").append(suggestBox);

async function loadContacts() {
  if (contactList) return contactList;
  try {
    contactList = (await api("/api/contacts")).contacts.map((c) => c.email);
  } catch (_) {
    contactList = [];
  }
  return contactList;
}

function currentToken() {
  const value = toInput.value;
  const caret = toInput.selectionStart == null ? value.length : toInput.selectionStart;
  const start = Math.max(value.lastIndexOf(",", caret - 1), value.lastIndexOf(";", caret - 1)) + 1;
  return { start, end: caret, text: value.slice(start, caret).trim().toLowerCase() };
}

function hideSuggestions() {
  suggestBox.classList.add("hidden");
  suggestBox.replaceChildren();
  suggestIndex = -1;
  toInput.setAttribute("aria-expanded", "false");
}

async function showSuggestions() {
  const list = await loadContacts();
  if (document.activeElement !== toInput) return;
  const token = currentToken();
  const already = new Set(parseRecipients(toInput.value));
  const matches = list
    .filter((email) => !already.has(email) || email === token.text)
    .filter((email) => !token.text || email.includes(token.text))
    .filter((email) => email !== token.text)
    .slice(0, 6);
  suggestBox.replaceChildren();
  suggestIndex = -1;
  if (!matches.length) { hideSuggestions(); return; }
  const head = el("li", "to-suggest-head", token.text ? "Matching addresses" : "Recent");
  head.setAttribute("role", "presentation");
  suggestBox.append(head);
  matches.forEach((email, i) => {
    const item = el("li", "to-suggest-item");
    item.setAttribute("role", "option");
    item.dataset.email = email;
    item.append(avatar(email, "sm"), el("span", "to-suggest-email", email));
    item.addEventListener("mousedown", (event) => {
      event.preventDefault(); // keep focus in the To box
      pickSuggestion(email);
    });
    item.addEventListener("mousemove", () => highlightSuggestion(i));
    suggestBox.append(item);
  });
  suggestBox.classList.remove("hidden");
  toInput.setAttribute("aria-expanded", "true");
}

function highlightSuggestion(i) {
  const items = [...suggestBox.querySelectorAll(".to-suggest-item")];
  suggestIndex = items.length ? (i + items.length) % items.length : -1;
  items.forEach((item, n) => item.classList.toggle("active", n === suggestIndex));
}

function pickSuggestion(email) {
  const value = toInput.value;
  const token = currentToken();
  const before = value.slice(0, token.start).replace(/\s*$/, "");
  const rest = value.slice(token.end).replace(/^[^,;]*[,;]?\s*/, "");
  const text = (before ? before + " " : "") + email + ", " + rest;
  toInput.value = text;
  const caret = (before ? before.length + 1 : 0) + email.length + 2;
  toInput.setSelectionRange(caret, caret);
  hideSuggestions();
  toInput.dispatchEvent(new Event("input", { bubbles: true }));
  showSuggestions(); // offer the next person straight away
}

toInput.addEventListener("input", (event) => {
  if (event.isTrusted) showSuggestions();
});
toInput.addEventListener("focus", showSuggestions);
toInput.addEventListener("blur", () => setTimeout(hideSuggestions, 100));
toInput.addEventListener("keydown", (event) => {
  if (suggestBox.classList.contains("hidden")) return;
  const items = suggestBox.querySelectorAll(".to-suggest-item");
  if (event.key === "ArrowDown") { event.preventDefault(); highlightSuggestion(suggestIndex + 1); }
  else if (event.key === "ArrowUp") { event.preventDefault(); highlightSuggestion(suggestIndex - 1); }
  else if ((event.key === "Enter" || event.key === "Tab") && suggestIndex >= 0) {
    event.preventDefault();
    pickSuggestion(items[suggestIndex].dataset.email);
  } else if (event.key === "Escape") { event.stopPropagation(); hideSuggestions(); }
});

function parseRecipients(text) {
  return text.split(/[,;\s]+/).map((s) => s.trim().toLowerCase()).filter(Boolean);
}

async function openDraft(id) {
  try {
    const data = await api("/api/messages/" + encodeURIComponent(id));
    openCompose(data.message);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function saveDraft() {
  const button = $("save-draft-btn");
  setBusy(button, true, "Saving…");
  try {
    const result = await api("/api/drafts", {
      method: "POST",
      body: {
        draft_id: state.draftId,
        to: parseRecipients(composeForm.elements.to.value),
        subject: composeForm.elements.subject.value,
        body: composeForm.elements.body.value,
      },
    });
    state.draftId = result.draft_id;
    state.composeSnapshot = composeSnapshot();
    toast(state.files.length ? "Draft saved (attachments aren't kept in drafts)" : "Draft saved", "success");
    if (state.folder === "drafts" && !state.query) loadMessages({ quiet: true });
    Shell.refreshCounts();
    return true;
  } catch (err) {
    showComposeMessage(err.message);
    return false;
  } finally {
    setBusy(button, false);
  }
}

async function loadFromAddresses() {
  const select = $("compose-from");
  try {
    const data = await api("/api/domains/from-addresses");
    select.replaceChildren();
    data.addresses.forEach((email) => {
      const option = el("option", null, email);
      option.value = email;
      select.append(option);
    });
    select.closest(".compose-row").classList.toggle("hidden", data.addresses.length < 2);
  } catch {
    // If this fails, the server uses your main address
    select.closest(".compose-row").classList.add("hidden");
  }
}

$("attachments").addEventListener("change", (event) => {
  hideComposeMessage();
  for (const file of event.target.files) {
    const ext = file.name.includes(".") ? file.name.split(".").pop().toLowerCase() : "";
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      showComposeMessage("“" + file.name + "” can't be attached. Allowed: images, PDF, Word and text files.");
      continue;
    }
    if (file.size > maxFileMb() * 1024 * 1024) {
      showComposeMessage("“" + file.name + "” is larger than " + maxFileMb() + " MB."
        + (maxFileMb() < 25 ? " Premium allows 25 MB per file." : ""));
      continue;
    }
    if (state.files.length >= MAX_FILES) {
      showComposeMessage("You can attach up to " + MAX_FILES + " files.");
      break;
    }
    state.files.push(file);
  }
  event.target.value = ""; // allow choosing the same file again
  renderFileList();
});

// The paperclip is a <label>; make it work with the keyboard too
document.querySelector(".attach-btn").addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    $("attachments").click();
  }
});

composeForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  hideComposeMessage();
  const sendAt = state.sendAt;  // set by "Schedule send" (only for this one submit)
  state.sendAt = null;

  const recipients = parseRecipients(composeForm.elements.to.value);
  if (recipients.length === 0) {
    showComposeMessage("Add at least one recipient.");
    composeForm.elements.to.focus();
    return;
  }
  const invalid = recipients.find((r) => !EMAIL_PATTERN.test(r));
  if (invalid) {
    showComposeMessage("“" + invalid + "” isn't a valid email address.");
    composeForm.elements.to.focus();
    return;
  }
  if (!composeForm.elements.subject.value.trim()) {
    const ok = await confirmDialog({
      title: "Send without a subject?",
      message: "A short subject helps people find your message later.",
      confirmText: "Send anyway",
      cancelText: "Add a subject",
      iconName: "info",
    });
    if (!ok) {
      composeForm.elements.subject.focus();
      return;
    }
  }

  // FormData is needed because we are sending files
  const formData = new FormData();
  if (composeForm.elements.from.value) formData.append("from", composeForm.elements.from.value);
  formData.append("to", recipients.join(","));
  formData.append("subject", composeForm.elements.subject.value.trim());
  formData.append("body", composeForm.elements.body.value);
  if (state.draftId) formData.append("draft_id", state.draftId);
  formData.append("allow_forward", $("compose-allow-forward").checked ? "1" : "0");
  if (state.forwardOf) formData.append("forward_of", state.forwardOf);
  state.files.forEach((file) => formData.append("attachments", file));
  if (sendAt) formData.append("send_at", sendAt.toISOString());

  const sendButton = $("send-btn");
  setBusy(sendButton, true, sendAt ? "Scheduling…" : "Sending…");
  try {
    const result = await api("/api/messages/send", { method: "POST", body: formData });
    setBusy(sendButton, false);
    hideCompose();
    toast(sendAt ? "Scheduled for " + whenLabel(sendAt) : (result && result.message) || "Message sent", "success");
    if (["sent", "drafts", "scheduled"].includes(state.folder) || state.query) loadMessages({ quiet: true });
    else Shell.refreshCounts();
  } catch (err) {
    setBusy(sendButton, false);
    showComposeMessage(err.message);
  }
});

$("save-draft-btn").addEventListener("click", saveDraft);
$("compose-close").addEventListener("click", closeCompose);
$("discard-btn").addEventListener("click", async () => {
  if (isComposeDirty()) {
    const ok = await confirmDialog({
      title: "Discard this message?",
      message: state.draftId ? "Changes since you last saved will be lost. The saved draft stays in Drafts." : "What you've written will be lost.",
      confirmText: "Discard",
      danger: true,
    });
    if (!ok) return;
  }
  hideCompose();
  toast("Message discarded");
});
$("compose-min").addEventListener("click", () => {
  compose.classList.toggle("minimized");
  compose.classList.remove("expanded");
});
$("compose-expand").addEventListener("click", () => {
  compose.classList.toggle("expanded");
  compose.classList.remove("minimized");
  setIcon($("compose-expand"), "expand");
});
document.querySelector(".compose-head").addEventListener("click", (event) => {
  if (compose.classList.contains("minimized") && !event.target.closest("button")) compose.classList.remove("minimized");
});
composeForm.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    event.preventDefault();
    composeForm.requestSubmit();
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && compose.classList.contains("open") && !document.querySelector(".modal-backdrop")) {
    if (compose.contains(document.activeElement)) closeCompose();
  }
});

// ---------- Toolbar ----------
$("back-btn").addEventListener("click", () => closeReader());
$("star-btn").addEventListener("click", () => {
  const m = state.current;
  if (!m) return;
  const item = state.items.find((x) => x.id === m.id) || m;
  toggleStar(item);
});
$("unread-btn").addEventListener("click", async () => {
  const m = state.current;
  if (!m) return;
  try {
    await messageAction(m.id, "unread");
    const item = state.items.find((x) => x.id === m.id);
    closeReader();
    if (item) { item.is_read = false; replaceRow(item); }
    Shell.refreshCounts();
    toast("Marked as unread", "success");
  } catch (err) {
    toast(err.message, "error");
  }
});
$("spam-btn").addEventListener("click", () => toolbarAction("spam", "Moved to spam"));

// ---------- Block sender / Report this email ----------
$("block-btn").addEventListener("click", async () => {
  const m = state.current;
  if (!m) return;
  if (m.sender_blocked) {
    try {
      await api("/api/blocked/remove", { method: "POST", body: { email: m.from } });
      m.sender_blocked = false;
      updateToolbar(m);
      toast(m.from + " is unblocked.", "success");
    } catch (err) { toast(err.message, "error"); }
    return;
  }
  const ok = await confirmDialog({
    title: "Block " + m.from + "?",
    message: "Their emails will go straight to Spam, and they won't be able to call you. You can unblock them any time in Settings.",
    confirmText: "Block", danger: true, iconName: "block",
  });
  if (!ok) return;
  try {
    await api("/api/blocked", { method: "POST", body: { email: m.from } });
    toast(m.from + " is blocked. Their emails will go to Spam.", "success");
    if (m.folder === "inbox") {
      const id = m.id;
      closeReader();
      removeRow(id);
      Shell.refreshCounts();
    } else {
      m.sender_blocked = true;
      updateToolbar(m);
    }
  } catch (err) { toast(err.message, "error"); }
});

$("report-btn").addEventListener("click", () => {
  const m = state.current;
  if (m) reportDialog(m);
});

function reportDialog(m) {
  const box = el("div", "modal report-modal");
  box.setAttribute("aria-labelledby", "report-title");
  const head = el("div", "modal-head");
  const text = el("div");
  const badge = el("div", "modal-icon");
  badge.append(icon("flag"));
  const h = el("h2", null, "Report this email");
  h.id = "report-title";
  text.append(badge, h, el("p", null, "Our team will review it. The email moves to your Spam folder."));
  head.append(text);

  const form = el("form", "modal-body report-form");
  const legend = el("p", "report-label", "Why are you reporting it?");
  const options = el("div", "report-options");
  options.setAttribute("role", "radiogroup");
  [["spam", "Spam", "Ads or mail you didn't ask for"],
   ["scam", "Scam or phishing", "Asks for passwords, money or personal details"],
   ["harassment", "Harassment or threats", "Abusive, hateful or threatening"],
   ["other", "Something else", "Tell us below"]].forEach(([value, label, hint], i) => {
    const row = el("label", "report-option");
    const input = el("input");
    input.type = "radio"; input.name = "reason"; input.value = value;
    if (i === 0) input.checked = true;
    const words = el("span");
    words.append(el("strong", null, label), el("small", null, hint));
    row.append(input, words);
    options.append(row);
  });
  const note = el("textarea", "input report-note");
  note.name = "note"; note.maxLength = 500; note.rows = 3;
  note.placeholder = "Anything else we should know? (optional)";
  const blockRow = el("label", "check-row");
  const blockBox = el("input");
  blockBox.type = "checkbox"; blockBox.name = "block"; blockBox.checked = !m.sender_blocked;
  blockBox.disabled = Boolean(m.sender_blocked);
  blockRow.append(blockBox, el("span", null, m.sender_blocked ? m.from + " is already blocked" : "Also block " + m.from));
  form.append(legend, options, note, blockRow);

  const foot = el("div", "modal-foot");
  const cancel = el("button", "btn", "Cancel");
  const send = el("button", "btn btn-primary", "Report");
  cancel.type = send.type = "button";
  foot.append(cancel, send);
  box.append(head, form, foot);

  const close = openModal(box);
  cancel.addEventListener("click", close);
  form.addEventListener("submit", (e) => e.preventDefault());
  send.addEventListener("click", async () => {
    setBusy(send, true, "Reporting…");
    try {
      await api("/api/messages/" + m.id + "/report", { method: "POST", body: {
        reason: form.elements.reason.value, note: note.value.trim(), block: blockBox.checked && !blockBox.disabled,
      } });
      close();
      toast("Thanks for reporting. Our team will review it.", "success");
      const id = m.id;
      closeReader();
      if (m.folder === "inbox") removeRow(id);
      Shell.refreshCounts();
    } catch (err) {
      setBusy(send, false);
      toast(err.message, "error");
    }
  });
}
$("trash-btn").addEventListener("click", () => toolbarAction("trash", "Moved to trash"));
$("restore-btn").addEventListener("click", () => {
  const inSpam = state.current && state.current.folder === "spam";
  toolbarAction(inSpam ? "not_spam" : "restore", inSpam ? "Moved to inbox" : "Message restored");
});
$("delete-forever-btn").addEventListener("click", async () => {
  const ok = await confirmDialog({
    title: "Delete this message forever?",
    message: "It will be removed from your mailbox and can't be recovered.",
    confirmText: "Delete forever",
    danger: true,
  });
  if (ok) toolbarAction("delete_forever", "Message deleted forever");
});
$("reply-btn-top").addEventListener("click", () => state.current && replyTo(state.current));
$("reply-all-btn-top").addEventListener("click", () => state.current && replyAll(state.current));
$("forward-btn-top").addEventListener("click", () => state.current && forwardMessage(state.current));

$("call-btn").addEventListener("click", () => dial("audio"));
$("video-call-btn").addEventListener("click", () => dial("video"));

// ---------- Calls: dial buttons (blue when the other person is online) ----------
let dialTimer = null;
const SYSTEM_SENDERS = /^(calls|alerts|no-?reply)@/i;

function callTarget(m) {
  if (!m) return null;
  const email = isOutgoing(m) ? (m.to || [])[0] : m.from;
  if (!email || SYSTEM_SENDERS.test(email)) return null;
  return email;
}

function setDialState(canCall, tip) {
  ["call-btn", "video-call-btn"].forEach((id) => {
    const b = $(id);
    b.disabled = !canCall;
    b.dataset.tip = tip || (id === "call-btn" ? "Voice call" : "Video call");
  });
}

function updateDialButtons(m) {
  clearInterval(dialTimer);
  const email = callTarget(m);
  const show = !!email && m.folder !== "trash" && typeof Calls !== "undefined";
  $("call-btn").classList.toggle("hidden", !show);
  $("video-call-btn").classList.toggle("hidden", !show);
  if (!show) return;
  setDialState(false, "Checking if " + email + " is online…");
  const check = async () => {
    const p = await Calls.presence(email);
    if (!state.current || callTarget(state.current) !== email) return;
    setDialState(p.can_call, p.can_call ? null : (p.reason || email + " is offline"));
  };
  check();
  dialTimer = setInterval(check, 8000);
}

function dial(kind) {
  const email = callTarget(state.current);
  if (email) Calls.start(email, kind);
}

// ---------- Mail protection ----------
// 1) Copying text from an email gives only stars (*****).
// 2) Print Screen / screen-capture shortcuts are noticed: the email is blurred
//    and the person who wrote it gets a "screenshot alert" email.
//    (Browsers can't detect every screenshot tool or a phone camera.)
function starsFor(text) {
  const n = Math.min(Math.max((text || "").length, 8), 2000);
  return "*".repeat(n);
}

// The admin is not limited by these protections (copy, screenshots, print).
function isAdmin() {
  return !!(Shell.user && Shell.user.role === "admin");
}

function guardDocument(doc) {
  if (!doc || doc.__mailGuard) return;
  doc.__mailGuard = true;
  const onCopy = (event) => {
    if (isAdmin()) return; // normal copy for the admin
    const target = event.target;
    if (target && target.closest && target.closest("input, textarea, [contenteditable='true']")) return; // your own typing
    const sel = doc.getSelection ? doc.getSelection() : null;
    const text = sel ? sel.toString() : "";
    event.preventDefault();
    if (event.clipboardData) event.clipboardData.setData("text/plain", starsFor(text));
    if (text) toast("Copying email text is not allowed.");
  };
  doc.addEventListener("copy", onCopy);
  doc.addEventListener("cut", onCopy);
  doc.addEventListener("dragstart", (event) => {
    if (isAdmin()) return;
    if (!(event.target.closest && event.target.closest("input, textarea"))) event.preventDefault();
  });
  doc.addEventListener("keyup", onCaptureKey);
  doc.addEventListener("keydown", onCaptureKeyDown);
}

let captureKeyAt = 0;
function reportScreenshot(method) {
  if (isAdmin()) return;
  const m = state.current;
  blurMail(1800);
  // Replace the picture in the clipboard (Print Screen copies the screen)
  try { navigator.clipboard && navigator.clipboard.writeText("Screenshots of emails are not allowed on DoMailit."); } catch (_) { /* ignore */ }
  if (!m) return;
  toast("Screenshot detected. The sender has been notified.", "error");
  api("/api/messages/" + m.id + "/screenshot", { method: "POST", body: { method } }).catch(() => {});
}

function onCaptureKey(event) {
  if (event.key === "PrintScreen" || event.code === "PrintScreen") reportScreenshot("printscreen");
}
function onCaptureKeyDown(event) {
  if (isAdmin()) return;
  // Only real capture shortcuts count — the Windows key alone (Start menu, Win+D, Win+E…) does not:
  //   Windows: Win+Shift(+S) = Snipping Tool, Win+Alt = Game Bar capture
  //   Mac:     Cmd+Shift(+3/4/5)
  const winKey = event.metaKey || event.key === "Meta" || event.key === "OS";
  if (winKey && (event.shiftKey || event.altKey)) {
    captureKeyAt = Date.now();
    blurMail(1500);
  }
  if (event.metaKey && event.shiftKey && ["3", "4", "5", "s", "S"].includes(event.key)) {
    reportScreenshot("web-capture");
  }
  if ((event.ctrlKey || event.metaKey) && (event.key === "p" || event.key === "P")) {
    event.preventDefault();
    toast("Printing emails is not allowed.");
  }
}

let blurTimer = null;
function blurMail(ms) {
  if (isAdmin()) return;
  document.body.classList.add("mail-guard-blur");
  clearTimeout(blurTimer);
  if (ms) blurTimer = setTimeout(() => { if (document.hasFocus()) document.body.classList.remove("mail-guard-blur"); }, ms);
}

// Admin: printing allowed too (see calls.css "body.no-mail-guard")
Shell.userReady.then((u) => { if (u && u.role === "admin") document.body.classList.add("no-mail-guard"); }).catch(() => {});

(function setUpMailGuard() {
  const notice = el("div", "guard-notice");
  notice.append(icon("eye-off", "i-sm"), el("span", null, "Email hidden — click here to show it again"));
  document.body.append(notice);
  guardDocument(document);
  // Leaving the window (snipping tool, another app) hides the email
  window.addEventListener("blur", () => {
    // Clicking inside an email's design (iframe) also "blurs" the window — that's fine
    setTimeout(() => {
      if (document.activeElement && document.activeElement.tagName === "IFRAME" && document.hasFocus()) return;
      blurMail(0);
      // A capture shortcut was pressed just before → most likely a screenshot tool
      if (Date.now() - captureKeyAt < 2500 && state.current) reportScreenshot("web-capture");
    }, 0);
  });
  window.addEventListener("focus", () => document.body.classList.remove("mail-guard-blur"));
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) blurMail(0);
  });
  document.addEventListener("contextmenu", (event) => {
    if (isAdmin()) return;
    if (event.target.closest && event.target.closest(".read-article, .message-list")) event.preventDefault();
  });
})();

// ---------- Search, refresh, pages ----------
function setSearch(q) {
  state.query = q;
  state.page = 1;
  const input = $("search-input");
  if (input && input.value !== q) {
    input.value = q;
    input.closest("form").classList.toggle("has-value", q !== "");
  }
  closeReader();
  loadMessages();
}
document.addEventListener("mailsearch", (event) => setSearch(event.detail));
document.addEventListener("compose", () => openCompose());

$("refresh-btn").addEventListener("click", (event) => {
  const svg = event.currentTarget.querySelector("svg");
  svg.animate([{ transform: "rotate(0)" }, { transform: "rotate(360deg)" }], { duration: 600, easing: "ease-out" });
  loadMessages({ quiet: true });
});
$("prev-btn").addEventListener("click", () => {
  if (state.page > 1) { state.page--; loadMessages(); $("message-list").scrollTop = 0; }
});
$("next-btn").addEventListener("click", () => {
  if (state.page < state.totalPages) { state.page++; loadMessages(); $("message-list").scrollTop = 0; }
});

// Clicking a folder changes the #hash
window.addEventListener("hashchange", () => {
  const folder = folderFromHash();
  if (folder === state.folder && !state.query && location.hash !== "") return;
  state.folder = folder;
  state.page = 1;
  state.query = "";
  const input = $("search-input");
  if (input) { input.value = ""; input.closest("form").classList.remove("has-value"); }
  closeReader({ fromHistory: true });
  loadMessages();
});

// Check for new mail every minute while the tab is visible
setInterval(async () => {
  if (document.hidden) return;
  const before = document.getElementById("count-inbox").textContent;
  await Shell.refreshCounts();
  const after = document.getElementById("count-inbox").textContent;
  if (after !== before && state.folder === "inbox" && !state.query && state.page === 1) {
    loadMessages({ quiet: true });
  }
}, 60000);

// A notification was clicked while the inbox is open
document.addEventListener("push-open", (event) => {
  loadMessages({ quiet: true });
  openMessage(event.detail.id);
});

// ---------- Start ----------
(function start() {
  const params = new URLSearchParams(location.search);
  state.folder = folderFromHash();
  state.query = (params.get("q") || "").trim();
  const openId = params.get("open"); // from a notification: /inbox?open=<id>
  if (params.has("q") || params.has("compose") || openId) {
    history.replaceState(null, "", "/inbox" + location.hash);
  }
  Shell.userReady.then(() => {
    loadMessages();
    if (openId) openMessage(openId);
    loadFromAddresses().then(() => {
      if (params.has("compose")) openCompose();
    });
  }).catch(() => renderListError("Couldn't reach DoMailit. Check your connection and refresh."));
})();

// ============================================================
// Resizable divider between the message list and reading pane
// ============================================================
(function () {
  const mail = document.getElementById("mail");
  const handle = document.getElementById("pane-resizer");
  if (!mail || !handle) return;
  const KEY = "mailspace-list-width";
  const DEFAULT = 380, MIN = 280, MIN_READ = 360;

  const maxWidth = () => Math.max(MIN, mail.clientWidth - MIN_READ);
  const clamp = (w) => Math.round(Math.min(maxWidth(), Math.max(MIN, w)));
  let width = DEFAULT;

  function apply(w, save) {
    width = clamp(w);
    mail.style.setProperty("--list-w", width + "px");
    handle.setAttribute("aria-valuenow", String(width));
    handle.setAttribute("aria-valuemin", String(MIN));
    handle.setAttribute("aria-valuemax", String(maxWidth()));
    if (save) { try { localStorage.setItem(KEY, String(width)); } catch (e) {} }
  }

  let saved = DEFAULT;
  try { saved = parseInt(localStorage.getItem(KEY), 10) || DEFAULT; } catch (e) {}
  apply(saved, false);

  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    handle.setPointerCapture(e.pointerId);
    const left = mail.getBoundingClientRect().left;
    document.body.classList.add("resizing");
    const move = (ev) => apply(ev.clientX - left, false);
    const up = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("pointercancel", up);
      document.body.classList.remove("resizing");
      apply(width, true);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
    handle.addEventListener("pointercancel", up);
  });

  // Keyboard: arrows move 20px (Shift = 60px), Home/End jump to the limits
  handle.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 60 : 20;
    const map = { ArrowLeft: width - step, ArrowRight: width + step, Home: MIN, End: maxWidth() };
    if (!(e.key in map)) return;
    e.preventDefault();
    apply(map[e.key], true);
  });

  handle.addEventListener("dblclick", () => apply(DEFAULT, true));
  window.addEventListener("resize", () => apply(width, false));
})();


// ---------- Scheduled emails ----------
// Compose: the arrow next to Send offers a few times, or any date and time.
const scheduleMenu = $("schedule-menu");

function at(date, hours, minutes = 0) {
  const d = new Date(date);
  d.setHours(hours, minutes, 0, 0);
  return d;
}

function scheduleChoices() {
  const now = new Date();
  const tomorrow = new Date(now); tomorrow.setDate(now.getDate() + 1);
  const monday = new Date(now); monday.setDate(now.getDate() + ((8 - now.getDay()) % 7 || 7));
  const list = [];
  if (now.getHours() < 17) list.push(["Later today", at(now, 18)]);
  list.push(["Tomorrow morning", at(tomorrow, 8)], ["Tomorrow afternoon", at(tomorrow, 13)]);
  if (monday.toDateString() !== tomorrow.toDateString()) list.push(["Monday morning", at(monday, 8)]);
  return list;
}

function whenLabel(date) {
  return date.toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

function fillScheduleMenu() {
  scheduleMenu.replaceChildren(el("div", "menu-head", ""));
  scheduleMenu.firstChild.append(el("strong", null, "Schedule send"), el("span", null, "Pick when this email goes out."));
  scheduleChoices().forEach(([label, date]) => {
    const item = el("button", "menu-item");
    item.type = "button";
    item.setAttribute("role", "menuitem");
    item.append(icon("clock", "i-sm"), el("span", "grow", label), el("small", "menu-when", whenLabel(date)));
    item.addEventListener("click", () => scheduleAndSend(date));
    scheduleMenu.append(item);
  });
  scheduleMenu.append(el("div", "menu-sep"));
  const pick = el("button", "menu-item");
  pick.type = "button";
  pick.setAttribute("role", "menuitem");
  pick.append(icon("pencil", "i-sm"), el("span", null, "Pick date & time…"));
  pick.addEventListener("click", () => pickTime("Schedule send", "Schedule", scheduleAndSend));
  scheduleMenu.append(pick);
}
$("schedule-btn").addEventListener("click", fillScheduleMenu);

function closeScheduleMenu() {
  scheduleMenu.classList.remove("open");
  $("schedule-btn").setAttribute("aria-expanded", "false");
}

function scheduleAndSend(date) {
  closeScheduleMenu();
  state.sendAt = date;
  composeForm.requestSubmit();
}

// A small window with a date & time box ("Pick date & time", "Change time")
function pickTime(title, okText, onPick, current) {
  const box = el("div", "modal");
  const head = el("div", "modal-head");
  const headText = el("div");
  headText.append(el("h2", null, title), el("p", null, "The email is sent at this time, in your time zone."));
  head.append(headText);
  const body = el("div", "modal-body");
  const msg = el("div", "alert alert-error hidden");
  msg.setAttribute("role", "alert");
  const field = el("div", "field");
  const label = el("label", null, "Date and time");
  const input = el("input", "input");
  input.type = "datetime-local";
  input.id = label.htmlFor = "schedule-at";
  const local = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  const soon = new Date(Date.now() + 5 * 60000);
  input.min = local(new Date(Date.now() + 60000));
  input.max = local(new Date(Date.now() + 365 * 86400000));
  input.value = local(current ? new Date(current) : at(new Date(Date.now() + 86400000), 8)) || local(soon);
  field.append(label, input);
  body.append(msg, field);
  const foot = el("div", "modal-foot");
  const cancel = el("button", "btn", "Cancel");
  const ok = el("button", "btn btn-primary", okText);
  cancel.type = ok.type = "button";
  foot.append(cancel, ok);
  box.append(head, body, foot);
  const close = openModal(box);
  cancel.addEventListener("click", close);
  ok.addEventListener("click", async () => {
    const date = new Date(input.value);
    if (!input.value || isNaN(date)) { msg.textContent = "Pick a date and time."; msg.classList.remove("hidden"); return; }
    if (date.getTime() < Date.now() + 50000) { msg.textContent = "Pick a time at least a minute from now."; msg.classList.remove("hidden"); return; }
    close();
    await onPick(date);
  });
}

// Reading a scheduled email: when it goes out, and what you can do
function scheduledBar(m) {
  const bar = el("div", "scheduled-bar");
  const text = el("div", "scheduled-bar-text");
  text.append(icon("clock"), el("span", null, "This email will be sent " + formatFullDate(m.scheduled_at) + "."));
  const actions = el("div", "scheduled-bar-actions");
  const act = async (action, extra, done) => {
    try {
      const res = await api("/api/messages/" + m.id, { method: "PATCH", body: { action, ...extra } });
      toast(done || (res && res.message) || "Done", "success");
      closeReader();
      loadMessages({ quiet: true });
    } catch (err) {
      toast(err.message, "error");
    }
  };
  const now = el("button", "btn btn-sm btn-primary", "Send now");
  const change = el("button", "btn btn-sm", "Change time");
  const stop = el("button", "btn btn-sm btn-ghost", "Cancel send");
  [now, change, stop].forEach((b) => (b.type = "button"));
  now.addEventListener("click", () => act("send_now", {}, "Message sent"));
  change.addEventListener("click", () => pickTime("Change send time", "Save", (date) =>
    act("reschedule", { send_at: date.toISOString() }, "Scheduled for " + whenLabel(date)), m.scheduled_at));
  stop.addEventListener("click", () => act("cancel_schedule", {}, "Schedule cancelled. The email is in Drafts."));
  actions.append(now, change, stop);
  bar.append(text, actions);
  return bar;
}

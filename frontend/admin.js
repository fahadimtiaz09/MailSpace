// ============================================================
// admin.js — platform admin console.
// Three tabs: Overview, Users, Mail. Opening a message's
// content asks for a reason and is logged on the server.
// Needs api.js, ui.js, shell.js.
// ============================================================

const view = document.getElementById("admin-view");
const state = { tab: "overview", page: 1, totalPages: 1, q: "", userId: "", userLabel: "" };

// ---------- Shell ----------
function pageHead() {
  const head = el("div", "page-head");
  const left = el("div");
  left.append(el("h1", null, "Admin console"));
  left.append(el("p", null, "You are viewing data across all of DoMailit. Opening a message is recorded in the audit log."));
  head.append(left);
  return head;
}

function notice() {
  const box = el("div", "admin-notice");
  box.append(icon("shield", "i-sm"),
    el("span", null, "Admin access is logged. Open message content only for safety or policy reasons."));
  return box;
}

function tabs() {
  const row = el("div", "admin-tabs");  [["overview", "Overview"], ["users", "Users"], ["mail", "Mail"], ["flagged", "Flagged"], ["reports", "Reports"], ["payments", "Payments"], ["audit", "Audit log"]].forEach(([key, label]) => {

    const b = el("button", "admin-tab" + (state.tab === key ? " active" : ""), label);
    b.type = "button";
    b.addEventListener("click", () => {
      state.tab = key;
      state.page = 1;
      state.q = "";
      if (key !== "mail") { state.userId = ""; state.userLabel = ""; }
      render();
    });
    row.append(b);
  });
  return row;
}

function render() {
  view.replaceChildren(pageHead(), notice(), tabs(), el("div", null, "Loading…"));
  if (state.tab === "overview") renderOverview();
  else if (state.tab === "users") renderUsers();
  else if (state.tab === "mail") renderMail();
  else if (state.tab === "flagged") renderMail(true);
  else if (state.tab === "reports") renderReports();
  else if (state.tab === "payments") renderPayments();
  else renderAudit();}

function body(...nodes) {
  // Re-render keeping head + notice + tabs, replacing only the body (last child)
  view.replaceChildren(pageHead(), notice(), tabs(), ...nodes);
}

// ---------- Overview ----------
async function renderOverview() {
  try {
    const s = await api("/api/admin/stats");
    const grid = el("div", "stat-grid");
    const cards = [
      ["users", "Users"], ["admins", "Admins"], ["temporary", "Temporary accounts"],
      ["messages", "Messages"], ["domains", "Verified domains"], ["addresses", "Custom addresses"],
      ["reviews", "Logged reviews"], ["flagged", "Flagged messages"],
    ];
    cards.forEach(([key, label]) => {
      const card = el("div", "stat-card");
      card.append(el("div", "stat-num", String(s[key] ?? 0)), el("div", "stat-label", label));
      grid.append(card);
    });
    body(grid);
  } catch (err) {
    body(errorBox(err));
  }
}

// ---------- Users ----------
async function renderUsers() {
  const search = el("form", "admin-search");
  const input = el("input", "input");
  input.type = "search";
  input.placeholder = "Search username or email…";
  input.value = state.q;
  const go = el("button", "btn btn-primary", "Search");
  go.type = "submit";
  const show = el("select", "input");
  show.style.maxWidth = "190px";
  show.setAttribute("aria-label", "Show");
  [["", "All accounts"], ["suspended", "Suspended"], ["deleted", "Deleted"]].forEach(([v, l]) => {
    const o = el("option", null, l);
    o.value = v;
    if ((state.userStatus || "") === v) o.selected = true;
    show.append(o);
  });
  show.addEventListener("change", () => { state.userStatus = show.value; state.page = 1; renderUsers(); });
  search.append(input, show, go);
  search.addEventListener("submit", (e) => { e.preventDefault(); state.q = input.value.trim(); state.page = 1; renderUsers(); });

  body(search, el("div", null, "Loading…"));
  try {
    const data = await api("/api/admin/users?page=" + state.page + "&q=" + encodeURIComponent(state.q)
      + "&status=" + encodeURIComponent(state.userStatus || ""));
    state.totalPages = data.total_pages;

    const table = el("table", "admin-table");
    const thead = el("thead");
    const htr = el("tr");
    // Select several accounts → the bar above the table deletes or suspends them together
    const selected = new Set();
    const selectable = data.users.filter((u) => u.role !== "admin" && !u.is_me && u.status !== "deleted");
    const bar = el("div", "bulk-bar");
    const countText = el("strong");
    const bSuspend = el("button", "btn btn-sm", "Suspend");
    const bDelete = el("button", "btn btn-sm btn-danger-solid", "Delete");
    const bClear = el("button", "btn btn-sm btn-text", "Clear");
    [bSuspend, bDelete, bClear].forEach((b) => { b.type = "button"; });
    bar.append(countText, bSuspend, bDelete, bClear);
    const allBox = el("input");
    allBox.type = "checkbox";
    allBox.setAttribute("aria-label", "Select all on this page");
    const boxes = [];
    const refresh = () => {
      bar.classList.toggle("show", selected.size > 0);
      countText.textContent = selected.size + " selected";
      allBox.checked = selectable.length > 0 && selected.size === selectable.length;
      allBox.indeterminate = selected.size > 0 && selected.size < selectable.length;
      boxes.forEach(([box, tr, u]) => { box.checked = selected.has(u.id); tr.classList.toggle("row-selected", box.checked); });
    };
    allBox.disabled = selectable.length === 0;
    allBox.addEventListener("change", () => {
      selected.clear();
      if (allBox.checked) selectable.forEach((u) => selected.add(u.id));
      refresh();
    });
    bClear.addEventListener("click", () => { selected.clear(); refresh(); });
    const chosen = () => data.users.filter((u) => selected.has(u.id));
    bDelete.addEventListener("click", () => bulkAction("delete", chosen()));
    bSuspend.addEventListener("click", () => bulkAction("suspend", chosen()));

    const selTh = el("th", "col-select");
    selTh.append(allBox);
    htr.append(selTh);
    ["User", "Type", "Plan", "Status", "Inbox", "Joined", ""].forEach((h) => htr.append(el("th", null, h)));
    thead.append(htr);
    const tbody = el("tbody");

    data.users.forEach((u) => {
      const tr = el("tr");
      const who = el("td");
      const wrap = el("div", "who");
      wrap.append(avatar(u.email, "sm"));
      const col = el("div");
      const name = el("strong", null, u.username);
      if (u.role === "admin") name.append(" ", badge("Admin", "info"));
      col.append(name, el("div", "sub", u.email));
      wrap.append(col);
      who.append(wrap);

      const type = el("td", null, u.account_type === "regular" ? "Regular" : "Temporary");
      const plan = el("td");
      if (u.role === "admin") plan.append(el("span", "sub", "Team"));
      else if (u.plan === "premium") {
        const pr = el("span", "plan-cell");
        pr.append(verifiedBadge("premium"), el("span", null, "Premium"));
        plan.append(pr, el("div", "sub", "until " + shortDate(u.premium_until)));
      } else plan.append(el("span", "sub", "Free"));
      const status = el("td");
      const STATUS = { active: ["Active", "success"], suspended: ["Suspended", "error"], deleted: ["Deleted", "warning"] };
      const [label, kind] = STATUS[u.status] || [u.status, "warning"];
      status.append(badge(label, kind));
      if (u.suspended_reason) status.append(el("div", "sub clip", u.suspended_reason));
      const inbox = el("td", null, String(u.inbox_count));
      const joined = el("td", "sub", shortDate(u.created_at));

      const act = el("td");
      const mailBtn = el("button", "btn btn-sm", "View mail");
      mailBtn.type = "button";
      mailBtn.addEventListener("click", () => {
        state.tab = "mail"; state.userId = u.id; state.userLabel = u.email; state.q = ""; state.page = 1;
        render();
      });
      act.append(mailBtn);
      if (u.role !== "admin" && !u.is_me && u.status !== "deleted") {
        const manage = el("button", "btn btn-sm", "Manage");
        manage.type = "button";
        manage.addEventListener("click", () => manageUser(u));
        act.append(" ", manage);
      }

      const sel = el("td", "col-select");
      if (selectable.includes(u)) {
        const box = el("input");
        box.type = "checkbox";
        box.setAttribute("aria-label", "Select " + u.username);
        box.addEventListener("change", () => { box.checked ? selected.add(u.id) : selected.delete(u.id); refresh(); });
        boxes.push([box, tr, u]);
        sel.append(box);
      }
      tr.append(sel, who, type, plan, status, inbox, joined, act);
      tbody.append(tr);
    });

    table.append(thead, tbody);
    const wrap = el("div", "table-wrap");
    wrap.append(table);
    refresh();
    body(search, bar, wrap, pager(renderUsers), countLine(data.total, "users"));
  } catch (err) {
    body(search, errorBox(err));
  }
}

// ---------- Several accounts at once ----------
function bulkAction(action, list) {
  if (!list.length) return;
  const del = action === "delete";
  const box = el("div", "modal");
  const head = el("div", "modal-head");
  const title = el("div");
  title.append(el("h2", null, (del ? "Delete " : "Suspend ") + list.length + (list.length === 1 ? " account?" : " accounts?")),
    el("p", null, del ? "Their mail, domains and photos are deleted for good. This can't be undone."
                      : "They are logged out, can't log in, and mail to them is refused. You can undo this one by one."));
  head.append(title);
  const names = el("div", "bulk-names");
  list.slice(0, 12).forEach((u) => names.append(el("span", "bulk-name", u.username)));
  if (list.length > 12) names.append(el("span", "sub", "and " + (list.length - 12) + " more"));
  const field = el("div", "field");
  const input = el("input", "input");
  input.autocomplete = "off";
  if (del) { input.placeholder = "Type DELETE to confirm"; } else { input.placeholder = "Reason (e.g. spam accounts)"; input.maxLength = 300; }
  field.append(input);
  const foot = el("div", "modal-foot");
  foot.style.paddingTop = "18px";
  const cancel = el("button", "btn", "Cancel");
  const ok = el("button", "btn btn-danger-solid", del ? "Delete for good" : "Suspend");
  cancel.type = ok.type = "button";
  if (del) ok.disabled = true;
  input.addEventListener("input", () => { if (del) ok.disabled = input.value.trim().toUpperCase() !== "DELETE"; });
  foot.append(cancel, ok);
  const inner = el("div", "modal-body");
  inner.append(names, field);
  box.append(head, inner, foot);
  const close = openModal(box);
  cancel.addEventListener("click", close);
  ok.addEventListener("click", async () => {
    if (!del && input.value.trim().length < 3) { input.focus(); toast("Please write a short reason.", "error"); return; }
    setBusy(ok, true, del ? "Deleting…" : "Suspending…");
    try {
      const res = await api("/api/admin/users/bulk", { method: "POST", body: {
        action, ids: list.map((u) => u.id), confirm: del ? input.value.trim() : undefined, reason: del ? undefined : input.value.trim() } });
      close();
      const verb = del ? "deleted" : "suspended";
      toast(res.done.length + " " + verb + (res.skipped.length ? " · " + res.skipped.length + " skipped" : "") + ".", "success");
      renderUsers();
    } catch (err) {
      setBusy(ok, false);
      toast(err.message, "error");
    }
  });
}

// ---------- Manage one account: Premium, suspend, delete ----------
// Every action here is recorded in the audit log.
function manageUser(u) {
  const box = el("div", "modal");
  box.style.maxWidth = "560px";
  const head = el("div", "modal-head");
  const title = el("div");
  title.append(el("h2", null, u.username), el("p", null, u.email));
  head.append(title);
  box.append(head);

  let close = () => {};
  const done = (msg) => { close(); toast(msg, "success"); renderUsers(); };
  const call = async (button, path, payload, msg, busyText) => {
    setBusy(button, true, busyText);
    try {
      await api("/api/admin/users/" + u.id + "/" + path, { method: "POST", body: payload || {} });
      done(msg);
    } catch (err) {
      setBusy(button, false);
      toast(err.message, "error");
    }
  };

  // Premium
  const prem = el("section", "manage-block");
  prem.append(el("h3", null, "Premium"),
    el("p", "sub", u.plan === "premium" ? "Premium until " + shortDate(u.premium_until) + ". Adding days extends it." : "This account is on the Free plan."));
  const premRow = el("div", "manage-row");
  const days = el("select", "input");
  days.setAttribute("aria-label", "How long");
  [["30", "1 month"], ["365", "1 year"], ["7", "7 days"]].forEach(([v, l]) => { const o = el("option", null, l); o.value = v; days.append(o); });
  const give = el("button", "btn btn-primary", u.plan === "premium" ? "Add time" : "Give Premium");
  give.type = "button";
  give.addEventListener("click", () => call(give, "premium", { days: Number(days.value) },
    u.username + " has Premium now.", "Saving…"));
  premRow.append(days, give);
  if (u.plan === "premium") {
    const end = el("button", "btn", "End Premium now");
    end.type = "button";
    end.addEventListener("click", async () => {
      const yes = await confirmDialog({ title: "End Premium for " + u.username + "?",
        message: "They go back to the Free plan right away. Their domains keep working.", confirmText: "End Premium", danger: true, iconName: "x" });
      if (yes) call(end, "premium", { days: 0 }, "Premium ended for " + u.username + ".", "Ending…");
    });
    premRow.append(end);
  }
  prem.append(premRow);

  // Suspend / unsuspend
  const sus = el("section", "manage-block");
  if (u.status === "suspended") {
    sus.append(el("h3", null, "Suspended"), el("p", "sub", "Reason: " + (u.suspended_reason || "—")));
    const un = el("button", "btn btn-primary", "Unsuspend");
    un.type = "button";
    un.addEventListener("click", () => call(un, "unsuspend", null, u.username + " can log in again.", "Saving…"));
    sus.append(un);
  } else {
    sus.append(el("h3", null, "Suspend"), el("p", "sub", "They are logged out, can't log in, and mail to them is refused. You can undo this."));
    const row = el("div", "manage-row");
    const reason = el("input", "input");
    reason.placeholder = "Reason (e.g. sending spam)";
    reason.maxLength = 300;
    const go = el("button", "btn btn-danger-solid", "Suspend");
    go.type = "button";
    go.addEventListener("click", () => {
      if (reason.value.trim().length < 3) { reason.focus(); toast("Please write a short reason.", "error"); return; }
      call(go, "suspend", { reason: reason.value.trim() }, u.username + " is suspended.", "Suspending…");
    });
    row.append(reason, go);
    sus.append(row);
  }

  // Delete
  const del = el("section", "manage-block danger-zone");
  del.append(el("h3", null, "Delete account"),
    el("p", "sub", "Deletes their mail, domains and photo for good. This can't be undone. Type " + u.username + " to confirm."));
  const drow = el("div", "manage-row");
  const confirmInput = el("input", "input");
  confirmInput.placeholder = u.username;
  confirmInput.autocomplete = "off";
  const delBtn = el("button", "btn btn-danger-solid", "Delete for good");
  delBtn.type = "button";
  delBtn.disabled = true;
  confirmInput.addEventListener("input", () => { delBtn.disabled = confirmInput.value.trim().toLowerCase() !== u.username; });
  delBtn.addEventListener("click", () => call(delBtn, "delete", { confirm: confirmInput.value.trim() },
    u.username + " was deleted.", "Deleting…"));
  drow.append(confirmInput, delBtn);
  del.append(drow);

  const foot = el("div", "modal-foot");
  foot.style.paddingTop = "12px";
  const shut = el("button", "btn", "Close");
  shut.type = "button";
  foot.append(shut);
  box.append(prem, sus, del, foot);
  close = openModal(box);
  shut.addEventListener("click", close);
}

// ---------- Mail ----------
async function renderMail(flaggedOnly = false) {
  const reload = () => renderMail(flaggedOnly);
  const search = el("form", "admin-search");
  const input = el("input", "input");
  input.type = "search";
  input.placeholder = "Search sender, recipient or subject…";
  input.value = state.q;
  const go = el("button", "btn btn-primary", "Search");
  go.type = "submit";
  search.append(input, go);
  if (state.userId) {
    const chip = el("button", "btn btn-sm", "");
    chip.type = "button";
    chip.append(icon("x", "i-sm"), el("span", null, "Filtered: " + state.userLabel));
        chip.addEventListener("click", () => { state.userId = ""; state.userLabel = ""; state.page = 1; reload(); });
    search.append(chip);
  }
    search.addEventListener("submit", (e) => { e.preventDefault(); state.q = input.value.trim(); state.page = 1; reload(); });

  body(search, el("div", null, "Loading…"));
  try {
      const url = "/api/admin/messages?page=" + state.page +
      "&q=" + encodeURIComponent(state.q) +
      (state.userId ? "&user_id=" + state.userId : "") +
      (flaggedOnly ? "&flagged=1" : "");
    const data = await api(url);
    state.totalPages = data.total_pages;

    const table = el("table", "admin-table");
    const thead = el("thead");
    const htr = el("tr");
    ["From", "To", "Subject", "When", ""].forEach((h) => htr.append(el("th", null, h)));
    thead.append(htr);
    const tbody = el("tbody");

    if (data.messages.length === 0) {
      const tr = el("tr");
      const td = el("td", "sub", "No messages match.");
      td.colSpan = 5;
      tr.append(td);
      tbody.append(tr);
    }

    data.messages.forEach((m) => {
      const tr = el("tr");
      tr.append(el("td", "clip", m.from));
      tr.append(el("td", "clip", (m.to || []).join(", ")));
      const subj = el("td");
      const s = el("span", null, m.subject || "(no subject)");
      subj.append(s);
      if (m.has_attachments) subj.append(" ", icon("paperclip", "i-sm"));
      if (m.external) subj.append(" ", badge("External", "info"));
      if (m.flagged) subj.append(" ", badge("Flagged", "error"));
      tr.append(subj);
      tr.append(el("td", "sub", shortDate(m.created_at)));

      const act = el("td");
      const open = el("button", "btn btn-sm", "Open");
      open.type = "button";
      open.addEventListener("click", () => openMessage(m));
      act.append(open);
      tr.append(act);
      tbody.append(tr);
    });

    table.append(thead, tbody);
    const wrap = el("div", "table-wrap");
    wrap.append(table);
    body(search, wrap, pager(reload), countLine(data.total, "messages"));
  } catch (err) {
    body(search, errorBox(err));
  }
}

// ---------- Open a message (asks reason, then shows content) ----------
async function openMessage(m) {
  const box = el("div", "modal");
  box.style.maxWidth = "640px";
  const head = el("div", "modal-head");
  head.append(el("h2", null, "Open message content"));
  box.append(head);

  box.append(el("p", "reason-note",
    "Opening “" + (m.subject || "(no subject)") + "” from " + m.from +
    ". This is logged. Give a short reason:"));

  const field = el("div", "field");
  const input = el("input", "input");
  input.placeholder = "e.g. reported spam, safety review";
  field.append(input);
  box.append(field);

  const foot = el("div", "modal-foot");
  foot.style.paddingTop = "18px";
  const cancel = el("button", "btn", "Cancel");
  const ok = el("button", "btn btn-primary", "Open and log");
  cancel.type = ok.type = "button";
  foot.append(cancel, ok);
  box.append(foot);

  const close = openModal(box);
  cancel.addEventListener("click", close);
  ok.addEventListener("click", async () => {
    const reason = input.value.trim();
    if (reason.length < 3) { input.focus(); toast("Please type a short reason.", "error"); return; }
    setBusy(ok, true, "Opening…");
    try {
      const data = await api("/api/admin/messages/" + m.id + "/view", { method: "POST", body: { reason } });
      close();
      showContent(data.message);
    } catch (err) {
      setBusy(ok, false);
      toast(err.message, "error");
    }
  });
}

function showContent(m) {
  const box = el("div", "modal");
  box.style.maxWidth = "680px";
  const head = el("div", "modal-head");
  head.append(el("h2", null, m.subject || "(no subject)"));
  box.append(head);

  const meta = el("div", "reason-note");
  meta.append(el("div", null, "From: " + m.from));
  meta.append(el("div", null, "To: " + (m.to || []).join(", ")));
  meta.append(el("div", null, "Date: " + formatFullDate(m.created_at)));
  box.append(meta);

  box.append(el("div", "read-body-admin", m.body || "(empty)"));

  if ((m.attachments || []).length) {
    const row = el("div", "att-row");
    m.attachments.forEach((a) => {
      const link = el("a", "att-chip");
      link.href = "/api/admin/attachments/" + encodeURIComponent(a.id);
      link.append(icon("download", "i-sm"), el("span", null, a.filename + " · " + formatSize(a.size)));
      row.append(link);
    });
    box.append(row);
  }

  const foot = el("div", "modal-foot");
  foot.style.paddingTop = "16px";
  const done = el("button", "btn btn-primary", "Close");
  done.type = "button";
  foot.append(done);
  box.append(foot);
  const close = openModal(box);
  done.addEventListener("click", close);
}

// ---------- Payments (manual Binance payments to check) ----------
// Check each one in the Binance app (Pay → History: same Order ID, amount and
// USDT received), then Approve. Approve turns Premium on and emails the user.
async function renderPayments() {
  const filter = el("div", "admin-search");
  const select = el("select", "input");
  select.style.maxWidth = "220px";
  [["pending", "Waiting for check"], ["paid", "Approved"], ["rejected", "Rejected"], ["all", "All"]].forEach(([v, t]) => {
    const o = el("option", null, t);
    o.value = v;
    if ((state.payStatus || "pending") === v) o.selected = true;
    select.append(o);
  });
  select.setAttribute("aria-label", "Show payments");
  select.addEventListener("change", () => { state.payStatus = select.value; renderPayments(); });
  filter.append(select);
  const help = el("p", "sub", "Before approving, open the Binance app → Pay → History and check that this Order ID really sent this amount in USDT.");
  help.style.margin = "0 0 12px";

  body(filter, help, el("div", null, "Loading…"));
  try {
    const data = await api("/api/premium/admin/payments?status=" + (state.payStatus || "pending"));
    if (!data.payments.length) {
      body(filter, help, el("p", "sub", (state.payStatus || "pending") === "pending" ? "No payments waiting. All caught up." : "Nothing here yet."));
      return;
    }
    const table = el("table", "admin-table");
    const thead = el("thead");
    const htr = el("tr");
    ["User", "Plan", "Amount", "Binance Order ID", "Sent", "Status", ""].forEach((h) => htr.append(el("th", null, h)));
    thead.append(htr);
    const tbody = el("tbody");
    data.payments.forEach((pm) => {
      const tr = el("tr");
      const who = el("td");
      const col = el("div");
      col.append(el("strong", null, pm.username), el("div", "sub", pm.email));
      who.append(col);
      const plan = el("td", null, pm.period === "year" ? "1 year" : "1 month");
      const amount = el("td", null, pm.amount + " USDT");
      plan.style.whiteSpace = amount.style.whiteSpace = "nowrap";
      const order = el("td");
      const code = el("code", null, pm.order_id);
      order.append(code, " ", copyButton(pm.order_id));
      const sent = el("td", "sub", formatFullDate(pm.created_at));
      const status = el("td");
      status.append(pm.status === "pending" ? badge("Waiting", "warning")
        : pm.status === "paid" ? badge("Approved", "success") : badge("Rejected", "error"));
      if (pm.decided_by) status.append(el("div", "sub", "by " + pm.decided_by));
      if (pm.reason) status.append(el("div", "sub", pm.reason));
      const act = el("td");
      if (pm.status === "pending") {
        const ok = el("button", "btn btn-sm btn-primary", "Approve");
        const no = el("button", "btn btn-sm", "Reject");
        ok.type = no.type = "button";
        ok.addEventListener("click", async () => {
          const yes = await confirmDialog({
            title: "Approve this payment?",
            message: "Only if you found Order ID " + pm.order_id + " for " + pm.amount + " USDT in your Binance app. "
              + pm.username + " gets Premium for " + (pm.period === "year" ? "1 year" : "1 month") + " and an email.",
            confirmText: "Approve", iconName: "check-circle",
          });
          if (!yes) return;
          try {
            await api("/api/premium/admin/payments/" + pm.id + "/approve", { method: "POST" });
            toast("Approved. " + pm.username + " is Premium now.", "success");
            renderPayments();
          } catch (err) { toast(err.message, "error"); }
        });
        no.addEventListener("click", () => rejectPayment(pm));
        act.append(ok, " ", no);
      }
      tr.append(who, plan, amount, order, sent, status, act);
      tbody.append(tr);
    });
    table.append(thead, tbody);
    const wrap = el("div", "table-wrap");
    wrap.append(table);
    body(filter, help, wrap, countLine(data.pending, "waiting for check"));
  } catch (err) {
    body(filter, help, errorBox(err));
  }
}

function rejectPayment(pm) {
  const box = el("div", "modal");
  const head = el("div", "modal-head");
  head.append(el("h2", null, "Reject this payment?"));
  box.append(head, el("p", "reason-note", "Order ID " + pm.order_id + " from " + pm.username + ". The user gets an email with this reason:"));
  const field = el("div", "field");
  const input = el("input", "input");
  input.placeholder = "e.g. No payment with this Order ID was received";
  input.maxLength = 300;
  field.append(input);
  box.append(field);
  const foot = el("div", "modal-foot");
  foot.style.paddingTop = "18px";
  const cancel = el("button", "btn", "Cancel");
  const ok = el("button", "btn btn-danger-solid", "Reject");
  cancel.type = ok.type = "button";
  foot.append(cancel, ok);
  box.append(foot);
  const close = openModal(box);
  cancel.addEventListener("click", close);
  ok.addEventListener("click", async () => {
    const reason = input.value.trim();
    if (reason.length < 3) { input.focus(); toast("Please write a short reason.", "error"); return; }
    setBusy(ok, true, "Rejecting…");
    try {
      await api("/api/premium/admin/payments/" + pm.id + "/reject", { method: "POST", body: { reason } });
      close();
      toast("Rejected. The user was told why.");
      renderPayments();
    } catch (err) {
      setBusy(ok, false);
      toast(err.message, "error");
    }
  });
}

// ---------- Reports (emails users reported) ----------
async function renderReports() {
  const filter = el("div", "admin-search");
  const select = el("select", "input");
  select.style.maxWidth = "220px";
  [["open", "Open"], ["resolved", "Resolved"], ["dismissed", "Dismissed"], ["all", "All"]].forEach(([v, t]) => {
    const o = el("option", null, t);
    o.value = v;
    if ((state.reportStatus || "open") === v) o.selected = true;
    select.append(o);
  });
  select.setAttribute("aria-label", "Show reports");
  select.addEventListener("change", () => { state.reportStatus = select.value; state.page = 1; renderReports(); });
  filter.append(select);

  body(filter, el("div", null, "Loading…"));
  try {
    const data = await api("/api/admin/reports?page=" + state.page + "&status=" + (state.reportStatus || "open"));
    state.totalPages = data.total_pages;
    const table = el("table", "admin-table");
    const thead = el("thead");
    const htr = el("tr");
    ["Reason", "Email", "Reported by", "When", ""].forEach((h) => htr.append(el("th", null, h)));
    thead.append(htr);
    const tbody = el("tbody");
    if (!data.reports.length) {
      const tr = el("tr");
      const td = el("td", "sub", "No reports here.");
      td.colSpan = 5;
      tr.append(td);
      tbody.append(tr);
    }
    const KIND = { spam: "warning", scam: "error", harassment: "error", other: "info" };
    data.reports.forEach((r) => {
      const tr = el("tr");
      const why = el("td");
      why.append(badge(r.reason_label, KIND[r.reason] || "info"));
      if (r.count > 1) why.append(" ", el("span", "sub", "×" + r.count));
      if (r.note) why.append(el("div", "sub clip", "“" + r.note + "”"));
      tr.append(why);
      const mail = el("td", "clip");
      mail.append(el("div", null, r.subject || "(no subject)"), el("div", "sub", "From " + r.from));
      tr.append(mail);
      tr.append(el("td", "clip", r.reporter));
      tr.append(el("td", "sub", shortDate(r.created_at)));
      const act = el("td");
      act.style.whiteSpace = "nowrap";
      const open = el("button", "btn btn-sm", "Open");
      open.type = "button";
      open.addEventListener("click", () => openMessage({ id: r.message_id, subject: r.subject, from: r.from }));
      act.append(open);
      const next = r.status === "open" ? [["resolved", "Resolve"], ["dismissed", "Dismiss"]] : [["open", "Reopen"]];
      next.forEach(([status, label]) => {
        const b = el("button", "btn btn-sm btn-ghost", label);
        b.type = "button";
        b.addEventListener("click", async () => {
          setBusy(b, true, "…");
          try {
            await api("/api/admin/reports/" + r.id, { method: "POST", body: { status } });
            toast("Report " + (status === "open" ? "reopened" : status) + ".", "success");
            renderReports();
          } catch (err) { setBusy(b, false); toast(err.message, "error"); }
        });
        act.append(" ", b);
      });
      tr.append(act);
      tbody.append(tr);
    });
    table.append(thead, tbody);
    const wrap = el("div", "table-wrap");
    wrap.append(table);
    body(filter, wrap, pager(renderReports), countLine(data.total, "reports"));
  } catch (err) {
    body(filter, errorBox(err));
  }
}

// ---------- Audit log ----------
async function renderAudit() {
  body(el("div", null, "Loading…"));
  try {
    const data = await api("/api/admin/audit?page=" + state.page);
    state.totalPages = data.total_pages;

    const table = el("table", "admin-table");
    const thead = el("thead");
    const htr = el("tr");
    ["Admin", "Action", "Target", "Reason", "When"].forEach((h) => htr.append(el("th", null, h)));
    thead.append(htr);
    const tbody = el("tbody");

    if (data.logs.length === 0) {
      const tr = el("tr");
      const td = el("td", "sub", "Nothing here yet.");
      td.colSpan = 5;
      tr.append(td);
      tbody.append(tr);
    }
    const ACTIONS = { view_message: "Viewed message", download_attachment: "Downloaded file",
      suspend_user: "Suspended account", unsuspend_user: "Unsuspended account", delete_user: "Deleted account",
      give_premium: "Gave Premium", end_premium: "Ended Premium" };
    data.logs.forEach((r) => {
      const tr = el("tr");
      tr.append(el("td", "clip", r.admin_email));
      tr.append(el("td", null, ACTIONS[r.action] || r.action));
      tr.append(el("td", "clip", r.target_email));
      tr.append(el("td", "clip", r.reason));
      tr.append(el("td", "sub", formatFullDate(r.created_at)));
      tbody.append(tr);
    });

    table.append(thead, tbody);
    const wrap = el("div", "table-wrap");
    wrap.append(table);
    body(wrap, pager(renderAudit), countLine(data.total, "entries"));
  } catch (err) {
    body(errorBox(err));
  }
}

// ---------- Small helpers ----------
function badge(text, kind) { return el("span", "badge badge-" + kind, text); }
function shortDate(iso) { return iso ? new Date(iso).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "—"; }
function countLine(total, noun) { const p = el("p", "sub"); p.style.marginTop = "10px"; p.textContent = total + " " + noun; return p; }

function pager(reload) {
  if (state.totalPages <= 1) return el("span");
  const box = el("div", "pager");
  box.append(el("span", "page-info", "Page " + state.page + " of " + state.totalPages));
  const nav = el("div");
  const prev = iconButton("chevron-left", "Previous", "icon-btn icon-btn-sm");
  const next = iconButton("chevron-right", "Next", "icon-btn icon-btn-sm");
  prev.disabled = state.page <= 1;
  next.disabled = state.page >= state.totalPages;
  prev.addEventListener("click", () => { state.page--; reload(); });
  next.addEventListener("click", () => { state.page++; reload(); });
  nav.append(prev, next);
  box.append(nav);
  return box;
}

function errorBox(err) {
  const box = el("div", "empty");
  box.append(el("div", "empty-art", ""));
  box.append(el("h3", null, err.status === 403 ? "Admins only" : "Something went wrong"));
  box.append(el("p", null, err.message));
  return box;
}

// ---------- Start ----------
Shell.userReady.then((u) => {
  if (!u || u.role !== "admin") {
    view.replaceChildren(errorBox({ status: 403, message: "This page is for administrators." }));
    return;
  }
  render();
}).catch(() => {});
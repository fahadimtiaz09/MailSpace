// ============================================================
// auth.js — login and signup pages
// ============================================================

// Shown in the address preview. The backend decides the real address.
const MAIL_DOMAIN = "domailit.com";

function showMessage(text, type = "error") {
  const box = document.getElementById("form-message");
  box.className = "alert alert-" + type;
  box.replaceChildren(icon(type === "success" ? "check-circle" : "alert", "i-sm"), el("span", null, text));
}

function hideMessage() {
  document.getElementById("form-message").className = "alert hidden";
}

function markInvalid(input, invalid) {
  if (invalid) input.setAttribute("aria-invalid", "true");
  else input.removeAttribute("aria-invalid");
}

// Show / hide password buttons
document.querySelectorAll(".pw-toggle").forEach((button) => {
  button.addEventListener("click", () => {
    const input = button.parentElement.querySelector("input");
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.setAttribute("aria-label", show ? "Hide password" : "Show password");
    button.querySelector("use").setAttribute("href", "/icons.svg#" + (show ? "eye-off" : "eye"));
    input.focus();
  });
});

// "Add another account" (from the account menu): /login.html?add=1
// The accounts already signed in on this browser stay signed in.
const addingAccount = new URLSearchParams(location.search).get("add") === "1";

// "Continue with DoMailit" on another website: after logging in, go back to the
// app's sign-in (/oauth/authorize only, so this link can't send people anywhere else).
const nextParam = new URLSearchParams(location.search).get("next") || "";
const afterLogin = /^\/oauth\/authorize\?/.test(nextParam) ? nextParam : "/inbox";
if (afterLogin !== "/inbox") {
  const card = document.querySelector(".auth-card");
  const lead = card?.querySelector("p.muted");
  if (lead && !addingAccount) lead.textContent = "Use your DoMailit account to continue to the app you came from.";
  document.querySelectorAll('a[href^="/signup.html"], a[href^="/login.html"]').forEach((a) => {
    const url = new URL(a.getAttribute("href"), location.origin);
    if (addingAccount) url.searchParams.set("add", "1");
    url.searchParams.set("next", afterLogin);
    a.href = url.pathname + url.search;
  });
}

if (addingAccount) {
  const card = document.querySelector(".auth-card");
  const title = card?.querySelector("h1");
  const lead = card?.querySelector("p.muted");
  const onSignup = Boolean(document.getElementById("signup-form"));
  if (title) title.textContent = onSignup ? "Create another account" : "Add another account";
  if (lead) lead.textContent = "You'll stay logged in to your other DoMailit accounts and can switch between them from your profile picture.";
  // Keep ?add=1 when moving between Log in and Create account
  card?.querySelectorAll('a[href="/signup.html"], a[href="/login.html"]').forEach((a) => (a.href += "?add=1"));
  const back = el("p", "auth-switch");
  const link = el("a", null, "Back to my inbox");
  link.href = "/inbox";
  back.append(link);
  card?.append(back);
}

// ---------- Login page ----------
const loginForm = document.getElementById("login-form");

if (loginForm) {
  loginForm.addEventListener("submit", async (event) => {
    event.preventDefault(); // stop the browser from reloading the page
    hideMessage();

    const login = loginForm.elements.login.value.trim();
    const password = loginForm.elements.password.value;
    markInvalid(loginForm.elements.login, !login);
    markInvalid(loginForm.elements.password, !password);
    if (!login || !password) {
      showMessage("Enter your username or email and your password.");
      (login ? loginForm.elements.password : loginForm.elements.login).focus();
      return;
    }

    const button = loginForm.querySelector("button[type=submit]");
    setBusy(button, true, "Logging in…");
    try {
      const data = await api("/api/auth/login", {
        method: "POST", body: { login, password, add: addingAccount, supports_2fa: true },
      });
      if (data && data.two_factor_required) {
        setBusy(button, false);
        showTwoFactorStep();
        return;
      }
      window.location.href = afterLogin;
    } catch (err) {
      setBusy(button, false);
      showMessage(err.message);
      loginForm.elements.password.select();
    }
  });
}

// ---------- Two-step verification (step 2 of logging in) ----------
const twofaForm = document.getElementById("twofa-form");

function showTwoFactorStep() {
  const card = document.querySelector(".auth-card");
  card.querySelector("h1").textContent = "Two-step verification";
  card.querySelector("p.muted").textContent = "Your password was right. One more step to keep your account safe.";
  loginForm.classList.add("hidden");
  card.querySelectorAll(":scope > .auth-switch").forEach((p) => p.classList.add("hidden"));
  twofaForm.classList.remove("hidden");
  twofaForm.elements.code.focus();
}

if (twofaForm) {
  if (addingAccount) document.getElementById("twofa-back").href = "/login.html?add=1";
  twofaForm.elements.code.addEventListener("input", () => {
    markInvalid(twofaForm.elements.code, false);
    const digits = twofaForm.elements.code.value.replace(/\s/g, "");
    // 6 digits typed (or pasted): send right away
    if (/^\d{6}$/.test(digits)) twofaForm.requestSubmit();
  });
  twofaForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    hideMessage();
    const code = twofaForm.elements.code.value.trim();
    if (!code) {
      markInvalid(twofaForm.elements.code, true);
      showMessage("Enter the code from your authenticator app.");
      return;
    }
    const button = twofaForm.querySelector("button[type=submit]");
    if (button.disabled) return;
    setBusy(button, true, "Checking…");
    try {
      const data = await api("/api/auth/login/2fa", { method: "POST", body: { code } });
      if (data && typeof data.backup_codes_left === "number") {
        sessionStorage.setItem("dm_backup_left", String(data.backup_codes_left));
      }
      window.location.href = afterLogin;
    } catch (err) {
      setBusy(button, false);
      markInvalid(twofaForm.elements.code, true);
      showMessage(err.message);
      if (err.status === 401 && /too long|log in again/i.test(err.message)) {
        setTimeout(() => (window.location.href = twofaForm.querySelector("#twofa-back").href), 1800);
      }
      twofaForm.elements.code.select();
    }
  });
}

// ---------- Signup page ----------
const signupForm = document.getElementById("signup-form");

if (signupForm) {
  const usernameInput = signupForm.elements.username;
  const passwordInput = signupForm.elements.password;

  // Live preview of the email address while typing
  usernameInput.addEventListener("input", () => {
    usernameInput.value = usernameInput.value.toLowerCase().replace(/\s/g, "");
    const name = usernameInput.value || "username";
    document.getElementById("email-preview").textContent = name + "@" + MAIL_DOMAIN;
    markInvalid(usernameInput, false);
    checkUsernameSoon();
  });

  // "Already taken?" — asks the server a moment after you stop typing
  const usernameStatus = document.getElementById("username-status");
  let usernameTimer = null;
  let usernameCheck = 0;
  let usernameTaken = false;

  function showUsernameStatus(text, ok) {
    usernameStatus.hidden = !text;
    usernameStatus.textContent = text || "";
    usernameStatus.classList.toggle("ok", ok === true);
    usernameStatus.classList.toggle("bad", ok === false);
  }

  function checkUsernameSoon() {
    clearTimeout(usernameTimer);
    usernameTaken = false;
    const name = usernameInput.value.trim();
    if (name.length < 3) return showUsernameStatus("");
    showUsernameStatus("Checking…");
    usernameTimer = setTimeout(async () => {
      const mine = ++usernameCheck;
      try {
        const res = await api("/api/auth/username-available?u=" + encodeURIComponent(name));
        if (mine !== usernameCheck || name !== usernameInput.value.trim()) return;  // they kept typing
        usernameTaken = res.reason === "taken";
        showUsernameStatus(res.message, res.available);
        markInvalid(usernameInput, !res.available);
      } catch {
        if (mine === usernameCheck) showUsernameStatus("");  // offline: the server checks again on submit
      }
    }, 400);
  }

  // Simple strength hint (the server only requires 8+ characters)
  passwordInput.addEventListener("input", () => {
    const p = passwordInput.value;
    let level = 0;
    if (p.length >= 8) level = 1;
    if (p.length >= 10 && /[a-z]/i.test(p) && /\d/.test(p)) level = 2;
    if (p.length >= 12 && /[a-z]/.test(p) && /[A-Z]/.test(p) && /\d/.test(p)) level = 3;
    if (p.length >= 14 && /[^a-z0-9]/i.test(p) && level >= 2) level = 4;
    document.getElementById("strength").dataset.level = p ? Math.max(level, 1) : 0;
    markInvalid(passwordInput, false);
  });

  // Plan: Free or Premium (1 month free). Only for Regular accounts; the pricing
  // buttons on the home page open this page with ?plan=free or ?plan=premium.
  const planBox = document.getElementById("plan-choice");
  if (planBox) {
    const wanted = new URLSearchParams(location.search).get("plan");
    if (wanted === "free" || wanted === "premium") {
      const radio = signupForm.querySelector(`input[name=plan][value=${wanted}]`);
      if (radio) radio.checked = true;
    }
    const syncPlan = () => { planBox.hidden = signupForm.elements.account_type.value !== "regular"; };
    signupForm.querySelectorAll("input[name=account_type]").forEach((r) => r.addEventListener("change", syncPlan));
    syncPlan();
  }

  signupForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    hideMessage();

    const username = usernameInput.value.trim();
    const password = passwordInput.value;
    const confirmInput = signupForm.elements.confirm_password;
    const accountType = signupForm.elements.account_type.value;
    const plan = accountType === "regular" ? (signupForm.elements.plan?.value || "premium") : "free";

    // Quick checks in the browser (the backend checks again — never trust only the browser)
    if (!/^[a-z0-9._]{3,20}$/.test(username) || username.includes("..") || username.startsWith(".") || username.endsWith(".")) {
      showMessage("Username must be 3–20 characters: lowercase letters, numbers, dot or underscore, and can't start or end with a dot.");
      markInvalid(usernameInput, true);
      usernameInput.focus();
      return;
    }
    if (usernameTaken) {
      showMessage("That username is already taken. Please choose another one.");
      markInvalid(usernameInput, true);
      usernameInput.focus();
      return;
    }
    if (password.length < 8) {
      showMessage("Password must be at least 8 characters.");
      markInvalid(passwordInput, true);
      passwordInput.focus();
      return;
    }
    if (password !== confirmInput.value) {
      showMessage("The passwords don't match.");
      markInvalid(confirmInput, true);
      confirmInput.focus();
      return;
    }
    markInvalid(confirmInput, false);

    // Like Gmail: the account is only created after "I agree"
    if (!(await termsDialog())) return;

    const button = signupForm.querySelector("button[type=submit]");
    setBusy(button, true, "Creating account…");
    try {
      await api("/api/auth/signup", {
        method: "POST",
          body: {
          username, password, account_type: accountType, plan, accept_terms: true, add: addingAccount,
          recovery_email: (signupForm.elements.recovery_email?.value || "").trim(),
          security_question: (signupForm.elements.security_question?.value || "").trim(),
          security_answer: (signupForm.elements.security_answer?.value || "").trim(),
        },
      });
      if (window.gtag) window.gtag("event", "sign_up", { method: accountType });  // counted in Google Analytics
      showMessage("Account created. Opening your inbox…", "success");
      setTimeout(() => (window.location.href = afterLogin), 700);
    } catch (err) {
      setBusy(button, false);
      showMessage(err.message);
      if (err.status === 409) {
        usernameTaken = true;
        showUsernameStatus("That username is already taken.", false);
        markInvalid(usernameInput, true);
        usernameInput.focus();
      }
    }
  });
}

// "Privacy and Terms" step before a new account is created.
// Resolves to true when the user taps "I agree", false for Cancel / Escape.
function termsDialog() {
  return new Promise((resolve) => {
    const box = el("div", "modal modal-wide terms-modal");
    box.setAttribute("aria-labelledby", "terms-title");

    const head = el("div", "modal-head");
    const text = el("div");
    const badge = el("div", "modal-icon terms-icon");
    badge.append(icon("shield"));
    const h = el("h2", null, "Privacy and Terms");
    h.id = "terms-title";
    text.append(badge, h, el("p", null,
      "To create a DoMailit account, you need to agree to the Terms of Service. " +
      "When you create an account, we process your information as described in our Privacy Policy, including these key points:"));
    head.append(text);

    const body = el("div", "modal-body terms-body");
    body.tabIndex = 0; // scrollable with the keyboard
    const points = [
      ["Data we process when you use DoMailit",
        "Your username and password (stored only as a secure hash), the emails and attachments you send and receive, " +
        "your call history (not the calls themselves), and technical data such as your IP address."],
      ["Why we process it",
        "To deliver your mail and calls, send the notifications you turn on, keep your account secure, and stop spam and abuse. " +
        "We don't show ads and we never sell your data."],
      ["Keeping DoMailit safe",
        "Administrators may review messages and attachments for illegal or harmful content. Every review is recorded in an audit log."],
      ["Acceptable use",
        "No spam, scams, phishing, malware, harassment or illegal content. Accounts that break these rules can be suspended."],
      ["You're in control",
        "Hide your online status, turn notifications on or off, and delete your account and its data at any time from Settings."],
    ];
    for (const [title, line] of points) {
      const item = el("div", "terms-point");
      item.append(el("h3", null, title), el("p", null, line));
      body.append(item);
    }
    const links = el("p", "terms-links");
    const t = el("a", null, "Terms of Service");
    t.href = "/terms.html"; t.target = "_blank"; t.rel = "noopener";
    const p = el("a", null, "Privacy Policy");
    p.href = "/privacy.html"; p.target = "_blank"; p.rel = "noopener";
    links.append("Read the full ", t, " and ", p, ".");
    body.append(links);

    const foot = el("div", "modal-foot");
    const cancel = el("button", "btn", "Cancel");
    const ok = el("button", "btn btn-primary", "I agree");
    cancel.type = ok.type = "button";
    foot.append(cancel, ok);
    box.append(head, body, foot);

    let agreed = false;
    const close = openModal(box, { onClose: () => resolve(agreed) });
    cancel.addEventListener("click", close);
    ok.addEventListener("click", () => {
      agreed = true;
      close();
    });
  });
}

// If the user is already logged in, skip these pages (open the inbox, or go back to the app)
if ((loginForm || signupForm) && !addingAccount) {
  api("/api/auth/me")
    .then(() => (window.location.href = afterLogin))
    .catch(() => {}); // not logged in — stay here
}

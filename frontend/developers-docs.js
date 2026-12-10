// developers-docs.js — copy buttons on code and the language tabs
document.querySelectorAll(".docs pre").forEach((pre) => {
  pre.append(copyButton(pre.querySelector("code").textContent));
});

const tabs = document.querySelectorAll(".docs .tabs [data-tab]");
tabs.forEach((tab) => tab.addEventListener("click", () => {
  tabs.forEach((t) => t.setAttribute("aria-selected", String(t === tab)));
  document.querySelectorAll(".docs pre[data-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.panel !== tab.dataset.tab;
  });
}));

// The preview buttons only show the design
document.querySelectorAll(".button-preview a").forEach((a) => a.addEventListener("click", (e) => e.preventDefault()));

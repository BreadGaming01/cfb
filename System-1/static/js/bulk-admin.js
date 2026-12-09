/* Bulk-management table selection, confirmation and progress UI. */
(function () {
  "use strict";

  function selectAll(root, checked) {
    root.querySelectorAll('input[type="checkbox"][name="user_ids"], input[type="checkbox"][name="card_ids"]')
      .forEach(function (box) { box.checked = checked; });
    var master = root.querySelector("[data-select-all]");
    if (master) master.checked = checked;
    syncToolbar(root);
  }

  function syncToolbar(root) {
    var boxes = root.querySelectorAll('input[type="checkbox"][name="user_ids"]:checked, input[type="checkbox"][name="card_ids"]:checked');
    var count = root.querySelector("[data-selected-count]");
    if (count) count.textContent = String(boxes.length);
    var all = root.querySelectorAll('input[type="checkbox"][name="user_ids"], input[type="checkbox"][name="card_ids"]');
    var master = root.querySelector("[data-select-all]");
    if (master) {
      master.checked = all.length > 0 && boxes.length === all.length;
      master.indeterminate = boxes.length > 0 && boxes.length < all.length;
    }
  }

  function init(root) {
    var master = root.querySelector("[data-select-all]");
    if (master) {
      master.addEventListener("change", function () {
        selectAll(root, master.checked);
      });
    }
    root.querySelectorAll('input[type="checkbox"][name="user_ids"], input[type="checkbox"][name="card_ids"]')
      .forEach(function (box) {
        box.addEventListener("change", function () { syncToolbar(root); });
      });
    root.querySelectorAll("[data-confirm]").forEach(function (form) {
      form.addEventListener("submit", function (event) {
        var action = form.querySelector('[name="action"]');
        if (action && ["export", "transactions"].indexOf(action.value) !== -1) return;
        var text = form.getAttribute("data-confirm") || "Apply this bulk action?";
        if (!window.confirm(text)) event.preventDefault();
      });
    });
    root.querySelectorAll("[data-progress-form]").forEach(function (form) {
      form.addEventListener("submit", function () {
        var wrap = root.querySelector("[data-progress-wrap]");
        var bar = root.querySelector("[data-progress-bar]");
        var label = root.querySelector("[data-progress-label]");
        if (wrap) wrap.classList.remove("d-none");
        if (label) label.textContent = "Processing. Large batches can take a moment...";
        if (bar) {
          var width = 8;
          bar.style.width = width + "%";
          var timer = setInterval(function () {
            width = Math.min(92, width + Math.max(1, (92 - width) / 12));
            bar.style.width = width + "%";
          }, 300);
          setTimeout(function () {
            clearInterval(timer);
            if (bar) bar.style.width = "100%";
            if (label) label.textContent = "Request sent. Your download will start shortly.";
          }, 20000);
        }
      });
    });
    syncToolbar(root);
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-bulk-root]").forEach(init);
  });
})();

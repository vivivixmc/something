(function () {
  "use strict";

  const form = document.getElementById("search-form");
  const results = document.getElementById("results");
  const input = document.getElementById("article");

  function setLoading(targetForm, targetResults, active) {
    if (!targetForm) return;
    targetForm.classList.toggle("is-loading", active);
    const button = targetForm.querySelector("button[type='submit']");
    if (button) button.disabled = active;
    if (targetResults) targetResults.classList.toggle("is-loading", active);
  }

  function showError(container, message) {
    if (!container) return;
    container.innerHTML =
      '<div class="alert alert-error" role="alert">' +
      message.replace(/[<>&]/g, function (c) {
        return { "<": "&lt;", ">": "&gt;", "&": "&amp;" }[c];
      }) +
      "</div>";
  }

  function initPagedLists(root) {
    const scope = root || document;
    scope.querySelectorAll("[data-page-size]").forEach(function (container) {
      if (container.dataset.pagedInit) return;
      container.dataset.pagedInit = "1";
      const size = Math.max(1, parseInt(container.getAttribute("data-page-size"), 10) || 20);
      const rows = Array.prototype.slice.call(container.querySelectorAll("[data-page-row]"));
      const moreBtn = container.querySelector("[data-show-more]");
      const info = container.querySelector("[data-rows-info]");
      if (rows.length <= size) {
        if (info) info.textContent = "";
        return;
      }
      let shown = size;
      function render() {
        rows.forEach(function (row, i) {
          row.hidden = i >= shown;
        });
        if (info) info.textContent = "Shown " + Math.min(shown, rows.length) + " of " + rows.length;
        if (moreBtn) {
          moreBtn.hidden = shown >= rows.length;
          moreBtn.textContent = "Show more (" + Math.min(size, rows.length - shown) + ")";
        }
      }
      if (moreBtn) {
        moreBtn.addEventListener("click", function () {
          shown += size;
          render();
        });
      }
      render();
    });
  }

  function bindVehicleSelects(makeId, modelId) {
    const makeSelect = document.getElementById(makeId);
    const modelSelect = document.getElementById(modelId);
    if (!makeSelect || !modelSelect) return;
    function sync() {
      const make = makeSelect.value;
      modelSelect.disabled = !make;
      Array.prototype.forEach.call(modelSelect.options, function (opt) {
        if (!opt.value) return;
        opt.hidden = Boolean(make) && opt.getAttribute("data-make") !== make;
      });
      if (modelSelect.selectedOptions[0] && modelSelect.selectedOptions[0].hidden) {
        modelSelect.value = "";
      }
    }
    makeSelect.addEventListener("change", sync);
    sync();
  }

  if (form) {
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      const article = input ? input.value.trim() : "";
      const vinInput = document.getElementById("vin");
      const vinRaw = vinInput ? vinInput.value.trim() : "";
      const vin = vinRaw || (/^[A-HJ-NPR-Z0-9]{17}$/i.test(article) ? article : "");
      if (article.length < 3 && !vin) {
        showError(results, "Enter article, OEM, keywords or VIN (17 characters).");
        if (input) input.focus();
        return;
      }
      setLoading(form, results, true);
      try {
        const response = await fetch("/search?partial=1", {
          method: "POST",
          body: new FormData(form),
          headers: { "X-Requested-With": "fetch" },
        });
        if (!response.ok) throw new Error("HTTP " + response.status);
        if (results) {
          results.innerHTML = await response.text();
          initPagedLists(results);
        }
      } catch (error) {
        showError(results, "Search error: " + error.message);
      } finally {
        setLoading(form, results, false);
      }
    });
  }

  const catalogForm = document.getElementById("catalog-form");
  if (catalogForm) {
    catalogForm.addEventListener("submit", function () {
      setLoading(catalogForm, null, true);
    });
  }

  bindVehicleSelects("vehicle-make", "vehicle-model");

  const params = new URLSearchParams(window.location.search);
  if (form && input && params.get("article") && !params.get("error")) {
    input.value = params.get("article");
    form.requestSubmit();
  }
  initPagedLists();
})();

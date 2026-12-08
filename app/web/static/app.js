(function () {
  "use strict";

  const form = document.getElementById("search-form");
  const results = document.getElementById("results");
  const articleInput = document.getElementById("article");

  const adminForm = document.getElementById("admin-search-form");
  const adminResults = document.getElementById("admin-results");
  const adminArticleInput = document.getElementById("admin-article");

  function setLoading(targetForm, targetResults, active) {
    if (!targetForm) return;
    targetForm.classList.toggle("is-loading", active);
    const button = targetForm.querySelector("button[type='submit']");
    if (button) button.disabled = active;
    if (targetResults) targetResults.classList.toggle("is-loading", active);
  }

  function formatRub(amount) {
    const num = Number(amount);
    if (!Number.isFinite(num) || num <= 0) return "по запросу";
    const fixed = num.toFixed(2);
    const parts = fixed.split(".");
    const intPart = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    const decPart = parts[1] === "00" ? "" : "," + parts[1];
    return intPart + decPart + " ₽";
  }

  function updateOrderTotal() {
    const priceEl = document.getElementById("selected-unit-price");
    const qtyInput = document.getElementById("order_quantity");
    const totalEl = document.getElementById("order-total-display");
    if (!priceEl || !qtyInput || !totalEl) return;
    const rawPrice = parseFloat(priceEl.getAttribute("data-raw-price") || "0");
    const qty = Math.max(1, parseInt(qtyInput.value || "1", 10) || 1);
    totalEl.textContent = formatRub(rawPrice * qty);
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
        if (info) info.textContent = "Показано " + Math.min(shown, rows.length) + " из " + rows.length;
        if (moreBtn) {
          moreBtn.hidden = shown >= rows.length;
          moreBtn.textContent = "Показать ещё " + Math.min(size, rows.length - shown);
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

  async function submitSearch(event) {
    if (event) event.preventDefault();
    if (!form || !articleInput) return;
    const article = articleInput.value.trim();
    const vinInput = document.getElementById("vin");
    const vinRaw = vinInput ? vinInput.value.trim() : "";
    const vin = vinRaw || (/^[A-HJ-NPR-Z0-9]{17}$/i.test(article) ? article : "");
    const categorySelect = document.getElementById("category");
    const hasCategory = Boolean(categorySelect && categorySelect.value);
    if (article.length < 3 && !vin && !hasCategory) {
      showError(results, "Введите артикул, OEM-номер, ключевые слова, VIN или выберите категорию.");
      articleInput.focus();
      return;
    }
    if (vin && article.length < 3) {
      setLoading(form, results, true);
      window.location.href = "/catalog?vin=" + encodeURIComponent(vin.toUpperCase());
      return;
    }

    const data = new FormData(form);
    setLoading(form, results, true);
    try {
      const response = await fetch("/search?partial=1", {
        method: "POST",
        body: data,
        headers: { "X-Requested-With": "fetch" },
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const html = await response.text();
      if (results) {
        results.innerHTML = html;
        initPagedLists(results);
      }

      const url = new URL(window.location.href);
      url.searchParams.set("article", article);
      url.searchParams.delete("error");
      url.searchParams.delete("order_created");
      window.history.replaceState({}, "", url);
      updateOrderTotal();
    } catch (error) {
      showError(results, "Не удалось выполнить поиск: " + error.message);
    } finally {
      setLoading(form, results, false);
    }
  }

  async function submitAdminSearch(event) {
    if (event) event.preventDefault();
    if (!adminForm || !adminArticleInput) return;
    const article = adminArticleInput.value.trim();
    const adminVinInput = document.getElementById("admin-vin");
    const vinRaw = adminVinInput ? adminVinInput.value.trim() : "";
    const vin = vinRaw || (/^[A-HJ-NPR-Z0-9]{17}$/i.test(article) ? article : "");
    if (article.length < 3 && !vin) {
      showError(adminResults, "Введите артикул, OEM-номер, ключевые слова или VIN (17 символов).");
      adminArticleInput.focus();
      return;
    }
    if (vin && article.length < 3) {
      setLoading(adminForm, adminResults, true);
      window.location.href = "/catalog?vin=" + encodeURIComponent(vin.toUpperCase());
      return;
    }

    const data = new FormData(adminForm);
    setLoading(adminForm, adminResults, true);
    try {
      const response = await fetch("/admin/search?partial=1", {
        method: "POST",
        body: data,
        headers: { "X-Requested-With": "fetch" },
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const html = await response.text();
      if (adminResults) {
        adminResults.innerHTML = html;
        initPagedLists(adminResults);
      }
    } catch (error) {
      showError(adminResults, "Не удалось выполнить проверку: " + error.message);
    } finally {
      setLoading(adminForm, adminResults, false);
    }
  }

  if (form) {
    form.addEventListener("submit", submitSearch);
  }
  if (adminForm) {
    adminForm.addEventListener("submit", submitAdminSearch);
  }

  const catalogForm = document.getElementById("catalog-form");
  if (catalogForm) {
    catalogForm.addEventListener("submit", function () {
      setLoading(catalogForm, null, true);
    });
  }

  document.addEventListener("submit", async function (event) {
    const orderForm = event.target.closest("#order-form");
    if (!orderForm) return;
    event.preventDefault();

    const feedback = document.getElementById("order-feedback");
    setLoading(orderForm, null, true);
    try {
      const data = new FormData(orderForm);
      const response = await fetch("/order?partial=1", {
        method: "POST",
        body: data,
        headers: { "X-Requested-With": "fetch" },
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const html = await response.text();
      if (feedback) {
        feedback.innerHTML = html;
        feedback.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
      orderForm.reset();
      updateOrderTotal();
    } catch (error) {
      showError(feedback || results, "Ошибка оформления заказа: " + error.message);
    } finally {
      setLoading(orderForm, null, false);
    }
  });

  document.addEventListener("click", function (event) {
    const chip = event.target.closest("[data-article]");
    if (chip) {
      const article = chip.getAttribute("data-article");
      if (articleInput && form) {
        articleInput.value = article;
        form.requestSubmit();
      } else {
        window.location.href = "/?article=" + encodeURIComponent(article);
      }
      return;
    }

    const variantBtn = event.target.closest(".variant-choice");
    if (variantBtn) {
      document.querySelectorAll(".variant-choice").forEach(function (btn) {
        btn.classList.toggle("is-selected", btn === variantBtn);
      });
      const offerId = variantBtn.getAttribute("data-offer-id") || "";
      const title = variantBtn.getAttribute("data-title") || "";
      const article = variantBtn.getAttribute("data-article") || "";
      const brand = variantBtn.getAttribute("data-brand") || "";
      const price = variantBtn.getAttribute("data-price") || "0";
      const priceFormatted = variantBtn.getAttribute("data-price-formatted") || "";

      const offerIdInput = document.getElementById("order-offer-id");
      const titleEl = document.getElementById("selected-title");
      const articleEl = document.getElementById("selected-article");
      const brandEl = document.getElementById("selected-brand");
      const priceEl = document.getElementById("selected-unit-price");

      if (offerIdInput) offerIdInput.value = offerId;
      const modeInput = document.getElementById("order-price-mode");
      if (modeInput) modeInput.value = "offer";
      if (titleEl && title) titleEl.textContent = title;
      if (articleEl && article) articleEl.textContent = article;
      if (brandEl) {
        brandEl.textContent = brand;
        brandEl.style.display = brand ? "" : "none";
      }
      if (priceEl) {
        priceEl.setAttribute("data-raw-price", price);
        priceEl.textContent = priceFormatted || formatRub(price);
      }
      updateOrderTotal();
    }
  });

  document.addEventListener("input", function (event) {
    if (event.target && event.target.id === "order_quantity") {
      updateOrderTotal();
    }
  });

  function bindVehicleSelects(makeId, modelId) {
    const makeSelect = document.getElementById(makeId);
    const modelSelect = document.getElementById(modelId);
    if (!makeSelect || !modelSelect) return;

    function syncModels() {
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

    makeSelect.addEventListener("change", syncModels);
    syncModels();
  }

  bindVehicleSelects("vehicle-make", "vehicle-model");
  bindVehicleSelects("admin-vehicle-make", "admin-vehicle-model");

  updateOrderTotal();
  initPagedLists();

  const params = new URLSearchParams(window.location.search);
  if (form && articleInput && params.get("article") && !params.get("error") && !params.get("order_created")) {
    articleInput.value = params.get("article");
    form.requestSubmit();
  }
})();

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

  async function submitSearch(event) {
    if (event) event.preventDefault();
    if (!form || !articleInput) return;
    const article = articleInput.value.trim();
    if (article.length < 5) {
      showError(results, "Введите артикул или OEM-номер (минимум 5 символов).");
      articleInput.focus();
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
      if (results) results.innerHTML = html;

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
    if (article.length < 5) {
      showError(adminResults, "Введите артикул или OEM-номер (минимум 5 символов).");
      adminArticleInput.focus();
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
      if (adminResults) adminResults.innerHTML = html;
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

  updateOrderTotal();

  const params = new URLSearchParams(window.location.search);
  if (form && articleInput && params.get("article") && !params.get("error") && !params.get("order_created")) {
    articleInput.value = params.get("article");
    form.requestSubmit();
  }
})();

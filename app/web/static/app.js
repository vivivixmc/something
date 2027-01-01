(function () {
  "use strict";

  const form = document.getElementById("search-form");
  const results = document.getElementById("results");
  const input = document.getElementById("q");

  function setLoading(active) {
    if (!form) return;
    form.classList.toggle("is-loading", active);
    const button = form.querySelector("button[type='submit']");
    if (button) button.disabled = active;
    if (results) results.classList.toggle("is-loading", active);
  }

  function showError(message) {
    if (!results) return;
    results.innerHTML =
      '<div class="alert alert-error" role="alert">' +
      message.replace(/[<>&]/g, function (c) {
        return { "<": "&lt;", ">": "&gt;", "&": "&amp;" }[c];
      }) +
      "</div>";
  }

  if (form) {
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      const q = input ? input.value.trim() : "";
      if (q.length < 3) {
        showError("Введите артикул или название детали (минимум 3 символа).");
        if (input) input.focus();
        return;
      }
      setLoading(true);
      try {
        const response = await fetch("/search?partial=1", {
          method: "POST",
          body: new FormData(form),
          headers: { "X-Requested-With": "fetch" },
        });
        if (!response.ok) throw new Error("HTTP " + response.status);
        if (results) results.innerHTML = await response.text();
      } catch (error) {
        showError("Ошибка поиска: " + error.message);
      } finally {
        setLoading(false);
      }
    });
  }
})();

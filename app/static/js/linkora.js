/* =====================================================================
   Linkora - vanilla JS interactions
   - copy to clipboard
   - live alias availability check (debounced)
   - expiry presets
   - password reveal
   - confirm-before-submit for destructive actions
   - flash message dismissal
   - animated counters
   ===================================================================== */
(function () {
  "use strict";

  /* ---------- helpers ---------- */
  function toast(message) {
    var el = document.querySelector(".toast");
    if (!el) {
      el = document.createElement("div");
      el.className = "toast";
      el.setAttribute("role", "status");
      el.setAttribute("aria-live", "polite");
      document.body.appendChild(el);
    }
    el.textContent = message;
    el.classList.add("is-visible");
    window.clearTimeout(el._timer);
    el._timer = window.setTimeout(function () {
      el.classList.remove("is-visible");
    }, 2200);
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (err) {
      /* fall through to the legacy path */
    }
    // Fallback for browsers without the async clipboard API.
    try {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      var ok = document.execCommand("copy");
      document.body.removeChild(area);
      return ok;
    } catch (err) {
      return false;
    }
  }

  function debounce(fn, wait) {
    var timer;
    return function () {
      var args = arguments;
      var self = this;
      window.clearTimeout(timer);
      timer = window.setTimeout(function () {
        fn.apply(self, args);
      }, wait);
    };
  }

  /* ---------- copy buttons ---------- */
  document.addEventListener("click", function (event) {
    var trigger = event.target.closest("[data-copy]");
    if (!trigger) return;
    event.preventDefault();
    var value = trigger.getAttribute("data-copy");
    copyText(value).then(function (ok) {
      toast(ok ? "Tersalin ke clipboard" : "Gagal menyalin - salin manual ya");
      if (ok) {
        var original = trigger.textContent;
        trigger.textContent = "Tersalin!";
        window.setTimeout(function () {
          trigger.textContent = original;
        }, 1400);
      }
    });
  });

  /* ---------- flash dismissal ---------- */
  document.addEventListener("click", function (event) {
    var close = event.target.closest(".flash-close");
    if (!close) return;
    var flash = close.closest(".flash");
    if (flash) {
      flash.style.transition = "opacity .15s ease";
      flash.style.opacity = "0";
      window.setTimeout(function () {
        flash.remove();
      }, 160);
    }
  });

  // Auto-hide success flashes after a while so the page stays tidy.
  document.querySelectorAll(".flash-success").forEach(function (flash) {
    window.setTimeout(function () {
      flash.style.transition = "opacity .4s ease";
      flash.style.opacity = "0";
      window.setTimeout(function () {
        flash.remove();
      }, 420);
    }, 5000);
  });

  /* ---------- confirm destructive submits ---------- */
  document.addEventListener("submit", function (event) {
    var form = event.target;
    var message = form.getAttribute("data-confirm");
    if (!message) return;
    if (!window.confirm(message)) {
      event.preventDefault();
    }
  });

  /* ---------- password reveal ---------- */
  document.addEventListener("click", function (event) {
    var toggle = event.target.closest("[data-toggle-password]");
    if (!toggle) return;
    var input = document.getElementById(toggle.getAttribute("data-toggle-password"));
    if (!input) return;
    var showing = input.type === "text";
    input.type = showing ? "password" : "text";
    toggle.textContent = showing ? "Lihat" : "Sembunyikan";
    toggle.setAttribute(
      "aria-label",
      showing ? "Tampilkan password" : "Sembunyikan password"
    );
  });

  /* ---------- clear-field affix ---------- */
  document.addEventListener("click", function (event) {
    var clear = event.target.closest("[data-clear-target]");
    if (!clear) return;
    var input = document.getElementById(clear.getAttribute("data-clear-target"));
    if (input) input.value = "";
  });

  /* ---------- expiry presets ---------- */
  document.addEventListener("click", function (event) {
    var preset = event.target.closest("[data-expiry-preset]");
    if (!preset) return;
    var input = document.getElementById("expires_at");
    if (!input) return;

    var value = preset.getAttribute("data-expiry-preset");
    if (value === "never") {
      input.value = "";
      toast("Link tidak akan kedaluwarsa");
      return;
    }
    var days = parseInt(value, 10);
    if (!days || days <= 0) return;

    var date = new Date();
    date.setDate(date.getDate() + days);
    // Format as the local wall-clock string datetime-local expects.
    var pad = function (n) {
      return String(n).padStart(2, "0");
    };
    input.value =
      date.getFullYear() +
      "-" +
      pad(date.getMonth() + 1) +
      "-" +
      pad(date.getDate()) +
      "T" +
      pad(date.getHours()) +
      ":" +
      pad(date.getMinutes());
    toast("Kedaluwarsa diatur " + days + " hari dari sekarang");
  });

  /* ---------- live alias availability ---------- */
  var aliasField = document.querySelector("[data-alias-field]");
  if (aliasField) {
    var aliasInput = aliasField.querySelector("#alias");
    var status = aliasField.querySelector("#alias-status");
    var endpoint = aliasField.getAttribute("data-check-url");
    var excludeId = aliasField.getAttribute("data-exclude-id");

    var setStatus = function (text, state) {
      if (!status) return;
      status.textContent = text;
      status.className = "field-status" + (state ? " is-" + state : "");
    };

    var check = debounce(async function () {
      var value = (aliasInput.value || "").trim();
      if (!value) {
        setStatus("", "");
        return;
      }
      if (value.length < 3) {
        setStatus("Alias minimal 3 karakter.", "error");
        return;
      }

      setStatus("Memeriksa ketersediaan...", "checking");
      var url =
        endpoint +
        "?alias=" +
        encodeURIComponent(value) +
        (excludeId ? "&exclude_id=" + encodeURIComponent(excludeId) : "");

      try {
        var response = await fetch(url, {
          headers: { Accept: "application/json" },
          credentials: "same-origin"
        });
        if (!response.ok) throw new Error("bad status " + response.status);
        var data = await response.json();
        setStatus(data.reason, data.available ? "ok" : "error");
      } catch (err) {
        // A failed check must never block form submission; the server is the
        // authoritative validator anyway.
        setStatus("", "");
      }
    }, 400);

    aliasInput.addEventListener("input", check);
    aliasInput.addEventListener("blur", check);
  }

  /* ---------- animated counters ---------- */
  var counters = document.querySelectorAll("[data-countup]");
  if (counters.length && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    var animate = function (el) {
      var target = parseInt(el.getAttribute("data-countup"), 10);
      if (!Number.isFinite(target) || target <= 0) return;
      var duration = 900;
      var start = null;
      var step = function (timestamp) {
        if (start === null) start = timestamp;
        var progress = Math.min((timestamp - start) / duration, 1);
        // easeOutCubic
        var eased = 1 - Math.pow(1 - progress, 3);
        el.textContent = Math.round(target * eased).toLocaleString("id-ID");
        if (progress < 1) window.requestAnimationFrame(step);
        else el.textContent = target.toLocaleString("id-ID");
      };
      window.requestAnimationFrame(step);
    };

    if ("IntersectionObserver" in window) {
      var observer = new IntersectionObserver(
        function (entries) {
          entries.forEach(function (entry) {
            if (entry.isIntersecting) {
              animate(entry.target);
              observer.unobserve(entry.target);
            }
          });
        },
        { threshold: 0.4 }
      );
      counters.forEach(function (el) {
        observer.observe(el);
      });
    } else {
      counters.forEach(animate);
    }
  }
})();

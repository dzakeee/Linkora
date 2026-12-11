/* =====================================================================
   Linkora — progressive enhancement
   No framework, no build step. Everything here is additive: every form
   and link works with JavaScript disabled.
   ===================================================================== */
(function () {
  "use strict";

  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------- helpers ---------- */
  function $(selector, root) {
    return (root || document).querySelector(selector);
  }

  function $all(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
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

  function cssVar(name, fallback) {
    var value = getComputedStyle(document.documentElement).getPropertyValue(name);
    return (value || "").trim() || fallback;
  }

  /* ---------- toast ---------- */
  var toastEl = $("#toast");
  var toastTimer;

  function toast(message) {
    if (!toastEl) return;
    toastEl.textContent = message;
    toastEl.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      toastEl.classList.remove("is-visible");
    }, 2400);
  }

  /* ---------- clipboard ---------- */
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(
        function () {
          return true;
        },
        function () {
          return legacyCopy(text);
        }
      );
    }
    return Promise.resolve(legacyCopy(text));
  }

  function legacyCopy(text) {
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
    } catch (error) {
      return false;
    }
  }

  document.addEventListener("click", function (event) {
    var trigger = event.target.closest("[data-copy], [data-copy-value]");
    if (!trigger) return;
    event.preventDefault();
    var value = trigger.getAttribute("data-copy-value") || trigger.getAttribute("data-copy");
    if (!value) return;
    copyText(value).then(function (ok) {
      toast(ok ? "Copied to clipboard" : "Could not copy — select it manually");
    });
  });

  /* ---------- flash messages ---------- */
  document.addEventListener("click", function (event) {
    var close = event.target.closest("[data-flash-close]");
    if (!close) return;
    var flash = close.closest(".flash");
    if (!flash) return;
    flash.style.opacity = "0";
    window.setTimeout(function () {
      flash.remove();
    }, 150);
  });

  $all(".flash-success").forEach(function (flash) {
    window.setTimeout(function () {
      flash.style.transition = "opacity .4s ease";
      flash.style.opacity = "0";
      window.setTimeout(function () {
        flash.remove();
      }, 420);
    }, 6000);
  });

  /* ---------- destructive confirmation ---------- */
  var dialog = $("#confirm-dialog");
  var dialogMessage = $("#confirm-message");
  var pendingForm = null;

  function closeDialog() {
    if (dialog && typeof dialog.close === "function") dialog.close();
    pendingForm = null;
  }

  document.addEventListener("submit", function (event) {
    var form = event.target;
    var message = form.getAttribute("data-confirm");
    if (!message) return;
    if (form.dataset.confirmed === "1") return;

    if (!dialog || typeof dialog.showModal !== "function") {
      if (!window.confirm(message)) event.preventDefault();
      else form.dataset.confirmed = "1";
      return;
    }

    event.preventDefault();
    pendingForm = form;
    if (dialogMessage) dialogMessage.textContent = message;
    dialog.showModal();
  });

  if (dialog) {
    var okButton = $("[data-confirm-ok]", dialog);
    var cancelButton = $("[data-confirm-cancel]", dialog);

    if (okButton) {
      okButton.addEventListener("click", function () {
        var form = pendingForm;
        closeDialog();
        if (form) {
          form.dataset.confirmed = "1";
          form.submit();
        }
      });
    }
    if (cancelButton) cancelButton.addEventListener("click", closeDialog);
    dialog.addEventListener("cancel", function () {
      pendingForm = null;
    });
  }

  /* ---------- theme ---------- */
  function effectiveTheme() {
    var pinned = document.documentElement.getAttribute("data-theme");
    if (pinned === "light" || pinned === "dark") return pinned;
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function setTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    document.cookie =
      "linkora_theme=" + theme + ";path=/;max-age=31536000;SameSite=Lax";
    document.dispatchEvent(new CustomEvent("linkora:theme", { detail: { theme: theme } }));
  }

  $all("[data-theme-toggle]").forEach(function (button) {
    button.addEventListener("click", function () {
      var next = effectiveTheme() === "dark" ? "light" : "dark";
      setTheme(next);
      toast(next === "dark" ? "Dark theme" : "Light theme");
    });
  });

  /* ---------- navigation (public) ---------- */
  var navToggle = $("[data-nav-toggle]");
  var nav = $("#site-nav");

  function closeNav() {
    if (!nav || !navToggle) return;
    nav.classList.remove("is-open");
    navToggle.setAttribute("aria-expanded", "false");
  }

  if (navToggle && nav) {
    navToggle.addEventListener("click", function () {
      var open = nav.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  /* ---------- rail (admin, small screens) ---------- */
  var railToggle = $("[data-rail-toggle]");
  var rail = $("#rail");
  var scrim = $("[data-rail-scrim]");

  function setRail(open) {
    if (!rail || !railToggle || !scrim) return;
    rail.classList.toggle("is-open", open);
    scrim.hidden = !open;
    scrim.classList.toggle("is-open", open);
    railToggle.setAttribute("aria-expanded", open ? "true" : "false");
    document.body.style.overflow = open ? "hidden" : "";
    if (open) {
      var first = $("a, button", rail);
      if (first) first.focus({ preventScroll: true });
    }
  }

  if (railToggle && rail && scrim) {
    railToggle.addEventListener("click", function () {
      setRail(!rail.classList.contains("is-open"));
    });
    scrim.addEventListener("click", function () {
      setRail(false);
    });
  }

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    if (dialog && dialog.open) closeDialog();
    closeNav();
    if (rail && rail.classList.contains("is-open")) setRail(false);
  });

  document.addEventListener("click", function (event) {
    if (!nav || !nav.classList.contains("is-open")) return;
    if (nav.contains(event.target) || (navToggle && navToggle.contains(event.target))) return;
    closeNav();
  });

  /* ---------- password reveal ---------- */
  document.addEventListener("click", function (event) {
    var toggle = event.target.closest("[data-toggle-password]");
    if (!toggle) return;
    var input = document.getElementById(toggle.getAttribute("data-toggle-password"));
    if (!input) return;
    var showing = input.type === "text";
    input.type = showing ? "password" : "text";
    toggle.textContent = showing ? "Show" : "Hide";
    toggle.setAttribute("aria-label", showing ? "Show password" : "Hide password");
  });

  /* ---------- clear a field ---------- */
  document.addEventListener("click", function (event) {
    var clear = event.target.closest("[data-clear-target]");
    if (!clear) return;
    var input = document.getElementById(clear.getAttribute("data-clear-target"));
    if (!input) return;
    input.value = "";
    input.focus();
  });

  /* ---------- expiry presets ---------- */
  function toLocalInput(date) {
    var pad = function (n) {
      return String(n).padStart(2, "0");
    };
    return (
      date.getFullYear() +
      "-" +
      pad(date.getMonth() + 1) +
      "-" +
      pad(date.getDate()) +
      "T" +
      pad(date.getHours()) +
      ":" +
      pad(date.getMinutes())
    );
  }

  document.addEventListener("click", function (event) {
    var preset = event.target.closest("[data-expiry-preset]");
    if (!preset) return;
    var input = document.getElementById("expires_at");
    if (!input) return;

    var value = preset.getAttribute("data-expiry-preset");
    $all("[data-expiry-preset]").forEach(function (chip) {
      chip.setAttribute("aria-pressed", chip === preset ? "true" : "false");
    });

    if (value === "never") {
      input.value = "";
      toast("Link will never expire");
      return;
    }

    var days = parseInt(value, 10);
    if (!days || days <= 0) return;
    var date = new Date();
    date.setDate(date.getDate() + days);
    input.value = toLocalInput(date);
    toast("Expires in " + days + " day" + (days === 1 ? "" : "s"));
  });

  /* ---------- short URL preview + live availability (delegated) ----------
     Delegated from the document rather than bound to the field element: the
     script is cached and re-executed across navigations, and binding to a node
     that is not yet in the DOM silently disables the whole interaction. */
  function updateAliasPreview(value) {
    var out = $("[data-alias-out]");
    if (out) out.textContent = value || "your-alias";
    var preview = $("[data-alias-preview]");
    if (preview) preview.classList.toggle("is-empty", !value);
  }

  var setAliasStatus = function (text, state) {
    var status = document.getElementById("alias-status");
    if (!status) return;
    status.textContent = text;
    status.className = "field-status" + (state ? " is-" + state : "");
  };

  var setAliasInvalid = function (invalid) {
    var input = document.getElementById("alias");
    if (!input) return;
    if (invalid) input.setAttribute("aria-invalid", "true");
    else input.removeAttribute("aria-invalid");
  };

  var aliasCheck = debounce(function () {
    var input = document.getElementById("alias");
    var field = $("[data-alias-field]");
    if (!input || !field) return;

    var value = (input.value || "").trim();
    updateAliasPreview(value);

    if (!value) {
      setAliasStatus("", "");
      setAliasInvalid(false);
      return;
    }
    if (value.length < 3) {
      setAliasStatus("Alias needs at least 3 characters.", "error");
      setAliasInvalid(true);
      return;
    }
    if (!/^[A-Za-z0-9](?:[A-Za-z0-9_-]*[A-Za-z0-9])?$/.test(value)) {
      setAliasStatus(
        "Use letters, digits, hyphen or underscore; start and end with a letter or digit.",
        "error"
      );
      setAliasInvalid(true);
      return;
    }

    var endpoint = field.getAttribute("data-check-url");
    var excludeId = field.getAttribute("data-exclude-id");
    if (!endpoint) return;

    setAliasStatus("Checking availability…", "checking");
    setAliasInvalid(false);

    var url =
      endpoint +
      "?alias=" +
      encodeURIComponent(value) +
      (excludeId ? "&exclude_id=" + encodeURIComponent(excludeId) : "");

    fetch(url, { headers: { Accept: "application/json" }, credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) throw new Error("status " + response.status);
        return response.json();
      })
      .then(function (data) {
        // Ignore a response that arrived after the field changed again.
        var latest = document.getElementById("alias");
        if (!latest || latest.value.trim() !== value) return;
        setAliasStatus(data.reason, data.available ? "ok" : "error");
        setAliasInvalid(!data.available);
      })
      .catch(function () {
        // The server validates anyway; a failed pre-check must not block submit.
        setAliasStatus("", "");
        setAliasInvalid(false);
      });
  }, 320);

  document.addEventListener("input", function (event) {
    if (event.target && event.target.id === "alias") aliasCheck();
  });
  document.addEventListener("focusout", function (event) {
    if (event.target && event.target.id === "alias") aliasCheck();
  });
  updateAliasPreview((document.getElementById("alias") || {}).value || "");

  /* ---------- landing page demo (delegated, same reason as above) ---------- */
  function syncDemo() {
    var demoAlias = document.querySelector("[data-demo-alias]");
    var demoOut = document.querySelector("[data-demo-out]");
    var demoCopy = document.querySelector("[data-demo-copy]");
    if (!demoAlias || !demoOut) return;

    var cleaned = (demoAlias.value || "").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 32);
    if (cleaned !== demoAlias.value) demoAlias.value = cleaned;
    demoOut.textContent = cleaned || "your-alias";

    if (demoCopy) {
      var current = demoCopy.getAttribute("data-copy-value") || "";
      var prefix = current.slice(0, current.lastIndexOf("/") + 1);
      if (prefix) demoCopy.setAttribute("data-copy-value", prefix + cleaned);
    }
    var preview = document.querySelector("[data-demo-preview]");
    if (preview) preview.classList.toggle("is-empty", !cleaned);
  }

  document.addEventListener("input", function (event) {
    if (event.target && event.target.hasAttribute("data-demo-alias")) syncDemo();
  });
  syncDemo();

  /* ---------- animated counters ---------- */
  var counters = $all("[data-countup]");
  if (counters.length && !reduceMotion) {
    var animate = function (el) {
      var target = parseFloat(el.getAttribute("data-countup"));
      if (!isFinite(target) || target <= 0) return;
      var decimals = Math.abs(target % 1) > 0.001 ? 1 : 0;
      var duration = 720;
      var start = null;

      var frame = function (timestamp) {
        if (start === null) start = timestamp;
        var progress = Math.min((timestamp - start) / duration, 1);
        var eased = 1 - Math.pow(1 - progress, 3);
        el.textContent = (target * eased).toLocaleString("en-US", {
          minimumFractionDigits: decimals,
          maximumFractionDigits: decimals
        });
        if (progress < 1) window.requestAnimationFrame(frame);
        else
          el.textContent = target.toLocaleString("en-US", {
            minimumFractionDigits: decimals,
            maximumFractionDigits: decimals
          });
      };
      window.requestAnimationFrame(frame);
    };

    if ("IntersectionObserver" in window) {
      var observer = new IntersectionObserver(
        function (entries) {
          entries.forEach(function (entry) {
            if (!entry.isIntersecting) return;
            animate(entry.target);
            observer.unobserve(entry.target);
          });
        },
        { threshold: 0.35 }
      );
      counters.forEach(function (el) {
        observer.observe(el);
      });
    } else {
      counters.forEach(animate);
    }
  }

  // Charts re-read the CSS tokens after a theme switch.
  window.LinkoraTheme = { current: effectiveTheme, set: setTheme, cssVar: cssVar };
})();
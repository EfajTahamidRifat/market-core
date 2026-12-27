// Shared behaviour for every page: smooth scroll, reveals, header, drawer, toasts,
// confirmation dialogs and a few touches of motion. No inline scripts are used,
// so the page can run under a strict Content-Security-Policy.
(function () {
  "use strict";
  var doc = document.documentElement;
  doc.classList.add("js");
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Smooth scrolling (Lenis) on pointer devices only.
  var lenis = null;
  if (!reduceMotion && window.Lenis && window.matchMedia("(hover: hover)").matches && !document.body.classList.contains("admin-body")) {
    lenis = new window.Lenis({ duration: 1.15, smoothWheel: true });
    var raf = function (time) { lenis.raf(time); requestAnimationFrame(raf); };
    requestAnimationFrame(raf);
  }

  // Reveal on scroll.
  var revealables = document.querySelectorAll("[data-reveal]");
  if ("IntersectionObserver" in window && !reduceMotion) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) { entry.target.classList.add("is-in"); io.unobserve(entry.target); }
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    revealables.forEach(function (el, i) {
      if (el.dataset.stagger !== undefined) { el.style.setProperty("--delay", (i % 4) * 90 + "ms"); }
      io.observe(el);
    });
  } else {
    revealables.forEach(function (el) { el.classList.add("is-in"); });
  }

  // Header: border after scrolling, hide on scroll down, show on scroll up.
  var header = document.querySelector(".site-header");
  if (header) {
    var lastY = window.scrollY;
    window.addEventListener("scroll", function () {
      var y = window.scrollY;
      header.classList.toggle("is-scrolled", y > 10);
      header.classList.toggle("is-hidden", y > lastY && y > 400);
      lastY = y;
    }, { passive: true });
  }

  // Parallax for images marked data-parallax.
  var parallax = document.querySelectorAll("[data-parallax]");
  if (parallax.length && !reduceMotion) {
    var ticking = false;
    var update = function () {
      parallax.forEach(function (el) {
        var rect = el.parentElement.getBoundingClientRect();
        var progress = (rect.top + rect.height / 2 - window.innerHeight / 2) / window.innerHeight;
        el.style.transform = "translate3d(0," + (progress * -60).toFixed(1) + "px,0)";
      });
      ticking = false;
    };
    window.addEventListener("scroll", function () {
      if (!ticking) { requestAnimationFrame(update); ticking = true; }
    }, { passive: true });
    update();
  }

  // Mobile drawer.
  var drawer = document.getElementById("drawer");
  document.querySelectorAll("[data-drawer-open]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      drawer.classList.add("is-open"); btn.setAttribute("aria-expanded", "true");
      if (lenis) { lenis.stop(); }
      var first = drawer.querySelector("a, button"); if (first) { first.focus(); }
    });
  });
  document.querySelectorAll("[data-drawer-close]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      drawer.classList.remove("is-open");
      document.querySelectorAll("[data-drawer-open]").forEach(function (b) { b.setAttribute("aria-expanded", "false"); });
      if (lenis) { lenis.start(); }
    });
  });

  // Toasts fade out after a few seconds.
  document.querySelectorAll(".alert").forEach(function (el, i) {
    setTimeout(function () {
      el.classList.add("is-leaving");
      setTimeout(function () { el.remove(); }, 450);
    }, 4500 + i * 400);
  });

  // Confirmation dialog for forms with data-confirm.
  var dialog = document.getElementById("confirm-dialog");
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form.dataset || !form.dataset.confirm || form.dataset.confirmed === "1") { return; }
    event.preventDefault();
    if (!dialog || typeof dialog.showModal !== "function") {
      if (window.confirm(form.dataset.confirm)) { form.dataset.confirmed = "1"; form.submit(); }
      return;
    }
    dialog.querySelector("[data-confirm-text]").textContent = form.dataset.confirm;
    dialog.showModal();
    dialog.addEventListener("close", function onClose() {
      dialog.removeEventListener("close", onClose);
      if (dialog.returnValue === "ok") { form.dataset.confirmed = "1"; form.requestSubmit ? form.requestSubmit() : form.submit(); }
    });
  });

  // Prevent double submits and show a spinner on the clicked button.
  document.addEventListener("submit", function (event) {
    if (event.defaultPrevented) { return; }
    var btn = event.submitter;
    if (btn && btn.classList.contains("btn")) {
      setTimeout(function () { btn.setAttribute("aria-disabled", "true"); }, 0);
    }
  });

  // Auto-submit selects marked data-autosubmit (sorting, filters).
  document.querySelectorAll("[data-autosubmit]").forEach(function (el) {
    el.addEventListener("change", function () { el.form.submit(); });
  });

  // Cursor that grows over links and product images.
  if (!reduceMotion && window.matchMedia("(hover: hover)").matches && !document.body.classList.contains("admin-body")) {
    var cursor = document.createElement("div");
    cursor.className = "cursor"; cursor.setAttribute("aria-hidden", "true");
    document.body.appendChild(cursor);
    var cx = 0, cy = 0, tx = 0, ty = 0;
    window.addEventListener("pointermove", function (e) { tx = e.clientX; ty = e.clientY; }, { passive: true });
    var loop = function () {
      cx += (tx - cx) * 0.2; cy += (ty - cy) * 0.2;
      cursor.style.transform = "translate3d(" + cx + "px," + cy + "px,0)";
      requestAnimationFrame(loop);
    };
    loop();
    document.querySelectorAll(".card, .collection, .gallery img").forEach(function (el) {
      el.addEventListener("pointerenter", function () { cursor.classList.add("is-big"); });
      el.addEventListener("pointerleave", function () { cursor.classList.remove("is-big"); });
    });
  }

  // Magnetic buttons.
  if (!reduceMotion && window.matchMedia("(hover: hover)").matches) {
    document.querySelectorAll("[data-magnetic]").forEach(function (el) {
      el.addEventListener("pointermove", function (e) {
        var r = el.getBoundingClientRect();
        var x = (e.clientX - r.left - r.width / 2) * 0.18, y = (e.clientY - r.top - r.height / 2) * 0.28;
        el.style.transform = "translate(" + x + "px," + y + "px)";
      });
      el.addEventListener("pointerleave", function () { el.style.transform = ""; });
    });
  }
})();

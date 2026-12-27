// Payment step. With Stripe, mounts the Payment Element and confirms with Stripe.js;
// card details go straight to Stripe. The server marks the order paid only after
// Stripe's signed webhook (or a direct check), never because of this script.
(function () {
  "use strict";
  var box = document.getElementById("payment");
  if (!box) { return; }
  var cfg = box.dataset;
  var errorEl = document.getElementById("payment-error");
  var button = document.getElementById("pay-button");

  if (cfg.provider === "stripe" && window.Stripe && cfg.clientSecret) {
    var stripe = window.Stripe(cfg.publishableKey);
    var elements = stripe.elements({ clientSecret: cfg.clientSecret, appearance: { theme: "flat", variables: { colorPrimary: "#161513", borderRadius: "2px", fontFamily: "Inter, system-ui, sans-serif" } } });
    var element = elements.create("payment");
    element.mount("#payment-element");
    button.addEventListener("click", function () {
      button.setAttribute("aria-disabled", "true");
      errorEl.textContent = "";
      stripe.confirmPayment({ elements: elements, confirmParams: { return_url: cfg.returnUrl } }).then(function (result) {
        if (result.error) { errorEl.textContent = result.error.message || "Payment failed."; button.removeAttribute("aria-disabled"); }
      });
    });
  }

  // Order status page: poll until the webhook has confirmed the payment.
  var status = document.getElementById("order-status");
  if (status && status.dataset.poll === "1") {
    var tries = 0;
    var poll = function () {
      tries += 1;
      fetch(status.dataset.url, { headers: { Accept: "application/json" }, credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.status !== status.dataset.status) { window.location.reload(); return; }
          if (tries < 40) { setTimeout(poll, 3000); }
        })
        .catch(function () { if (tries < 40) { setTimeout(poll, 5000); } });
    };
    setTimeout(poll, 2500);
  }
})();

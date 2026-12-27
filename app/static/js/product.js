// Product page: turn the plain variant <select> into size and colour swatches.
// Without JavaScript the select still works, so the page degrades gracefully.
(function () {
  "use strict";
  var dataEl = document.getElementById("variant-data");
  var form = document.getElementById("buy-form");
  if (!dataEl || !form) { return; }
  var variants = JSON.parse(dataEl.textContent);
  var select = form.querySelector("select[name=variant_id]");
  var priceEl = document.querySelector("[data-price]");
  var stockEl = document.querySelector("[data-stock]");
  var button = form.querySelector("button[type=submit]");
  var groupsEl = document.getElementById("option-groups");
  if (!variants.length || !groupsEl) { return; }

  var names = [];
  variants.forEach(function (v) { Object.keys(v.options).forEach(function (k) { if (names.indexOf(k) < 0) { names.push(k); } }); });
  if (!names.length) { return; }

  var colorMap = JSON.parse(document.getElementById("color-map").textContent || "{}");
  var chosen = {};
  var first = variants.find(function (v) { return v.in_stock; }) || variants[0];
  names.forEach(function (n) { chosen[n] = first.options[n]; });

  names.forEach(function (name) {
    var values = [];
    variants.forEach(function (v) { var val = v.options[name]; if (val && values.indexOf(val) < 0) { values.push(val); } });
    var fs = document.createElement("fieldset");
    fs.className = "option-group";
    var legend = document.createElement("legend");
    legend.innerHTML = "";
    legend.textContent = name.charAt(0).toUpperCase() + name.slice(1) + ": ";
    var current = document.createElement("span");
    current.className = "muted"; legend.appendChild(current);
    fs.appendChild(legend);
    var wrap = document.createElement("div"); wrap.className = "swatches";
    values.forEach(function (val) {
      var isColor = name.toLowerCase() === "color" || name.toLowerCase() === "colour";
      var label = document.createElement("label");
      label.className = "swatch" + (isColor ? " swatch--color" : "");
      var input = document.createElement("input");
      input.type = "radio"; input.name = "opt-" + name; input.value = val;
      input.checked = chosen[name] === val;
      input.setAttribute("aria-label", name + " " + val);
      var span = document.createElement("span");
      if (isColor) {
        var dot = document.createElement("i");
        dot.style.setProperty("--c", colorMap[val.toLowerCase()] || "#bbb");
        span.appendChild(dot); span.title = val;
      } else { span.textContent = val; }
      input.addEventListener("change", function () { chosen[name] = val; current.textContent = val; sync(); });
      label.appendChild(input); label.appendChild(span); wrap.appendChild(label);
    });
    current.textContent = chosen[name] || "";
    fs.appendChild(wrap);
    groupsEl.appendChild(fs);
  });
  select.closest(".field").hidden = true;

  function match() {
    return variants.find(function (v) { return names.every(function (n) { return v.options[n] === chosen[n]; }); });
  }

  function sync() {
    var v = match();
    groupsEl.querySelectorAll("input[type=radio]").forEach(function (input) {
      var n = input.name.slice(4);
      var probe = Object.assign({}, chosen); probe[n] = input.value;
      var exists = variants.some(function (x) { return names.every(function (k) { return x.options[k] === probe[k]; }) && x.in_stock; });
      input.parentElement.classList.toggle("is-unavailable", !exists);
      input.disabled = !variants.some(function (x) { return names.every(function (k) { return x.options[k] === probe[k]; }); });
    });
    if (!v) { button.setAttribute("aria-disabled", "true"); stockEl.textContent = "This combination is not available."; return; }
    select.value = String(v.id);
    priceEl.innerHTML = "";
    if (v.on_sale) {
      var s = document.createElement("s"); s.textContent = v.price_label; priceEl.appendChild(s);
      var sale = document.createElement("span"); sale.className = "price--sale"; sale.textContent = v.unit_price_label; priceEl.appendChild(sale);
    } else { priceEl.textContent = v.unit_price_label; }
    if (v.in_stock) {
      button.removeAttribute("aria-disabled"); button.textContent = "Add to bag";
      stockEl.textContent = v.low_stock ? "Only a few left." : "In stock, ready to ship.";
    } else {
      button.setAttribute("aria-disabled", "true"); button.textContent = "Sold out";
      stockEl.textContent = "This size is sold out.";
    }
  }
  form.addEventListener("submit", function (event) {
    if (button.getAttribute("aria-disabled") === "true") { event.preventDefault(); }
  });
  sync();
})();

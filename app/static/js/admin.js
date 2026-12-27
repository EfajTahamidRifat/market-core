// Admin helpers: image preview before upload.
(function () {
  "use strict";
  var input = document.querySelector("input[type=file][data-preview]");
  if (!input) { return; }
  var target = document.getElementById(input.dataset.preview);
  input.addEventListener("change", function () {
    target.innerHTML = "";
    var file = input.files && input.files[0];
    if (!file || !/^image\//.test(file.type)) { return; }
    var img = document.createElement("img");
    img.alt = "Preview"; img.src = URL.createObjectURL(file);
    img.width = 112;
    target.appendChild(img);
  });
})();

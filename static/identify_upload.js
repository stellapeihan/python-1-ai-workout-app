(function () {
  "use strict";

  var photoInput = document.getElementById("photo");
  var form = photoInput && photoInput.form;
  var submitButton = document.getElementById("identify-submit");
  var status = document.getElementById("identify-status");
  var maxImageDimension = 1280;
  var compressAboveBytes = 1024 * 1024;
  var submitting = false;

  if (!form || !photoInput || !submitButton || !status) {
    return;
  }

  async function preparePhoto(file) {
    if (typeof createImageBitmap !== "function") {
      return file;
    }

    var bitmap = await createImageBitmap(file);
    try {
      var longestSide = Math.max(bitmap.width, bitmap.height);
      if (longestSide <= maxImageDimension && file.size <= compressAboveBytes) {
        return file;
      }

      var scale = Math.min(1, maxImageDimension / longestSide);
      var canvas = document.createElement("canvas");
      canvas.width = Math.round(bitmap.width * scale);
      canvas.height = Math.round(bitmap.height * scale);
      var context = canvas.getContext("2d", { alpha: false });
      if (!context) {
        throw new Error("瀏覽器無法處理這張照片。");
      }

      context.fillStyle = "#fff";
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);

      var compressed = await new Promise(function (resolve) {
        canvas.toBlob(resolve, "image/jpeg", 0.84);
      });
      if (!compressed) {
        throw new Error("瀏覽器無法縮小這張照片。");
      }
      if (compressed.size >= file.size) {
        return file;
      }

      var filename = file.name.replace(/\.[^.]+$/, "") + ".jpg";
      return new File([compressed], filename, {
        type: "image/jpeg",
        lastModified: file.lastModified
      });
    } finally {
      bitmap.close();
    }
  }

  form.addEventListener("submit", async function (event) {
    if (submitting) {
      event.preventDefault();
      return;
    }

    var original = photoInput.files && photoInput.files[0];
    if (!original) {
      return;
    }

    event.preventDefault();
    submitting = true;
    submitButton.disabled = true;
    status.hidden = false;
    status.className = "notice warn";
    status.textContent = "正在準備照片，請稍候……";

    var progressMessage = "正在上傳並辨識；首次載入模型可能需要較久，請勿重複送出。";
    try {
      var prepared = await preparePhoto(original);
      if (prepared !== original) {
        if (typeof DataTransfer === "function") {
          var transfer = new DataTransfer();
          transfer.items.add(prepared);
          photoInput.files = transfer.files;
        } else {
          progressMessage = "此瀏覽器無法套用縮小版，將使用原圖；首次載入模型可能需要較久。";
        }
      }
    } catch (error) {
      console.error("Unable to resize photo before upload.", error);
      progressMessage = "照片無法縮小，將使用原圖繼續；首次載入模型可能需要較久。";
    }

    status.textContent = progressMessage;
    await new Promise(function (resolve) {
      requestAnimationFrame(function () {
        requestAnimationFrame(resolve);
      });
    });
    form.submit();
  });
})();

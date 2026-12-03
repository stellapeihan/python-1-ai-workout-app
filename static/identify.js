(() => {
  const form = document.getElementById("identify-form");
  const photoInput = document.getElementById("photo");
  const submitButton = document.getElementById("identify-submit");
  const status = document.getElementById("identify-status");
  const maxImageDimension = 1280;
  const maxImagePixels = 20_000_000;
  const maxUploadBytes = 8 * 1024 * 1024;
  const compressAboveBytes = 1024 * 1024;
  let submitting = false;

  if (!form || !photoInput || !submitButton || !status) {
    return;
  }

  async function preparePhoto(file) {
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
      return file;
    }
    if (typeof createImageBitmap !== "function") {
      return file;
    }

    const bitmap = await createImageBitmap(file);
    try {
      if (bitmap.width * bitmap.height > maxImagePixels) {
        throw new Error("照片尺寸過大，請縮小圖片後再試一次。");
      }

      const longestSide = Math.max(bitmap.width, bitmap.height);
      if (longestSide <= maxImageDimension && file.size <= compressAboveBytes) {
        return file;
      }

      const scale = Math.min(1, maxImageDimension / longestSide);
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(bitmap.width * scale);
      canvas.height = Math.round(bitmap.height * scale);
      const context = canvas.getContext("2d", { alpha: false });
      if (!context) {
        throw new Error("無法處理這張照片，請改用器材搜尋。");
      }

      context.fillStyle = "#fff";
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);

      const compressed = await new Promise((resolve) => {
        canvas.toBlob(resolve, "image/jpeg", 0.84);
      });
      if (!compressed) {
        throw new Error("照片縮小失敗，請改用較小的 JPG、PNG 或 WebP 圖片。");
      }
      if (compressed.size >= file.size) {
        return file;
      }

      const filename = file.name.replace(/\.[^.]+$/, "") + ".jpg";
      return new File([compressed], filename, {
        type: "image/jpeg",
        lastModified: file.lastModified,
      });
    } finally {
      bitmap.close();
    }
  }

  form.addEventListener("submit", async (event) => {
    if (submitting) {
      event.preventDefault();
      return;
    }

    event.preventDefault();
    const original = photoInput.files[0];
    if (!original) {
      form.reportValidity();
      return;
    }

    submitting = true;
    submitButton.disabled = true;
    status.hidden = false;
    status.className = "notice warn";
    status.textContent = "正在準備照片，請稍候……";

    try {
      const prepared = await preparePhoto(original);
      let usedOriginalFallback = false;
      if (prepared.size > maxUploadBytes) {
        throw new Error("照片超過 8 MB，請縮小圖片後再試一次。");
      }
      if (prepared !== original) {
        if (typeof DataTransfer === "function") {
          const transfer = new DataTransfer();
          transfer.items.add(prepared);
          photoInput.files = transfer.files;
        } else if (original.size > maxUploadBytes) {
          throw new Error("此瀏覽器無法自動縮小照片，請選擇 8 MB 以下的圖片。");
        } else {
          usedOriginalFallback = true;
          status.textContent = "此瀏覽器無法套用縮小版，將使用原圖辨識。";
        }
      }

      if (!usedOriginalFallback) {
        status.textContent =
          "照片已準備好，正在上傳並辨識；首次載入模型可能需要較久，請勿重複送出。";
      }
      await new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(resolve));
      });
      form.submit();
    } catch (error) {
      submitting = false;
      submitButton.disabled = false;
      status.className = "notice danger";
      status.textContent =
        error instanceof Error ? error.message : "照片處理失敗，請改用器材搜尋。";
    }
  });
})();

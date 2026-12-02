(function () {
  "use strict";

  var startButton = document.getElementById("camera-start");
  var captureButton = document.getElementById("camera-capture");
  var stopButton = document.getElementById("camera-stop");
  var cameraPanel = document.getElementById("camera-panel");
  var video = document.getElementById("camera-preview");
  var canvas = document.getElementById("camera-canvas");
  var photoInput = document.getElementById("photo");
  var photoPreview = document.getElementById("photo-preview");
  var status = document.getElementById("camera-status");

  if (!startButton || !captureButton || !stopButton || !cameraPanel ||
      !video || !canvas || !photoInput || !photoPreview || !status) {
    return;
  }

  var stream = null;
  var previewUrl = null;
  var cameraRequestId = 0;

  function setStatus(message) {
    status.textContent = message;
  }

  function releasePreviewUrl() {
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      previewUrl = null;
    }
  }

  function showPhotoPreview(file) {
    releasePreviewUrl();
    try {
      previewUrl = URL.createObjectURL(file);
      photoPreview.src = previewUrl;
      photoPreview.hidden = false;
      return true;
    } catch (error) {
      console.error("Unable to preview selected photo.", error);
      photoPreview.removeAttribute("src");
      photoPreview.hidden = true;
      setStatus("照片已選取，但無法顯示預覽；仍可送出或重新選擇圖片。");
      return false;
    }
  }

  function stopCamera() {
    cameraRequestId += 1;
    if (stream) {
      stream.getTracks().forEach(function (track) {
        track.stop();
      });
      stream = null;
    }
    video.srcObject = null;
    cameraPanel.hidden = true;
    captureButton.disabled = true;
    stopButton.hidden = true;
    startButton.disabled = false;
  }

  function cameraErrorMessage(error) {
    var errorName = error && error.name;
    if (errorName === "NotAllowedError" || errorName === "PermissionDeniedError") {
      return "相機權限未開啟；請在瀏覽器網站設定允許相機，或改用上傳圖片。";
    }
    if (errorName === "NotFoundError" || errorName === "DevicesNotFoundError") {
      return "找不到可用相機；請確認裝置有相機，或改用上傳圖片。";
    }
    if (errorName === "NotReadableError" || errorName === "TrackStartError") {
      return "相機可能正被其他程式使用；請關閉其他視訊程式後重試，或改用上傳圖片。";
    }
    return "無法開啟相機；請確認瀏覽器支援並允許相機權限，或改用上傳圖片。";
  }

  async function startCamera() {
    if (!window.isSecureContext) {
      setStatus("相機需要 HTTPS 或 localhost 網址；請在本機開發網址或安全連線中開啟。");
      return;
    }
    if (!navigator.mediaDevices ||
        typeof navigator.mediaDevices.getUserMedia !== "function") {
      setStatus("此瀏覽器不支援網頁相機；請改用上傳圖片。");
      return;
    }

    startButton.disabled = true;
    var requestId = ++cameraRequestId;
    setStatus("正在等待瀏覽器相機權限...");
    try {
      var requestedStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
        audio: false
      });
      if (requestId !== cameraRequestId) {
        requestedStream.getTracks().forEach(function (track) {
          track.stop();
        });
        return;
      }
      stream = requestedStream;
      video.srcObject = stream;
      cameraPanel.hidden = false;
      await video.play();
      if (requestId !== cameraRequestId) {
        return;
      }
      captureButton.disabled = false;
      stopButton.hidden = false;
      setStatus("相機已開啟；確認畫面後按「拍照」。");
    } catch (error) {
      if (requestId !== cameraRequestId) {
        return;
      }
      stopCamera();
      setStatus(cameraErrorMessage(error));
      console.error("Unable to open camera.", error);
    }
  }

  startButton.addEventListener("click", startCamera);

  captureButton.addEventListener("click", function () {
    if (!stream || video.videoWidth === 0 || video.videoHeight === 0) {
      setStatus("相機畫面尚未準備好，請稍候再拍。");
      return;
    }

    var context = canvas.getContext("2d");
    if (!context) {
      setStatus("無法擷取相機畫面；請改用上傳圖片。");
      return;
    }

    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(function (blob) {
      if (!blob) {
        setStatus("拍照失敗，請重試或改用上傳圖片。");
        return;
      }

      try {
        var photo = new File([blob], "camera-capture.jpg", { type: "image/jpeg" });
        var transfer = new DataTransfer();
        transfer.items.add(photo);
        photoInput.files = transfer.files;
        showPhotoPreview(photo);
        stopCamera();
        setStatus("拍照完成，照片已附加；按「送出輔助確認」繼續。");
      } catch (error) {
        setStatus("此瀏覽器無法附加拍攝的照片；請改用下方上傳圖片。");
        console.error("Unable to attach captured photo.", error);
      }
    }, "image/jpeg", 0.9);
  });

  stopButton.addEventListener("click", function () {
    stopCamera();
    setStatus("相機已關閉。");
  });

  photoInput.addEventListener("change", function () {
    var file = photoInput.files && photoInput.files[0];
    if (!file) {
      return;
    }
    stopCamera();
    showPhotoPreview(file);
    setStatus("已選取圖片；按「送出輔助確認」繼續。");
  });

  photoInput.form.addEventListener("submit", stopCamera);
  window.addEventListener("pagehide", function () {
    stopCamera();
    releasePreviewUrl();
  });
})();

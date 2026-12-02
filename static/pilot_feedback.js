(function () {
  "use strict";

  var storageKey = "gymstart-pilot-feedback-v1";
  var participantCodes = ["P1", "P2", "P3", "P4", "P5"];
  var form = document.getElementById("pilotFeedbackForm");
  if (!form) {
    return;
  }

  var status = document.getElementById("pilotFeedbackStatus");
  var codeInput = document.getElementById("pilotCode");
  var searchBeforeInput = document.getElementById("searchBefore");
  var searchAfterInput = document.getElementById("searchAfter");
  var completionInput = document.getElementById("planCompleted");
  var confidenceBeforeInput = document.getElementById("confidenceBefore");
  var understandingBeforeInput = document.getElementById("understandingBefore");
  var confidenceAfterInput = document.getElementById("confidenceAfter");
  var understandingAfterInput = document.getElementById("understandingAfter");
  var adjustmentAssessedInput = document.getElementById("adjustmentAssessed");
  var adjustmentReasonableField = document.getElementById("adjustmentReasonableField");
  var adjustmentReasonableInput = document.getElementById("adjustmentReasonable");
  var notesInput = document.getElementById("pilotNotes");
  var sampleStatus = document.getElementById("pilotSampleStatus");
  var searchMetric = document.getElementById("pilotSearchMetric");
  var completionMetric = document.getElementById("pilotCompletionMetric");
  var confidenceMetric = document.getElementById("pilotConfidenceMetric");
  var adjustmentMetric = document.getElementById("pilotAdjustmentMetric");
  var rows = document.getElementById("pilotFeedbackRows");
  var saveButton = document.getElementById("savePilotFeedback");
  var exportButton = document.getElementById("exportPilotFeedback");
  var clearButton = document.getElementById("clearPilotFeedback");
  var records = [];
  var storageAvailable = true;

  function setStatus(message) {
    status.textContent = message;
  }

  function isRating(value) {
    return Number.isInteger(value) && value >= 1 && value <= 5;
  }

  function isValidRecord(record) {
    return record &&
      participantCodes.indexOf(record.participantCode) !== -1 &&
      /^\d{4}-\d{2}-\d{2}$/.test(record.collectedOn) &&
      Number.isFinite(record.searchBefore) && record.searchBefore > 0 &&
      Number.isFinite(record.searchAfter) && record.searchAfter > 0 &&
      typeof record.planCompleted === "boolean" &&
      isRating(record.confidenceBefore) &&
      isRating(record.understandingBefore) &&
      isRating(record.confidenceAfter) &&
      isRating(record.understandingAfter) &&
      typeof record.adjustmentAssessed === "boolean" &&
      (record.adjustmentAssessed
        ? typeof record.adjustmentReasonable === "boolean"
        : record.adjustmentReasonable === null) &&
      typeof record.notes === "string";
  }

  function readRecords() {
    try {
      var stored = localStorage.getItem(storageKey);
      if (stored === null) {
        return [];
      }
      var parsed = JSON.parse(stored);
      if (!Array.isArray(parsed) || !parsed.every(isValidRecord)) {
        throw new Error("Stored pilot feedback has an unsupported format.");
      }
      return parsed;
    } catch (error) {
      storageAvailable = false;
      saveButton.disabled = true;
      exportButton.disabled = true;
      clearButton.disabled = true;
      setStatus("無法讀取本機試用資料；為避免覆寫，已停用新增、匯出與刪除。請檢查瀏覽器儲存空間。");
      console.error("Unable to read pilot feedback.", error);
      return [];
    }
  }

  function persistRecords(nextRecords) {
    try {
      localStorage.setItem(storageKey, JSON.stringify(nextRecords));
      records = nextRecords;
      return true;
    } catch (error) {
      setStatus("儲存失敗；請確認瀏覽器儲存空間未滿，且允許此網站使用本機儲存。");
      console.error("Unable to save pilot feedback.", error);
      return false;
    }
  }

  function average(field) {
    if (records.length === 0) {
      return null;
    }
    return records.reduce(function (sum, record) {
      return sum + record[field];
    }, 0) / records.length;
  }

  function normalizedRating(fieldOne, fieldTwo) {
    if (records.length === 0) {
      return null;
    }
    var total = records.reduce(function (sum, record) {
      return sum + record[fieldOne] + record[fieldTwo];
    }, 0);
    return total / (records.length * 2 * 5) * 100;
  }

  function appendCell(row, value) {
    var cell = document.createElement("td");
    cell.textContent = value;
    row.appendChild(cell);
    return cell;
  }

  function renderRows() {
    while (rows.firstChild) {
      rows.removeChild(rows.firstChild);
    }
    if (records.length === 0) {
      var emptyRow = document.createElement("tr");
      var emptyCell = appendCell(emptyRow, "尚無試用資料。");
      emptyCell.colSpan = 7;
      rows.appendChild(emptyRow);
      return;
    }

    records.slice().sort(function (left, right) {
      return left.participantCode.localeCompare(right.participantCode);
    }).forEach(function (record) {
      var row = document.createElement("tr");
      appendCell(row, record.participantCode);
      appendCell(row, record.searchBefore.toFixed(1) + " / " + record.searchAfter.toFixed(1));
      appendCell(row, record.planCompleted ? "是" : "否");
      appendCell(row, record.confidenceBefore + " / " + record.confidenceAfter);
      appendCell(row, record.understandingBefore + " / " + record.understandingAfter);
      appendCell(
        row,
        record.adjustmentAssessed
          ? (record.adjustmentReasonable ? "認同" : "不認同")
          : "未評估"
      );
      var deleteCell = document.createElement("td");
      var deleteButton = document.createElement("button");
      deleteButton.type = "button";
      deleteButton.className = "pilot-row-button secondary";
      deleteButton.setAttribute("data-participant-code", record.participantCode);
      deleteButton.textContent = "刪除";
      deleteButton.disabled = !storageAvailable;
      deleteCell.appendChild(deleteButton);
      row.appendChild(deleteCell);
      rows.appendChild(row);
    });
  }

  function renderMetrics() {
    sampleStatus.textContent =
      "已收集 " + records.length + "/5 位匿名回覆；正式五人比例只在收滿 5 份後計算。";
    if (records.length === 0) {
      searchMetric.textContent = "尚無試用資料。";
      completionMetric.textContent = "尚無試用資料。";
      confidenceMetric.textContent = "尚無試用資料。";
      adjustmentMetric.textContent = "尚無試用資料。";
      return;
    }

    var before = average("searchBefore");
    var after = average("searchAfter");
    var reduction = (before - after) / before * 100;
    searchMetric.textContent =
      "樣本 n=" + records.length + "；試用前平均 " + before.toFixed(1) +
      " 秒，試用後 " + after.toFixed(1) + " 秒；時間變化 " +
      (reduction >= 0 ? "縮短 " : "增加 ") + Math.abs(reduction).toFixed(1) + "%。";

    var completed = records.filter(function (record) { return record.planCompleted; }).length;
    completionMetric.textContent = records.length === 5
      ? "完成 " + completed + "/5 人，完成率 " + Math.round(completed / 5 * 100) + "%。"
      : "目前 " + completed + "/" + records.length + " 份回覆完成課表；收滿 5 份後再計算正式比例。";

    var beforeConfidence = normalizedRating("confidenceBefore", "understandingBefore");
    var afterConfidence = normalizedRating("confidenceAfter", "understandingAfter");
    confidenceMetric.textContent =
      "操作信心＋流程理解標準化平均：試用前 " + beforeConfidence.toFixed(1) +
      "%，試用後 " + afterConfidence.toFixed(1) + "%（樣本 n=" + records.length + "）。";

    var assessed = records.filter(function (record) { return record.adjustmentAssessed; });
    if (assessed.length === 0) {
      adjustmentMetric.textContent = "尚無參與者評估調整建議。";
    } else {
      var reasonable = assessed.filter(function (record) { return record.adjustmentReasonable; }).length;
      adjustmentMetric.textContent =
        "認同 " + reasonable + "/" + assessed.length + " 位實際評估者（" +
        Math.round(reasonable / assessed.length * 100) + "%）；分母僅含有評估者。";
    }
  }

  function render() {
    renderRows();
    renderMetrics();
    exportButton.disabled = !storageAvailable || records.length === 0;
  }

  function setAdjustmentFieldVisibility() {
    var assessed = adjustmentAssessedInput.value === "yes";
    adjustmentReasonableField.hidden = !assessed;
    adjustmentReasonableInput.required = assessed;
  }

  function loadParticipant(code) {
    var record = records.find(function (item) { return item.participantCode === code; });
    searchBeforeInput.value = record ? record.searchBefore : "";
    searchAfterInput.value = record ? record.searchAfter : "";
    completionInput.value = record ? (record.planCompleted ? "yes" : "no") : "";
    confidenceBeforeInput.value = record ? String(record.confidenceBefore) : "";
    understandingBeforeInput.value = record ? String(record.understandingBefore) : "";
    confidenceAfterInput.value = record ? String(record.confidenceAfter) : "";
    understandingAfterInput.value = record ? String(record.understandingAfter) : "";
    adjustmentAssessedInput.value = record && record.adjustmentAssessed ? "yes" : "no";
    adjustmentReasonableInput.value =
      record && record.adjustmentAssessed ? (record.adjustmentReasonable ? "yes" : "no") : "";
    notesInput.value = record ? record.notes : "";
    setAdjustmentFieldVisibility();
    setStatus(record ? "已載入 " + code + " 的紀錄，可修改後更新。" : "");
  }

  function csvCell(value) {
    var text = String(value === null || value === undefined ? "" : value);
    if (/^[=+\-@]/.test(text)) {
      text = "'" + text;
    }
    return '"' + text.replace(/"/g, '""') + '"';
  }

  function exportCsv() {
    try {
      var header = [
        "參與者代碼", "紀錄日期", "搜尋前秒", "搜尋後秒", "完成第一份課表",
        "操作信心前測", "操作信心後測", "流程理解前測", "流程理解後測",
        "有評估調整建議", "認同建議保守且未增加負荷", "匿名意見"
      ];
      var data = records.map(function (record) {
        return [
          record.participantCode, record.collectedOn, record.searchBefore, record.searchAfter,
          record.planCompleted ? "是" : "否", record.confidenceBefore, record.confidenceAfter,
          record.understandingBefore, record.understandingAfter,
          record.adjustmentAssessed ? "是" : "否",
          record.adjustmentAssessed ? (record.adjustmentReasonable ? "是" : "否") : "未評估",
          record.notes
        ];
      });
      var csv = "\uFEFF" + [header].concat(data).map(function (row) {
        return row.map(csvCell).join(",");
      }).join("\r\n");
      var blobUrl = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
      var link = document.createElement("a");
      link.href = blobUrl;
      link.download = "ncu-pilot-feedback.csv";
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(function () { URL.revokeObjectURL(blobUrl); }, 1000);
      setStatus("CSV 匯出已開始，請確認瀏覽器下載列。");
    } catch (error) {
      setStatus("CSV 匯出失敗；請確認瀏覽器允許下載檔案。");
      console.error("Unable to export pilot feedback.", error);
    }
  }

  function readDate() {
    var date = new Date();
    var local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
    return local.toISOString().slice(0, 10);
  }

  records = readRecords();
  render();
  setAdjustmentFieldVisibility();
  loadParticipant(codeInput.value);
  codeInput.addEventListener("change", function () { loadParticipant(codeInput.value); });
  adjustmentAssessedInput.addEventListener("change", setAdjustmentFieldVisibility);

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (!storageAvailable || !form.reportValidity()) {
      return;
    }

    var participantCode = codeInput.value;
    var adjustmentAssessed = adjustmentAssessedInput.value === "yes";
    var record = {
      participantCode: participantCode,
      collectedOn: readDate(),
      searchBefore: Number(searchBeforeInput.value),
      searchAfter: Number(searchAfterInput.value),
      planCompleted: completionInput.value === "yes",
      confidenceBefore: Number(confidenceBeforeInput.value),
      understandingBefore: Number(understandingBeforeInput.value),
      confidenceAfter: Number(confidenceAfterInput.value),
      understandingAfter: Number(understandingAfterInput.value),
      adjustmentAssessed: adjustmentAssessed,
      adjustmentReasonable: adjustmentAssessed ? adjustmentReasonableInput.value === "yes" : null,
      notes: notesInput.value.trim()
    };

    var existingIndex = records.findIndex(function (item) {
      return item.participantCode === participantCode;
    });
    var nextRecords = records.slice();
    if (existingIndex === -1) {
      nextRecords.push(record);
    } else {
      nextRecords[existingIndex] = record;
    }
    if (persistRecords(nextRecords)) {
      render();
      setStatus(existingIndex === -1 ? "匿名試用回饋已儲存在此瀏覽器。" : participantCode + " 的回饋已更新。");
    }
  });

  rows.addEventListener("click", function (event) {
    var button = event.target.closest("[data-participant-code]");
    if (!button || !storageAvailable) {
      return;
    }
    var code = button.getAttribute("data-participant-code");
    if (!window.confirm("要刪除 " + code + " 的試用紀錄嗎？")) {
      return;
    }
    var nextRecords = records.filter(function (record) { return record.participantCode !== code; });
    if (persistRecords(nextRecords)) {
      render();
      if (codeInput.value === code) {
        loadParticipant(code);
      }
      setStatus(code + " 的試用紀錄已刪除。");
    }
  });

  exportButton.addEventListener("click", exportCsv);
  clearButton.addEventListener("click", function () {
    if (!storageAvailable || records.length === 0 ||
        !window.confirm("確定清除全部五人試用資料？建議先匯出 CSV 備份。")) {
      return;
    }
    if (persistRecords([])) {
      render();
      loadParticipant(codeInput.value);
      setStatus("已清除全部試用資料。");
    }
  });
})();

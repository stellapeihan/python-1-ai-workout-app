(function () {
  "use strict";

  var storageKey = "gymstart-pilot-feedback-v1";
  var participantCodes = ["P1", "P2", "P3", "P4", "P5"];
  var status = document.getElementById("pilot-metrics-source-status");
  if (!status) {
    return;
  }

  var autoFilled = false;
  var resultDefaults = {
    "search-efficiency-result": "輸入前後平均時間即可計算搜尋效率。",
    "plan-completion-result": "輸入完成課表人數即可計算完成率。",
    "safety-confidence-result": "填完 5 位試用者的自評分數即可計算安全信心度。",
    "adjustment-reasonableness-result": "輸入認同人數及實際評估人數即可計算比例。"
  };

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
    var stored;
    try {
      stored = localStorage.getItem(storageKey);
    } catch (error) {
      return { records: null, error: "無法讀取此瀏覽器的試用回覆，請檢查網站儲存權限。" };
    }

    if (stored === null) {
      return { records: [], error: null };
    }

    try {
      var parsed = JSON.parse(stored);
      if (!Array.isArray(parsed) || parsed.length > participantCodes.length ||
          !parsed.every(isValidRecord)) {
        return { records: null, error: "試用回覆資料格式無效；未自動填入，請檢查回饋頁資料。" };
      }
      var codes = parsed.map(function (record) { return record.participantCode; });
      if (new Set(codes).size !== codes.length) {
        return { records: null, error: "試用回覆有重複匿名代碼；未自動填入，請先整理資料。" };
      }
      return { records: parsed, error: null };
    } catch (error) {
      return { records: null, error: "試用回覆無法解析；未自動填入，請檢查回饋頁資料。" };
    }
  }

  function getInput(id) {
    return document.getElementById(id);
  }

  function setField(id, value, readOnly) {
    var input = getInput(id);
    input.value = value;
    input.readOnly = readOnly;
  }

  function setAllMetricFieldsReadOnly(readOnly) {
    document.querySelectorAll(
      "#search-efficiency-calculator input, " +
      "#plan-completion-calculator input, " +
      "#safety-confidence-calculator input, " +
      "#adjustment-reasonableness-calculator input"
    ).forEach(function (input) {
      input.readOnly = readOnly;
    });
  }

  function clearAutoFilledFields() {
    if (!autoFilled) {
      return;
    }
    setAllMetricFieldsReadOnly(false);
    document.querySelectorAll(
      "#search-efficiency-calculator input, " +
      "#plan-completion-calculator input, " +
      "#safety-confidence-calculator input, " +
      "#adjustment-reasonableness-calculator input"
    ).forEach(function (input) {
      input.value = "";
    });
    Object.keys(resultDefaults).forEach(function (id) {
      getInput(id).textContent = resultDefaults[id];
    });
    autoFilled = false;
  }

  function updateMetrics() {
    var result = readRecords();
    if (result.error) {
      clearAutoFilledFields();
      status.textContent = result.error;
      return;
    }

    var records = result.records;
    if (records.length === 0) {
      clearAutoFilledFields();
      status.textContent =
        "此瀏覽器尚無試用回覆；可在本區手動填值，或先輸入回覆再返回此頁自動帶入。";
      return;
    }

    autoFilled = true;
    setAllMetricFieldsReadOnly(true);
    status.textContent =
      "已從此瀏覽器自動帶入 " + records.length + "/5 份匿名回覆；未回覆者保持空白且不計為失敗。";

    var searchBefore = records.reduce(function (sum, record) {
      return sum + record.searchBefore;
    }, 0) / records.length;
    var searchAfter = records.reduce(function (sum, record) {
      return sum + record.searchAfter;
    }, 0) / records.length;
    setField("search-time-before", searchBefore.toFixed(1), true);
    setField("search-time-after", searchAfter.toFixed(1), true);
    var searchChange = (searchBefore - searchAfter) / searchBefore * 100;
    getInput("search-efficiency-result").textContent =
      "自動計算（樣本 n=" + records.length + "）：試用前平均 " +
      searchBefore.toFixed(1) + " 秒，試用後 " + searchAfter.toFixed(1) +
      " 秒；搜尋時間" + (searchChange >= 0 ? "縮短 " : "增加 ") +
      Math.abs(searchChange).toFixed(1) + "%。";

    var completed = records.filter(function (record) {
      return record.planCompleted;
    }).length;
    setField("completed-plan-users", String(completed), true);
    getInput("plan-completion-result").textContent = records.length === 5
      ? "自動計算：完成 " + completed + "/5 人，課表完成率 " +
        Math.round(completed / 5 * 100) + "%。"
      : "目前 " + records.length + "/5 份回覆中有 " + completed +
        " 人完成；收滿 5 份後才顯示正式完成率。";

    var beforeTotal = 0;
    var afterTotal = 0;
    records.forEach(function (record) {
      beforeTotal += record.confidenceBefore + record.understandingBefore;
      afterTotal += record.confidenceAfter + record.understandingAfter;
    });
    participantCodes.forEach(function (code, index) {
      var record = records.find(function (item) {
        return item.participantCode === code;
      });
      var participantNumber = index + 1;
      setField(
        "operation-confidence-" + participantNumber,
        record ? String(record.confidenceAfter) : "",
        true
      );
      setField(
        "process-understanding-" + participantNumber,
        record ? String(record.understandingAfter) : "",
        true
      );
    });
    var ratingMaximum = records.length * 2 * 5;
    getInput("safety-confidence-result").textContent =
      "自動計算（樣本 n=" + records.length + "/5）：試用前 " +
      (beforeTotal / ratingMaximum * 100).toFixed(1) + "%，試用後 " +
      (afterTotal / ratingMaximum * 100).toFixed(1) + "%（僅以已回覆者計算）。";

    var assessedRecords = records.filter(function (record) {
      return record.adjustmentAssessed;
    });
    var reasonableCount = assessedRecords.filter(function (record) {
      return record.adjustmentReasonable;
    }).length;
    setField(
      "adjustment-agree-count",
      assessedRecords.length ? String(reasonableCount) : "",
      true
    );
    setField(
      "adjustment-evaluated-count",
      assessedRecords.length ? String(assessedRecords.length) : "",
      true
    );
    getInput("adjustment-reasonableness-result").textContent = assessedRecords.length
      ? "自動計算：認同 " + reasonableCount + "/" + assessedRecords.length +
        " 位實際評估者（" +
        (reasonableCount / assessedRecords.length * 100).toFixed(1) +
        "%）；未評估者不列入分母。"
      : "目前 " + records.length + "/5 份回覆；尚無人實際評估調整建議。";
  }

  updateMetrics();
  window.addEventListener("storage", function (event) {
    if (event.key === storageKey) {
      updateMetrics();
    }
  });
})();

(function () {
  "use strict";

  var searchKey = "gymstartSearchStartedAt";
  var searchForm = document.getElementById("equipmentSearchForm");
  var searchStatus = document.getElementById("searchTimeStatus");

  if (searchForm) {
    function markSearchStart() {
      try {
        if (sessionStorage.getItem(searchKey) === null) {
          sessionStorage.setItem(searchKey, String(Date.now()));
        }
      } catch (error) {
        if (searchStatus) {
          searchStatus.textContent = "瀏覽器未允許計時功能；器材搜尋仍可正常使用。";
        }
        console.error("Unable to store search timing.", error);
      }
    }

    searchForm.addEventListener("input", markSearchStart);
    searchForm.addEventListener("change", markSearchStart);
    searchForm.addEventListener("submit", markSearchStart);

    try {
      var startValue = sessionStorage.getItem(searchKey);
      if (startValue !== null && searchStatus) {
        var startedAt = Number(startValue);
        var elapsed = Date.now() - startedAt;
        if (Number.isFinite(startedAt) && elapsed >= 0 && elapsed <= 30 * 60 * 1000) {
          searchStatus.textContent = "本次搜尋結果載入時間：" + (elapsed / 1000).toFixed(2) + " 秒。";
        } else {
          searchStatus.textContent = "搜尋計時資料已失效，請重新搜尋以計時。";
        }
        sessionStorage.removeItem(searchKey);
      }
    } catch (error) {
      if (searchStatus) {
        searchStatus.textContent = "無法讀取搜尋計時；器材搜尋仍可正常使用。";
      }
      console.error("Unable to read search timing.", error);
    }
  }

  var logRoot = document.getElementById("trainingLog");
  if (!logRoot) {
    return;
  }

  var storageKey = "gymstart-training-logs";
  var logForm = document.getElementById("trainingLogForm");
  var logList = document.getElementById("trainingLogList");
  var logStatus = document.getElementById("trainingLogStatus");
  var saveButton = document.getElementById("saveTrainingLog");
  var dateInput = document.getElementById("logDate");
  var activityInput = document.getElementById("logActivity");
  var minutesInput = document.getElementById("logMinutes");
  var completionInput = document.getElementById("logStatus");
  var exerciseInput = document.getElementById("logExercise");
  var weightInput = document.getElementById("logWeight");
  var setsInput = document.getElementById("logSets");
  var repsInput = document.getElementById("logReps");
  var difficultyInput = document.getElementById("logDifficulty");
  var confidenceInput = document.getElementById("logConfidence");
  var ratingInput = document.getElementById("logSuggestionRating");
  var notesInput = document.getElementById("logNotes");
  var weeklyProgressText = document.getElementById("weeklyProgressText");
  var weeklyProgressBar = document.getElementById("weeklyProgressBar");
  var trainingStats = document.getElementById("trainingStats");
  var logs = [];
  var storageAvailable = true;

  function setLogMessage(message) {
    logStatus.textContent = message;
  }

  function localDateString(date) {
    var localDate = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
    return localDate.toISOString().slice(0, 10);
  }

  function isRating(value) {
    return value === null || (Number.isInteger(value) && value >= 1 && value <= 5);
  }

  function isValidLog(log) {
    return log &&
      typeof log.id === "string" &&
      /^\d{4}-\d{2}-\d{2}$/.test(log.date) &&
      typeof log.activity === "string" &&
      Number.isFinite(log.minutes) &&
      log.minutes > 0 &&
      ["completed", "partial", "skipped"].indexOf(log.status) !== -1 &&
      isRating(log.confidence) &&
      isRating(log.suggestionRating) &&
      (log.exercise === undefined || typeof log.exercise === "string") &&
      (log.weight === undefined || log.weight === null || (Number.isFinite(log.weight) && log.weight >= 0)) &&
      (log.sets === undefined || log.sets === null || (Number.isInteger(log.sets) && log.sets > 0)) &&
      (log.reps === undefined || typeof log.reps === "string") &&
      (log.difficulty === undefined || isRating(log.difficulty)) &&
      typeof log.notes === "string";
  }

  function readLogs() {
    try {
      var stored = localStorage.getItem(storageKey);
      if (stored === null) {
        return [];
      }
      var parsed = JSON.parse(stored);
      if (!Array.isArray(parsed) || !parsed.every(isValidLog)) {
        throw new Error("Stored training records have an unsupported format.");
      }
      return parsed;
    } catch (error) {
      storageAvailable = false;
      saveButton.disabled = true;
      setLogMessage("無法讀取本機訓練紀錄，為避免覆寫資料，已停用新增與刪除。請檢查瀏覽器儲存空間。");
      console.error("Unable to read training records.", error);
      return [];
    }
  }

  function persistLogs(nextLogs) {
    try {
      localStorage.setItem(storageKey, JSON.stringify(nextLogs));
      logs = nextLogs;
      storageAvailable = true;
      return true;
    } catch (error) {
      setLogMessage("儲存失敗；請確認瀏覽器儲存空間未滿，並允許此網站使用本機儲存。");
      console.error("Unable to save training records.", error);
      return false;
    }
  }

  function averageRating(field) {
    var values = logs
      .map(function (log) { return log[field]; })
      .filter(function (value) { return Number.isInteger(value); });
    if (values.length === 0) {
      return "尚無評分";
    }
    var average = values.reduce(function (sum, value) { return sum + value; }, 0) / values.length;
    return average.toFixed(1) + "/5";
  }

  function startOfWeek(date) {
    var monday = new Date(date.getFullYear(), date.getMonth(), date.getDate());
    monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
    return monday;
  }

  function renderSummary() {
    var today = new Date();
    var monday = startOfWeek(today);
    var sunday = new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + 7);
    var completedDays = {};
    logs.forEach(function (log) {
      var logDate = new Date(log.date + "T00:00:00");
      if (log.status === "completed" && logDate >= monday && logDate < sunday) {
        completedDays[log.date] = true;
      }
    });

    var target = Number(logRoot.getAttribute("data-weekly-target"));
    if (!Number.isInteger(target) || target < 1 || target > 6) {
      target = 2;
    }
    var count = Object.keys(completedDays).length;
    var percentage = Math.min(100, Math.round((count / target) * 100));
    weeklyProgressText.textContent = "本週完成 " + count + " / " + target + " 天訓練";
    weeklyProgressBar.style.width = percentage + "%";
    weeklyProgressBar.parentElement.setAttribute("aria-valuenow", String(percentage));

    var completedCount = logs.filter(function (log) { return log.status === "completed"; }).length;
    var completionRate = logs.length ? Math.round((completedCount / logs.length) * 100) : 0;
    trainingStats.textContent =
      "累計完成比例 " + completionRate + "%；平均操作信心 " +
      averageRating("confidence") + "；建議合理度 " + averageRating("suggestionRating") +
      "；主觀難度 " + averageRating("difficulty") + "。";
  }

  function appendText(parent, tagName, className, text) {
    var element = document.createElement(tagName);
    if (className) {
      element.className = className;
    }
    element.textContent = text;
    parent.appendChild(element);
    return element;
  }

  function renderLogs() {
    while (logList.firstChild) {
      logList.removeChild(logList.firstChild);
    }

    var sortedLogs = logs.slice().sort(function (left, right) {
      return right.date.localeCompare(left.date) || right.id.localeCompare(left.id);
    });

    if (sortedLogs.length === 0) {
      appendText(logList, "li", "meta", "尚無訓練紀錄。");
      renderSummary();
      return;
    }

    var statusNames = { completed: "完成", partial: "部分完成", skipped: "未完成" };
    sortedLogs.forEach(function (log) {
      var item = document.createElement("li");
      item.className = "log-item";
      appendText(item, "strong", "", log.date + "｜" + log.activity);
      appendText(item, "span", "tag", statusNames[log.status]);
      appendText(item, "p", "meta", "訓練時間：" + log.minutes + " 分鐘");
      var exerciseDetails = [];
      if (log.exercise) {
        exerciseDetails.push("動作：" + log.exercise);
      }
      if (log.weight !== undefined && log.weight !== null) {
        exerciseDetails.push("重量：" + log.weight + " 公斤");
      }
      if (log.sets !== undefined && log.sets !== null) {
        exerciseDetails.push(log.sets + " 組");
      }
      if (log.reps) {
        exerciseDetails.push("次數/時間：" + log.reps);
      }
      if (log.difficulty !== undefined && log.difficulty !== null) {
        exerciseDetails.push("主觀難度 " + log.difficulty + "/5");
      }
      if (exerciseDetails.length > 0) {
        appendText(item, "p", "meta", exerciseDetails.join("；"));
      }
      if (log.confidence !== null || log.suggestionRating !== null) {
        var ratings = [];
        if (log.confidence !== null) {
          ratings.push("操作信心 " + log.confidence + "/5");
        }
        if (log.suggestionRating !== null) {
          ratings.push("建議合理度 " + log.suggestionRating + "/5");
        }
        appendText(item, "p", "meta", ratings.join("；"));
      }
      if (log.notes) {
        appendText(item, "p", "", log.notes);
      }
      var deleteButton = appendText(item, "button", "log-delete-button", "刪除此筆");
      deleteButton.type = "button";
      deleteButton.setAttribute("data-log-id", log.id);
      deleteButton.disabled = !storageAvailable;
      logList.appendChild(item);
    });
    renderSummary();
  }

  var todayString = localDateString(new Date());
  dateInput.max = todayString;
  dateInput.value = todayString;
  logs = readLogs();
  renderLogs();

  document.querySelectorAll(".log-session-button").forEach(function (button) {
    button.addEventListener("click", function () {
      activityInput.value = button.getAttribute("data-session") || "課表訓練";
      dateInput.value = todayString;
      logForm.scrollIntoView({ behavior: "smooth", block: "start" });
      activityInput.focus();
    });
  });

  saveButton.addEventListener("click", function () {
    if (!storageAvailable || !logForm.reportValidity()) {
      return;
    }
    var activity = activityInput.value.trim();
    var minutes = Number(minutesInput.value);
    if (!activity || !Number.isInteger(minutes) || minutes < 1 || minutes > 300) {
      setLogMessage("請輸入有效的訓練內容與 1 至 300 分鐘的訓練時間。");
      return;
    }
    if (dateInput.value > todayString) {
      setLogMessage("訓練日期不能晚於今天。");
      return;
    }

    var nextLogs = logs.concat([{
      id: Date.now() + "-" + Math.random().toString(36).slice(2, 8),
      date: dateInput.value,
      activity: activity,
      minutes: minutes,
      status: completionInput.value,
      exercise: exerciseInput.value.trim(),
      weight: weightInput.value === "" ? null : Number(weightInput.value),
      sets: setsInput.value === "" ? null : Number(setsInput.value),
      reps: repsInput.value.trim(),
      difficulty: difficultyInput.value ? Number(difficultyInput.value) : null,
      confidence: confidenceInput.value ? Number(confidenceInput.value) : null,
      suggestionRating: ratingInput.value ? Number(ratingInput.value) : null,
      notes: notesInput.value.trim()
    }]);

    if (persistLogs(nextLogs)) {
      renderLogs();
      logForm.reset();
      dateInput.value = todayString;
      activityInput.value = "一般訓練";
      setLogMessage("訓練紀錄已儲存在此瀏覽器。");
    }
  });

  logList.addEventListener("click", function (event) {
    var button = event.target.closest("[data-log-id]");
    if (!button || !storageAvailable) {
      return;
    }
    var id = button.getAttribute("data-log-id");
    var nextLogs = logs.filter(function (log) { return log.id !== id; });
    if (nextLogs.length !== logs.length && persistLogs(nextLogs)) {
      renderLogs();
      setLogMessage("訓練紀錄已刪除。");
    }
  });
})();

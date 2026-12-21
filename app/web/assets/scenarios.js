let scenarioChartObserver;

function showScenarioChart() {
  scenarioChartObserver?.disconnect();
  const canvas = document.querySelector("#scenario-chart");
  const chartData = document.querySelector("#scenario-chart-data");
  if (!canvas || !chartData) return;
  const context = canvas.getContext("2d");
  if (context) {
    const data = JSON.parse(chartData.textContent);
    const selected = Number(canvas.dataset.period) - 1;
    const periods = data.fixed.length;
    const values = Object.values(data).flat().map((minor) => minor / 100);
    const minimum = Math.min(...values);
    const maximum = Math.max(...values);
    const tick = Math.max(5, Math.ceil((maximum - minimum) / 20) * 5);
    const lower = Math.max(0, Math.floor(minimum / tick) * tick - tick);
    const upper = Math.ceil(maximum / tick) * tick + tick;
    const ticks = new Intl.NumberFormat("uk-UA");
    const styles = {
      full: { color: "#dfb58a", dash: [], width: 3, marker: "circle" },
      raw: { color: "#a4bbc8", dash: [2, 5], width: 2, marker: "square" },
      fixed: { color: "#c4b9aa", dash: [8, 6], width: 1.8 },
      comparison: { color: "#a9d6c1", dash: [9, 4], width: 2.8, marker: "square" },
    };

    function draw() {
      const { width, height } = canvas.getBoundingClientRect();
      if (!width || !height) return;
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      context.clearRect(0, 0, width, height);

      const left = 44;
      const top = 23;
      const bottom = height - 31;
      const right = width - 18;
      const spacing = (right - left) / (periods - 1);
      const x = (index) => left + index * spacing;
      const y = (price) => bottom - ((price - lower) / (upper - lower)) * (bottom - top);
      context.fillStyle = "#2b2824";
      const bandWidth = Math.min(42, spacing * 0.7);
      context.fillRect(x(selected) - bandWidth / 2, top, bandWidth, bottom - top);

      context.font = "12px system-ui, sans-serif";
      context.fillStyle = "#c4b9aa";
      context.textAlign = "left";
      context.fillText("Ціна, грн", 0, 13);
      context.strokeStyle = "#484139";
      context.lineWidth = 1;
      context.textAlign = "right";
      for (let price = lower; price <= upper; price += tick) {
        context.beginPath();
        context.moveTo(left, y(price));
        context.lineTo(right, y(price));
        context.stroke();
        context.fillText(ticks.format(price), left - 7, y(price) + 4);
      }
      context.textAlign = "center";
      for (let index = 0; index < periods; index++) {
        context.fillText(ticks.format(index + 1), x(index), bottom + 19);
      }

      for (const [name, style] of Object.entries(styles)) {
        const series = data[name];
        if (!series) continue;
        context.strokeStyle = context.fillStyle = style.color;
        context.lineWidth = style.width;
        context.setLineDash(style.dash);
        context.beginPath();
        series.forEach((minor, index) => {
          if (index === 0) context.moveTo(x(index), y(minor / 100));
          else context.lineTo(x(index), y(minor / 100));
        });
        context.stroke();
        context.setLineDash([]);
        series.forEach((minor, index) => {
          const pointX = x(index);
          const pointY = y(minor / 100);
          if (style.marker === "circle") {
            context.beginPath();
            context.arc(pointX, pointY, 3.2, 0, Math.PI * 2);
            context.fill();
          } else if (style.marker === "square") {
            context.fillRect(pointX - 2, pointY - 2, 4, 4);
          }
        });
      }
    }

    canvas.closest("figure").hidden = false;
    draw();
    if (typeof ResizeObserver === "function") {
      scenarioChartObserver = new ResizeObserver(draw);
      scenarioChartObserver.observe(canvas);
    }
  }
}

function enableScenarioPreview() {
  const presets = document.querySelector("#scenario-preset");
  const form = document.querySelector("#scenario-edit");
  if (!presets || !form) return;

  const live = form.querySelector("#scenario-live");
  const feedback = form.querySelectorAll("#scenario-observation-error, #scenario-weight-error");
  const reset = form.querySelector("#scenario-reset");
  const requestError = form.querySelector("#scenario-request-error");
  const parameters = [...form.querySelectorAll("[data-scenario-parameter]")];
  let timer;
  let request;

  function cancelPreview() {
    clearTimeout(timer);
    request?.abort();
    request = null;
  }

  async function refresh(submitted = false) {
    const url = new URL(form.action);
    url.search = new URLSearchParams(new FormData(form)).toString();
    const current = new AbortController();
    request = current;

    try {
      const response = await fetch(url, { signal: current.signal });
      if (!response.ok && response.status !== 422) throw new Error("Scenario request failed");
      const html = await response.text();
      if (request !== current) return;
      const documentFragment = new DOMParser().parseFromString(html, "text/html");
      const results = documentFragment.querySelector(".scenario-results");
      if (!results) throw new Error("Scenario results are missing");

      document.querySelector(".scenario-results").replaceWith(results);
      for (const message of feedback) {
        const nextMessage = documentFragment.getElementById(message.id);
        message.textContent = nextMessage.textContent;
        message.hidden = nextMessage.hidden;
      }
      const nextReset = documentFragment.querySelector("#scenario-reset");
      reset.hidden = nextReset.hidden;
      reset.href = nextReset.href;
      live.textContent = response.ok ? "Ціни перераховано." : "";
      if (response.ok) history.replaceState(null, "", url);
      showScenarioChart();
    } catch (error) {
      if (request !== current) return;
      if (submitted) {
        window.location.assign(url);
      } else {
        live.textContent = "";
        requestError.hidden = false;
      }
    } finally {
      if (request === current) request = null;
    }
  }

  presets.addEventListener("change", () => {
    cancelPreview();
    presets.requestSubmit();
  });

  presets.addEventListener("formdata", (event) => {
    if (parameters.every((field) => field.validity.valid)) {
      for (const field of parameters) event.formData.set(field.name, field.value);
    }
  });

  form.addEventListener("input", () => {
    cancelPreview();
    requestError.hidden = true;
    if (!form.checkValidity()) {
      live.textContent = "Заповни всі поля цілими числами в допустимих межах.";
      return;
    }
    live.textContent = "Перераховуємо ціну…";
    timer = setTimeout(refresh, 300);
  });

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    cancelPreview();
    requestError.hidden = true;
    live.textContent = "Перераховуємо ціну…";
    refresh(true);
  });
}

showScenarioChart();
enableScenarioPreview();

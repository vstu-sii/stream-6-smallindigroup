const routes = "/api/v1/batches";
const upload = document.querySelector("#upload");
const input = document.querySelector("#csv");
const form = document.querySelector("#upload-form");
const fileStatus = document.querySelector("#file-status");
const preview = document.querySelector("#preview");
const confirm = document.querySelector("#confirm");
const batch = document.querySelector("#batch");
const start = document.querySelector("#start");
const refresh = document.querySelector("#refresh");
const batchStatus = document.querySelector("#batch-status");
const report = document.querySelector("#report");
const platforms = { wildberries: "Wildberries", ozon: "Ozon", yandex_market: "Яндекс Маркет" };
const severity = { critical: "Критический", high: "Высокий", medium: "Средний", low: "Низкий" };
const owners = { seller: "Продавец", marketplace: "Площадка" };
const errors = {
  MODEL_NOT_CONFIGURED: "Укажите адрес сервиса модели в AI_API_URL.",
  MODEL_TIMEOUT: "Истекло время анализа.",
  MODEL_UNAVAILABLE: "Сервис модели недоступен.",
  WORKER_TIMEOUT: "Воркер не завершил задание в отведённое время.",
  BUDGET_EXHAUSTED: "Достигнут предел расходов на анализ.",
  INVALID_EVIDENCE: "Часть цитат не совпала с исходными отзывами.",
  INVALID_MODEL_OUTPUT: "Ответ модели не прошёл проверку формата.",
  NEEDS_REVIEW: "Часть отзывов требует ручной проверки.",
};
let batchId = new URLSearchParams(location.search).get("batch");
let selection = null;
let checkNumber = 0;
let timer;

function node(tag, value, className) {
  const element = document.createElement(tag);
  element.textContent = value;
  if (className) element.className = className;
  return element;
}

async function request(path, options) {
  const response = await fetch(routes + path, options);
  const data = await response.json();
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "Запрос не выполнен.");
  }
  return data;
}

function showStatus(element, message, error = false) {
  element.textContent = message;
  element.classList.toggle("error-text", error);
}

function renderList(selector, values) {
  document.querySelector(selector).replaceChildren(...values.map((text) => node("li", text)));
}

input.addEventListener("change", async () => {
  const current = ++checkNumber;
  selection = null;
  preview.hidden = true;
  const file = input.files[0];
  if (!file) {
    showStatus(fileStatus, "Выберите CSV с отзывами.");
    return;
  }
  showStatus(fileStatus, "Проверяем строки CSV…");
  try {
    if (!file.name.toLowerCase().endsWith(".csv")) throw new Error("Выберите файл .csv.");
    const result = await request("/validate", {
      method: "POST", headers: { "Content-Type": "text/csv" }, body: file,
    });
    if (current !== checkNumber) return;
    selection = { file, key: crypto.randomUUID() };
    showStatus(fileStatus, file.name);
    document.querySelector("#preview-summary").textContent =
      `Принято: ${result.accepted}. Строк с ошибками: ${result.rejected}.`;
    renderList("#preview-products", result.products.map(
      (row) => `${platforms[row.platform]} · ${row.product_id} · ${row.review_count}`,
    ));
    renderList("#row-errors", result.errors.map(
      (row) => `Строка ${row.line}. ${row.issues.join(" ")}`,
    ));
    confirm.disabled = result.accepted === 0;
    preview.hidden = false;
  } catch (error) {
    if (current === checkNumber) showStatus(fileStatus, error.message, true);
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selection || confirm.disabled) return;
  input.disabled = confirm.disabled = true;
  try {
    showStatus(fileStatus, "Сохраняем состав пакета…");
    const saved = await request("", {
      method: "POST",
      headers: { "Content-Type": "text/csv", "X-Confirmation-Key": selection.key },
      body: selection.file,
    });
    batchId = saved.batch_id;
    history.replaceState(null, "", `?batch=${encodeURIComponent(batchId)}`);
    await openBatch();
  } catch (error) {
    showStatus(fileStatus, error.message, true);
    input.disabled = confirm.disabled = false;
  }
});

async function openBatch() {
  upload.hidden = true;
  batch.hidden = false;
  document.querySelector("#batch-id").textContent = `Пакет № ${batchId}`;
  await update();
}

async function update() {
  clearTimeout(timer);
  refresh.hidden = true;
  start.hidden = true;
  try {
    const data = await request(`/${encodeURIComponent(batchId)}`);
    switch (data.status) {
      case "confirmed":
        showStatus(batchStatus, `Состав подтверждён. Отзывов: ${data.accepted}.`);
        start.hidden = false;
        break;
      case "queued":
      case "running":
        showStatus(batchStatus, data.status === "queued" ? "Пакет в очереди…" : "Разбираем отзывы…");
        timer = setTimeout(update, 1200);
        break;
      case "completed":
      case "partial": {
        const result = await request(`/${encodeURIComponent(batchId)}/report`);
        showStatus(batchStatus, result.incomplete
          ? `Неполный отчёт. Разобрано: ${result.analyzed}. Не разобрано: ${result.unanalyzed}. ${errors[result.error_code] ?? ""}`
          : `Разбор завершён. Разобрано отзывов: ${result.analyzed}.`);
        renderReport(result);
        break;
      }
      case "failed":
        showStatus(batchStatus, `Разбор не завершён. Не разобрано: ${data.unanalyzed}. ${errors[data.error_code] ?? "Сервис не смог обработать пакет."}`, true);
        break;
      default:
        throw new Error("Получено неизвестное состояние пакета.");
    }
  } catch (error) {
    showStatus(batchStatus, error.message, true);
    refresh.hidden = false;
  }
}

start.addEventListener("click", async () => {
  start.disabled = true;
  try {
    await request(`/${encodeURIComponent(batchId)}/start`, { method: "POST" });
    await update();
  } catch (error) {
    showStatus(batchStatus, error.message, true);
  } finally {
    start.disabled = false;
  }
});
refresh.addEventListener("click", update);

function renderReport(data) {
  const entries = [];
  const products = new Map(data.products.map((row) => [JSON.stringify([row.platform, row.product_id]), row]));
  entries.push(node("h2", "Товары в пакете", "report-section"));
  const summary = node("ul", "", "card detail");
  for (const product of data.products) {
    const item = node("li", `${platforms[product.platform]} · ${product.product_id} · отзывов ${product.review_count} · помечено ${product.flagged_review_count}`);
    if (product.flagged_reviews?.length) {
      const details = node("details", "");
      details.append(node("summary", "Показать помеченные отзывы"));
      for (const row of product.flagged_reviews) {
        details.append(node("p", `${row.review_id} · ${row.source_text}`, "quote-source"));
      }
      item.append(details);
    }
    summary.append(item);
  }
  entries.push(summary, node("h2", "Проблемы по приоритету", "report-section"));
  for (const [platform, productId, code] of data.top) {
    const product = products.get(JSON.stringify([platform, productId]));
    const group = product.groups.find((value) => value.code === code);
    const article = node("article", "", "card report-card");
    const percent = new Intl.NumberFormat("ru", { style: "percent", maximumFractionDigits: 1 }).format(group.review_share);
    const pill = { critical: "severity-critical", high: "high", medium: "medium", low: "low" }[group.severity];
    article.append(
      node("span", severity[group.severity], `pill ${pill}`),
      node("h3", group.title),
      node("p", `${platforms[platform]} · ${productId} · ${group.review_count} из ${product.review_count} · ${percent}`, "product-meta"),
      node("p", `Зона ответственности — ${owners[group.owner] ?? "не определена"}.`),
      node("p", group.recommendation),
    );
    const details = node("details", "");
    details.append(node("summary", "Цитаты и исходные отзывы"));
    for (const quote of group.evidence) {
      details.append(
        node("p", quote.review_id),
        node("blockquote", quote.text, "quote"),
        node("p", quote.source_text, "quote-source"),
      );
    }
    article.append(details);
    entries.push(article);
  }
  if (!data.top.length) {
    entries.push(node("p", data.incomplete
      ? "В разобранных отзывах проблемы не найдены."
      : "В пакете не найдено проблем."));
  }
  report.replaceChildren(...entries);
  report.hidden = false;
}

if (batchId) openBatch();

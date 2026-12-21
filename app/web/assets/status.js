const statusMessage = document.querySelector("#api-status");
const refreshButton = document.querySelector("#refresh-status");

async function checkStatus() {
  refreshButton.disabled = true;
  statusMessage.textContent = "Перевіряємо доступність API…";
  statusMessage.dataset.state = "pending";

  try {
    const response = await fetch("api/v1/health", {
      cache: "no-store",
      signal: AbortSignal.timeout(4000),
    });
    if (!response.ok || (await response.json()).status !== "ok") {
      throw new Error("Unexpected health response");
    }
    statusMessage.textContent = "API працює";
    statusMessage.dataset.state = "ready";
  } catch {
    statusMessage.textContent = "API недоступний";
    statusMessage.dataset.state = "unavailable";
  } finally {
    refreshButton.disabled = false;
  }
}

refreshButton.addEventListener("click", checkStatus);
checkStatus();


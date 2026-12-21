const player = document.querySelector("video[data-watch-slug]");

if (player) {
  const maxSessionMs = 24 * 60 * 60 * 1000;
  const reportIntervalMs = 5000;
  let session = null;
  let phase = "idle";
  let since = performance.now();
  let canReport = true;

  function accountForElapsedTime() {
    const now = performance.now();
    if (session) {
      const available = maxSessionMs - session.watched - session.stalled;
      const elapsed = Math.min(now - since, available);
      if (phase === "playing") session.watched += elapsed;
      if (phase === "buffering") session.stalled += elapsed;
    }
    since = now;
  }

  function transition(next) {
    accountForElapsedTime();
    phase = next;
  }

  function beginPlaying() {
    if (!session) {
      const bytes = crypto.getRandomValues(new Uint8Array(16));
      bytes[6] = (bytes[6] & 15) | 64;
      bytes[8] = (bytes[8] & 63) | 128;
      const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
      const id = `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
      session = { id, watched: 0, stalled: 0, sentWatched: 0, sentStalled: 0 };
    }
    transition("playing");
  }

  function flush() {
    accountForElapsedTime();
    if (!session || !canReport) return;
    const record = session;
    const watched = Math.floor(record.watched);
    const stalled = Math.floor(record.stalled);
    if (!watched || (watched === record.sentWatched && stalled === record.sentStalled)) return;

    fetch(player.dataset.watchEndpoint + record.id, {
      method: "PUT",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Watch-Account": player.dataset.watchAccount },
      keepalive: true,
      body: JSON.stringify({ video_slug: player.dataset.watchSlug, watched_ms: watched, stalled_ms: stalled }),
    }).then((response) => {
      if ([401, 403, 409].includes(response.status)) canReport = false;
      if (response.ok) {
        record.sentWatched = Math.max(record.sentWatched, watched);
        record.sentStalled = Math.max(record.sentStalled, stalled);
      }
    }).catch(() => {
      // The next report retries the cumulative snapshot while the page is open.
    });
  }

  function stopCounting() {
    transition("idle");
    flush();
  }

  player.addEventListener("playing", beginPlaying);
  player.addEventListener("waiting", () => {
    if (session && !player.paused && !player.seeking && !player.ended) transition("buffering");
  });
  player.addEventListener("seeking", () => transition("idle"));
  function resumeIfPlaying() {
    if (!player.paused && !player.seeking && !player.ended && player.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA) {
      beginPlaying();
    }
  }
  player.addEventListener("seeked", resumeIfPlaying);
  player.addEventListener("pause", stopCounting);
  for (const event of ["ended", "error", "emptied"]) {
    player.addEventListener(event, () => {
      stopCounting();
      session = null;
    });
  }
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") flush();
  });
  window.addEventListener("pagehide", stopCounting);
  window.addEventListener("pageshow", resumeIfPlaying);
  setInterval(flush, reportIntervalMs);
}

(function () {
  const el = document.querySelector("[data-dwell-post-id]");
  if (!el) return;
  const postId = el.dataset.dwellPostId;
  const beaconUrl = el.dataset.dwellBeaconUrl;
  const csrfToken = el.dataset.csrfToken;
  let activeMs = 0;
  let lastTick = null;
  let visible = document.visibilityState === "visible";
  let intersecting = false;
  let idleTimer = null;

  function isActive() {
    return visible && intersecting;
  }
  function resetIdle() {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => {
      lastTick = null;
    }, 30000);
  }
  document.addEventListener("mousemove", resetIdle);
  document.addEventListener("keydown", resetIdle);
  document.addEventListener("scroll", resetIdle, { passive: true });
  document.addEventListener("visibilitychange", () => {
    visible = document.visibilityState === "visible";
    if (visible) lastTick = Date.now();
  });
  lastTick = Date.now();
  if ("IntersectionObserver" in window) {
    const obs = new IntersectionObserver(
      (entries) => {
        intersecting = entries[0].isIntersecting && entries[0].intersectionRatio >= 0.5;
        if (isActive()) lastTick = Date.now();
      },
      { threshold: 0.5 }
    );
    const article = document.querySelector("article");
    if (article) obs.observe(article);
  } else {
    intersecting = true;
  }
  setInterval(() => {
    if (isActive() && lastTick) {
      activeMs += Date.now() - lastTick;
      lastTick = Date.now();
    } else {
      lastTick = isActive() ? Date.now() : null;
    }
  }, 1000);
  let lastSent = 0;
  function send() {
    if (activeMs - lastSent < 5000) return;
    lastSent = activeMs;
    fetch(beaconUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
      body: JSON.stringify({ dwell: Math.floor(activeMs / 1000) }),
    });
  }
  setInterval(() => {
    if (isActive()) send();
  }, 15000);
  window.addEventListener("pagehide", () => {
    navigator.sendBeacon(beaconUrl, JSON.stringify({ dwell: Math.floor(activeMs / 1000) }));
  });
})();

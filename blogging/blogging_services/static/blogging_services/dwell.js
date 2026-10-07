/**
 * Dwell-time tracker for post detail pages.
 *
 * Usage in template:
 *   <article
 *     x-data="dwellTracker('{% url ... %}', '{{ csrf_token }}')"
 *     x-init="init()"
 *   >
 *
 * Counts milliseconds while the article is at least half-visible, the tab
 * is focused, and the reader is not idle. Posts the count as JSON seconds
 * to the beacon URL every SEND_INTERVAL_MS and once on pagehide.
 */

const DWELL_IDLE_TIMEOUT_MS = 30_000;
const DWELL_TICK_MS = 1_000;
const DWELL_SEND_INTERVAL_MS = 15_000;
const DWELL_MIN_SEND_DELTA_MS = 5_000;
const DWELL_VISIBILITY_THRESHOLD = 0.5;

function dwellTracker(beaconUrl, csrfToken) {
  return {
    activeMs: 0,
    lastSentMs: 0,
    lastTick: null,
    visible: true,
    intersecting: false,
    isIdle: false,
    idleTimer: null,
    observer: null,
    intervalIds: [],
    boundHandlers: {},

    get dwellSeconds() {
      return Math.floor(this.activeMs / 1000);
    },

    get isActive() {
      return this.visible && this.intersecting && !this.isIdle;
    },

    init() {
      if (!beaconUrl) return;

      this.visible = document.visibilityState === "visible";
      this.lastTick = Date.now();
      this.resetIdle();

      this.boundHandlers.resetIdle = () => this.resetIdle();
      this.boundHandlers.visibilityChange = () => {
        this.visible = document.visibilityState === "visible";
        if (this.visible) this.lastTick = Date.now();
      };

      ["pointerdown", "keydown"].forEach((eventName) =>
        document.addEventListener(eventName, this.boundHandlers.resetIdle)
      );
      document.addEventListener("scroll", this.boundHandlers.resetIdle, {
        passive: true,
      });
      document.addEventListener(
        "visibilitychange",
        this.boundHandlers.visibilityChange
      );

      if ("IntersectionObserver" in window) {
        this.observer = new IntersectionObserver(
          (entries) => {
            const entry = entries[0];
            this.intersecting =
              entry.isIntersecting &&
              entry.intersectionRatio >= DWELL_VISIBILITY_THRESHOLD;
            if (this.isActive) this.lastTick = Date.now();
          },
          { threshold: DWELL_VISIBILITY_THRESHOLD }
        );
        this.observer.observe(this.$el);
      } else {
        this.intersecting = true;
      }

      this.intervalIds.push(setInterval(() => this.tick(), DWELL_TICK_MS));
      this.intervalIds.push(
        setInterval(() => {
          if (this.isActive) this.send(false);
        }, DWELL_SEND_INTERVAL_MS)
      );
      this.boundHandlers.pageHide = () => this.send(true);
      window.addEventListener("pagehide", this.boundHandlers.pageHide);
    },

    destroy() {
      this.intervalIds.forEach((intervalId) => clearInterval(intervalId));
      this.intervalIds = [];
      clearTimeout(this.idleTimer);

      if (this.observer) {
        this.observer.disconnect();
        this.observer = null;
      }

      ["pointerdown", "keydown"].forEach((eventName) =>
        document.removeEventListener(eventName, this.boundHandlers.resetIdle)
      );
      document.removeEventListener("scroll", this.boundHandlers.resetIdle);
      document.removeEventListener(
        "visibilitychange",
        this.boundHandlers.visibilityChange
      );
      window.removeEventListener("pagehide", this.boundHandlers.pageHide);
      this.boundHandlers = {};
    },

    resetIdle() {
      if (this.isIdle) {
        this.isIdle = false;
        this.lastTick = Date.now();
      }
      clearTimeout(this.idleTimer);
      this.idleTimer = setTimeout(() => {
        this.isIdle = true;
      }, DWELL_IDLE_TIMEOUT_MS);
    },

    tick() {
      const now = Date.now();
      if (this.isActive && this.lastTick) {
        this.activeMs += now - this.lastTick;
        this.lastTick = now;
      } else if (this.isActive) {
        this.lastTick = now;
      } else {
        this.lastTick = null;
      }
    },

    send(isFinal) {
      if (!isFinal && this.activeMs - this.lastSentMs < DWELL_MIN_SEND_DELTA_MS)
        return;
      this.lastSentMs = this.activeMs;
      fetch(beaconUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({ dwell: this.dwellSeconds }),
        ...(isFinal ? { keepalive: true } : {}),
      }).catch(() => {});
    },
  };
}

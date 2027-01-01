/*
 * Vision Gallery Card
 *
 * Bundled with the Vision GIFs integration and loaded via the frontend extra
 * module URL. Reads events from the official LLM Vision timeline API and shows
 * animated GIFs from a GIF key frame or from
 * media-source://media_source/local/<media_root>/gifs/<camera>.<keyframe>.gif,
 * otherwise the JPG key frame.
 * Fullscreen viewer with wheel/pinch zoom, drag pan and double-click reset.
 */

/**
 * @typedef {object} GalleryEvent
 * @property {string} [start]
 * @property {string} [camera_name]
 * @property {string} [key_frame]
 * @property {string} [title]
 * @property {string} [description]
 */

/**
 * @typedef {object} GalleryItem
 * @property {GalleryEvent} event
 * @property {string} base
 * @property {string} missingKey
 * @property {boolean} isGif
 * @property {string | null} fallback
 * @property {string | null} url
 */

/**
 * @typedef {object} GalleryConfig
 * @property {number} limit
 * @property {number} days
 * @property {string} header
 * @property {string[]} cameras
 * @property {string} media_root
 * @property {number | string | null} media_ratio
 * @property {boolean} show_title
 * @property {boolean} show_time
 * @property {boolean} show_camera
 * @property {boolean} show_description
 */

/**
 * @typedef {object} HassEntity
 * @property {{ friendly_name?: string }} attributes
 */

/**
 * @typedef {object} HomeAssistant
 * @property {(method: string, path: string) => Promise<{ events?: GalleryEvent[] } | null>} callApi
 * @property {(message: { type: string, media_content_id: string, expires: number }) => Promise<{ url?: string } | null>} callWS
 * @property {Record<string, HassEntity>} states
 */

/**
 * @typedef {object} CustomCardEntry
 * @property {string} type
 * @property {string} name
 * @property {string} description
 * @property {boolean} preview
 */

const MEDIA_ROOT = "media-source://media_source/local/";
const DEFAULT_MEDIA_ROOT = "vision_gifs";
const MEDIA_URL_TTL_SECONDS = 9000;
const RESOLVE_TTL_MS = MEDIA_URL_TTL_SECONDS * 1000;
const RESOLVE_CACHE_SKEW_MS = 60000;
const GIF_MISSING_TTL_MS = 15000;
const SAFE_SEGMENT = /^[A-Za-z0-9._-]+$/;
/** @type {GalleryConfig} */
const DEFAULT_CONFIG = {
  limit: 8,
  days: 7,
  header: "AI Analysis",
  cameras: [],
  media_root: DEFAULT_MEDIA_ROOT,
  media_ratio: null,
  show_title: true,
  show_time: true,
  show_camera: true,
  show_description: true,
};

/**
 * @param {string} value
 * @returns {boolean}
 */
const isSafeSegment = (value) =>
  SAFE_SEGMENT.test(value) && value !== "." && value !== "..";

/**
 * @param {string} [start]
 * @param {Intl.DateTimeFormatOptions} [options]
 * @returns {string}
 */
const formatEventTime = (start, options) => {
  const when = new Date(start || "");
  if (Number.isNaN(when.getTime())) return "";
  return options ? when.toLocaleString(undefined, options) : when.toLocaleString();
};

/**
 * @param {HomeAssistant | undefined} hass
 * @param {GalleryEvent} event
 * @returns {string}
 */
const cameraDisplayName = (hass, event) => {
  const entity = hass && event.camera_name ? hass.states[event.camera_name] : undefined;
  return entity
    ? entity.attributes.friendly_name || event.camera_name || ""
    : event.camera_name || "";
};

class VisionGalleryCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    /** @type {HomeAssistant | undefined} */
    this._hass = undefined;
    /** @type {GalleryEvent[]} */
    this._events = [];
    /** @type {Map<string, { url: string, expiresAt: number }>} */
    this._resolved = new Map();
    /** @type {Map<string, number>} */
    this._gifMissing = new Map();
    this._busy = false;
    /** @type {ReturnType<typeof setInterval> | null} */
    this._timer = null;
    this._zoom = 1;
    this._tx = 0;
    this._ty = 0;
    /** @type {Map<number, { x: number, y: number }>} */
    this._pointers = new Map();
    /** @type {{ dist: number, zoom: number } | null} */
    this._pinchStart = null;
    /** @type {{ x: number, y: number, tx: number, ty: number } | null} */
    this._panStart = null;
    /** @type {EventTarget | null} */
    this._downTarget = null;
    /** @type {{ x: number, y: number } | null} */
    this._downAt = null;
    this._pinched = false;
    this._historyPushed = false;
    /** @param {KeyboardEvent} ev */
    this._onKeyDown = (ev) => {
      if (ev.key === "Escape") this._close();
    };
    this._onPopState = () => {
      this._historyPushed = false;
      this._hideViewer();
    };
  }

  static getStubConfig() {
    return {
      limit: DEFAULT_CONFIG.limit,
      days: DEFAULT_CONFIG.days,
      header: DEFAULT_CONFIG.header,
      cameras: [...DEFAULT_CONFIG.cameras],
    };
  }

  getCardSize() {
    return 4;
  }

  /** @param {Partial<GalleryConfig>} [config] */
  setConfig(config) {
    this.config = {
      ...DEFAULT_CONFIG,
      cameras: [...DEFAULT_CONFIG.cameras],
      ...(config || {}),
    };
    this._resolved.clear();
    this._gifMissing.clear();
    this._build();
  }

  connectedCallback() {
    this._build();
    if (!this._timer) {
      this._timer = setInterval(() => this._fetch(), 30000);
    }
  }

  disconnectedCallback() {
    if (this._timer) {
      clearInterval(this._timer);
      this._timer = null;
    }
    this._close();
  }

  /** @param {HomeAssistant} hass */
  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._fetch();
  }

  _build() {
    if (!this.config) return;
    if (!this._root) {
      this.shadowRoot.innerHTML = `
        <style>
          ha-card { padding: 12px; }
          .hdr { font-size: 1.15em; font-weight: 600; margin: 0 0 8px 4px; color: var(--primary-text-color); }
          .grid { display: grid; gap: 12px; }
          .ev { display: grid; grid-template-columns: minmax(160px, var(--media-col, 280px)) minmax(0, 1fr); gap: 12px; align-items: start; padding: 10px; border-radius: 14px; background: var(--secondary-background-color, #222); cursor: zoom-in; }
          @media (max-width: 600px) { .ev { grid-template-columns: 1fr; } }
          .ev .media { position: relative; border-radius: 10px; overflow: hidden; aspect-ratio: 16 / 9; background: #000; }
          .ev .media img { width: 100%; height: 100%; object-fit: cover; display: block; }
          .ev .badge { position: absolute; top: 6px; right: 6px; background: rgba(0,0,0,.55); color: #fff; border-radius: 8px; padding: 1px 6px; font-size: 10px; }
          .ev .info { min-width: 0; display: flex; flex-direction: column; gap: 4px; }
          .ev .title { font-size: 15px; font-weight: 600; color: var(--primary-text-color); line-height: 1.25; }
          .ev .meta { font-size: 12px; color: var(--secondary-text-color); }
          .ev .desc { font-size: 13px; color: var(--primary-text-color); line-height: 1.4; white-space: pre-wrap; }
          .empty { color: var(--secondary-text-color); padding: 12px 4px; }
          .viewer { position: fixed; inset: 0; background: rgba(0,0,0,.93); z-index: 9999; display: flex; flex-direction: column; }
          .viewer[hidden] { display: none; }
          .vbar { display: flex; align-items: center; gap: 8px; padding: calc(8px + env(safe-area-inset-top)) calc(10px + env(safe-area-inset-right)) 8px calc(10px + env(safe-area-inset-left)); color: #fff; }
          .vtitle { font-weight: 600; font-size: 14px; }
          .vmeta { font-size: 12px; opacity: .75; margin-left: 4px; }
          .vspace { flex: 1; }
          .vbtns { display: flex; gap: 6px; }
          .vbtns button, .vbtns a { background: rgba(255,255,255,.14); color: #fff; border: 0; border-radius: 8px; width: 34px; height: 34px; font-size: 18px; line-height: 1; cursor: pointer; text-decoration: none; display: flex; align-items: center; justify-content: center; }
          .vstage { flex: 1; overflow: hidden; display: flex; align-items: center; justify-content: center; touch-action: none; }
          .vstage img { max-width: 100%; max-height: 100%; transform-origin: center center; user-select: none; -webkit-user-drag: none; }
          .vsum { color: #ddd; font-size: 13px; line-height: 1.4; padding: 0 12px 10px; max-height: 22vh; overflow: auto; white-space: pre-wrap; }
        </style>
        <ha-card>
          <div class="hdr"></div>
          <div class="grid"></div>
        </ha-card>
        <div class="viewer" hidden>
          <div class="vbar">
            <div class="vtitle"></div><div class="vmeta"></div><div class="vspace"></div>
            <div class="vbtns">
              <button data-act="in" title="Zoom +">+</button>
              <button data-act="out" title="Zoom -">−</button>
              <button data-act="reset" title="Reset">↺</button>
              <a data-act="download" download title="Download">⭳</a>
              <button data-act="close" title="Close">✕</button>
            </div>
          </div>
          <div class="vstage"><img alt="Event"></div>
          <div class="vsum"></div>
        </div>`;

      this._header = /** @type {HTMLElement} */ (this.shadowRoot.querySelector(".hdr"));
      this._grid = /** @type {HTMLElement} */ (this.shadowRoot.querySelector(".grid"));
      this._viewer = /** @type {HTMLElement} */ (this.shadowRoot.querySelector(".viewer"));
      this._vtitle = /** @type {HTMLElement} */ (this.shadowRoot.querySelector(".vtitle"));
      this._vmeta = /** @type {HTMLElement} */ (this.shadowRoot.querySelector(".vmeta"));
      this._vimg = /** @type {HTMLImageElement} */ (this.shadowRoot.querySelector(".vstage img"));
      this._vsum = /** @type {HTMLElement} */ (this.shadowRoot.querySelector(".vsum"));
      this._stage = /** @type {HTMLElement} */ (this.shadowRoot.querySelector(".vstage"));
      this._root = true;
      this._bindViewer();
    }
    this._header.textContent = this.config.header || "";
    this._header.style.display = this.config.header ? "" : "none";
    const rawRatio = this.config.media_ratio;
    const ratio =
      rawRatio === null || rawRatio === undefined || rawRatio === ""
        ? NaN
        : Number.parseFloat(String(rawRatio).replace("%", ""));
    this._grid.style.setProperty(
      "--media-col",
      Number.isFinite(ratio) ? Math.min(90, Math.max(10, ratio)) + "%" : "280px"
    );
  }

  async _fetch() {
    if (!this._hass || this._busy) return;
    this._busy = true;
    try {
      const params = new URLSearchParams();
      params.set("limit", String(this.config.limit));
      if (this.config.days) params.set("days", String(this.config.days));
      if (this.config.cameras && this.config.cameras.length) {
        params.set("cameras", this.config.cameras.join(","));
      }
      const response = await this._hass.callApi(
        "GET",
        "llmvision/timeline/events?" + params.toString()
      );
      const events = (response && response.events) || [];
      this._events = events.filter(
        (e) => !/keine aktivit|no activity/i.test(e.title || "")
      );
      await this._render();
    } catch (err) {
      console.error("vision-gallery-card: fetch failed", err);
    } finally {
      this._busy = false;
    }
  }

  async _render() {
    if (!this._grid) return;
    if (!this._events.length) {
      this._grid.innerHTML = '<div class="empty">No events found.</div>';
      return;
    }

    const mediaRoot = String(
      this.config.media_root || DEFAULT_MEDIA_ROOT
    ).replace(/^\/+|\/+$/g, "");
    const items = await Promise.all(
      this._events.map(async (event) => {
        const keyFrame = event.key_frame || "";
        const keyFrameIsGif = /\.gif(?:[?#].*)?$/i.test(keyFrame);
        const rawBase = keyFrame ? (keyFrame.split("/").pop() || "").replace(/\.[^.]+$/, "") : "";
        const base = isSafeSegment(rawBase) ? rawBase : "";
        const rawCameraSlug = String(event.camera_name || "").replace(/^camera\./, "");
        const cameraSlug = isSafeSegment(rawCameraSlug) ? rawCameraSlug : "";
        const missingKey = cameraSlug && base ? cameraSlug + "." + base : "";
        /** @type {string | null} */
        let fallback = null;
        /** @type {string | null} */
        let gifUrl = null;
        if (keyFrame) {
          fallback = await this._resolve(keyFrame.replace(/^\/media\//, ""));
        }
        if (keyFrameIsGif) {
          gifUrl = fallback;
        } else if (mediaRoot && missingKey) {
          const missingSince = this._gifMissing.get(missingKey);
          if (!missingSince || Date.now() - missingSince > GIF_MISSING_TTL_MS) {
            gifUrl = await this._resolve(
              mediaRoot + "/gifs/" + missingKey + ".gif"
            );
            if (!gifUrl) {
              this._gifMissing.set(missingKey, Date.now());
            }
          }
        }
        const isGif = Boolean(gifUrl);
        return {
          event,
          base,
          missingKey,
          isGif,
          fallback,
          url: gifUrl || fallback,
        };
      })
    );

    /** @type {Record<string, string>} */
    const escapes = {
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    };
    /**
     * @param {string} [s]
     * @returns {string}
     */
    const esc = (s) =>
      String(s || "").replace(/[&<>"']/g, (c) => escapes[c]);

    const showTitle = this.config.show_title !== false;
    const showTime = this.config.show_time !== false;
    const showCamera = this.config.show_camera !== false;
    const showDescription = this.config.show_description !== false;

    this._grid.innerHTML = "";
    for (const item of items) {
      const time = formatEventTime(item.event.start, {
        day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
      });
      const cameraName = cameraDisplayName(this._hass, item.event);
      const meta = [showTime ? time : "", showCamera ? cameraName : ""]
        .filter(Boolean)
        .join(" · ");
      const div = document.createElement("div");
      div.className = "ev";
      div.innerHTML = `
        <div class="media">
          ${item.url ? `<img loading="lazy" src="${esc(item.url)}" alt="">` : ""}
          ${item.isGif ? '<span class="badge">GIF</span>' : ""}
        </div>
        <div class="info">
          ${showTitle ? `<div class="title">${esc(item.event.title || "Event")}</div>` : ""}
          ${meta ? `<div class="meta">${esc(meta)}</div>` : ""}
          ${showDescription ? `<div class="desc">${esc(item.event.description || "No LLM description available.")}</div>` : ""}
        </div>`;
      const img = /** @type {HTMLImageElement | null} */ (div.querySelector("img"));
      if (img && item.isGif && item.fallback) {
        img.addEventListener("error", () => {
          if (img.dataset.fallback) return;
          img.dataset.fallback = "1";
          if (item.missingKey) {
            this._gifMissing.set(item.missingKey, Date.now());
          }
          item.url = item.fallback;
          item.isGif = false;
          img.src = item.fallback;
          const badge = div.querySelector(".badge");
          if (badge) badge.remove();
        });
      }
      div.addEventListener("click", () => this._open(item));
      this._grid.appendChild(div);
    }
  }

  /**
   * @param {string} localPath
   * @returns {Promise<string | null>}
   */
  async _resolve(localPath) {
    const cacheKey = localPath;
    const cached = this._resolved.get(cacheKey);
    if (cached && cached.expiresAt > Date.now()) return cached.url;
    /** @type {string | null} */
    let url = null;
    try {
      const result = await this._hass.callWS({
        type: "media_source/resolve_media",
        media_content_id: MEDIA_ROOT + localPath,
        expires: MEDIA_URL_TTL_SECONDS,
      });
      url = result && result.url ? result.url : null;
    } catch {
      // Media resolution failures fall back to the JPG key frame.
    }
    if (url) {
      this._resolved.set(cacheKey, {
        url,
        expiresAt: Date.now() + RESOLVE_TTL_MS - RESOLVE_CACHE_SKEW_MS,
      });
    } else {
      this._resolved.delete(cacheKey);
    }
    return url;
  }

  /** @param {GalleryItem} item */
  _open(item) {
    const showTitle = this.config.show_title !== false;
    const showTime = this.config.show_time !== false;
    const showCamera = this.config.show_camera !== false;
    const showDescription = this.config.show_description !== false;
    this._vtitle.textContent = showTitle ? item.event.title || "Event" : "";
    this._vtitle.style.display = showTitle ? "" : "none";
    const time = formatEventTime(item.event.start);
    const cameraName = cameraDisplayName(this._hass, item.event);
    const viewerMeta = [
      showTime ? time : "",
      showCamera ? cameraName : "",
      item.isGif ? "GIF" : "",
    ]
      .filter(Boolean)
      .join(" · ");
    this._vmeta.textContent = viewerMeta;
    this._vmeta.style.display = viewerMeta ? "" : "none";
    this._vsum.textContent = showDescription
      ? item.event.description || ""
      : "";
    this._vsum.style.display = showDescription ? "" : "none";
    this._vimg.src = item.url || "";
    const downloadLink = /** @type {HTMLAnchorElement} */ (
      this.shadowRoot.querySelector('[data-act="download"]')
    );
    if (item.url) {
      downloadLink.href = item.url;
      downloadLink.setAttribute(
        "download",
        (item.base || "vision") + (item.isGif ? ".gif" : ".jpg")
      );
    } else {
      downloadLink.removeAttribute("href");
      downloadLink.removeAttribute("download");
    }
    this._viewer.hidden = false;
    this._reset();
    window.addEventListener("keydown", this._onKeyDown);
    window.addEventListener("popstate", this._onPopState);
    if (!this._historyPushed) {
      this._historyPushed = true;
      history.pushState({ visionGalleryViewer: true }, "");
    }
  }

  _hideViewer() {
    if (!this._viewer) return;
    this._viewer.hidden = true;
    this._vimg.removeAttribute("src");
    window.removeEventListener("keydown", this._onKeyDown);
    window.removeEventListener("popstate", this._onPopState);
  }

  _close() {
    if (!this._viewer || this._viewer.hidden) return;
    this._hideViewer();
    if (this._historyPushed) {
      this._historyPushed = false;
      history.back();
    }
  }

  _reset() {
    this._zoom = 1;
    this._tx = 0;
    this._ty = 0;
    this._apply();
  }

  _clamp() {
    // Keep the image centered in the stage: never pan so far that an edge
    // moves inside the frame (otherwise it leaves the viewport).
    const stage = this._stage.getBoundingClientRect();
    const w = this._vimg.clientWidth;
    const h = this._vimg.clientHeight;
    if (!w || !h) return;
    const maxX = Math.max(0, (w * this._zoom - stage.width) / 2);
    const maxY = Math.max(0, (h * this._zoom - stage.height) / 2);
    this._tx = Math.min(maxX, Math.max(-maxX, this._tx));
    this._ty = Math.min(maxY, Math.max(-maxY, this._ty));
  }

  _apply() {
    this._clamp();
    this._vimg.style.transform =
      `translate(${this._tx}px, ${this._ty}px) scale(${this._zoom})`;
  }

  /**
   * @param {number} [cx]
   * @param {number} [cy]
   * @returns {{ x: number, y: number }}
   */
  _anchor(cx, cy) {
    // Offset of the anchor from the stage center in CSS pixels.
    if (cx == null || cy == null) return { x: 0, y: 0 };
    const rect = this._stage.getBoundingClientRect();
    return {
      x: cx - rect.left - rect.width / 2,
      y: cy - rect.top - rect.height / 2,
    };
  }

  /**
   * @param {number} next
   * @param {number} [cx]
   * @param {number} [cy]
   */
  _zoomTo(next, cx, cy) {
    next = Math.min(8, Math.max(1, next));
    if (next === this._zoom) return;
    const p = this._anchor(cx, cy);
    const ratio = next / this._zoom;
    this._tx = p.x - ratio * (p.x - this._tx);
    this._ty = p.y - ratio * (p.y - this._ty);
    this._zoom = next;
    if (this._zoom === 1) {
      this._tx = 0;
      this._ty = 0;
    }
    this._apply();
  }

  /**
   * @param {number} factor
   * @param {number} [cx]
   * @param {number} [cy]
   */
  _zoomBy(factor, cx, cy) {
    this._zoomTo(this._zoom * factor, cx, cy);
  }

  _bindViewer() {
    const buttons = /** @type {HTMLElement} */ (
      this.shadowRoot.querySelector(".vbtns")
    );
    /** @param {MouseEvent} ev */
    const onButtonClick = (ev) => {
      const target = /** @type {HTMLElement} */ (ev.target);
      const act = /** @type {HTMLElement | null} */ (
        target.closest("[data-act]")
      )?.dataset.act;
      if (act === "in") this._zoomBy(1.5);
      else if (act === "out") this._zoomBy(1 / 1.5);
      else if (act === "reset") this._reset();
      else if (act === "close") this._close();
    };
    buttons.addEventListener("click", onButtonClick);

    /** @param {MouseEvent} ev */
    const onDoubleClick = (ev) => {
      ev.preventDefault();
      this._reset();
    };
    this._viewer.addEventListener("dblclick", onDoubleClick);

    /** @param {WheelEvent} ev */
    const onWheel = (ev) => {
      ev.preventDefault();
      this._zoomBy(ev.deltaY < 0 ? 1.15 : 1 / 1.15, ev.clientX, ev.clientY);
    };
    this._stage.addEventListener("wheel", onWheel, { passive: false });

    /** @param {PointerEvent} ev */
    const onPointerDown = (ev) => {
      this._stage.setPointerCapture(ev.pointerId);
      this._downTarget = ev.target;
      this._downAt = { x: ev.clientX, y: ev.clientY };
      this._pointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      if (this._pointers.size === 2) {
        this._pinched = true;
        const pts = [...this._pointers.values()];
        this._pinchStart = {
          dist: Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y),
          zoom: this._zoom,
        };
        this._panStart = null;
      } else if (this._pointers.size === 1) {
        this._panStart = { x: ev.clientX, y: ev.clientY, tx: this._tx, ty: this._ty };
      }
    };
    this._stage.addEventListener("pointerdown", onPointerDown);

    /** @param {PointerEvent} ev */
    const onPointerMove = (ev) => {
      if (!this._pointers.has(ev.pointerId)) return;
      this._pointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });

      if (this._pointers.size === 2 && this._pinchStart) {
        const pts = [...this._pointers.values()];
        const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
        if (this._pinchStart.dist > 0) {
          const target = Math.min(
            8,
            Math.max(1, this._pinchStart.zoom * (dist / this._pinchStart.dist))
          );
          this._zoomTo(target, (pts[0].x + pts[1].x) / 2, (pts[0].y + pts[1].y) / 2);
        }
      } else if (this._panStart && this._zoom > 1) {
        this._tx = this._panStart.tx + (ev.clientX - this._panStart.x);
        this._ty = this._panStart.ty + (ev.clientY - this._panStart.y);
        this._apply();
      }
    };
    this._stage.addEventListener("pointermove", onPointerMove);

    /** @param {PointerEvent} ev */
    const release = (ev) => {
      this._pointers.delete(ev.pointerId);
      if (this._pointers.size < 2) this._pinchStart = null;
      if (this._pointers.size === 1) {
        this._panStart = { x: ev.clientX, y: ev.clientY, tx: this._tx, ty: this._ty };
      } else if (this._pointers.size === 0) {
        this._panStart = null;
      }
    };
    this._stage.addEventListener("pointerup", release);
    this._stage.addEventListener("pointercancel", release);
    this._stage.addEventListener("pointerleave", release);

    /** @param {PointerEvent} ev */
    const onPointerUp = (ev) => {
      const down = this._downAt;
      const onBackdrop = this._downTarget === this._stage;
      const wasPinched = this._pinched;
      this._downAt = null;
      this._downTarget = null;
      if (this._pointers.size === 0) this._pinched = false;
      if (
        this._pointers.size !== 0 ||
        wasPinched ||
        !onBackdrop ||
        this._zoom !== 1 ||
        !down
      ) {
        return;
      }
      if (Math.hypot(ev.clientX - down.x, ev.clientY - down.y) < 8) this._close();
    };
    this._stage.addEventListener("pointerup", onPointerUp);
    this._stage.addEventListener("pointercancel", () => {
      this._downAt = null;
      this._downTarget = null;
    });
  }
}

export { VisionGalleryCard };

customElements.define("vision-gallery-card", VisionGalleryCard);
/** @type {Window & { customCards?: CustomCardEntry[] }} */
const customCardsWindow = window;
customCardsWindow.customCards = customCardsWindow.customCards || [];
customCardsWindow.customCards.push({
  type: "vision-gallery-card",
  name: "Vision Gallery Card",
  description: "Bundled LLM Vision gallery with GIF support and zoom",
  preview: true,
});

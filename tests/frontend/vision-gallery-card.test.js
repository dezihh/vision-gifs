import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { VisionGalleryCard } from "../../custom_components/vision_gifs/frontend/vision-gallery-card.js";

/**
 * @param {ParentNode} root
 * @param {string} selector
 * @returns {HTMLElement}
 */
function el(root, selector) {
  const element = root.querySelector(selector);
  if (!(element instanceof HTMLElement)) {
    throw new Error(`Missing element: ${selector}`);
  }
  return element;
}

/**
 * @param {Partial<import("../../custom_components/vision_gifs/frontend/vision-gallery-card.js").GalleryConfig>} [config]
 * @returns {VisionGalleryCard}
 */
function makeCard(config = {}) {
  const card = /** @type {VisionGalleryCard} */ (
    document.createElement("vision-gallery-card")
  );
  card.setConfig(config);
  return card;
}

/**
 * @param {VisionGalleryCard} card
 * @param {Partial<import("../../custom_components/vision_gifs/frontend/vision-gallery-card.js").HomeAssistant>} [overrides]
 */
function setHass(card, overrides = {}) {
  card._hass = {
    callApi: vi.fn().mockResolvedValue({ events: [] }),
    callWS: vi.fn().mockResolvedValue(null),
    states: {},
    ...overrides,
  };
}

/**
 * @param {Partial<import("../../custom_components/vision_gifs/frontend/vision-gallery-card.js").GalleryEvent>} [overrides]
 * @returns {import("../../custom_components/vision_gifs/frontend/vision-gallery-card.js").GalleryEvent}
 */
function makeEvent(overrides = {}) {
  return {
    start: "2027-01-01T10:00:00Z",
    camera_name: "camera.front",
    key_frame: "",
    title: "Motion",
    description: "Description",
    ...overrides,
  };
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("config and layout", () => {
  it("provides stub config and card size", () => {
    const card = makeCard();
    expect(VisionGalleryCard.getStubConfig()).toEqual({
      limit: 8,
      days: 7,
      header: "AI Analysis",
      cameras: [],
    });
    expect(card.getCardSize()).toBe(4);
  });

  it.each([
    [undefined, "280px"],
    [null, "280px"],
    ["", "280px"],
    ["abc", "280px"],
    [40, "40%"],
    ["40%", "40%"],
    [5, "10%"],
    [95, "90%"],
    ["0", "10%"],
    [-5, "10%"],
    [100, "90%"],
  ])("maps media_ratio %j to --media-col %s", (media_ratio, expected) => {
    const card = makeCard(media_ratio === undefined ? {} : { media_ratio });
    const grid = el(card.shadowRoot, ".grid");
    expect(grid.style.getPropertyValue("--media-col")).toBe(expected);
  });

  it("renders the configured header and hides an empty header", () => {
    const card = makeCard({ header: "My events" });
    const header = el(card.shadowRoot, ".hdr");
    expect(header.textContent).toBe("My events");
    expect(header.style.display).toBe("");

    card.setConfig({ header: "" });
    expect(header.style.display).toBe("none");
  });
});

describe("timeline fetching", () => {
  it("requests timeline events with filters and drops no-activity entries", async () => {
    const card = makeCard({
      limit: 5,
      days: 3,
      cameras: ["camera.front", "camera.back"],
    });
    const callApi = vi.fn().mockResolvedValue({
      events: [
        makeEvent({ title: "Motion at front" }),
        makeEvent({ title: "No activity observed" }),
        makeEvent({ title: "Keine Aktivität beobachtet" }),
      ],
    });
    setHass(card, { callApi });

    await card._fetch();

    expect(callApi).toHaveBeenCalledTimes(1);
    const [method, path] = callApi.mock.calls[0];
    expect(method).toBe("GET");
    const url = new URL(path, "http://homeassistant.local");
    expect(url.pathname).toBe("/llmvision/timeline/events");
    expect(url.searchParams.get("limit")).toBe("5");
    expect(url.searchParams.get("days")).toBe("3");
    expect(url.searchParams.get("cameras")).toBe("camera.front,camera.back");
    expect(card._events.map((event) => event.title)).toEqual(["Motion at front"]);
    expect(card.shadowRoot.querySelectorAll(".ev")).toHaveLength(1);
  });

  it("omits empty optional filters and resets busy after errors", async () => {
    const card = makeCard({ limit: 2, days: 0, cameras: [] });
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    const callApi = vi
      .fn()
      .mockRejectedValueOnce(new Error("network"))
      .mockResolvedValueOnce({ events: [] });
    setHass(card, { callApi });

    await card._fetch();
    expect(consoleError).toHaveBeenCalled();
    expect(card._busy).toBe(false);
    expect(card._events).toEqual([]);

    await card._fetch();
    expect(el(card.shadowRoot, ".empty").textContent).toBe(
      "No events found."
    );
    const url = new URL(callApi.mock.calls[1][1], "http://homeassistant.local");
    expect(url.searchParams.get("limit")).toBe("2");
    expect(url.searchParams.get("days")).toBeNull();
    expect(url.searchParams.get("cameras")).toBeNull();
  });
});

describe("media resolution and rendering", () => {
  it("caches resolved media URLs for their TTL and retries after expiry", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2027-01-01T00:00:00Z"));
    const card = makeCard();
    const callWS = vi.fn().mockResolvedValue({ url: "http://ha/media/a.gif" });
    setHass(card, { callWS });

    expect(await card._resolve("vision_gifs/gifs/a.gif")).toBe(
      "http://ha/media/a.gif"
    );
    expect(await card._resolve("vision_gifs/gifs/a.gif")).toBe(
      "http://ha/media/a.gif"
    );
    expect(callWS).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(8939 * 1000);
    expect(await card._resolve("vision_gifs/gifs/a.gif")).toBe(
      "http://ha/media/a.gif"
    );
    expect(callWS).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(2 * 1000);
    expect(await card._resolve("vision_gifs/gifs/a.gif")).toBe(
      "http://ha/media/a.gif"
    );
    expect(callWS).toHaveBeenCalledTimes(2);
  });

  it("does not cache failed media resolutions", async () => {
    const card = makeCard();
    const callWS = vi
      .fn()
      .mockResolvedValueOnce(null)
      .mockResolvedValueOnce({ url: "http://ha/media/recovered.gif" });
    setHass(card, { callWS });

    expect(await card._resolve("vision_gifs/gifs/missing.gif")).toBeNull();
    expect(await card._resolve("vision_gifs/gifs/missing.gif")).toBe(
      "http://ha/media/recovered.gif"
    );
    expect(callWS).toHaveBeenCalledTimes(2);
  });

  it("renders GIF fallback, metadata and image-error fallback", async () => {
    const card = makeCard({ media_root: "vision_gifs" });
    const callWS = vi.fn(async ({ media_content_id }) => {
      if (media_content_id.endsWith("/gifs/front.abc.gif")) {
        return { url: "http://ha/media/gif.gif" };
      }
      if (media_content_id.endsWith("/llmvision/snapshots/abc.jpg")) {
        return { url: "http://ha/media/frame.jpg" };
      }
      return null;
    });
    setHass(card, {
      callWS,
      states: { "camera.front": { attributes: { friendly_name: "Front Door" } } },
    });
    card._events = [
      makeEvent({
        key_frame: "/media/llmvision/snapshots/abc.jpg",
        title: "Motion",
        description: "Person at door",
      }),
    ];

    await card._render();

    const ev = el(card.shadowRoot, ".ev");
    expect(ev).not.toBeNull();
    expect(ev.querySelector(".title").textContent).toBe("Motion");
    expect(ev.querySelector(".desc").textContent).toBe("Person at door");
    expect(ev.querySelector(".meta").textContent).toContain("Front Door");
    expect(ev.querySelector(".badge").textContent).toBe("GIF");
    const img = ev.querySelector(".media img");
    expect(img.getAttribute("src")).toBe("http://ha/media/gif.gif");
    expect(callWS).toHaveBeenCalledWith({
      type: "media_source/resolve_media",
      media_content_id:
        "media-source://media_source/local/vision_gifs/gifs/front.abc.gif",
      expires: 9000,
    });

    img.dispatchEvent(new Event("error"));
    expect(img.getAttribute("src")).toBe("http://ha/media/frame.jpg");
    expect(ev.querySelector(".badge")).toBeNull();
    expect(card._gifMissing.has("front.abc")).toBe(true);

    ev.click();
    const download = el(card.shadowRoot, '[data-act="download"]');
    expect(el(card.shadowRoot, ".vstage img").getAttribute("src")).toBe(
      "http://ha/media/frame.jpg"
    );
    expect(download.getAttribute("href")).toBe("http://ha/media/frame.jpg");
    expect(download.getAttribute("download")).toBe("abc.jpg");
  });

  it("uses a GIF key frame directly and skips the GIF fallback lookup", async () => {
    const card = makeCard();
    const callWS = vi
      .fn()
      .mockResolvedValue({ url: "http://ha/media/direct.gif" });
    setHass(card, { callWS });
    card._events = [
      makeEvent({
        key_frame: "/media/vision_gifs/gifs/front.abc.gif",
      }),
    ];

    await card._render();

    expect(callWS).toHaveBeenCalledTimes(1);
    expect(
      el(card.shadowRoot, ".media img").getAttribute("src")
    ).toBe("http://ha/media/direct.gif");
    expect(el(card.shadowRoot, ".badge").textContent).toBe("GIF");
  });

  it("retries a missing GIF only after the negative-cache TTL", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2027-01-01T00:00:00Z"));
    const card = makeCard();
    /** @type {string[]} */
    const calls = [];
    setHass(card, {
      callWS: vi.fn(async ({ media_content_id }) => {
        calls.push(media_content_id);
        if (media_content_id.endsWith(".jpg")) {
          return { url: "http://ha/media/frame.jpg" };
        }
        return null;
      }),
    });
    card._events = [
      makeEvent({ key_frame: "/media/llmvision/snapshots/abc.jpg" }),
    ];

    const gifCalls = () => calls.filter((value) => value.endsWith(".gif")).length;

    await card._render();
    expect(gifCalls()).toBe(1);

    await card._render();
    expect(gifCalls()).toBe(1);

    vi.advanceTimersByTime(15001);
    await card._render();
    expect(gifCalls()).toBe(2);
  });

  it("ignores unsafe camera and key-frame basename segments for fallback paths", async () => {
    const card = makeCard();
    const callWS = vi.fn().mockResolvedValue({ url: "http://ha/media/frame.jpg" });
    setHass(card, { callWS });
    card._events = [
      makeEvent({
        camera_name: "camera.../../evil",
        key_frame: "/media/vision_gifs/gifs/bad name.jpg",
      }),
    ];

    await card._render();

    expect(callWS).toHaveBeenCalledTimes(1);
    expect(callWS.mock.calls[0][0].media_content_id).toBe(
      "media-source://media_source/local/vision_gifs/gifs/bad name.jpg"
    );
    expect(callWS.mock.calls[0][0].media_content_id).not.toContain("../");
  });

  it("escapes user-controlled event fields before rendering them", async () => {
    const card = makeCard();
    setHass(card);
    const title = '<script>alert("title")</script>';
    const description = '<img src=x onerror="alert(1)"> & "quotes"';
    card._events = [makeEvent({ title, description })];

    await card._render();

    const grid = el(card.shadowRoot, ".grid");
    expect(grid.querySelector("script")).toBeNull();
    expect(grid.querySelector("img")).toBeNull();
    expect(grid.querySelector(".title").textContent).toBe(title);
    expect(grid.querySelector(".desc").textContent).toBe(description);
  });
});

describe("viewer", () => {
  beforeEach(() => {
    vi.spyOn(window.history, "pushState").mockImplementation(() => {});
    vi.spyOn(window.history, "back").mockImplementation(() => {});
  });

  it("opens, zooms, resets, downloads and closes an event", async () => {
    const card = makeCard();
    setHass(card, {
      callWS: vi.fn().mockResolvedValue({ url: "http://ha/media/abc.gif" }),
    });
    card._events = [
      makeEvent({
        key_frame: "/media/vision_gifs/gifs/front.abc.gif",
        title: "Motion",
        description: "Person at door",
      }),
    ];
    await card._render();

    el(card.shadowRoot, ".ev").click();

    const viewer = el(card.shadowRoot, ".viewer");
    const vimg = el(card.shadowRoot, ".vstage img");
    const download = el(card.shadowRoot, '[data-act="download"]');
    expect(viewer.hidden).toBe(false);
    expect(el(card.shadowRoot, ".vtitle").textContent).toBe("Motion");
    expect(el(card.shadowRoot, ".vsum").textContent).toBe(
      "Person at door"
    );
    expect(vimg.getAttribute("src")).toBe("http://ha/media/abc.gif");
    expect(download.getAttribute("href")).toBe("http://ha/media/abc.gif");
    expect(download.getAttribute("download")).toBe("front.abc.gif");

    el(card.shadowRoot, '[data-act="in"]').click();
    expect(card._zoom).toBe(1.5);
    expect(vimg.style.transform).toContain("scale(1.5)");

    el(card.shadowRoot, '[data-act="reset"]').click();
    expect(card._zoom).toBe(1);
    expect(vimg.style.transform).toContain("scale(1)");

    el(card.shadowRoot, '[data-act="close"]').click();
    expect(viewer.hidden).toBe(true);
    expect(window.history.back).toHaveBeenCalled();
  });

  it("closes the viewer with Escape", async () => {
    const card = makeCard();
    setHass(card);
    card._events = [makeEvent({ key_frame: "" })];
    await card._render();

    el(card.shadowRoot, ".ev").click();
    expect(el(card.shadowRoot, ".viewer").hidden).toBe(false);

    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    expect(el(card.shadowRoot, ".viewer").hidden).toBe(true);
  });
});

describe("visibility options", () => {
  beforeEach(() => {
    vi.spyOn(window.history, "pushState").mockImplementation(() => {});
    vi.spyOn(window.history, "back").mockImplementation(() => {});
  });

  /**
   * @param {Partial<import("../../custom_components/vision_gifs/frontend/vision-gallery-card.js").GalleryConfig>} [config]
   * @param {Partial<import("../../custom_components/vision_gifs/frontend/vision-gallery-card.js").GalleryEvent>} [event]
   */
  async function renderEvent(config = {}, event = {}) {
    const card = makeCard(config);
    setHass(card, {
      callWS: vi.fn().mockResolvedValue({ url: "http://ha/media/abc.gif" }),
      states: { "camera.front": { attributes: { friendly_name: "Front Door" } } },
    });
    card._events = [
      makeEvent({
        key_frame: "/media/vision_gifs/gifs/front.abc.gif",
        title: "Motion",
        description: "Person at door",
        ...event,
      }),
    ];
    await card._render();
    return card;
  }

  it("renders all elements by default", async () => {
    const card = await renderEvent();
    const ev = el(card.shadowRoot, ".ev");
    expect(el(ev, ".title").textContent).toBe("Motion");
    expect(el(ev, ".meta").textContent).toContain("Front Door");
    expect(el(ev, ".meta").textContent).not.toBe("Front Door");
    expect(el(ev, ".desc").textContent).toBe("Person at door");

    ev.click();
    expect(el(card.shadowRoot, ".vtitle").textContent).toBe("Motion");
    expect(el(card.shadowRoot, ".vmeta").textContent).toContain("Front Door");
    expect(el(card.shadowRoot, ".vmeta").textContent).toContain("GIF");
    expect(el(card.shadowRoot, ".vsum").textContent).toBe("Person at door");
  });

  it("hides the list title only when show_title is false", async () => {
    const card = await renderEvent({ show_title: false });
    const ev = el(card.shadowRoot, ".ev");
    expect(ev.querySelector(".title")).toBeNull();
    expect(el(ev, ".meta").textContent).toContain("Front Door");
    expect(el(ev, ".desc").textContent).toBe("Person at door");
  });

  it("keeps the title when show_title is true", async () => {
    const card = await renderEvent({ show_title: true });
    expect(el(el(card.shadowRoot, ".ev"), ".title").textContent).toBe("Motion");
  });

  it("hides the fallback title when show_title is false and title is empty", async () => {
    const card = await renderEvent({ show_title: false }, { title: "" });
    const ev = el(card.shadowRoot, ".ev");
    expect(ev.querySelector(".title")).toBeNull();
    expect(ev.innerHTML).not.toContain(">Event<");
  });

  it("hides only the time when show_time is false", async () => {
    const card = await renderEvent({ show_time: false });
    const ev = el(card.shadowRoot, ".ev");
    expect(el(ev, ".meta").textContent).toBe("Front Door");
    expect(el(ev, ".title").textContent).toBe("Motion");
    expect(el(ev, ".desc").textContent).toBe("Person at door");
  });

  it("hides only the camera when show_camera is false", async () => {
    const card = await renderEvent({ show_camera: false });
    const ev = el(card.shadowRoot, ".ev");
    const meta = el(ev, ".meta").textContent;
    expect(meta).not.toBe("");
    expect(meta).not.toContain("Front Door");
    expect(meta).not.toContain(" ·");
  });

  it("omits the meta element when time and camera are hidden", async () => {
    const card = await renderEvent({ show_time: false, show_camera: false });
    const ev = el(card.shadowRoot, ".ev");
    expect(ev.querySelector(".meta")).toBeNull();
    expect(el(ev, ".title").textContent).toBe("Motion");
    expect(el(ev, ".desc").textContent).toBe("Person at door");
  });

  it("hides the description and its fallback text when show_description is false", async () => {
    const card = await renderEvent({ show_description: false }, { description: "" });
    const ev = el(card.shadowRoot, ".ev");
    expect(ev.querySelector(".desc")).toBeNull();
    expect(ev.innerHTML).not.toContain("No LLM description available.");
  });

  it("applies visibility options to the fullscreen viewer", async () => {
    const card = await renderEvent({
      show_title: false,
      show_time: false,
      show_camera: false,
      show_description: false,
    });
    el(card.shadowRoot, ".ev").click();
    const vtitle = el(card.shadowRoot, ".vtitle");
    const vmeta = el(card.shadowRoot, ".vmeta");
    const vsum = el(card.shadowRoot, ".vsum");
    expect(vtitle.textContent).toBe("");
    expect(vtitle.style.display).toBe("none");
    expect(vmeta.textContent).toBe("GIF");
    expect(vmeta.style.display).toBe("");
    expect(vsum.textContent).toBe("");
    expect(vsum.style.display).toBe("none");
  });

  it("hides viewer time and camera but keeps the GIF badge", async () => {
    const card = await renderEvent({ show_time: false, show_camera: false });
    el(card.shadowRoot, ".ev").click();
    const vmeta = el(card.shadowRoot, ".vmeta");
    expect(vmeta.textContent).toBe("GIF");
    expect(vmeta.style.display).toBe("");
    expect(el(card.shadowRoot, ".vtitle").textContent).toBe("Motion");
    expect(el(card.shadowRoot, ".vsum").textContent).toBe("Person at door");
  });

  it("renders only the camera in the viewer when show_time is false", async () => {
    const card = await renderEvent({ show_time: false });
    el(card.shadowRoot, ".ev").click();
    const vmeta = el(card.shadowRoot, ".vmeta");
    expect(vmeta.textContent).toBe("Front Door · GIF");
    expect(vmeta.style.display).toBe("");
  });

  it("renders only the time in the viewer when show_camera is false", async () => {
    const card = await renderEvent({ show_camera: false });
    el(card.shadowRoot, ".ev").click();
    const vmeta = el(card.shadowRoot, ".vmeta");
    expect(vmeta.textContent).not.toContain("Front Door");
    expect(vmeta.textContent.endsWith(" · GIF")).toBe(true);
  });

  it("keeps existing options valid with partial visibility config", async () => {
    const card = makeCard({ show_title: false, header: "My events" });
    expect(card.config.show_title).toBe(false);
    expect(card.config.show_time).toBe(true);
    expect(card.config.show_camera).toBe(true);
    expect(card.config.show_description).toBe(true);
    expect(card.config.limit).toBe(8);
  });
});

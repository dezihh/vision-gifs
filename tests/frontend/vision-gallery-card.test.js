import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import "../../custom_components/vision_gifs/frontend/vision-gallery-card.js";

function makeCard(config = {}) {
  const card = document.createElement("vision-gallery-card");
  card.setConfig(config);
  return card;
}

function setHass(card, overrides = {}) {
  card._hass = {
    callApi: vi.fn().mockResolvedValue({ events: [] }),
    callWS: vi.fn().mockResolvedValue(null),
    states: {},
    ...overrides,
  };
  return card._hass;
}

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
    expect(card.constructor.getStubConfig()).toEqual({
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
    const grid = card.shadowRoot.querySelector(".grid");
    expect(grid.style.getPropertyValue("--media-col")).toBe(expected);
  });

  it("renders the configured header and hides an empty header", () => {
    const card = makeCard({ header: "My events" });
    const header = card.shadowRoot.querySelector(".hdr");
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
    const hass = setHass(card, {
      callApi: vi.fn().mockResolvedValue({
        events: [
          makeEvent({ title: "Motion at front" }),
          makeEvent({ title: "No activity observed" }),
          makeEvent({ title: "Keine Aktivität beobachtet" }),
        ],
      }),
    });

    await card._fetch();

    expect(hass.callApi).toHaveBeenCalledTimes(1);
    const [method, path] = hass.callApi.mock.calls[0];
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
    const hass = setHass(card, {
      callApi: vi
        .fn()
        .mockRejectedValueOnce(new Error("network"))
        .mockResolvedValueOnce({ events: [] }),
    });

    await card._fetch();
    expect(consoleError).toHaveBeenCalled();
    expect(card._busy).toBe(false);
    expect(card._events).toEqual([]);

    await card._fetch();
    expect(card.shadowRoot.querySelector(".empty").textContent).toBe(
      "No events found."
    );
    const url = new URL(hass.callApi.mock.calls[1][1], "http://homeassistant.local");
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
    const hass = setHass(card, {
      callWS: vi.fn().mockResolvedValue({ url: "http://ha/media/a.gif" }),
    });

    expect(await card._resolve("vision_gifs/gifs/a.gif")).toBe(
      "http://ha/media/a.gif"
    );
    expect(await card._resolve("vision_gifs/gifs/a.gif")).toBe(
      "http://ha/media/a.gif"
    );
    expect(hass.callWS).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(8939 * 1000);
    expect(await card._resolve("vision_gifs/gifs/a.gif")).toBe(
      "http://ha/media/a.gif"
    );
    expect(hass.callWS).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(2 * 1000);
    expect(await card._resolve("vision_gifs/gifs/a.gif")).toBe(
      "http://ha/media/a.gif"
    );
    expect(hass.callWS).toHaveBeenCalledTimes(2);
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

    const ev = card.shadowRoot.querySelector(".ev");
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
    const download = card.shadowRoot.querySelector('[data-act="download"]');
    expect(card.shadowRoot.querySelector(".vstage img").getAttribute("src")).toBe(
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
      card.shadowRoot.querySelector(".media img").getAttribute("src")
    ).toBe("http://ha/media/direct.gif");
    expect(card.shadowRoot.querySelector(".badge").textContent).toBe("GIF");
  });

  it("retries a missing GIF only after the negative-cache TTL", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2027-01-01T00:00:00Z"));
    const card = makeCard();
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

    const grid = card.shadowRoot.querySelector(".grid");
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

    card.shadowRoot.querySelector(".ev").click();

    const viewer = card.shadowRoot.querySelector(".viewer");
    const vimg = card.shadowRoot.querySelector(".vstage img");
    const download = card.shadowRoot.querySelector('[data-act="download"]');
    expect(viewer.hidden).toBe(false);
    expect(card.shadowRoot.querySelector(".vtitle").textContent).toBe("Motion");
    expect(card.shadowRoot.querySelector(".vsum").textContent).toBe(
      "Person at door"
    );
    expect(vimg.getAttribute("src")).toBe("http://ha/media/abc.gif");
    expect(download.getAttribute("href")).toBe("http://ha/media/abc.gif");
    expect(download.getAttribute("download")).toBe("front.abc.gif");

    card.shadowRoot.querySelector('[data-act="in"]').click();
    expect(card._zoom).toBe(1.5);
    expect(vimg.style.transform).toContain("scale(1.5)");

    card.shadowRoot.querySelector('[data-act="reset"]').click();
    expect(card._zoom).toBe(1);
    expect(vimg.style.transform).toContain("scale(1)");

    card.shadowRoot.querySelector('[data-act="close"]').click();
    expect(viewer.hidden).toBe(true);
    expect(window.history.back).toHaveBeenCalled();
  });

  it("closes the viewer with Escape", async () => {
    const card = makeCard();
    setHass(card);
    card._events = [makeEvent({ key_frame: "" })];
    await card._render();

    card.shadowRoot.querySelector(".ev").click();
    expect(card.shadowRoot.querySelector(".viewer").hidden).toBe(false);

    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    expect(card.shadowRoot.querySelector(".viewer").hidden).toBe(true);
  });
});

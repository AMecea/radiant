import { describe, expect, it } from "vitest";
import { SHORT_MISSING, isShortId, linkHash, pageDir, readShortAnswer, shortEndpoint, shortUrl } from "../src/core/shortlink";

describe("short links", () => {
  it("sends the part after # to the s/ folder next to the page", () => {
    expect(linkHash("https://host/#title=A&words=https://x/y.words.json")).toBe("title=A&words=https://x/y.words.json");
    expect(linkHash("https://host/")).toBe("");
    expect(shortEndpoint("https://host/")).toBe("https://host/s/");
    expect(shortEndpoint("https://host/app/index.html?t=1#words=x")).toBe("https://host/app/s/");
    expect(pageDir("https://host/app/")).toBe("https://host/app/");
  });

  it("keeps a # inside the link's own values", () => {
    expect(linkHash("https://host/#title=A#1&at=3")).toBe("title=A#1&at=3");
  });

  it("builds the short link from the id", () => {
    expect(shortUrl("https://host/app/#words=x", "k3v9x2a")).toBe("https://host/app/s/k3v9x2a");
  });

  it("reads the script's answer", () => {
    expect(readShortAnswer(201, '{"id":"k3v9x2a"}')).toEqual({ ok: true, id: "k3v9x2a" });
    expect(readShortAnswer(200, '{"id":"k3v9x2a"}')).toEqual({ ok: true, id: "k3v9x2a" });
    expect(readShortAnswer(429, '{"error":"Too many short links this hour"}'))
      .toEqual({ ok: false, missing: false, error: "Too many short links this hour" });
  });

  it("says short links are not available where nothing answers for them", () => {
    // a static host: a 404 page, a 405, or the app's own index.html
    for (const [status, body] of [[404, "<html>Not Found</html>"], [405, ""], [200, "<!doctype html><title>rReelIT</title>"]] as const) {
      expect(readShortAnswer(status, body)).toEqual({ ok: false, missing: true, error: SHORT_MISSING });
    }
    // a 200 with an id that is not one of ours is not trusted either
    expect(readShortAnswer(200, '{"id":"../../x"}').ok).toBe(false);
  });

  it("knows an id", () => {
    expect(isShortId("k3v9x2a")).toBe(true);
    expect(isShortId("K3V9X2A")).toBe(false);
    expect(isShortId("a/b")).toBe(false);
    expect(isShortId(7)).toBe(false);
  });
});

import { afterEach, describe, expect, it, vi } from "vitest";
import { githubReleases, newerRelease } from "../releaseUpdates";

afterEach(() => vi.unstubAllGlobals());
const release = (tag_name: string, prerelease = false) => ({
  tag_name,
  prerelease,
  draft: false,
});
describe("release channel selection", () => {
  it("treats legacy 0.1.0 as stable rather than inferring an RC channel", () => {
    // SemVer considers 0.1.0 newer than 0.1.0-rc.*, and a stable
    // installation must not opt into even a numerically newer RC.
    expect(
      newerRelease("0.1.0", [
        release("v0.1.0-rc.29", true),
        release("v1.0.0-rc.29", true),
      ]),
    ).toBeNull();
    expect(
      newerRelease("0.1.0", [
        release("v1.0.0-rc.29", true),
        release("v0.2.0"),
      ])?.version,
    ).toBe("0.2.0");
  });
  it("orders numeric prerelease components and promotes to stable", () => {
    expect(
      newerRelease("1.0.0-rc.9", [release("v1.0.0-rc.10", true)])?.version,
    ).toBe("1.0.0-rc.10");
    expect(newerRelease("1.0.0-rc.10", [release("v1.0.0")])?.version).toBe(
      "1.0.0",
    );
  });
  it("excludes drafts, invalid versions, downgrades, equal metadata and prereleases for stable", () => {
    expect(
      newerRelease("1.0.0+build-1", [
        release("v1.1.0-rc.1", true),
        release("bad"),
        release("v1.0.0+other"),
        release("v0.9.0"),
        { ...release("v2.0.0"), draft: true },
      ]),
    ).toBeNull();
  });
  it("rejects malformed native versions and release responses", () => {
    expect(() => newerRelease("invalid", [])).toThrow();
    expect(() => newerRelease("1.0.0", {})).toThrow();
  });
});

describe("public release requests", () => {
  it("paginates without credentials and forwards cancellation", async () => {
    const first = Array.from({ length: 100 }, () => release("v1.0.0"));
    const fetch = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => first })
      .mockResolvedValueOnce({ ok: true, json: async () => [] });
    vi.stubGlobal("fetch", fetch);
    const signal = new AbortController().signal;
    expect(await githubReleases(signal)).toEqual(first);
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(fetch).toHaveBeenLastCalledWith(expect.stringContaining("page=2"), {
      signal,
      credentials: "omit",
      headers: { Accept: "application/vnd.github+json" },
    });
  });
  it("rejects truncated listings rather than claiming up-to-date", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValue({ ok: true, json: async () => Array(100).fill(null) });
    vi.stubGlobal("fetch", fetch);
    await expect(githubReleases(new AbortController().signal)).rejects.toThrow(
      "incomplete",
    );
    expect(fetch).toHaveBeenCalledTimes(10);
  });
  it("rejects rate limits and malformed payloads", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce({ ok: false, status: 403 })
        .mockResolvedValueOnce({ ok: true, json: async () => ({}) }),
    );
    const signal = new AbortController().signal;
    await expect(githubReleases(signal)).rejects.toThrow("failed");
    await expect(githubReleases(signal)).rejects.toThrow("Invalid");
  });
});

import { gt, prerelease, rcompare, valid } from "semver";

export interface UpdateInfo {
  version: string;
  date?: string;
  body?: string;
}

/** Discovery only: GitHub metadata never authorizes installation. */
export function newerRelease(
  installed: string,
  payload: unknown,
): UpdateInfo | null {
  if (!valid(installed))
    throw new Error("Installed version is not valid SemVer");
  if (!Array.isArray(payload))
    throw new Error("Invalid GitHub release response");
  const candidates: UpdateInfo[] = [];
  for (const item of payload) {
    if (
      !item ||
      typeof item !== "object" ||
      item.draft !== false ||
      typeof item.prerelease !== "boolean" ||
      typeof item.tag_name !== "string"
    )
      continue;
    const version = valid(item.tag_name.replace(/^v/, ""));
    if (!version || !gt(version, installed)) continue;
    if (!prerelease(installed) && (item.prerelease || prerelease(version)))
      continue;
    candidates.push({
      version,
      date:
        typeof item.published_at === "string" ? item.published_at : undefined,
      body: typeof item.body === "string" ? item.body : undefined,
    });
  }
  return candidates.sort((a, b) => rcompare(a.version, b.version))[0] ?? null;
}

export async function githubReleases(signal: AbortSignal): Promise<unknown[]> {
  const releases: unknown[] = [];
  // Bounded pagination; never claim up-to-date from a truncated listing.
  for (let page = 1; page <= 10; page++) {
    const response = await fetch(
      `https://api.github.com/repos/wowc8/atc/releases?per_page=100&page=${page}`,
      {
        signal,
        credentials: "omit",
        headers: { Accept: "application/vnd.github+json" },
      },
    );
    if (!response.ok) throw new Error("GitHub release check failed");
    const batch: unknown = await response.json();
    if (!Array.isArray(batch))
      throw new Error("Invalid GitHub release response");
    releases.push(...batch);
    if (batch.length < 100) return releases;
  }
  throw new Error("GitHub release listing is incomplete");
}

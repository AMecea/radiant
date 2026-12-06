/**
 * Short links. A link carries everything after its "#", which gets long once clips and
 * hooks are on it. Where the app is hosted with the small script in `s/` (see
 * `public/s/index.php`), that part can be kept on the server under a short id:
 *
 *   https://host/app/#title=…&words=…&ai=…   →   https://host/app/s/k3v9x2a
 *
 * This file is the app's side of it, without the network: what to send, where, and how
 * to read the answer. On a host without the script the answer is not one of ours, and
 * `readShortAnswer` says short links are not available there.
 */

/** The folder the script lives in, next to the app's page. */
export const SHORT_DIR = "s/";

/** The folder a page is in: `https://host/app/index.html?x#y` → `https://host/app/`. */
export function pageDir(pageUrl: string): string {
  return pageUrl.replace(/[?#].*$/, "").replace(/[^/]*$/, "");
}

/** Where a link is sent to be kept. */
export function shortEndpoint(pageUrl: string): string {
  return pageDir(pageUrl) + SHORT_DIR;
}

/** What is kept: the part of a link after "#" ("" when it has none). */
export function linkHash(link: string): string {
  const i = link.indexOf("#");
  return i < 0 ? "" : link.slice(i + 1);
}

export function isShortId(id: unknown): id is string {
  return typeof id === "string" && /^[a-z0-9]{6,20}$/.test(id);
}

/** The short link for an id the script gave. */
export function shortUrl(pageUrl: string, id: string): string {
  return shortEndpoint(pageUrl) + id;
}

export type ShortAnswer =
  | { ok: true; id: string }
  /** `missing`: nothing on this host answers for short links (a static copy of the app) */
  | { ok: false; missing: boolean; error: string };

export const SHORT_MISSING = "Short links aren't available on this copy of the app — the full link works everywhere.";

/** Read the script's answer (HTTP status and body) to a link sent to `shortEndpoint`. */
export function readShortAnswer(status: number, body: string): ShortAnswer {
  let data: unknown;
  try { data = JSON.parse(body); } catch { data = null; }
  const o = data && typeof data === "object" ? data as { id?: unknown; error?: unknown } : {};
  if (status >= 200 && status < 300 && isShortId(o.id)) return { ok: true, id: o.id };
  if (typeof o.error === "string" && o.error) return { ok: false, missing: false, error: o.error };
  return { ok: false, missing: true, error: SHORT_MISSING };
}

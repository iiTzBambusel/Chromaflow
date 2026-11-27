/**
 * Allowlist-validated HTTPS platform link helpers and CSP-safe local SVG icon
 * factories for Spotify, YouTube, and SoundCloud. Zero innerHTML usage.
 */

const SVG_NS = "http://www.w3.org/2000/svg";

export const PLATFORM_HOSTS = Object.freeze({
  spotify: "open.spotify.com",
  youtube: "www.youtube.com",
  soundcloud: "soundcloud.com",
});

export const ALLOWED_PLATFORM_HOSTS = Object.freeze(
  Object.values(PLATFORM_HOSTS)
);

export const PLATFORM_ORDER = Object.freeze([
  "spotify",
  "youtube",
  "soundcloud",
]);

export const PLATFORM_META = Object.freeze({
  spotify: Object.freeze({ label: "Spotify", shortLabel: "SP" }),
  youtube: Object.freeze({ label: "YouTube", shortLabel: "YT" }),
  soundcloud: Object.freeze({ label: "SoundCloud", shortLabel: "SC" }),
});

/**
 * Validates an external platform URL against strict HTTPS + exact host allowlist rules.
 */
export function validatePlatformUrl(rawUrl, expectedPlatform = null) {
  if (typeof rawUrl !== "string") {
    return null;
  }
  const trimmed = rawUrl.trim();
  if (!trimmed || trimmed.length > 512) {
    return null;
  }

  let parsed;
  try {
    parsed = new URL(trimmed);
  } catch {
    return null;
  }

  if (parsed.protocol !== "https:") {
    return null;
  }
  if (parsed.username || parsed.password) {
    return null;
  }
  if (parsed.port && parsed.port !== "443") {
    return null;
  }

  const host = parsed.hostname.toLowerCase().replace(/\.$/, "");
  if (expectedPlatform && PLATFORM_HOSTS[expectedPlatform]) {
    return host === PLATFORM_HOSTS[expectedPlatform] ? parsed.href : null;
  }
  return ALLOWED_PLATFORM_HOSTS.includes(host) ? parsed.href : null;
}

function createSvgEl(doc, tag, attrs = {}) {
  const el = doc.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    el.setAttribute(key, String(value));
  }
  return el;
}

/**
 * Creates a CSP-compliant inline SVG element for Spotify, YouTube, or SoundCloud.
 */
export function createPlatformIconSvg(platform, doc = document) {
  const svg = createSvgEl(doc, "svg", {
    class: `platform-icon platform-icon--${platform}`,
    viewBox: "0 0 24 24",
    width: "13",
    height: "13",
    "aria-hidden": "true",
    focusable: "false",
  });

  if (platform === "spotify") {
    svg.appendChild(
      createSvgEl(doc, "circle", {
        cx: "12",
        cy: "12",
        r: "10",
        fill: "none",
        stroke: "currentColor",
        "stroke-width": "1.8",
      })
    );
    svg.appendChild(
      createSvgEl(doc, "path", {
        d: "M7.2 9.7c3.1-1 6.7-.8 9.6.6",
        fill: "none",
        stroke: "currentColor",
        "stroke-width": "1.7",
        "stroke-linecap": "round",
      })
    );
    svg.appendChild(
      createSvgEl(doc, "path", {
        d: "M8.1 12.9c2.5-.7 5.3-.5 7.7.5",
        fill: "none",
        stroke: "currentColor",
        "stroke-width": "1.6",
        "stroke-linecap": "round",
      })
    );
    svg.appendChild(
      createSvgEl(doc, "path", {
        d: "M9.1 15.9c1.9-.5 4-.3 5.8.4",
        fill: "none",
        stroke: "currentColor",
        "stroke-width": "1.5",
        "stroke-linecap": "round",
      })
    );
    return svg;
  }

  if (platform === "youtube") {
    svg.appendChild(
      createSvgEl(doc, "rect", {
        x: "2.2",
        y: "5",
        width: "19.6",
        height: "14",
        rx: "3.5",
        fill: "none",
        stroke: "currentColor",
        "stroke-width": "1.8",
      })
    );
    svg.appendChild(
      createSvgEl(doc, "polygon", {
        points: "10,8.7 16,12 10,15.3",
        fill: "currentColor",
      })
    );
    return svg;
  }

  // SoundCloud cloud + equalizer bars
  svg.appendChild(
    createSvgEl(doc, "path", {
      d: "M10.5 16.5h8.2a3.3 3.3 0 0 0 .4-6.58A4.6 4.6 0 0 0 10.5 9.2v7.3z",
      fill: "none",
      stroke: "currentColor",
      "stroke-width": "1.7",
      "stroke-linejoin": "round",
    })
  );
  svg.appendChild(
    createSvgEl(doc, "line", {
      x1: "7.5",
      y1: "10.5",
      x2: "7.5",
      y2: "16.5",
      stroke: "currentColor",
      "stroke-width": "1.7",
      "stroke-linecap": "round",
    })
  );
  svg.appendChild(
    createSvgEl(doc, "line", {
      x1: "4.8",
      y1: "12.2",
      x2: "4.8",
      y2: "16.5",
      stroke: "currentColor",
      "stroke-width": "1.7",
      "stroke-linecap": "round",
    })
  );
  svg.appendChild(
    createSvgEl(doc, "line", {
      x1: "2.3",
      y1: "13.8",
      x2: "2.3",
      y2: "16.1",
      stroke: "currentColor",
      "stroke-width": "1.6",
      "stroke-linecap": "round",
    })
  );
  return svg;
}

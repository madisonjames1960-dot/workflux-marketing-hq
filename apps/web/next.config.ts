import type { NextConfig } from "next";

// The browser only ever talks to this web app. Requests to /api/* are forwarded to the
// FastAPI backend, so the login cookie stays same-site and no CORS is needed.
// NOTE: API_ORIGIN is read at BUILD time (`next build`), not at `next start`.
const apiOrigin = process.env.API_ORIGIN ?? "http://127.0.0.1:8800";

const securityHeaders = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  { key: "Content-Security-Policy", value: "frame-ancestors 'none'; base-uri 'self'; form-action 'self'" },
];

// The app lives at marketing-hq.site. The old vercel.app address sends people there, so the
// sign-in cookie (which belongs to one address) is always the same one. /api/* is left alone,
// so anything that calls the API on the old address (e.g. a webhook) keeps working.
// Preview deployments have other vercel.app names and are not affected.
const MAIN_ORIGIN = "https://marketing-hq.site";
const OLD_HOSTS = ["workflux-marketing-hq.vercel.app"];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  async redirects() {
    return OLD_HOSTS.flatMap((host) => [
      { source: "/", has: [{ type: "host" as const, value: host }], destination: `${MAIN_ORIGIN}/`, permanent: false },
      {
        source: "/:path((?!api(?:/|$)).+)",
        has: [{ type: "host" as const, value: host }],
        destination: `${MAIN_ORIGIN}/:path`,
        permanent: false,
      },
    ]);
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiOrigin}/api/:path*` }];
  },
  async headers() {
    return [
      { source: "/:path*", headers: securityHeaders },
      // The service worker must always be checked for updates, never served stale.
      {
        source: "/sw.js",
        headers: [
          { key: "Cache-Control", value: "no-cache, no-store, must-revalidate" },
          { key: "Service-Worker-Allowed", value: "/" },
        ],
      },
    ];
  },
};

export default nextConfig;

// Run by the Netlify build after `npm run build` (see netlify.toml). Writes the two files Netlify reads
// from the published folder: _redirects (send /api to your API server, same site so cookies work) and
// _headers (the page and code-preview security policies, the same ones nginx and the API set).
// Needs LOOMFORM_API_ORIGIN, for example https://api.example.com (no trailing slash, https only).
import { writeFileSync, existsSync } from "node:fs";
import { join } from "node:path";

const dist = process.argv[2] ?? "dist";
const origin = (process.env.LOOMFORM_API_ORIGIN ?? "").trim().replace(/\/+$/, "");

if (!existsSync(join(dist, "index.html"))) {
  console.error(`No built web app in ${dist}. Run npm run build first.`);
  process.exit(1);
}
let url;
try { url = new URL(origin); } catch { url = null; }
if (!url || url.protocol !== "https:" || url.pathname !== "/" || url.search || url.username) {
  console.error("Set the Netlify environment variable LOOMFORM_API_ORIGIN to your API's address, for example https://api.example.com (https only, no path).");
  process.exit(1);
}

// Status 200 makes this a proxy: the browser stays on your Netlify address, so the sign-in cookie is first-party.
const redirects = [
  `/api/*  ${url.origin}/api/:splat  200`,
  `/*      /index.html               200`,
  "",
].join("\n");

const page = "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self' blob:; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'";
const sandbox = "default-src 'none'; script-src 'self' 'unsafe-eval'; style-src 'unsafe-inline'; img-src data: blob:; frame-ancestors 'self'";
const headers = `/*
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  Referrer-Policy: no-referrer
  Content-Security-Policy: ${page}
/sandbox/*
  X-Frame-Options: SAMEORIGIN
  Content-Security-Policy: ${sandbox}
/assets/*
  Cache-Control: public, max-age=31536000, immutable
`;

writeFileSync(join(dist, "_redirects"), redirects);
writeFileSync(join(dist, "_headers"), headers);
console.log(`Wrote ${dist}/_redirects (API at ${url.origin}) and ${dist}/_headers`);

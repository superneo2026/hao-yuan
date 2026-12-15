#!/usr/bin/env node
// Production-ready static server preset: gzip/brotli, immutable assets, CSP,
// security headers, SPA fallback, robots/sitemap friendly.
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";

const root = path.resolve(process.argv[2] || "dist");
const port = Number(process.env.PORT || process.argv[3] || 8137);
const host = process.env.HOST || "127.0.0.1";
const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".woff2": "font/woff2",
  ".ico": "image/x-icon",
  ".txt": "text/plain; charset=utf-8",
  ".xml": "application/xml; charset=utf-8",
};
const COMPRESSIBLE = new Set([".html", ".js", ".mjs", ".css", ".json", ".svg", ".txt", ".xml"]);
const cache = new Map();

function compress(file, ext) {
  const stat = fs.statSync(file);
  const key = `${file}:${stat.mtimeMs}`;
  if (cache.has(key)) return cache.get(key);
  const raw = fs.readFileSync(file);
  const canZip = COMPRESSIBLE.has(ext) && raw.length > 1024;
  const entry = {
    raw,
    gzip: canZip ? zlib.gzipSync(raw, { level: 9 }) : null,
    br: canZip ? zlib.brotliCompressSync(raw) : null,
  };
  cache.set(key, entry);
  return entry;
}

function securityHeaders() {
  return {
    "Content-Security-Policy":
      "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self' https:; frame-ancestors 'self'; base-uri 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
  };
}

function send(req, res, status, body, headers) {
  const accept = String(req.headers["accept-encoding"] || "");
  const outHeaders = { ...securityHeaders(), ...headers };
  let payload = Buffer.isBuffer(body) ? body : Buffer.from(String(body));
  if (COMPRESSIBLE.has(headers.__ext || "") && payload.length > 1024) {
    if (accept.includes("br") && headers.__br) {
      payload = headers.__br;
      outHeaders["Content-Encoding"] = "br";
      outHeaders.Vary = "Accept-Encoding";
    } else if (accept.includes("gzip") && headers.__gzip) {
      payload = headers.__gzip;
      outHeaders["Content-Encoding"] = "gzip";
      outHeaders.Vary = "Accept-Encoding";
    }
  }
  delete outHeaders.__ext;
  delete outHeaders.__gzip;
  delete outHeaders.__br;
  outHeaders["Content-Length"] = payload.length;
  res.writeHead(status, outHeaders);
  res.end(req.method === "HEAD" ? undefined : payload);
}

const server = http.createServer((req, res) => {
  let pathname;
  try {
    pathname = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
  } catch {
    return send(req, res, 400, "Bad Request", { "Content-Type": "text/plain" });
  }
  if (pathname.includes("..")) return send(req, res, 400, "Bad Request", { "Content-Type": "text/plain" });
  let file = path.join(root, pathname === "/" ? "index.html" : pathname);
  const isAsset = pathname.startsWith("/assets/");
  if (!file.startsWith(root)) return send(req, res, 403, "Forbidden", { "Content-Type": "text/plain" });
  if (!fs.existsSync(file) || fs.statSync(file).isDirectory()) {
    const ext = path.extname(pathname).toLowerCase();
    if (ext && ext !== ".html") return send(req, res, 404, "Not Found", { "Content-Type": "text/plain" });
    file = path.join(root, "index.html");
  }
  if (!fs.existsSync(file)) return send(req, res, 404, "Not Found", { "Content-Type": "text/plain" });
  const ext = path.extname(file).toLowerCase();
  const entry = compress(file, ext);
  send(req, res, 200, entry.raw, {
    "Content-Type": MIME[ext] || "application/octet-stream",
    "Cache-Control": isAsset
      ? "public, max-age=31536000, immutable"
      : "no-cache, must-revalidate",
    __ext: ext,
    __gzip: entry.gzip,
    __br: entry.br,
  });
});

server.listen(port, host, () => console.log(`web-delivery server http://${host}:${port} -> ${root}`));

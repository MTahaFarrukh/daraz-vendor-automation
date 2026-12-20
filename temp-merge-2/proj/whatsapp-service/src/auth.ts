import { createHash, createHmac, timingSafeEqual } from "node:crypto";

import type { FastifyRequest } from "fastify";

const TIMESTAMP_WINDOW_SECONDS = 300;

export function secureEquals(left: string, right: string): boolean {
  const a = Buffer.from(left);
  const b = Buffer.from(right);
  return a.length === b.length && timingSafeEqual(a, b);
}

/** Returns an error message, or null when the signed request is valid. */
export function verifyInternalRequest(
  request: FastifyRequest,
  token: string,
  rawBody: Buffer,
): string | null {
  if (!token) return "WHATSAPP_INTERNAL_TOKEN is not configured";
  const authorization = request.headers.authorization;
  if (!authorization?.toLowerCase().startsWith("bearer ")) return "Missing internal bearer token";
  if (!secureEquals(authorization.slice(7), token)) return "Invalid internal bearer token";
  const timestampHeader = request.headers["x-internal-timestamp"];
  const signatureHeader = request.headers["x-internal-signature"];
  if (typeof timestampHeader !== "string" || typeof signatureHeader !== "string") {
    return "Missing internal request signature headers";
  }
  const timestamp = Number(timestampHeader);
  if (!Number.isInteger(timestamp)) return "Invalid internal request timestamp";
  if (Math.abs(Math.floor(Date.now() / 1000) - timestamp) > TIMESTAMP_WINDOW_SECONDS) {
    return "Internal request timestamp is outside the allowed window";
  }
  // The signature covers the real request body, so a signed request cannot be
  // replayed with a different payload.
  const bodyDigest = createHash("sha256").update(rawBody).digest("hex");
  const path = request.url.split("?")[0];
  const payload = `${timestamp}\n${request.method.toUpperCase()}\n${path}\n${bodyDigest}`;
  const expected = createHmac("sha256", token).update(payload).digest("hex");
  return secureEquals(signatureHeader, expected) ? null : "Invalid internal request signature";
}

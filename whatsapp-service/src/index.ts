import { createHash, createHmac, timingSafeEqual } from "node:crypto";

import Fastify, { FastifyReply, FastifyRequest } from "fastify";

const PORT = Number(process.env.PORT ?? "3001");
const HOST = process.env.HOST ?? "0.0.0.0";
const INTERNAL_TOKEN = process.env.WHATSAPP_INTERNAL_TOKEN ?? "";
const ENABLE_CONNECTION = process.env.WHATSAPP_ENABLE_CONNECTION === "true";
const DRY_RUN = process.env.WHATSAPP_DRY_RUN !== "false";
const TIMESTAMP_WINDOW_SECONDS = 300;

const app = Fastify({
  logger: {
    level: process.env.LOG_LEVEL?.toLowerCase() ?? "info",
    redact: {
      paths: [
        "req.headers.authorization",
        "req.headers.cookie",
        "req.headers.x-internal-signature",
      ],
      censor: "[REDACTED]",
    },
  },
  bodyLimit: 1024 * 1024,
});

function secureEquals(left: string, right: string): boolean {
  const leftBuffer = Buffer.from(left);
  const rightBuffer = Buffer.from(right);
  if (leftBuffer.length !== rightBuffer.length) {
    return false;
  }
  return timingSafeEqual(leftBuffer, rightBuffer);
}

function verifyInternalRequest(request: FastifyRequest): string | null {
  if (!INTERNAL_TOKEN) {
    return "WHATSAPP_INTERNAL_TOKEN is not configured";
  }
  const authorization = request.headers.authorization;
  if (!authorization?.toLowerCase().startsWith("bearer ")) {
    return "Missing internal bearer token";
  }
  if (!secureEquals(authorization.slice(7), INTERNAL_TOKEN)) {
    return "Invalid internal bearer token";
  }
  const timestampHeader = request.headers["x-internal-timestamp"];
  const signatureHeader = request.headers["x-internal-signature"];
  if (typeof timestampHeader !== "string" || typeof signatureHeader !== "string") {
    return "Missing internal request signature headers";
  }
  const timestamp = Number(timestampHeader);
  if (!Number.isInteger(timestamp)) {
    return "Invalid internal request timestamp";
  }
  if (Math.abs(Math.floor(Date.now() / 1000) - timestamp) > TIMESTAMP_WINDOW_SECONDS) {
    return "Internal request timestamp is outside the allowed window";
  }
  const bodyDigest = createHash("sha256").update("").digest("hex");
  const path = request.url.split("?")[0];
  const payload = `${timestamp}\n${request.method.toUpperCase()}\n${path}\n${bodyDigest}`;
  const expected = createHmac("sha256", INTERNAL_TOKEN)
    .update(payload)
    .digest("hex");
  if (!secureEquals(signatureHeader, expected)) {
    return "Invalid internal request signature";
  }
  return null;
}

app.get("/health", async () => ({
  status: "ok",
  service: "whatsapp",
  version: "0.1.0",
  connection_enabled: ENABLE_CONNECTION,
  connection_available: false,
  dry_run: DRY_RUN,
  phase: "shell",
}));

app.get(
  "/internal/health",
  async (request: FastifyRequest, reply: FastifyReply) => {
    const failure = verifyInternalRequest(request);
    if (failure) {
      return reply.status(failure.includes("not configured") ? 503 : 401).send({
        status: "error",
        message: failure,
      });
    }
    return {
      status: "ok",
      service: "whatsapp",
      database: "not_applicable",
      connection_available: false,
      dry_run: DRY_RUN,
    };
  },
);

async function start(): Promise<void> {
  if (ENABLE_CONNECTION) {
    app.log.warn(
      "WHATSAPP_ENABLE_CONNECTION=true is ignored in the Phase 0/1 shell; " +
        "pairing and message sending are not implemented.",
    );
  }
  await app.listen({ port: PORT, host: HOST });
}

async function shutdown(signal: string): Promise<void> {
  app.log.info({ signal }, "Shutting down WhatsApp service");
  await app.close();
  process.exit(0);
}

process.on("SIGTERM", () => {
  void shutdown("SIGTERM");
});
process.on("SIGINT", () => {
  void shutdown("SIGINT");
});

start().catch((error: unknown) => {
  app.log.error(error, "WhatsApp service failed to start");
  process.exit(1);
});

import { resolve } from "node:path";

import Fastify, { FastifyReply, FastifyRequest } from "fastify";

import { verifyInternalRequest } from "./auth";
import { WhatsAppManager } from "./whatsapp";

const PORT = Number(process.env.PORT ?? "3001");
const HOST = process.env.HOST ?? "127.0.0.1";
const INTERNAL_TOKEN = process.env.WHATSAPP_INTERNAL_TOKEN ?? "";
const ENABLE_CONNECTION = process.env.WHATSAPP_ENABLE_CONNECTION === "true";
const DRY_RUN = process.env.WHATSAPP_DRY_RUN !== "false";
const GROUP_JID = process.env.WHATSAPP_GROUP_JID || undefined;
const SESSION_DIR = resolve(process.env.WHATSAPP_SESSION_DIR ?? "./.whatsapp-session");
// Real sends require BOTH the backend leaving dry-run AND this service being allowed.
const SEND_ALLOWED = !DRY_RUN && process.env.WHATSAPP_ALLOW_SEND === "true";
const MAX_PER_HOUR = Math.max(1, Number(process.env.WHATSAPP_MAX_SENDS_PER_HOUR ?? "30") || 30);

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
  bodyLimit: 64 * 1024,
});

// Keep the raw bytes so the HMAC can cover the actual body.
app.addContentTypeParser("application/json", { parseAs: "buffer" }, (req, body, done) => {
  (req as FastifyRequest & { rawBody?: Buffer }).rawBody = body as Buffer;
  try {
    done(null, (body as Buffer).length ? JSON.parse((body as Buffer).toString("utf8")) : {});
  } catch (error) {
    done(error as Error, undefined);
  }
});

const manager = new WhatsAppManager(SESSION_DIR, GROUP_JID, SEND_ALLOWED, MAX_PER_HOUR);

function guard(request: FastifyRequest, reply: FastifyReply): boolean {
  const raw = (request as FastifyRequest & { rawBody?: Buffer }).rawBody ?? Buffer.alloc(0);
  const failure = verifyInternalRequest(request, INTERNAL_TOKEN, raw);
  if (failure) {
    void reply
      .status(failure.includes("not configured") ? 503 : 401)
      .send({ ok: false, code: "unauthorized" });
    return false;
  }
  return true;
}

app.get("/health", async () => ({
  status: "ok",
  service: "whatsapp",
  version: "0.3.0",
  connection_enabled: ENABLE_CONNECTION,
  dry_run: DRY_RUN,
  send_allowed: SEND_ALLOWED,
}));

app.get("/internal/status", async (request, reply) => {
  if (!guard(request, reply)) return reply;
  return { ...manager.status(), connectionEnabled: ENABLE_CONNECTION, dryRun: DRY_RUN };
});

app.post("/internal/connect", async (request, reply) => {
  if (!guard(request, reply)) return reply;
  if (!ENABLE_CONNECTION) {
    return reply.status(409).send({ ok: false, code: "connection_disabled" });
  }
  await manager.connect();
  return { ok: true, ...manager.status() };
});

app.get("/internal/qr", async (request, reply) => {
  if (!guard(request, reply)) return reply;
  return { qr: manager.qr() };
});

app.get("/internal/groups", async (request, reply) => {
  if (!guard(request, reply)) return reply;
  const groups = await manager.listGroups();
  if (groups === null) return reply.status(409).send({ ok: false, code: "not_connected" });
  return { groups };
});

app.get("/internal/messages/:clientMessageId", async (request, reply) => {
  if (!guard(request, reply)) return reply;
  const { clientMessageId } = request.params as { clientMessageId: string };
  return manager.messageStatus(clientMessageId);
});

app.post("/internal/disconnect", async (request, reply) => {
  if (!guard(request, reply)) return reply;
  await manager.disconnect();
  return { ok: true };
});

app.post("/internal/send", async (request, reply) => {
  if (!guard(request, reply)) return reply;
  const body = request.body as { jid?: unknown; text?: unknown; clientMessageId?: unknown };
  if (
    typeof body?.jid !== "string" ||
    typeof body?.text !== "string" ||
    typeof body?.clientMessageId !== "string" ||
    body.text.length === 0 ||
    body.text.length > 2000
  ) {
    return reply.status(400).send({ ok: false, code: "rejected", definitive: true });
  }
  const outcome = await manager.send(body.jid, body.text, body.clientMessageId);
  if (outcome.ok) return { ok: true, messageId: outcome.messageId };
  return reply
    .status(outcome.code === "rejected" ? 502 : outcome.code === "rate_limited" ? 429 : 409)
    .send({ ok: false, code: outcome.code, definitive: outcome.definitive ?? false });
});

async function start(): Promise<void> {
  if (!INTERNAL_TOKEN) {
    app.log.warn("WHATSAPP_INTERNAL_TOKEN is not set: every internal endpoint will refuse requests");
  }
  await app.listen({ port: PORT, host: HOST });
  if (ENABLE_CONNECTION) {
    // Resume a saved session after a restart. Never starts pairing and never sends anything.
    await manager.autoResume();
  }
}

async function shutdown(signal: string): Promise<void> {
  app.log.info({ signal }, "Shutting down WhatsApp service");
  await manager.disconnect();
  await app.close();
  process.exit(0);
}
process.on("SIGTERM", () => void shutdown("SIGTERM"));
process.on("SIGINT", () => void shutdown("SIGINT"));

start().catch((error: unknown) => {
  app.log.error(error, "WhatsApp service failed to start");
  process.exit(1);
});

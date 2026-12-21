import assert from "node:assert/strict";
import { createHash, createHmac } from "node:crypto";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import type { FastifyRequest } from "fastify";

import { verifyInternalRequest } from "./auth";
import { WhatsAppManager } from "./whatsapp";

const GROUP = "120363111111@g.us";
const OTHER = "120363222222@g.us";

interface FakeSocket {
  sent: { jid: string; text: string }[];
  sendMessage(jid: string, content: { text: string }): Promise<{ key: { id: string } }>;
  groupFetchAllParticipating(): Promise<Record<string, { id: string; subject: string; participants: unknown[] }>>;
}

function fakeSocket(): FakeSocket {
  const sent: FakeSocket["sent"] = [];
  return {
    sent,
    async sendMessage(jid, content) {
      sent.push({ jid, text: content.text });
      return { key: { id: `wamid-${sent.length}` } };
    },
    async groupFetchAllParticipating() {
      return { [OTHER]: { id: OTHER, subject: "Test group", participants: [1, 2] } };
    },
  };
}

function open(manager: WhatsAppManager, socket: FakeSocket): void {
  const m = manager as unknown as { state: string; socket: FakeSocket };
  m.state = "open";
  m.socket = socket;
}

function withDir(run: (dir: string) => Promise<void>): () => Promise<void> {
  return async () => {
    const dir = mkdtempSync(join(tmpdir(), "wa-test-"));
    try {
      await run(dir);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  };
}

test("sending is refused unless explicitly allowed", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, false, 30, 0);
  const socket = fakeSocket();
  open(manager, socket);
  assert.deepEqual(await manager.send(GROUP, "hi", "m1"), { ok: false, code: "send_disabled", definitive: true });
  assert.equal(socket.sent.length, 0);
}));

test("nothing is sent while disconnected", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, true, 30, 0);
  assert.equal((await manager.send(GROUP, "hi", "m1")).code, "not_connected");
}));

test("only groups are allowed: never an individual chat, never a group the account is not in", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, true, 30, 0);
  const socket = fakeSocket();
  open(manager, socket);
  assert.equal((await manager.send("923001234567@s.whatsapp.net", "hi", "a")).code, "group_not_found");
  assert.equal((await manager.send("120363999999@g.us", "hi", "b")).code, "group_not_found");
  assert.equal(socket.sent.length, 0);
  assert.equal((await manager.send(GROUP, "hi", "c")).ok, true); // configured default group
  assert.equal((await manager.send(OTHER, "hi", "d")).ok, true); // a group the account belongs to
  assert.deepEqual(socket.sent.map((s) => s.jid), [GROUP, OTHER]);
}));

test("the same clientMessageId never produces a second WhatsApp message", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, true, 30, 0);
  const socket = fakeSocket();
  open(manager, socket);
  const first = await manager.send(GROUP, "order", "msg-1");
  const second = await manager.send(GROUP, "order", "msg-1");
  assert.equal(socket.sent.length, 1);
  assert.deepEqual(first, second);
}));

test("two simultaneous sends with the same clientMessageId produce exactly one WhatsApp message", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, true, 30, 0);
  const socket = fakeSocket();
  const sendMessage = socket.sendMessage.bind(socket);
  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  let calls = 0;
  socket.sendMessage = async (jid, content) => {
    calls += 1;
    await gate;
    return sendMessage(jid, content);
  };
  open(manager, socket);

  const first = manager.send(GROUP, "order", "concurrent-1");
  const second = manager.send(GROUP, "order", "concurrent-1");
  release();
  const [a, b] = await Promise.all([first, second]);

  assert.equal(calls, 1);
  assert.equal(socket.sent.length, 1);
  assert.deepEqual(a, b);
  assert.deepEqual(a, { ok: true, messageId: "wamid-1" });
}));

test("many simultaneous sends with the same clientMessageId produce exactly one WhatsApp message", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, true, 30, 0);
  const socket = fakeSocket();
  const sendMessage = socket.sendMessage.bind(socket);
  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  let calls = 0;
  socket.sendMessage = async (jid, content) => {
    calls += 1;
    await gate;
    return sendMessage(jid, content);
  };
  open(manager, socket);

  const callsInFlight = Array.from({ length: 5 }, () => manager.send(GROUP, "order", "concurrent-2"));
  release();
  const results = await Promise.all(callsInFlight);

  assert.equal(calls, 1);
  assert.equal(socket.sent.length, 1);
  for (const result of results) assert.deepEqual(result, results[0]);
  assert.equal(results[0].ok, true);
}));

test("an uncertain send blocks the same ID before and after a restart", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, true, 30, 0);
  const socket = fakeSocket();
  const sendMessage = socket.sendMessage.bind(socket);
  let calls = 0;
  socket.sendMessage = async (jid, content) => {
    calls += 1;
    if (calls === 1) throw new Error("socket closed");
    return sendMessage(jid, content);
  };
  open(manager, socket);

  const [first, second] = await Promise.all([
    manager.send(GROUP, "order", "retry-1"),
    manager.send(GROUP, "order", "retry-1"),
  ]);
  assert.equal(calls, 1);
  assert.deepEqual(first, { ok: false, code: "rejected", definitive: false });
  assert.deepEqual(second, first);
  assert.equal(manager.messageStatus("retry-1").status, "uncertain");

  const retry = await manager.send(GROUP, "order", "retry-1");
  assert.deepEqual(retry, first);
  const restarted = new WhatsAppManager(dir, GROUP, true, 30, 0);
  open(restarted, socket);
  assert.deepEqual(await restarted.send(GROUP, "order", "retry-1"), first);
  assert.equal(calls, 1);
  assert.equal(socket.sent.length, 0);
}));

test("hourly sending cap is enforced", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, true, 2, 0);
  const socket = fakeSocket();
  open(manager, socket);
  assert.equal((await manager.send(GROUP, "1", "a")).ok, true);
  assert.equal((await manager.send(GROUP, "2", "b")).ok, true);
  const third = await manager.send(GROUP, "3", "c");
  assert.deepEqual([third.ok, third.code, third.definitive], [false, "rate_limited", true]);
  assert.equal(socket.sent.length, 2);
}));

test("what was sent survives a restart, so delivery can be checked", withDir(async (dir) => {
  const first = new WhatsAppManager(dir, GROUP, true, 30, 0);
  open(first, fakeSocket());
  await first.send(GROUP, "order", "msg-42");
  const afterRestart = new WhatsAppManager(dir, GROUP, true, 30, 0);
  const status = afterRestart.messageStatus("msg-42");
  assert.equal(status.known, true);
  assert.equal(status.status, "submitted");
  assert.equal(afterRestart.messageStatus("never-sent").known, false);
}));

test("a failed send is reported as not definitive and is not recorded as sent", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, true, 30, 0);
  const socket = fakeSocket();
  socket.sendMessage = async () => {
    throw new Error("socket closed");
  };
  open(manager, socket);
  const outcome = await manager.send(GROUP, "x", "m9");
  assert.deepEqual([outcome.ok, outcome.code, outcome.definitive], [false, "rejected", false]);
  assert.equal(manager.messageStatus("m9").status, "uncertain");
}));

test("a saved session is detected for automatic resume", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, true, 30, 0);
  assert.equal(manager.hasSavedSession(), false);
  const { writeFileSync } = await import("node:fs");
  writeFileSync(join(dir, "creds.json"), "{}");
  assert.equal(manager.hasSavedSession(), true);
}));

test("an hourly cap survives a service restart", withDir(async (dir) => {
  const socket = fakeSocket();
  const first = new WhatsAppManager(dir, GROUP, true, 1, 0);
  open(first, socket);
  assert.equal((await first.send(GROUP, "order", "a")).ok, true);
  const restarted = new WhatsAppManager(dir, GROUP, true, 1, 0);
  open(restarted, socket);
  assert.equal((await restarted.send(GROUP, "other", "b")).code, "rate_limited");
  assert.equal(socket.sent.length, 1);
}));

test("a definitive pre-send failure permits an explicit retry", withDir(async (dir) => {
  const manager = new WhatsAppManager(dir, GROUP, true, 30, 0);
  assert.equal((await manager.send(GROUP, "order", "a")).definitive, true);
  const socket = fakeSocket();
  open(manager, socket);
  assert.equal((await manager.send(GROUP, "order", "a")).ok, true);
  assert.equal(socket.sent.length, 1);
}));

function signedRequest(token: string, body: string, tamper = false): { request: FastifyRequest; raw: Buffer } {
  const ts = Math.floor(Date.now() / 1000);
  const digest = createHash("sha256").update(body).digest("hex");
  const signature = createHmac("sha256", token).update(`${ts}\nPOST\n/internal/send\n${digest}`).digest("hex");
  const request = {
    headers: { authorization: `Bearer ${token}`, "x-internal-timestamp": String(ts), "x-internal-signature": signature },
    method: "POST",
    url: "/internal/send",
  } as unknown as FastifyRequest;
  return { request, raw: Buffer.from(tamper ? body + " " : body) };
}

test("internal requests: valid signature passes; a changed body, wrong token or no token fails", () => {
  const token = "x".repeat(40);
  const ok = signedRequest(token, '{"a":1}');
  assert.equal(verifyInternalRequest(ok.request, token, ok.raw), null);
  const tampered = signedRequest(token, '{"a":1}', true);
  assert.match(String(verifyInternalRequest(tampered.request, token, tampered.raw)), /signature/);
  assert.match(String(verifyInternalRequest(ok.request, "y".repeat(40), ok.raw)), /Invalid/);
  assert.match(String(verifyInternalRequest(ok.request, "", ok.raw)), /not configured/);
});

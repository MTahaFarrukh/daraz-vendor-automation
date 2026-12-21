import { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import makeWASocket, {
  DisconnectReason,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
  type WASocket,
} from "@whiskeysockets/baileys";
import pino from "pino";
import QRCode from "qrcode";

export type ConnectionState = "idle" | "connecting" | "pairing" | "open" | "reconnecting" | "closed";

export interface SendOutcome {
  ok: boolean;
  messageId?: string;
  code?: "not_connected" | "group_not_found" | "send_disabled" | "rejected" | "rate_limited";
  definitive?: boolean;
}

interface SentRecord {
  messageId?: string;
  status: string;
  at: number;
}

export interface GroupInfo {
  jid: string;
  name: string;
  size: number;
}

const MIN_SEND_INTERVAL_MS = 5000;
const MAX_RECONNECT_ATTEMPTS = 8;
const STATUS_NAMES: Record<number, string> = { 2: "server_ack", 3: "delivered", 4: "read", 5: "played" };

/**
 * Owns the single Baileys connection.
 *  - Never sends anything on its own: only `send()` called by the authenticated API does.
 *  - Resumes a saved session on restart (no new QR) and reconnects with capped backoff.
 *  - Keeps a small log of what it sent so the API can answer "was it delivered?".
 *  - Never logs credentials, message text or session contents.
 */
export class WhatsAppManager {
  private socket: WASocket | null = null;
  private state: ConnectionState = "idle";
  private qrDataUrl: string | null = null;
  private lastSendAt = 0;
  private sendTimes: number[] = [];
  private reconnectAttempt = 0;
  private reconnectTimer: NodeJS.Timeout | null = null;
  private lastDisconnectCode: number | null = null;
  private groups = new Map<string, GroupInfo>();
  private readonly sent = new Map<string, SentRecord>();
  private readonly inFlight = new Map<string, Promise<SendOutcome>>();
  private readonly logger = pino({ level: "silent" });

  constructor(
    private readonly sessionDir: string,
    private readonly defaultGroupJid: string | undefined,
    private readonly sendAllowed: boolean,
    private readonly maxPerHour: number,
    private readonly minIntervalMs: number = MIN_SEND_INTERVAL_MS,
  ) {
    this.loadSentLog();
  }

  hasSavedSession(): boolean {
    return existsSync(join(this.sessionDir, "creds.json"));
  }

  status() {
    return {
      state: this.state,
      connected: this.state === "open",
      pairingRequired: this.state === "pairing",
      reconnectAttempt: this.reconnectAttempt,
      hasSavedSession: this.hasSavedSession(),
      lastDisconnectCode: this.lastDisconnectCode,
      sendAllowed: this.sendAllowed,
      maxPerHour: this.maxPerHour,
    };
  }

  qr(): string | null {
    return this.state === "pairing" ? this.qrDataUrl : null;
  }

  /** Called once at startup: resume an existing session without any QR or admin action. */
  async autoResume(): Promise<void> {
    if (this.hasSavedSession()) await this.connect();
  }

  async connect(): Promise<void> {
    if (["connecting", "open", "pairing", "reconnecting"].includes(this.state)) return;
    if (this.state === "closed") this.clearSession(); // logged out: old credentials are useless
    this.clearReconnectTimer();
    this.state = "connecting";
    mkdirSync(this.sessionDir, { recursive: true, mode: 0o700 });
    try {
      const { state, saveCreds } = await useMultiFileAuthState(this.sessionDir);
      const { version } = await fetchLatestBaileysVersion();
      const socket = makeWASocket({
        version,
        auth: state,
        logger: this.logger,
        printQRInTerminal: false,
        markOnlineOnConnect: false,
        syncFullHistory: false,
      });
      this.socket = socket;
      socket.ev.on("creds.update", () => void saveCreds());
      socket.ev.on("connection.update", (update) => {
        if (this.socket === socket) this.onConnectionUpdate(update);
      });
      socket.ev.on("messages.update", (updates) => {
        for (const u of updates) this.onMessageUpdate(u.key?.id ?? undefined, u.update?.status ?? undefined);
      });
    } catch {
      this.socket = null;
      this.scheduleReconnect();
    }
  }

  private onConnectionUpdate(update: {
    connection?: string;
    qr?: string;
    lastDisconnect?: { error?: unknown };
  }): void {
    if (update.qr) {
      this.state = "pairing";
      const pairingSocket = this.socket;
      void QRCode.toDataURL(update.qr).then((url) => {
        if (this.socket === pairingSocket && this.state === "pairing") this.qrDataUrl = url;
      }).catch(() => { /* a subsequent QR update may succeed */ });
    }
    if (update.connection === "open") {
      this.state = "open";
      this.qrDataUrl = null;
      this.reconnectAttempt = 0;
      this.lastDisconnectCode = null;
      void this.refreshGroups();
    }
    if (update.connection === "close") {
      const code = (update.lastDisconnect?.error as { output?: { statusCode?: number } } | undefined)?.output
        ?.statusCode;
      this.lastDisconnectCode = code ?? null;
      this.socket = null;
      this.groups.clear();
      this.qrDataUrl = null;
      if (code === DisconnectReason.loggedOut) {
        this.state = "closed"; // phone unlinked us: needs a new QR, never auto-retried
      } else {
        this.scheduleReconnect();
      }
    }
  }

  /** Capped exponential backoff, then give up and wait for the admin (no reconnect storms). */
  private scheduleReconnect(): void {
    this.reconnectAttempt += 1;
    if (this.reconnectAttempt > MAX_RECONNECT_ATTEMPTS) {
      this.state = "idle";
      return;
    }
    this.state = "reconnecting";
    const delay = Math.min(2000 * 2 ** (this.reconnectAttempt - 1), 60000);
    this.clearReconnectTimer();
    this.reconnectTimer = setTimeout(() => {
      this.state = "idle";
      void this.connect();
    }, delay);
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
  }

  private clearSession(): void {
    if (!existsSync(this.sessionDir)) return;
    for (const entry of readdirSync(this.sessionDir)) {
      if (entry !== "sent-log.json") rmSync(join(this.sessionDir, entry), { recursive: true, force: true });
    }
  }

  async disconnect(): Promise<void> {
    this.clearReconnectTimer();
    const socket = this.socket;
    this.socket = null;
    socket?.end(undefined);
    this.groups.clear();
    this.state = "idle";
    this.qrDataUrl = null;
  }

  async refreshGroups(): Promise<GroupInfo[]> {
    if (this.state !== "open" || !this.socket) return [...this.groups.values()];
    try {
      const all = await this.socket.groupFetchAllParticipating();
      this.groups = new Map(
        Object.values(all).map((g) => [
          g.id,
          { jid: g.id, name: (g.subject ?? "").slice(0, 120), size: g.participants?.length ?? 0 },
        ]),
      );
    } catch {
      /* keep the last known list */
    }
    return [...this.groups.values()];
  }

  async listGroups(): Promise<GroupInfo[] | null> {
    if (this.state !== "open") return null;
    return this.refreshGroups();
  }

  messageStatus(clientMessageId: string): { known: boolean; status?: string; messageId?: string } {
    const record = this.sent.get(clientMessageId);
    return record ? { known: true, status: record.status, messageId: record.messageId } : { known: false };
  }

  private onMessageUpdate(messageId: string | undefined, status: number | undefined): void {
    if (!messageId || status === undefined) return;
    for (const record of this.sent.values()) {
      if (record.messageId === messageId && STATUS_NAMES[status]) {
        record.status = STATUS_NAMES[status];
        this.saveSentLog();
      }
    }
  }

  private loadSentLog(): void {
    const path = join(this.sessionDir, "sent-log.json");
    if (!existsSync(path)) return;
    const raw = JSON.parse(readFileSync(path, "utf8")) as Record<string, SentRecord>;
    for (const [key, record] of Object.entries(raw)) {
      this.sent.set(key, record);
      this.lastSendAt = Math.max(this.lastSendAt, record.at);
      if (Date.now() - record.at < 3_600_000) this.sendTimes.push(record.at);
    }
  }

  private saveSentLog(): boolean {
    try {
      mkdirSync(this.sessionDir, { recursive: true, mode: 0o700 });
      const path = join(this.sessionDir, "sent-log.json");
      writeFileSync(path + ".tmp", JSON.stringify(Object.fromEntries(this.sent)), {
        mode: 0o600, flush: true,
      });
      renameSync(path + ".tmp", path);
      return true;
    } catch {
      return false;
    }
  }

  private async groupAllowed(jid: string): Promise<boolean> {
    if (!/^\d{5,}(?:-\d+)?@g\.us$/.test(jid)) return false;
    if (this.defaultGroupJid && jid === this.defaultGroupJid) return true;
    if (!this.groups.has(jid)) await this.refreshGroups();
    return this.groups.has(jid);
  }

  async send(jid: string, text: string, clientMessageId: string): Promise<SendOutcome> {
    const inFlight = this.inFlight.get(clientMessageId);
    if (inFlight) return inFlight; // concurrent call: reuse the one send already underway
    const known = this.sent.get(clientMessageId);
    if (known) return known.status === "uncertain"
      ? { ok: false, code: "rejected", definitive: false }
      : { ok: true, messageId: known.messageId };

    const attempt = this.sendOnce(jid, text, clientMessageId);
    this.inFlight.set(clientMessageId, attempt);
    try {
      return await attempt;
    } finally {
      if (this.inFlight.get(clientMessageId) === attempt) this.inFlight.delete(clientMessageId);
    }
  }

  private async sendOnce(jid: string, text: string, clientMessageId: string): Promise<SendOutcome> {
    if (!this.sendAllowed) return { ok: false, code: "send_disabled", definitive: true };
    if (this.state !== "open" || !this.socket) return { ok: false, code: "not_connected", definitive: true };
    if (!(await this.groupAllowed(jid))) return { ok: false, code: "group_not_found", definitive: true };

    const now = Date.now();
    this.sendTimes = this.sendTimes.filter((t) => now - t < 3_600_000);
    if (this.sendTimes.length >= this.maxPerHour) return { ok: false, code: "rate_limited", definitive: true };
    const wait = this.lastSendAt + this.minIntervalMs - now;
    if (wait > 0) return { ok: false, code: "rate_limited", definitive: true };
    this.sent.set(clientMessageId, { status: "uncertain", at: now });
    if (!this.saveSentLog()) {
      this.sent.delete(clientMessageId);
      return { ok: false, code: "rejected", definitive: true };
    }
    this.lastSendAt = Date.now();
    this.sendTimes.push(this.lastSendAt);
    try {
      const result = await this.socket.sendMessage(jid, { text });
      if (!result?.key?.id) return { ok: false, code: "rejected", definitive: false };
      const record: SentRecord = { messageId: result.key.id, status: "submitted", at: now };
      this.sent.set(clientMessageId, record);
      this.saveSentLog();
      return { ok: true, messageId: record.messageId };
    } catch {
      // It may or may not have reached WhatsApp: report as not-definitive.
      return { ok: false, code: "rejected", definitive: false };
    }
  }
}

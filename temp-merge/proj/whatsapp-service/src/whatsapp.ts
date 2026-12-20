import { mkdirSync } from "node:fs";

import makeWASocket, {
  DisconnectReason,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
  type WASocket,
} from "@whiskeysockets/baileys";
import pino from "pino";
import QRCode from "qrcode";

export type ConnectionState = "idle" | "connecting" | "pairing" | "open" | "closed";

export interface SendOutcome {
  ok: boolean;
  messageId?: string;
  code?: "not_connected" | "group_not_found" | "send_disabled" | "rejected";
  definitive?: boolean;
}

const MIN_SEND_INTERVAL_MS = 5000;

/** Owns the single Baileys connection. Never sends anything on its own. */
export class WhatsAppManager {
  private socket: WASocket | null = null;
  private state: ConnectionState = "idle";
  private qrDataUrl: string | null = null;
  private lastSendAt = 0;
  private readonly sent = new Map<string, SendOutcome>();
  private readonly logger = pino({ level: "silent" });

  constructor(
    private readonly sessionDir: string,
    private readonly groupJid: string | undefined,
    private readonly sendAllowed: boolean,
  ) {}

  status() {
    return {
      state: this.state,
      connected: this.state === "open",
      pairingRequired: this.state === "pairing",
      sendAllowed: this.sendAllowed,
      groupConfigured: Boolean(this.groupJid),
    };
  }

  qr(): string | null {
    return this.state === "pairing" ? this.qrDataUrl : null;
  }

  async connect(): Promise<void> {
    if (this.state === "connecting" || this.state === "open" || this.state === "pairing") return;
    this.state = "connecting";
    mkdirSync(this.sessionDir, { recursive: true, mode: 0o700 });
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
      if (update.qr) {
        this.state = "pairing";
        void QRCode.toDataURL(update.qr).then((url) => (this.qrDataUrl = url));
      }
      if (update.connection === "open") {
        this.state = "open";
        this.qrDataUrl = null;
      }
      if (update.connection === "close") {
        const code = (update.lastDisconnect?.error as { output?: { statusCode?: number } } | undefined)
          ?.output?.statusCode;
        this.socket = null;
        this.qrDataUrl = null;
        if (code === DisconnectReason.loggedOut) {
          this.state = "closed"; // needs manual re-pairing; never auto-loop
        } else {
          this.state = "idle"; // admin must press connect again; no hidden reconnect storm
        }
      }
    });
  }

  async disconnect(): Promise<void> {
    this.socket?.end(undefined);
    this.socket = null;
    this.state = "idle";
    this.qrDataUrl = null;
  }

  async send(jid: string, text: string, clientMessageId: string): Promise<SendOutcome> {
    const previous = this.sent.get(clientMessageId);
    if (previous) return previous; // same clientMessageId => same result, never a second send
    if (!this.sendAllowed) return { ok: false, code: "send_disabled", definitive: true };
    if (this.state !== "open" || !this.socket) {
      return { ok: false, code: "not_connected", definitive: true };
    }
    // Structural guard: only the one configured group, never individuals or other groups.
    if (!this.groupJid || jid !== this.groupJid || !jid.endsWith("@g.us")) {
      return { ok: false, code: "group_not_found", definitive: true };
    }
    const wait = this.lastSendAt + MIN_SEND_INTERVAL_MS - Date.now();
    if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
    this.lastSendAt = Date.now();
    try {
      const result = await this.socket.sendMessage(jid, { text });
      const outcome: SendOutcome = { ok: true, messageId: result?.key?.id ?? undefined };
      this.sent.set(clientMessageId, outcome);
      return outcome;
    } catch {
      // The request may or may not have reached WhatsApp: report as not-definitive.
      return { ok: false, code: "rejected", definitive: false };
    }
  }
}

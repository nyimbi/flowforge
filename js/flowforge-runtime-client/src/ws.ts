/**
 * WebSocket subscription client for the flowforge-fastapi `/ws` endpoint.
 *
 * Behaviour:
 * - Connects to `<wsBaseUrl>/ws` with credentials (cookie auth).
 * - Parses the `hello` frame on connect.
 * - Re-emits every subsequent JSON envelope to subscribers with typed known
 *   event envelopes and a typed extension fallback.
 * - Reconnects automatically on close/error using exponential backoff with
 *   jitter, up to `maxReconnectAttempts` times (default: unlimited).
 * - Callers can stop the subscription by calling `.close()`.
 */

export interface WsHelloFrame {
  type: "hello";
  user_id: string;
}

export interface WsInstanceCreatedEnvelope {
  type: "instance.created";
  instance_id: string;
  def_key: string;
  def_version: string;
  state: string;
  actor_user_id: string;
  tenant_id: string;
}

export interface WsInstanceStateChangedEnvelope {
  type: "instance.state_changed";
  instance_id: string;
  def_key: string;
  from_state: string;
  to_state: string;
  event: string;
  transition_id: string;
  terminal: boolean;
  actor_user_id: string;
  tenant_id: string;
}

export type WsKnownEnvelope =
  | WsInstanceCreatedEnvelope
  | WsInstanceStateChangedEnvelope;

export interface WsCustomEnvelope {
  type: string;
  [key: string]: unknown;
}

export type WsEnvelope = WsKnownEnvelope | WsCustomEnvelope;

export type WsEventHandler = (envelope: WsEnvelope) => void;
export type WsConnectHandler = (hello: WsHelloFrame) => void;
export type WsErrorHandler = (err: Event) => void;

export interface FlowforgeWsOptions {
  /** WebSocket base URL, e.g. "ws://localhost:8000". Defaults to auto-deriving from window.location. */
  wsBaseUrl?: string;
  /** Path for the WS endpoint (default: "/ws"). */
  path?: string;
  /** Base reconnect delay ms (default: 500). */
  baseReconnectDelayMs?: number;
  /** Max reconnect attempts; 0 = unlimited (default: 0). */
  maxReconnectAttempts?: number;
  /** Called when the socket connects and the hello frame is received. */
  onConnect?: WsConnectHandler;
  /** Called for each non-hello envelope. */
  onEvent?: WsEventHandler;
  /** Called on socket errors. */
  onError?: WsErrorHandler;
  /**
   * WebSocket constructor override — inject a mock in tests.
   * Must match the browser `WebSocket` interface.
   */
  WebSocketImpl?: typeof WebSocket;
}

// ---------------------------------------------------------------------------
// FlowforgeWsClient
// ---------------------------------------------------------------------------

export class FlowforgeWsClient {
  private readonly wsBaseUrl: string;
  private readonly path: string;
  private readonly baseReconnectDelayMs: number;
  private readonly maxReconnectAttempts: number;
  private readonly onConnect?: WsConnectHandler;
  private readonly onEvent?: WsEventHandler;
  private readonly onError?: WsErrorHandler;
  private readonly WebSocketImpl: typeof WebSocket;

  private ws: WebSocket | null = null;
  private attempt = 0;
  private closed = false;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private readonly _hookHandlers = new Set<WsEventHandler>();

  constructor(opts: FlowforgeWsOptions = {}) {
    this.wsBaseUrl = opts.wsBaseUrl ?? deriveWsBase();
    this.path = opts.path ?? "/ws";
    this.baseReconnectDelayMs = opts.baseReconnectDelayMs ?? 500;
    this.maxReconnectAttempts = opts.maxReconnectAttempts ?? 0;
    this.onConnect = opts.onConnect;
    this.onEvent = opts.onEvent;
    this.onError = opts.onError;
    this.WebSocketImpl = opts.WebSocketImpl ?? WebSocket;
  }

  /** Open the connection. Idempotent — multiple calls are safe. */
  open(): void {
    if (this.closed || this.ws !== null) return;
    this._connect();
  }

  /** Permanently close the connection and stop reconnection. */
  close(): void {
    this.closed = true;
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      this.ws.close(1000, "client closed");
      this.ws = null;
    }
  }

  /** True once `close()` has been called. */
  get isClosed(): boolean {
    return this.closed;
  }

  // -------------------------------------------------------------------------
  // Internal
  // -------------------------------------------------------------------------

  private _connect(): void {
    const url = `${this.wsBaseUrl}${this.path}`;
    const ws = new this.WebSocketImpl(url);
    this.ws = ws;

    ws.onopen = () => {
      // Reset backoff on successful connection.
      this.attempt = 0;
    };

    ws.onmessage = (event: MessageEvent) => {
      let envelope: unknown;
      try {
        envelope = JSON.parse(String(event.data));
      } catch {
        return;
      }

      const hello = parseHelloFrame(envelope);
      if (hello) {
        this.onConnect?.(hello);
      } else {
        const parsed = parseWsEnvelope(envelope);
        if (parsed) {
          this._dispatchEvent(parsed);
        }
      }
    };

    ws.onerror = (event: Event) => {
      this.onError?.(event);
    };

    ws.onclose = () => {
      this.ws = null;
      if (!this.closed) {
        this._scheduleReconnect();
      }
    };
  }

  private _scheduleReconnect(): void {
    if (this.closed) return;
    if (
      this.maxReconnectAttempts > 0 &&
      this.attempt >= this.maxReconnectAttempts
    ) {
      return;
    }

    this.attempt += 1;
    const delay =
      this.baseReconnectDelayMs * 2 ** Math.min(this.attempt - 1, 8) +
      Math.floor(Math.random() * this.baseReconnectDelayMs);

    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      if (!this.closed) {
        this._connect();
      }
    }, delay);
  }

  private _dispatchEvent(envelope: WsEnvelope): void {
    this.onEvent?.(envelope);
    for (const handler of this._hookHandlers) {
      handler(envelope);
    }
  }
}

// ---------------------------------------------------------------------------
// Helper
// ---------------------------------------------------------------------------

function deriveWsBase(): string {
  if (typeof window === "undefined") return "ws://localhost:8000";
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function hasString(record: Record<string, unknown>, key: string): boolean {
  return typeof record[key] === "string";
}

export function isInstanceCreatedEnvelope(
  envelope: WsEnvelope,
): envelope is WsInstanceCreatedEnvelope {
  const record = envelope as unknown as Record<string, unknown>;
  return (
    envelope.type === "instance.created" &&
    hasString(record, "instance_id") &&
    hasString(record, "def_key") &&
    hasString(record, "def_version") &&
    hasString(record, "state") &&
    hasString(record, "actor_user_id") &&
    hasString(record, "tenant_id")
  );
}

export function isInstanceStateChangedEnvelope(
  envelope: WsEnvelope,
): envelope is WsInstanceStateChangedEnvelope {
  const record = envelope as unknown as Record<string, unknown>;
  return (
    envelope.type === "instance.state_changed" &&
    hasString(record, "instance_id") &&
    hasString(record, "def_key") &&
    hasString(record, "from_state") &&
    hasString(record, "to_state") &&
    hasString(record, "event") &&
    hasString(record, "transition_id") &&
    typeof record["terminal"] === "boolean" &&
    hasString(record, "actor_user_id") &&
    hasString(record, "tenant_id")
  );
}

function parseHelloFrame(value: unknown): WsHelloFrame | null {
  if (!isRecord(value) || value["type"] !== "hello") {
    return null;
  }
  const userId = value["user_id"];
  if (typeof userId !== "string") {
    return null;
  }
  return { type: "hello", user_id: userId };
}

function parseWsEnvelope(value: unknown): WsEnvelope | null {
  if (!isRecord(value) || typeof value["type"] !== "string") {
    return null;
  }
  const custom = value as WsCustomEnvelope;
  if (custom.type === "instance.created") {
    return isInstanceCreatedEnvelope(custom) ? custom : null;
  }
  if (custom.type === "instance.state_changed") {
    return isInstanceStateChangedEnvelope(custom) ? custom : null;
  }
  return custom;
}

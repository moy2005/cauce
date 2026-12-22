// Buzón de Cauce (ADR 0008). Django duerme en el plan gratuito de Render; este Worker no:
// recibe los webhooks, los guarda en D1, contesta enseguida y los entrega cuando despierta.
// También lo despierta a la hora del próximo horario, y solo entonces.
//
// No comprueba la firma de quien envía: los secretos viven cifrados en Django. Aquí se
// filtra por dirección conocida, tamaño y cantidad; Django decide al recibir.

import { isAuthentic, signedHeaders } from "./signing";
import * as store from "./store";
import type { Message } from "./store";

export interface Env {
  DB: D1Database;
  ORIGIN_URL: string;
  EDGE_SECRET: string;
}

const MAX_BODY = 256 * 1024;
const MAX_HEADERS = 16 * 1024;
const MAX_STATE = 1024 * 1024;
const CONCURRENCY = 6;
// `waitUntil` da 30 s después de contestar; el cron puede esperar a que Render arranque.
const DELIVER_TIMEOUT = 25_000;
const WAKE_TIMEOUT = 100_000;
// Respuestas de Django que no cambiarían al reintentar.
const FINAL = new Set([200, 202, 400, 401, 404, 409, 413]);
// No se guardan: credenciales y datos del transporte.
const DROPPED = /^(cookie|authorization|proxy-authorization|host|connection|content-length|accept-encoding|cf-.*|x-forwarded-.*|x-real-ip|x-cauce-.*)$/;

function reply(status: number, data: Record<string, string>): Response {
  return Response.json(data, { status, headers: { "cache-control": "no-store" } });
}

/** Lee como mucho `limit` bytes; `null` si hay más. */
async function readBody(request: Request, limit: number): Promise<Uint8Array | null> {
  if (Number(request.headers.get("content-length") ?? 0) > limit) return null;
  const chunks: Uint8Array[] = [];
  let size = 0;
  for await (const chunk of request.body ?? []) {
    size += chunk.byteLength;
    if (size > limit) return null;
    chunks.push(chunk);
  }
  const whole = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    whole.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return whole;
}

/** El texto exacto, o `null` si no es UTF-8: la firma cubre cada byte. */
function decode(bytes: Uint8Array): string | null {
  try {
    const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
    return text.includes("\0") ? null : text;
  } catch {
    return null;
  }
}

async function receive(request: Request, env: Env, ctx: ExecutionContext, hook: string) {
  if (!(await store.isKnownHook(env.DB, hook))) return reply(404, { code: "not_found" });
  const bytes = await readBody(request, MAX_BODY);
  if (bytes === null) return reply(413, { code: "too_large" });
  const body = decode(bytes);
  if (body === null) return reply(415, { code: "not_utf8" });
  const headers = JSON.stringify([...request.headers].filter(([name]) => !DROPPED.test(name)));
  if (headers.length > MAX_HEADERS) return reply(431, { code: "headers_too_large" });

  const message: Message = {
    id: crypto.randomUUID(),
    hook,
    received_at: Date.now(),
    headers,
    body,
    attempts: 0,
  };
  if (!(await store.put(env.DB, message, bytes.byteLength))) {
    return reply(429, { code: "inbox_full" });
  }
  ctx.waitUntil(deliverAll(env, [message]));
  return reply(202, { status: "queued" });
}

/** ¿Django ya se hizo cargo? Si no contesta él (Render arrancando), se reintenta. */
async function deliver(env: Env, message: Message): Promise<boolean> {
  try {
    const parts = [message.hook, String(message.received_at)];
    const signed = await signedHeaders(env.EDGE_SECRET, "deliver", Date.now(), parts, message.body);
    const headers = new Headers(JSON.parse(message.headers) as [string, string][]);
    for (const [name, value] of Object.entries(signed)) headers.set(name, value);
    headers.set("x-cauce-edge-received", String(message.received_at));
    const response = await fetch(`${env.ORIGIN_URL}/h/${message.hook}`, {
      method: "POST",
      headers,
      body: message.body,
      redirect: "manual",
      signal: AbortSignal.timeout(DELIVER_TIMEOUT),
    });
    await response.body?.cancel();
    return response.headers.has("x-cauce") && FINAL.has(response.status);
  } catch {
    return false;
  }
}

async function deliverAll(env: Env, messages: Message[]): Promise<void> {
  const done: string[] = [];
  const queue = [...messages];
  const worker = async () => {
    for (let next = queue.shift(); next; next = queue.shift()) {
      if (await deliver(env, next)) done.push(next.id);
    }
  };
  await Promise.all(Array.from({ length: CONCURRENCY }, worker));
  await store.remove(env.DB, done);
}

/** Despierta a Django y guarda lo que contesta: la próxima hora y los webhooks válidos. */
async function wake(env: Env): Promise<boolean> {
  try {
    const response = await fetch(`${env.ORIGIN_URL}/edge/wake`, {
      method: "POST",
      headers: await signedHeaders(env.EDGE_SECRET, "wake", Date.now()),
      redirect: "manual",
      signal: AbortSignal.timeout(WAKE_TIMEOUT),
    });
    if (!response.ok || !response.headers.has("x-cauce")) {
      console.warn("wake_failed", response.status);
      await response.body?.cancel();
      return false;
    }
    const state = store.parseState(await response.json());
    if (state) await store.saveState(env.DB, state);
    return state !== null;
  } catch (error) {
    console.warn("wake_failed", error instanceof Error ? error.name : "error");
    return false;
  }
}

export async function everyMinute(env: Env, now: number): Promise<void> {
  const expired = await store.expire(env.DB, now);
  if (expired) console.warn("webhooks_expired", expired);
  if (!(await store.claimWake(env.DB, now))) return;
  if (await wake(env)) await deliverAll(env, await store.claimDue(env.DB, now));
}

async function updateState(request: Request, env: Env): Promise<Response> {
  const bytes = await readBody(request, MAX_STATE);
  const body = bytes && decode(bytes);
  if (!body) return reply(400, { code: "invalid_state" });
  if (!(await isAuthentic(env.EDGE_SECRET, "state", request.headers, Date.now(), body))) {
    return reply(401, { code: "invalid_signature" });
  }
  const state = store.parseState(JSON.parse(body));
  if (!state) return reply(400, { code: "invalid_state" });
  await store.saveState(env.DB, state);
  return reply(200, { status: "ok" });
}

export default {
  async fetch(request, env, ctx): Promise<Response> {
    const { pathname } = new URL(request.url);
    const hook = /^\/h\/([\w-]{16,64})$/.exec(pathname)?.[1];
    if (hook) {
      if (request.method !== "POST") return reply(405, { code: "method_not_allowed" });
      return receive(request, env, ctx, hook);
    }
    if (pathname === "/state" && request.method === "PUT") return updateState(request, env);
    return reply(404, { code: "not_found" });
  },
  async scheduled(controller, env, ctx): Promise<void> {
    ctx.waitUntil(everyMinute(env, controller.scheduledTime));
  },
} satisfies ExportedHandler<Env>;

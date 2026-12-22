import { createExecutionContext, env, waitOnExecutionContext } from "cloudflare:test";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker, { everyMinute } from "../src/index";
import { isAuthentic, signedHeaders } from "../src/signing";

const HOOK = "abcdefghijklmnop12345678";
const NOW = Date.UTC(2026, 11, 21, 15, 0, 0);
const MINUTE = 60_000;

type Reply = (request: Request, body: string) => Response | Promise<Response>;
const calls: { url: string; headers: Headers; body: string }[] = [];
let django: Reply;

const accepted: Reply = () => fromDjango(202, { status: "accepted" });
const asleep: Reply = () => new Response("Bad gateway", { status: 502 });

function fromDjango(status: number, data: unknown): Response {
  return Response.json(data, { status, headers: { "x-cauce": "1" } });
}

function awake(next: number | null = null, onHook: Reply = accepted): Reply {
  return (request, body) =>
    request.url.endsWith("/edge/wake")
      ? fromDjango(200, { at: Date.now() / 1000, next_wake_at: next, hooks: [HOOK] })
      : onHook(request, body);
}

beforeEach(() => {
  vi.useFakeTimers({ now: NOW, toFake: ["Date"] });
  calls.length = 0;
  django = asleep;
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  vi.stubGlobal("fetch", async (input: RequestInfo, init?: RequestInit) => {
    const request = new Request(input, init);
    const body = await request.clone().text();
    calls.push({ url: request.url, headers: request.headers, body });
    return django(request, body);
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function call(path: string, init: RequestInit<IncomingRequestCfProperties> = {}): Promise<Response> {
  const ctx = createExecutionContext();
  const request = new Request<unknown, IncomingRequestCfProperties>(`https://edge.test${path}`, init);
  const response = await worker.fetch(request, env, ctx);
  await waitOnExecutionContext(ctx);
  return response;
}

const post = (body: BodyInit = '{"total":1}', headers: Record<string, string> = {}, hook = HOOK) =>
  call(`/h/${hook}`, { method: "POST", body, headers });

async function pushState(
  state: { at?: number; next_wake_at?: number | null; hooks?: string[] } = {},
  secret = env.EDGE_SECRET,
): Promise<Response> {
  const body = JSON.stringify({ at: Date.now() / 1000, next_wake_at: null, hooks: [HOOK], ...state });
  const headers = await signedHeaders(secret, "state", Date.now(), [], body);
  return call("/state", { method: "PUT", body, headers });
}

const pending = async () =>
  (await env.DB.prepare("SELECT COUNT(*) AS n FROM inbox").first<number>("n")) ?? 0;
const wakes = () => calls.filter((c) => c.url.endsWith("/edge/wake")).length;
const tick = (minutes: number) => {
  vi.setSystemTime(NOW + minutes * MINUTE);
  return everyMinute(env, NOW + minutes * MINUTE);
};

describe("firma", () => {
  it("coincide con la de Python (src/cauce/triggers/domain/edge.py)", async () => {
    const headers = await signedHeaders("s".repeat(32), "deliver", 1_700_000_000_000, ["hook", "5"], "ñ{}");
    // Calculada con cauce.triggers.domain.edge.sign; ver tests/unit/triggers/test_signatures.py.
    expect(headers["x-cauce-edge-signature"]).toBe("3f2a41e583ac0d1551f58119735b15c239d163156d9ca3d608b183fbba070511");
  });

  it("vence, y no sirve para otro propósito ni para otro cuerpo", async () => {
    const signed = new Headers(await signedHeaders("k", "state", NOW, [], "a"));
    expect(await isAuthentic("k", "state", signed, NOW, "a")).toBe(true);
    expect(await isAuthentic("k", "wake", signed, NOW, "a")).toBe(false);
    expect(await isAuthentic("k", "state", signed, NOW, "b")).toBe(false);
    expect(await isAuthentic("k", "state", signed, NOW + 6 * MINUTE, "a")).toBe(false);
    expect(await isAuthentic("", "state", signed, NOW, "a")).toBe(false);
  });
});

describe("recibir", () => {
  it("contesta 202 y entrega enseguida, con la hora de llegada firmada", async () => {
    await pushState();
    django = accepted;
    const response = await post('{"total":1}', {
      "webhook-id": "msg_1",
      authorization: "Bearer x",
      cookie: "a=b",
      "x-cauce-edge-received": "1",
    });
    expect(response.status).toBe(202);
    expect(await pending()).toBe(0);
    const [sent] = calls;
    expect(sent?.url).toBe(`https://django.test/h/${HOOK}`);
    expect(sent?.body).toBe('{"total":1}');
    expect(sent?.headers.get("webhook-id")).toBe("msg_1");
    expect(sent?.headers.get("x-cauce-edge-received")).toBe(String(NOW));
    expect(sent?.headers.has("authorization")).toBe(false);
    expect(sent?.headers.has("cookie")).toBe(false);
  });

  it("con Django dormido lo guarda y lo entrega al despertar", async () => {
    await pushState();
    expect((await post()).status).toBe(202);
    expect(await pending()).toBe(1);
    django = awake();
    await tick(2);
    expect(await pending()).toBe(0);
    const delivered = calls.at(-1);
    expect(delivered?.body).toBe('{"total":1}');
    expect(delivered?.headers.get("x-cauce-edge-received")).toBe(String(NOW)); // la hora original
  });

  it("rechaza direcciones desconocidas sin guardar nada", async () => {
    expect((await post()).status).toBe(404); // Django aún no avisó
    await pushState();
    expect((await post("{}", {}, "otra-direccion-cualquiera")).status).toBe(404);
    expect((await call(`/h/${HOOK}`)).status).toBe(405);
    expect((await call("/")).status).toBe(404);
    expect(await pending()).toBe(0);
  });

  it("limita tamaño y codificación", async () => {
    await pushState();
    expect((await post("x".repeat(256 * 1024))).status).toBe(202);
    expect((await post("x".repeat(256 * 1024 + 1))).status).toBe(413);
    expect((await post(new Uint8Array([0xff, 0xfe]))).status).toBe(415);
    expect((await post("a\0b")).status).toBe(415);
    expect((await post("{}", { "x-enorme": "y".repeat(17_000) })).status).toBe(431);
  });

  it("conserva cada byte: acentos, emoji y BOM", async () => {
    await pushState();
    const body = "\ufeff{\"a\":\"ñ🚀\"}\r\n";
    await post(body);
    const stored = await env.DB.prepare("SELECT body FROM inbox").first<string>("body");
    expect(new TextEncoder().encode(stored ?? "")).toEqual(new TextEncoder().encode(body));
  });

  it("no deja que una dirección llene la base", async () => {
    await pushState();
    const row = env.DB.prepare(
      "INSERT INTO inbox (id, hook, received_at, headers, body, size, next_try_at) VALUES (?, ?, ?, '[]', '', 0, ?)",
    );
    await env.DB.batch(
      Array.from({ length: 500 }, (_, i) => row.bind(`r${i}`, HOOK, NOW, NOW + MINUTE)),
    );
    expect((await post()).status).toBe(429);
  });
});

describe("entregar", () => {
  it.each([
    [202, true, true],
    [401, true, true],
    [404, true, true],
    [403, true, false], // el secreto del buzón está mal: se conserva
    [500, true, false],
    [429, true, false],
    [404, false, false], // contestó Render, no Django
    [200, false, false],
  ])("respuesta %i (de Django: %s) → entregado: %s", async (status, isDjango, done) => {
    await pushState();
    django = () => (isDjango ? fromDjango(status, {}) : new Response("", { status }));
    await post();
    expect(await pending()).toBe(done ? 0 : 1);
  });

  it("espacia los reintentos y se rinde a las 24 horas", async () => {
    await pushState();
    await post();
    django = awake(null, asleep);
    await tick(1);
    await tick(1.5); // aún no toca
    expect(calls.filter((c) => c.url.includes("/h/")).length).toBe(2);
    await tick(24 * 60 + 1);
    expect(await pending()).toBe(0);
  });

  it("entrega por tandas de 40, en orden de llegada", async () => {
    await pushState();
    const row = env.DB.prepare(
      "INSERT INTO inbox (id, hook, received_at, headers, body, size, next_try_at) VALUES (?, ?, ?, '[]', ?, 1, ?)",
    );
    await env.DB.batch(
      Array.from({ length: 45 }, (_, i) => row.bind(`r${i}`, HOOK, NOW + i, String(i), NOW)),
    );
    django = awake();
    await tick(1);
    expect(await pending()).toBe(5);
    expect(calls.length).toBeLessThanOrEqual(50); // tope de subpeticiones gratis
    await tick(2);
    expect(await pending()).toBe(0);
  });

  it("no junta más de 2 MB por tanda, pero uno solo siempre pasa", async () => {
    await pushState();
    const row = env.DB.prepare(
      "INSERT INTO inbox (id, hook, received_at, headers, body, size, next_try_at) VALUES (?, ?, ?, '[]', '', ?, ?)",
    );
    await env.DB.batch([
      row.bind("a", HOOK, NOW, 2_500_000, NOW),
      row.bind("b", HOOK, NOW + 1, 100, NOW),
    ]);
    django = awake();
    await tick(1);
    expect(await pending()).toBe(1);
  });
});

describe("despertar", () => {
  it("no toca a Django si no hay nada que hacer", async () => {
    await tick(0); // sin estado todavía
    await pushState({ next_wake_at: NOW / 1000 + 600 });
    for (let minute = 1; minute < 10; minute++) await tick(minute);
    expect(calls.length).toBe(0);
  });

  it("lo despierta a la hora y aprende la siguiente", async () => {
    await pushState({ next_wake_at: NOW / 1000 + 600 });
    django = awake(NOW / 1000 + 3600);
    await tick(10);
    expect(wakes()).toBe(1);
    const signed = calls[0]?.headers ?? new Headers();
    expect(await isAuthentic(env.EDGE_SECRET, "wake", signed, Date.now(), "")).toBe(true);
    for (let minute = 11; minute < 60; minute++) await tick(minute);
    expect(wakes()).toBe(1);
    await tick(60);
    expect(wakes()).toBe(2);
  });

  it("si no contesta, insiste cada 2 minutos y no antes", async () => {
    await pushState({ next_wake_at: NOW / 1000 });
    await tick(0);
    await tick(1);
    expect(wakes()).toBe(1);
    await tick(2);
    expect(wakes()).toBe(2);
  });

  it("dos invocaciones a la vez lo despiertan una sola vez", async () => {
    await pushState({ next_wake_at: NOW / 1000 });
    django = awake(null);
    await Promise.all([tick(0), tick(0), tick(0)]);
    expect(wakes()).toBe(1);
  });
});

describe("avisos de Django", () => {
  it("exige firma y forma válidas", async () => {
    expect((await pushState({}, "otro secreto")).status).toBe(401);
    expect((await call("/state", { method: "PUT", body: "{}" })).status).toBe(401);
    expect((await pushState({ hooks: [1] as unknown as string[] })).status).toBe(400);
    expect((await pushState()).status).toBe(200);
  });

  it("ignora un aviso viejo que llega tarde", async () => {
    await pushState({ at: 200, next_wake_at: 5 });
    await pushState({ at: 100, next_wake_at: 1 });
    expect(await env.DB.prepare("SELECT next_wake_at FROM state").first("next_wake_at")).toBe(5);
  });
});

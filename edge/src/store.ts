// Lo que el buzón guarda en D1. En el plan gratuito: 50 consultas por invocación.

export interface State {
  at: number;
  next_wake_at: number | null;
  hooks: string[];
}

export interface Message {
  id: string;
  hook: string;
  received_at: number;
  headers: string;
  body: string;
  attempts: number;
}

const MINUTE = 60_000;
export const EXPIRES_AFTER = 24 * 60 * MINUTE;
// Lo que cabe por invocación: 50 subpeticiones y 10 ms de CPU en el plan gratuito.
export const BATCH = 40;
const BATCH_BYTES = 2_000_000;
// Topes de lo guardado: quien conozca una dirección no puede llenar la base (500 MB gratis).
const MAX_PER_HOOK = 500;
const MAX_BYTES = 200_000_000;
const WAKE_LEASE = 2 * MINUTE;

export function parseState(data: unknown): State | null {
  const s = data as Partial<State> | null;
  if (!s || typeof s !== "object" || typeof s.at !== "number") return null;
  if (s.next_wake_at !== null && typeof s.next_wake_at !== "number") return null;
  if (!Array.isArray(s.hooks) || !s.hooks.every((hook) => typeof hook === "string")) return null;
  return { at: s.at, next_wake_at: s.next_wake_at, hooks: s.hooks };
}

/** Un aviso viejo que llega tarde no pisa a uno más nuevo. */
export async function saveState(db: D1Database, state: State): Promise<void> {
  await db
    .prepare(
      `INSERT INTO state (id, sent_at, next_wake_at, hooks) VALUES (1, ?1, ?2, ?3)
       ON CONFLICT (id) DO UPDATE SET sent_at = ?1, next_wake_at = ?2, hooks = ?3, waking_until = 0
       WHERE state.sent_at <= ?1`,
    )
    .bind(state.at, state.next_wake_at, JSON.stringify(state.hooks))
    .run();
}

export async function isKnownHook(db: D1Database, hook: string): Promise<boolean> {
  const row = await db
    .prepare("SELECT 1 FROM state, json_each(state.hooks) AS h WHERE h.value = ?")
    .bind(hook)
    .first();
  return row !== null;
}

/** Devuelve `false` si ya no cabe. `next_try_at` da tiempo a la entrega inmediata. */
export async function put(db: D1Database, message: Message, size: number): Promise<boolean> {
  const result = await db
    .prepare(
      `INSERT INTO inbox (id, hook, received_at, headers, body, size, next_try_at)
       SELECT ?1, ?2, ?3, ?4, ?5, ?6, ?7
       WHERE (SELECT COUNT(*) FROM inbox WHERE hook = ?2) < ${MAX_PER_HOOK}
         AND (SELECT COALESCE(SUM(size), 0) FROM inbox) < ${MAX_BYTES}`,
    )
    .bind(
      message.id,
      message.hook,
      message.received_at,
      message.headers,
      message.body,
      size,
      message.received_at + MINUTE,
    )
    .run();
  return result.meta.changes > 0;
}

/** ¿Toca despertar a Django? Si sí, aparta el turno: solo una invocación lo despierta. */
export async function claimWake(db: D1Database, now: number): Promise<boolean> {
  const result = await db
    .prepare(
      `UPDATE state SET waking_until = ?1 + ${WAKE_LEASE}
       WHERE waking_until <= ?1
         AND (next_wake_at * 1000 <= ?1 OR EXISTS (SELECT 1 FROM inbox WHERE next_try_at <= ?1))`,
    )
    .bind(now)
    .run();
  return result.meta.changes > 0;
}

/** Toma los más antiguos y corre su próximo intento: 1, 2, 4… hasta 60 minutos. */
export async function claimDue(db: D1Database, now: number): Promise<Message[]> {
  const { results } = await db
    .prepare(
      `UPDATE inbox
       SET attempts = attempts + 1, next_try_at = ?1 + ${MINUTE} * MIN(60, 1 << MIN(attempts, 6))
       WHERE id IN (
         SELECT id FROM (
           SELECT id, size, SUM(size) OVER (ORDER BY received_at, id) AS total
           FROM inbox WHERE next_try_at <= ?1
           ORDER BY received_at, id LIMIT ${BATCH}
         ) WHERE total <= ${BATCH_BYTES} OR total = size
       )
       RETURNING id, hook, received_at, headers, body, attempts`,
    )
    .bind(now)
    .all<Message>();
  return results.sort((a, b) => a.received_at - b.received_at);
}

export async function remove(db: D1Database, ids: string[]): Promise<void> {
  if (ids.length === 0) return;
  await db
    .prepare("DELETE FROM inbox WHERE id IN (SELECT value FROM json_each(?))")
    .bind(JSON.stringify(ids))
    .run();
}

export async function expire(db: D1Database, now: number): Promise<number> {
  const result = await db
    .prepare("DELETE FROM inbox WHERE received_at < ?")
    .bind(now - EXPIRES_AFTER)
    .run();
  return result.meta.changes;
}

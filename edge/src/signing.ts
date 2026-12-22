// Mensajes firmados entre el buzón y Django. Mismo formato que
// src/cauce/triggers/domain/edge.py: propósito, hora y partes, una por línea, y el cuerpo.

const TOLERANCE_S = 300;
const encoder = new TextEncoder();

async function key(secret: string, usage: "sign" | "verify"): Promise<CryptoKey> {
  const raw = encoder.encode(secret);
  return crypto.subtle.importKey("raw", raw, { name: "HMAC", hash: "SHA-256" }, false, [usage]);
}

function message(purpose: string, timestamp: number, parts: string[], body: string): Uint8Array {
  return encoder.encode([purpose, String(timestamp), ...parts].join("\n") + "\n" + body);
}

export async function signedHeaders(
  secret: string,
  purpose: string,
  now: number,
  parts: string[] = [],
  body = "",
): Promise<Record<string, string>> {
  const timestamp = Math.floor(now / 1000);
  const content = message(purpose, timestamp, parts, body);
  const mac = await crypto.subtle.sign("HMAC", await key(secret, "sign"), content);
  const hex = [...new Uint8Array(mac)].map((b) => b.toString(16).padStart(2, "0")).join("");
  return { "x-cauce-edge-timestamp": String(timestamp), "x-cauce-edge-signature": hex };
}

export async function isAuthentic(
  secret: string,
  purpose: string,
  headers: Headers,
  now: number,
  body: string,
): Promise<boolean> {
  const rawTimestamp = headers.get("x-cauce-edge-timestamp") ?? "";
  const signature = headers.get("x-cauce-edge-signature") ?? "";
  if (!secret || !/^\d{1,12}$/.test(rawTimestamp) || !/^[0-9a-f]{64}$/.test(signature)) return false;
  const timestamp = Number(rawTimestamp);
  if (Math.abs(now / 1000 - timestamp) > TOLERANCE_S) return false;
  const mac = Uint8Array.from(signature.match(/../g) ?? [], (pair) => parseInt(pair, 16));
  const content = message(purpose, timestamp, [], body);
  // `verify` compara en tiempo constante.
  return crypto.subtle.verify("HMAC", await key(secret, "verify"), mac, content);
}

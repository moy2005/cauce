import { applyD1Migrations, env } from "cloudflare:test";
import { beforeEach } from "vitest";

beforeEach(async () => {
  await applyD1Migrations(env.DB, env.MIGRATIONS);
  await env.DB.batch([env.DB.prepare("DELETE FROM inbox"), env.DB.prepare("DELETE FROM state")]);
});

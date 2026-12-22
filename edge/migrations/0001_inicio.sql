-- Lo que Django le deja dicho al buzón: una sola fila.
CREATE TABLE state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  sent_at REAL NOT NULL,
  next_wake_at INTEGER,
  hooks TEXT NOT NULL,
  -- Mientras alguien está despertando a Django, los demás no lo intentan.
  waking_until INTEGER NOT NULL DEFAULT 0
);

-- Webhooks que Django aún no recibió. Se borran al entregarse o a las 24 horas.
CREATE TABLE inbox (
  id TEXT PRIMARY KEY,
  hook TEXT NOT NULL,
  received_at INTEGER NOT NULL,
  headers TEXT NOT NULL,
  body TEXT NOT NULL,
  size INTEGER NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  next_try_at INTEGER NOT NULL
);
CREATE INDEX inbox_due ON inbox (next_try_at);
CREATE INDEX inbox_hook ON inbox (hook, size);

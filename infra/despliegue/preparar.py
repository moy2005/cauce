"""Prepara la publicación gratuita: base en Neon y buzón en Cloudflare.

    uv run python infra/despliegue/preparar.py base      # roles, permisos, migraciones y llaves
    uv run python infra/despliegue/preparar.py buzon     # Worker y D1

Deja en `.env.render` lo que se pega en Render. Ese archivo no se sube a GitHub y nada secreto se
muestra en pantalla. Se puede repetir: conserva las llaves y la contraseña que
usa la aplicación, y renueva la de las migraciones.
Guía completa: docs/operacion/publicar.md
"""

import base64
import getpass
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NoReturn
from urllib.parse import quote, urlsplit, urlunsplit

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / ".env.render"
EDGE = ROOT / "edge"
WRANGLER = EDGE / "wrangler.jsonc"
DATABASE = "cauce"
MIGRATOR, APP = "cauce_migrator", "cauce_app"
GITHUB_SECRET = "MIGRATOR_DATABASE_URL"  # noqa: S105 - es el nombre, no el valor

# Lo que no es secreto. Los topes cuidan los planes gratuitos (ADR 0012 y 0013).
FIXED = {
    "DISPATCHER": "embedded",
    "DATABASE_POOL_SIZE": "5",
    "CLIENT_IP_HEADER": "CF-Connecting-IP",
    "SCHEDULE_MIN_MINUTES": "60",
    "RUNS_PER_DAY": "500",
    "DEMO_ENABLED": "true",
}


def stop(message: str) -> NoReturn:
    sys.exit(f"\n{message}")


def load() -> dict[str, str]:
    if not OUTPUT.exists():
        return {}
    lines = OUTPUT.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def save(values: dict[str, str]) -> None:
    body = "".join(f"{key}={value}\n" for key, value in values.items())
    OUTPUT.write_text(body, encoding="utf-8", newline="\n")
    OUTPUT.chmod(0o600)


def with_role(owner_url: str, role: str, password: str) -> str:
    """La misma dirección, con otro usuario y la base de Cauce."""
    parts = urlsplit(owner_url)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    netloc = f"{role}:{quote(password, safe='')}@{host}{port}"
    return urlunsplit((parts.scheme, netloc, f"/{DATABASE}", parts.query, ""))


def in_cauce(owner_url: str) -> str:
    """La dirección de la persona dueña, pero en la base de Cauce."""
    return urlunsplit(urlsplit(owner_url)._replace(path=f"/{DATABASE}"))


def password_in(url: str) -> str:
    return urlsplit(url).password or ""


def check_empty(owner_url: str) -> None:
    """Solo se cambia de dueño una base vacía: con tablas de otro, podría no ser la nuestra."""
    with psycopg.connect(in_cauce(owner_url), autocommit=True) as db:
        others = db.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE c.relkind IN ('r', 'p', 'v', 'm', 'S') AND n.nspname <> 'information_schema'"
            " AND n.nspname NOT LIKE 'pg\\_%'"
        ).fetchone()
    if others is None or others[0]:
        stop(
            f"La base «{DATABASE}» ya existe y tiene tablas, así que no la toco. Crea otro proyecto"
            " en Neon y usa su dirección."
        )


def own_schema(owner_url: str) -> None:
    """Quien migra necesita crear tablas en `public`, sea quien sea el dueño del esquema."""
    with psycopg.connect(in_cauce(owner_url), autocommit=True) as db:
        can = "SELECT has_schema_privilege(%s, 'public', 'CREATE')"
        names = {"role": sql.Identifier(MIGRATOR), "app": sql.Identifier(APP)}
        if db.execute(can, (MIGRATOR,)).fetchone() != (True,):
            db.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {role}").format(**names))
            db.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {app}").format(**names))
        if db.execute(can, (MIGRATOR,)).fetchone() != (True,):
            stop(f"Neon no deja que «{MIGRATOR}» cree tablas en la base «{DATABASE}».")


def create_roles(owner_url: str, passwords: dict[str, str]) -> None:
    """Mínimo privilegio, como en local: uno cambia tablas, el otro solo lee y escribe filas."""
    with psycopg.connect(owner_url, autocommit=True) as db:
        for role, password in passwords.items():
            exists = db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            verb = sql.SQL("ALTER" if exists else "CREATE")
            db.execute(
                sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
                    verb, sql.Identifier(role), sql.Literal(password)
                )
            )
        # Para crear la base a su nombre y fijar sus permisos hay que pertenecer a ese rol.
        db.execute(sql.SQL("GRANT {} TO CURRENT_USER").format(sql.Identifier(MIGRATOR)))
        owner = db.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = %s", (DATABASE,)
        ).fetchone()
        names = {"db": sql.Identifier(DATABASE), "role": sql.Identifier(MIGRATOR)}
        if owner is None:
            db.execute(sql.SQL("CREATE DATABASE {db} OWNER {role}").format(**names))
        elif owner[0] != MIGRATOR:  # ya existía, por ejemplo creada desde la página de Neon
            check_empty(owner_url)
            db.execute(sql.SQL("ALTER DATABASE {db} OWNER TO {role}").format(**names))
    own_schema(owner_url)
    migrator_url = with_role(owner_url, MIGRATOR, passwords[MIGRATOR])
    with psycopg.connect(migrator_url, autocommit=True) as db:
        app = sql.Identifier(APP)
        for statement in (
            "REVOKE ALL ON DATABASE {db} FROM PUBLIC",
            "GRANT CONNECT ON DATABASE {db} TO {app}",
            "GRANT USAGE ON SCHEMA public TO {app}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public"
            " GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {app}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {app}",
        ):
            db.execute(sql.SQL(statement).format(app=app, db=sql.Identifier(DATABASE)))


def migrate(migrator_url: str) -> None:
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "config.settings.local",
        "DJANGO_SECRET_KEY": "solo-para-migrar",
        "ENCRYPTION_KEYS": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "DATABASE_URL": migrator_url,
    }
    command = [sys.executable, "manage.py", "migrate", "--noinput", "--verbosity", "0"]
    if subprocess.run(command, cwd=ROOT, env=env, check=False).returncode:
        stop("Las migraciones fallaron: revisa el mensaje de arriba y vuelve a intentarlo.")


def save_in_github(migrator_url: str) -> bool:
    """GitHub Actions aplica las migraciones en cada publicación. El valor va por la entrada
    estándar para que no aparezca en la lista de procesos."""
    gh = shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"
    if not Path(gh).exists():
        return False
    command = [gh, "secret", "set", GITHUB_SECRET]
    return (
        subprocess.run(command, cwd=ROOT, input=migrator_url, text=True, check=False).returncode
        == 0
    )


def find_address(text: str) -> tuple[str, str]:
    """La dirección dentro de lo copiado (Neon también la da como `psql '…'`), o qué falta."""
    found = re.search(r"postgres(?:ql)?://[^@\s'\"]+@[^/\s'\"]+/[^\s'\"]+", text)
    if found is None:
        return "", "No veo una dirección que empiece con postgresql:// en lo que copiaste."
    address = found.group()
    if "-pooler." in address:
        return "", "Esa es la dirección con «pooler». Apaga «Connection pooling» y copia la otra."
    if "***" in address:
        return "", "La contraseña salió con asteriscos. En Neon usa el botón «Copy snippet»."
    return address, ""


def clipboard() -> str:
    """Lo copiado, en Windows. Ahí la entrada oculta no acepta Ctrl+V: llega un carácter ^V."""
    shell = shutil.which("powershell")
    if shell is None:
        return ""
    command = [shell, "-NoProfile", "-Command", "Get-Clipboard -Raw"]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    return done.stdout


def ask_address() -> str:
    if given := os.environ.get("NEON_OWNER_URL"):
        address, problem = find_address(given)
        return address or stop(problem)
    windows = sys.platform == "win32"
    print("En Neon: tu proyecto, Connect, apaga «Connection pooling» y copia la dirección.")
    prompt = "Pégala aquí (no se verá) y presiona Enter: "
    if windows:
        prompt = "Con la dirección copiada, presiona Enter aquí. No hace falta pegarla: "
    while True:
        typed = getpass.getpass(prompt)
        address, problem = find_address(typed)
        if not address and windows:
            address, problem = find_address(clipboard())
        if address:
            print("Dirección recibida.")
            return address
        print(f"{problem}\nCópiala y vuelve a presionar Enter, o Ctrl+C para salir.")


def base() -> None:
    owner_url = ask_address()
    values = load()
    passwords = {
        MIGRATOR: secrets.token_urlsafe(32),
        APP: password_in(values.get("DATABASE_URL", "")) or secrets.token_urlsafe(32),
    }
    print("Creando usuarios, permisos y base…")
    try:
        create_roles(owner_url, passwords)
    except psycopg.Error as error:
        stop(
            f"Neon no aceptó el cambio: {type(error).__name__}. {error.diag.message_primary or ''}"
        )
    migrator_url = with_role(owner_url, MIGRATOR, passwords[MIGRATOR])
    print("Aplicando migraciones…")
    migrate(migrator_url)

    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    save(
        {
            "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
            "ENCRYPTION_KEYS": key,
            "EDGE_SECRET": secrets.token_urlsafe(48),
            **values,
            **FIXED,
            "DATABASE_URL": with_role(owner_url, APP, passwords[APP]),
        }
    )
    print(f"Listo. Los valores para Render quedaron en {OUTPUT.name}.")
    if save_in_github(migrator_url):
        print(f"También guardé {GITHUB_SECRET} como secreto de GitHub.")
    else:
        print(f"No pude guardar {GITHUB_SECRET} en GitHub: inicia sesión con gh y repite.")


def wrangler(*args: str, text: str | None = None) -> str:
    npx = shutil.which("npx")
    if npx is None:
        stop("Falta Node 22: https://nodejs.org")
    done = subprocess.run(
        [str(npx), "wrangler", *args],
        cwd=EDGE,
        input=text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "WRANGLER_HIDE_BANNER": "true", "CI": "true"},
        check=False,
    )
    if done.returncode:
        stop(f"wrangler {args[0]} falló:\n{(done.stderr or done.stdout).strip()[-1500:]}")
    return done.stdout


def buzon() -> None:
    values = load()
    if "EDGE_SECRET" not in values:
        stop("Primero corre: uv run python infra/despliegue/preparar.py base")
    config = WRANGLER.read_text(encoding="utf-8")
    databases = json.loads(wrangler("d1", "list", "--json"))
    found = next((d["uuid"] for d in databases if d["name"] == "cauce-edge"), None)
    if found is None:
        print("Creando la base D1…")
        wrangler("d1", "create", "cauce-edge")
        databases = json.loads(wrangler("d1", "list", "--json"))
        found = next(d["uuid"] for d in databases if d["name"] == "cauce-edge")
    config = re.sub(r'"database_id": "[^"]*"', f'"database_id": "{found}"', config)
    WRANGLER.write_text(config, encoding="utf-8", newline="\n")
    print("Aplicando migraciones de D1 y publicando el Worker…")
    wrangler("d1", "migrations", "apply", "cauce-edge", "--remote")
    output = wrangler("deploy")
    wrangler("secret", "put", "EDGE_SECRET", text=values["EDGE_SECRET"])
    url = re.search(r"https://[\w.-]+\.workers\.dev", output)
    if url is None:
        stop("El Worker se publicó, pero no encontré su dirección. Cópiala de Cloudflare.")
    else:
        save({**values, "EDGE_URL": url.group(0)})
        print(f"Listo: {url.group(0)}. Lo agregué a {OUTPUT.name}.")


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):  # la consola de Windows no siempre usa UTF-8
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    commands = {"base": base, "buzon": buzon}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        stop(__doc__ or "")
    commands[sys.argv[1]]()

"""Pruebas contra un Cauce completo, con la imagen de producción. No toca el de desarrollo.

    uv run python infra/pruebas/correr.py subir      # construye y arranca (puerto 8020)
    uv run python infra/pruebas/correr.py carga      # 50 ejecuciones simultáneas de 10 pasos
    uv run python infra/pruebas/correr.py respaldo   # copia, restaura y compara
    uv run python infra/pruebas/correr.py zap        # escaneo activo con sesión iniciada
    uv run python infra/pruebas/correr.py zap-publico  # escaneo activo de lo que se ve sin cuenta
    uv run python infra/pruebas/correr.py bajar      # borra el entorno y su base

Todo entra por HTTP, como lo haría una persona o un programa. Los resultados quedan en
var/pruebas/, que no se sube a GitHub.
"""

import argparse
import base64
import concurrent.futures
import hashlib
import hmac
import json
import os
import re
import secrets
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "var" / "pruebas"
COMPOSE = ["docker", "compose", "-f", str(ROOT / "infra" / "pruebas" / "compose.yaml")]
MAIL = "http://127.0.0.1:8021"
BASE = "http://127.0.0.1:8020"  # con «localhost», Windows prueba antes IPv6 y suma 200 ms
SCOPES = ("workflows.view", "workflows.edit", "triggers.edit", "runs.view", "runs.execute")

FLOWS, RUNS_PER_FLOW = 10, 5  # 50 a la vez: cada flujo admite 5 simultáneas
CALM = 60  # webhooks uno tras otro: el uso normal
BURST = 200  # de cuatro en cuatro, con el motor todavía ocupado
MAX_ACCEPT_P95_MS = 300
MAX_WEB_CONNECTIONS = 10
# Ficticia: solo sirve para guardar algo cifrado y ver que se recupera.
SLACK_URL = "https://hooks.slack.com/services/T000/B000/" + "ejemplo"
FINISHED = {"succeeded", "failed", "cancelled", "timed_out"}


def say(text: str) -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def environment() -> dict[str, str]:
    """Llaves propias de cada entorno, al azar, guardadas junto a los resultados."""
    path = OUT / "llaves.json"
    if not path.exists():
        OUT.mkdir(parents=True, exist_ok=True)
        keys = {
            "CAUCE_PRUEBAS_SECRET": secrets.token_hex(40),
            "CAUCE_PRUEBAS_KEYS": new_key(),
        }
        path.write_text(json.dumps(keys), encoding="utf-8")
    return {**os.environ, **json.loads(path.read_text(encoding="utf-8"))}


def new_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def compose(*args: str, check: bool = True, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*COMPOSE, *args],
        env=environment(),
        input=stdin,
        check=check,
        text=True,
        encoding="utf-8",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


@dataclass
class Person:
    """Una persona con el navegador. Le dice a Django que la conexión llegó por HTTPS, como
    hace el proxy de Render."""

    client: httpx.Client = field(default_factory=lambda: httpx.Client(base_url=BASE, timeout=30))
    cookies: dict[str, str] = field(default_factory=dict)

    def request(self, method: str, path: str, data: Any = None) -> httpx.Response:
        headers = {
            "X-Forwarded-Proto": "https",
            "Origin": BASE.replace("http:", "https:"),
            "Cookie": self.cookie,
        }
        if method == "POST":
            data = {**(data or {}), "csrfmiddlewaretoken": self.cookies.get("csrftoken", "")}
        response = self.client.request(method, path, data=data, headers=headers)
        for raw in response.headers.get_list("set-cookie"):
            self.cookies.update({name: item.value for name, item in SimpleCookie(raw).items()})
        if response.status_code >= 400:
            raise SystemExit(f"{method} {path} respondió {response.status_code}")
        return response

    @property
    def cookie(self) -> str:
        return "; ".join(f"{name}={value}" for name, value in self.cookies.items())


@dataclass
class Space:
    person: Person
    slug: str
    token: str

    def api(self, method: str, path: str, body: Any = None) -> Any:
        headers = {"Authorization": f"Bearer {self.token}", "X-Forwarded-Proto": "https"}
        url = f"/api/v1/{path}"
        response = self.person.client.request(method, url, json=body, headers=headers)
        if response.status_code >= 400:
            raise SystemExit(f"{method} {url}: {response.status_code} {response.text[:300]}")
        return response.json()


def sign_up() -> Person:
    """Una sola cuenta por entorno: el registro admite 5 por hora desde la misma dirección."""
    path = OUT / "sesion.json"
    person = Person()
    if path.exists():
        person.cookies = json.loads(path.read_text(encoding="utf-8"))
        return person
    register(person, f"carga-{secrets.token_hex(6)}@ejemplo.com")
    path.write_text(json.dumps(person.cookies), encoding="utf-8")
    return person


def register(person: Person, email: str) -> None:
    person.request("GET", "/registro/")
    password = secrets.token_urlsafe(18)
    person.request(
        "POST",
        "/registro/",
        {
            "full_name": "Persona de carga",
            "email": email,
            "password1": password,
            "password2": password,
        },
    )


def new_space() -> Space:
    """Espacio y token nuevos, por las mismas pantallas que usa cualquiera."""
    person = sign_up()
    person.request("GET", "/espacios/")
    created = person.request("POST", "/espacios/", {"name": f"Carga {secrets.token_hex(3)}"})
    slug = created.headers["location"].split("/")[2]
    page = f"/e/{slug}/tokens/"
    person.request("GET", page)
    person.request("POST", page, {"name": "carga", "days": "30", "scopes": list(SCOPES)})
    found = re.search(r"cau_[a-z0-9]{8}_[\w-]{30,}", person.request("GET", page).text)
    if found is None:
        raise SystemExit("No se pudo leer el token recién creado.")
    return Space(person, slug, found.group())


def ten_nodes() -> dict[str, Any]:
    """Diez pasos: tres ramas en paralelo, condiciones, unión y una fila guardada."""

    def step(key: str, plugin: str = "transform", **config: Any) -> dict[str, Any]:
        return {"key": key, "plugin": plugin, "config": config or {"output": {"paso": key}}}

    nodes = [step("inicio", "trigger", sample={"body": {"n": 1}})]
    edges = []
    for branch in "abc":
        nodes += [step(f"{branch}1"), step(f"{branch}2")]
        edges += [("inicio", f"{branch}1"), (f"{branch}1", f"{branch}2"), (f"{branch}2", "union")]
    values = {"n": "{{ trigger.body.n }}"}
    nodes += [
        step("union", output={"n": "{{ trigger.body.n }}"}),
        step("guardar", "datastore_insert", table="carga", values=values),
        step("fin"),
    ]
    edges += [("union", "guardar"), ("guardar", "fin")]
    return {"nodes": nodes, "edges": [{"source": a, "target": b} for a, b in edges]}


@dataclass
class Hook:
    url: str
    secret: str

    def send(self, client: httpx.Client, number: int) -> tuple[int, float]:
        body = json.dumps({"n": number}).encode()
        event, stamp = secrets.token_hex(12), str(int(time.time()))
        key = base64.b64decode(self.secret.removeprefix("whsec_"))
        digest = hmac.new(key, f"{event}.{stamp}.".encode() + body, hashlib.sha256).digest()
        headers = {
            "Content-Type": "application/json",
            "X-Forwarded-Proto": "https",
            "webhook-id": event,
            "webhook-timestamp": stamp,
            "webhook-signature": "v1," + base64.b64encode(digest).decode(),
        }
        start = time.perf_counter()
        response = client.post(self.url, content=body, headers=headers)
        return response.status_code, (time.perf_counter() - start) * 1000


def prepare_flows(space: Space, count: int) -> list[Hook]:
    space.person.request("POST", f"/e/{space.slug}/tablas/nueva/", {"name": "carga"})
    hooks = []
    for number in range(count):
        flow = space.api("POST", "workflows/", {"name": f"Carga {number}"})["id"]
        space.api("PUT", f"workflows/{flow}/draft/", ten_nodes())
        space.api("POST", f"workflows/{flow}/publish/")
        hook = {"kind": "webhook", "name": "carga"}
        made = space.api("POST", f"workflows/{flow}/triggers/", hook)
        hooks.append(Hook(made["url"], made["secret"]))
    return hooks


def wait_until_done(space: Space, total: int, limit_s: float) -> dict[str, int]:
    """Cuenta por estado en el panel del motor hasta que no quede nada en curso."""
    deadline = time.monotonic() + limit_s
    sql = (
        "SELECT r.status || ' ' || count(*) FROM run r "
        "JOIN workflow_version v ON v.id = r.version_id JOIN workflow w ON w.id = v.workflow_id "
        "JOIN workspace s ON s.id = w.workspace_id WHERE s.slug = :'slug' GROUP BY r.status"
    )
    while True:
        lines = query(sql, slug=space.slug).splitlines()
        found = {line.split()[0]: int(line.split()[1]) for line in lines}
        if found.keys() <= FINISHED and sum(found.values()) >= total:
            return found
        if time.monotonic() > deadline:
            return found
        time.sleep(0.3)


def query(sql: str, **values: str) -> str:
    """Los valores van aparte, como variables de psql: nunca dentro del texto de la consulta."""
    variables = [part for name, value in values.items() for part in ("-v", f"{name}={value}")]
    psql = ["exec", "-T", "db", "psql", "-U", "postgres", "-d", "cauce", "-XAt", *variables]
    return compose(*psql, stdin=sql).stdout.strip()


def fire(hooks: list[Hook], total: int, at_once: int) -> tuple[list[float], list[int]]:
    with (
        httpx.Client(timeout=30, limits=httpx.Limits(max_connections=at_once)) as client,
        concurrent.futures.ThreadPoolExecutor(at_once) as pool,
    ):
        sent = [pool.submit(hooks[n % len(hooks)].send, client, n) for n in range(total)]
        results = [item.result() for item in sent]
    return [ms for _, ms in results], [code for code, _ in results if code != 202]


def p95(values: list[float]) -> float:
    return statistics.quantiles(values, n=20)[18]


def load() -> int:
    space = new_space()
    hooks = prepare_flows(space, FLOWS)
    problems = []

    fire(hooks[:1], 1, 1)  # la primera carga módulos; no se mide
    times, refused = fire(hooks, CALM, 1)
    say(f"{CALM} webhooks, uno tras otro: {summary(times)}")
    if refused or p95(times) > MAX_ACCEPT_P95_MS:
        problems.append(f"Aceptar tardó más de {MAX_ACCEPT_P95_MS} ms o hubo rechazos: {refused}")
    sent = CALM + 1
    wait_until_done(space, sent, 60)

    together = FLOWS * RUNS_PER_FLOW
    start = time.perf_counter()
    times, refused = fire(hooks, together, together)
    sent += together
    states = wait_until_done(space, sent, 90)
    elapsed = time.perf_counter() - start
    say(f"{together} ejecuciones de 10 pasos a la vez: {states}, en {elapsed:.1f} s")
    say(f"  aceptarlas todas juntas: {summary(times)}")
    if refused or states != {"succeeded": sent}:
        problems.append(f"Se esperaban {sent} completadas; rechazos: {refused}")

    times, refused = fire(hooks, BURST, 4)
    sent += BURST
    say(f"{BURST} webhooks con el motor a tope: {summary(times)}")
    if refused:
        problems.append(f"Hubo rechazos: {refused}")
    count = "SELECT count(*) FROM pg_stat_activity WHERE client_addr = :'web'::inet"
    web = compose("exec", "-T", "web", "hostname", "-i").stdout.strip()
    opened = int(query(count, web=web))
    say(f"  conexiones del servicio web a PostgreSQL: {opened}")
    if opened > MAX_WEB_CONNECTIONS:
        problems.append(f"El servicio web acumula conexiones: {opened}")
    states = wait_until_done(space, sent, 180)
    rows = int(
        query(
            "SELECT count(*) FROM data_row r JOIN data_table t ON t.id = r.table_id "
            "JOIN workspace s ON s.id = t.workspace_id WHERE s.slug = :'slug'",
            slug=space.slug,
        )
    )
    say(f"  al vaciarse la cola: {states} y {rows} filas guardadas")
    if states != {"succeeded": sent} or rows != sent:
        problems.append(f"Debían ser {sent} completadas y {sent} filas, ni una más")
    return report(problems)


def summary(times: list[float]) -> str:
    return f"p50 {statistics.median(times):.0f} ms, p95 {p95(times):.0f} ms"


def restore() -> int:
    """Copia la base, la restaura en otra y comprueba que no falte nada."""
    folder = OUT / "respaldos"
    folder.mkdir(parents=True, exist_ok=True)
    space = new_space()
    prepare_flows(space, 1)
    secret = {"provider": "slack", "name": "Prueba", "webhook_url": SLACK_URL}
    space.person.request("POST", f"/e/{space.slug}/credenciales/nueva/", secret)
    compose("stop", "web", "worker")  # nadie escribe mientras se compara
    problems = []

    start = time.perf_counter()
    say(compose("run", "--rm", "respaldar").stdout.strip().splitlines()[-1])
    newest = max(folder.glob("*.dump")).name
    query("DROP DATABASE IF EXISTS restaurada")
    query("CREATE DATABASE restaurada OWNER cauce_migrator")
    say(compose("run", "--rm", "restaurar", newest).stdout.strip().splitlines()[-1])
    say(f"Copiar y restaurar tomó {time.perf_counter() - start:.1f} s")

    target = "DATABASE_URL=postgres://cauce_migrator:migrator@db:5432/restaurada"
    before = compose("run", "--rm", "check", check=False).stdout
    after = compose("run", "--rm", "-e", target, "check", check=False).stdout
    tables = re.findall(r"^  (\w+: \d+)", before, re.MULTILINE)
    say(f"Tablas comparadas: {len(tables)}")
    if not tables or tables != re.findall(r"^  (\w+: \d+)", after, re.MULTILINE):
        problems.append("Las filas no coinciden:\n" + before + after)
    if "todos los secretos abren" not in after or "credential: 0" in after:
        problems.append(after)

    wrong = f"ENCRYPTION_KEYS={new_key()}"
    other = compose("run", "--rm", "-e", target, "-e", wrong, "check", check=False)
    if other.returncode == 0 or "no abren" not in other.stdout:
        problems.append("Con otra llave debía avisar que los secretos no abren")
    again = compose("run", "--rm", "restaurar", newest, check=False)
    if again.returncode == 0 or "ya tiene" not in again.stdout:
        problems.append("Restaurar sobre una base con datos debía negarse")
    compose("up", "-d", "--wait", "web", "worker")
    return report(problems)


def zap() -> int:
    """Escaneo activo con sesión de propietario y token de API. Falla con hallazgos altos."""
    space = new_space()
    prepare_flows(space, 1)
    values = {"COOKIE": space.person.cookie, "TOKEN": space.token, "SLUG": space.slug}
    return scan("zap.yaml", values)


def recovery_path() -> str:
    """Un enlace de recuperación de verdad, leído del buzón de pruebas."""
    email = f"recuperar-{secrets.token_hex(6)}@ejemplo.com"
    register(Person(), email)
    visitor = Person()
    visitor.request("GET", "/recuperar/")
    visitor.request("POST", "/recuperar/", {"email": email})
    for _ in range(30):
        found = httpx.get(f"{MAIL}/api/v1/search", params={"query": f"to:{email}"}, timeout=10)
        for message in found.json()["messages"]:
            text = httpx.get(f"{MAIL}/api/v1/message/{message['ID']}", timeout=10).json()["Text"]
            if link := re.search(r"/recuperar/[\w-]+/", text):
                return link.group()
        time.sleep(1)
    raise SystemExit("No llegó el correo de recuperación.")


def zap_public() -> int:
    """Escaneo activo sin sesión: portada, demostración, entrada, registro y recuperación."""
    visitor = Person()
    visitor.request("GET", "/registro/")
    cookie = f"csrftoken={visitor.cookies['csrftoken']}"
    values = {"COOKIE": cookie, "RECUPERAR": recovery_path()}
    failed = scan("zap-publico.yaml", values)
    exchanges = json.loads((OUT / "zap" / "peticiones.har").read_text(encoding="utf-8"))
    seen = {
        (e["request"]["method"], httpx.URL(e["request"]["url"]).path, e["response"]["status"])
        for e in exchanges["log"]["entries"]
    }
    expected = {("GET", path, 200) for path in ("/demo/", "/registro/", "/recuperar/")}
    expected |= {("GET", values["RECUPERAR"], 200), ("POST", "/demo/", 302)}
    missing = [f"ZAP no llegó a {m} {path} ({code})" for m, path, code in expected - seen]
    return max(failed, report(missing))


def scan(template: str, values: dict[str, str]) -> int:
    folder = OUT / "zap"
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o777)  # ZAP corre con otro usuario dentro del contenedor
    plan = (ROOT / "infra" / "pruebas" / template).read_text(encoding="utf-8")
    for name, value in values.items():
        plan = plan.replace(f"@{name}@", value)
    (folder / "plan.yaml").write_text(plan, encoding="utf-8")
    for old in ("reporte.json", "peticiones.har"):
        (folder / old).unlink(missing_ok=True)
    started = datetime.now(UTC).isoformat()
    done = compose("run", "--rm", "zap", check=False)
    (folder / "zap.log").write_text(done.stdout, encoding="utf-8")
    logs = compose("logs", "--no-log-prefix", "--since", started, "web").stdout
    (folder / "web.log").write_text(logs, encoding="utf-8")
    result = folder / "reporte.json"
    if not result.exists():
        return report(["ZAP no terminó:\n" + done.stdout[-3000:]])
    problems = [
        f"Error 500: {line[:3000]}"
        for line in logs.splitlines()
        # Los «Host» falsos que manda ZAP también quedan como error, pero son rechazos (400).
        if '"logger": "django.request", "level": "error"' in line
        or '"event": "unhandled_error"' in line
    ]
    for site in json.loads(result.read_text(encoding="utf-8"))["site"]:
        for alert in site["alerts"]:
            say(f"{alert['riskdesc']}: {alert['name']} ({alert['count']})")
            if int(alert["riskcode"]) >= 2:
                places = ", ".join(i["method"] + " " + i["uri"] for i in alert["instances"][:3])
                problems.append(f"{alert['name']}: {places}")
    return report(problems)


def report(problems: list[str]) -> int:
    say("\n".join(f"FALLA: {problem}" for problem in problems) or "Todo bien.")
    return 1 if problems else 0


def up() -> int:
    say("Construyendo la imagen de producción y arrancando…")
    compose("build", "migrate")
    compose("up", "-d", "--wait", "web", "worker")
    say(f"Listo en {BASE}")
    return 0


def down() -> int:
    compose("--profile", "*", "down", "--volumes")
    for name in ("llaves.json", "sesion.json"):
        (OUT / name).unlink(missing_ok=True)
    return 0


COMMANDS = {
    "subir": up,
    "carga": load,
    "respaldo": restore,
    "zap": zap,
    "zap-publico": zap_public,
    "bajar": down,
}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("command", choices=COMMANDS)
    try:
        sys.exit(COMMANDS[parser.parse_args().command]())
    except subprocess.CalledProcessError as failed:
        say(f"Falló {failed.cmd[4:]}:\n{failed.stdout[-4000:]}")
        sys.exit(1)

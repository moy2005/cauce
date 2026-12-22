"""Comprueba un Cauce publicado, desde fuera y sin cuenta:

    uv run python infra/despliegue/comprobar.py https://tu-servicio.onrender.com

Recorre la demostración como lo haría una visita. Lo que crea se borra solo a las 24 horas.
"""

import io
import ipaddress
import re
import sys
import time
from html import unescape
from urllib.parse import urlsplit

import httpx

FORGED = "203.0.113.77"  # dirección de documentación: nadie real la tiene
RUNNING = ("Pendiente", "En cola", "En curso", "Reintentando", "En espera")
problems: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"{'bien ' if ok else 'FALLA'}  {name}{f': {detail}' if detail else ''}")
    if not ok:
        problems.append(name)
    return ok


def csrf(page: httpx.Response) -> dict[str, str]:
    found = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.text)
    return {"csrfmiddlewaretoken": found.group(1)} if found else {}


def health(web: httpx.Client) -> None:
    start = time.monotonic()
    live = web.get("/health/live")
    detail = f"{time.monotonic() - start:.1f} s en contestar"
    check("responde", live.status_code == 200, detail)
    print(f"       versión: {live.json().get('release') or 'sin dato'}")
    ready = web.get("/health/ready")
    check("base de datos", ready.status_code == 200, str(ready.json().get("checks")))


def security(web: httpx.Client, *, https: bool) -> None:
    page = web.get("/entrar/")
    policy = page.headers.get("content-security-policy", "")
    check("CSP estricta", "default-src 'none'" in policy and "unsafe" not in policy)
    check("sin marcos ajenos", page.headers.get("x-frame-options") == "DENY")
    check("catálogo de desarrollo cerrado", web.get("/dev/componentes/").status_code == 404)
    check("admin cerrado", web.get("/admin/").status_code == 404)
    check("API pide credenciales", web.get("/api/v1/schema/").status_code in {401, 403})
    if https:
        check("HSTS", "max-age=31536000" in page.headers.get("strict-transport-security", ""))
        cookies = page.headers.get_list("set-cookie")
        check("cookies solo por HTTPS", all("Secure" in c for c in cookies if "csrftoken" in c))
        plain = httpx.get(str(web.base_url).replace("https://", "http://"), timeout=90)
        check("http lleva a https", plain.is_redirect)


def demo(web: httpx.Client, *, https: bool) -> None:
    # Una visita que intenta hacerse pasar por otra dirección.
    forged = {"X-Forwarded-For": FORGED, "X-Real-IP": FORGED, "True-Client-IP": FORGED}
    page = web.get("/demo/")
    if "cf-turnstile" in page.text:
        print("omito  la demostración: Turnstile pide una persona. Recórrela en el navegador.")
        return
    start = time.monotonic()
    opened = web.post("/demo/", data=csrf(page), headers=forged)
    if not check("abre la demostración", opened.is_redirect, f"{time.monotonic() - start:.1f} s"):
        return
    base = "/".join(opened.headers["location"].split("/")[:3])
    flows = web.get(f"{base}/flujos/")
    link = re.search(r'href="([^"]+)"[^>]*>\s*Recorrido en vivo', flows.text)
    if not check("ejemplos cargados", link is not None) or link is None:
        return
    form = web.get(f"{link.group(1)}ejecutar/")
    sample = re.search(r'<textarea[^>]*name="(\w+)"[^>]*>(.*?)</textarea>', form.text, re.S)
    body = {sample.group(1): unescape(sample.group(2)).strip()} if sample else {}
    start = time.monotonic()
    started = web.post(f"{link.group(1)}ejecutar/", data={**csrf(form), **body})
    if not check("ejecuta un flujo", started.is_redirect):
        return
    run = started.headers["location"]
    state = ""
    while time.monotonic() - start < 60:
        title = re.search(r'class="status[^"]*"[^>]*>(.*?)</span>', web.get(run).text, re.S)
        state = " ".join(re.sub(r"<[^>]+>", " ", title.group(1)).split()) if title else ""
        if state and state not in RUNNING:
            break
        time.sleep(2)
    check(
        "el flujo termina bien",
        state == "Completado",
        f"{state}, {time.monotonic() - start:.0f} s (5 son de espera a propósito)",
    )
    audit = web.get(f"{base}/bitacora/").text
    seen = set(
        re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b|\b[0-9a-f]{1,4}(?::[0-9a-f]{0,4}){3,7}", audit)
    )
    public = [ip for ip in seen if ipaddress.ip_address(ip).is_global]
    check("no se puede falsificar la IP", FORGED not in seen)
    if https:
        check("la IP registrada es la real", len(public) == 1 and len(seen) == 1)


def main() -> None:
    if len(sys.argv) != 2 or urlsplit(sys.argv[1]).scheme not in {"http", "https"}:
        sys.exit(__doc__)
    base = sys.argv[1].rstrip("/")
    https = base.startswith("https://")
    with httpx.Client(base_url=base, timeout=120, headers={"Referer": f"{base}/"}) as web:
        health(web)
        security(web, https=https)
        demo(web, https=https)
    print("\nTodo bien." if not problems else f"\nFalló: {', '.join(problems)}.")
    sys.exit(bool(problems))


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()

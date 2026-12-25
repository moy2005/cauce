"""Graba el video y el GIF del README recorriendo la demostración en Chrome:

    uv run --with playwright python infra/video/grabar.py http://localhost:8010

Necesita Chrome y ffmpeg. Los textos en pantalla están aquí; la app es la de verdad.
"""

import base64
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import CDPSession, Locator, Page, sync_playwright

WAIT = 0.4  # lo más que se ve de cada espera de red; el resto se recorta
OUT = Path(__file__).resolve().parents[2] / "docs" / "media"
FFMPEG = shutil.which("ffmpeg") or ""
SIZE = {"width": 1440, "height": 810}
# Puntero y texto: Chrome sin ventana no dibuja el ratón. Sobreviven al cambiar de página.
OVERLAY = """
(() => {
  const css = (e, s) => Object.assign(e.style, s);
  const paint = () => {
    if (document.getElementById("guia")) return;
    const text = document.createElement("div");
    text.id = "guia";
    css(text, {position: "fixed", left: 0, right: 0, bottom: "26px",
      margin: "0 auto", width: "fit-content",
      background: "#1b1a1d", color: "#fff", padding: "12px 22px", borderRadius: "8px",
      font: "600 21px 'Schibsted Grotesk', sans-serif", zIndex: 99999, maxWidth: "1100px",
      boxShadow: "0 6px 24px rgba(27,26,29,.35)", pointerEvents: "none"});
    const dot = document.createElement("div");
    dot.id = "puntero";
    css(dot, {position: "fixed", width: "22px", height: "22px", borderRadius: "50%",
      background: "rgba(138,31,87,.5)", border: "2px solid #fff", zIndex: 99999,
      boxShadow: "0 0 0 2px #8a1f57", pointerEvents: "none", transform: "translate(-50%,-50%)"});
    document.body.append(text, dot);
    window.guia = () => {
      text.textContent = sessionStorage.getItem("guia") || "";
      text.hidden = !text.textContent;
      dot.style.left = (sessionStorage.getItem("x") || 720) + "px";
      dot.style.top = (sessionStorage.getItem("y") || 640) + "px";
    };
    window.guia();
  };
  if (document.body) paint(); else addEventListener("DOMContentLoaded", paint);
})();
"""


class Recorder:
    """Guarda cada cuadro que Chrome dibuja, con la hora en que lo dibujó."""

    def __init__(self, cdp: CDPSession, folder: Path) -> None:
        self.cdp, self.folder = cdp, folder
        self.frames: list[tuple[float, Path]] = []
        self.waits: list[tuple[float, float]] = []
        cdp.on("Page.screencastFrame", self._frame)
        cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92})

    def _frame(self, event: dict[str, object]) -> None:
        path = self.folder / f"{len(self.frames):05}.jpg"
        path.write_bytes(base64.b64decode(str(event["data"])))
        metadata = event["metadata"]
        when = metadata.get("timestamp") if isinstance(metadata, dict) else None
        self.frames.append((float(when or time.time()), path))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

    def shown(self, when: float) -> float:
        """La hora en el video: sin lo que sobra de cada espera de red."""
        cut = (min(when, end) - start - WAIT for start, end in self.waits)
        return when - sum(extra for extra in cut if extra > 0)

    def playlist(self, start: float, end: float) -> Path:
        chosen: list[tuple[float, Path]] = []
        for frame in self.frames:
            # ffmpeg da a cada imagen al menos 40 ms: con más cuadros saldría en cámara lenta.
            if start <= frame[0] <= end:
                here = (self.shown(frame[0]), frame[1])
                if not chosen or here[0] - chosen[-1][0] >= 0.05:
                    chosen.append(here)
                else:  # muy seguidos: se queda el último, que es lo que se ve después
                    chosen[-1] = (chosen[-1][0], frame[1])
        lines = ["ffconcat version 1.0"]
        for (when, path), following in zip(
            chosen, [*chosen[1:], (self.shown(end), None)], strict=True
        ):
            lines += [f"file '{path.name}'", f"duration {max(following[0] - when, 0.001):.3f}"]
        lines.append(f"file '{chosen[-1][1].name}'")
        target = self.folder / f"lista-{int(start * 1000)}.txt"
        target.write_text("\n".join(lines), encoding="utf-8")
        return target


class Guide:
    def __init__(self, page: Page, recorder: Recorder) -> None:
        self.page, self.recorder, self.x, self.y = page, recorder, 720.0, 640.0

    def say(self, text: str, seconds: float) -> None:
        self.page.evaluate("t => { sessionStorage.setItem('guia', t); window.guia(); }", text)
        self.page.wait_for_timeout(seconds * 1000)

    def point(self, target: Locator) -> None:
        target.scroll_into_view_if_needed()
        box = target.bounding_box()
        if box is None:
            raise RuntimeError(f"No se ve: {target}")
        x, y = box["x"] + min(box["width"] / 2, 90), box["y"] + box["height"] / 2
        for step in range(1, 16):
            part = 1 - (1 - step / 15) ** 3
            here = [self.x + (x - self.x) * part, self.y + (y - self.y) * part]
            self.page.evaluate(
                "([x, y]) => { sessionStorage.setItem('x', x); sessionStorage.setItem('y', y);"
                " window.guia(); }",
                here,
            )
            self.page.wait_for_timeout(25)
        self.x, self.y = x, y
        self.page.wait_for_timeout(250)

    def click(self, target: Locator) -> None:
        self.point(target)
        self.page.evaluate("() => { sessionStorage.removeItem('guia'); window.guia(); }")
        with self.waiting():
            target.click()
            self.page.wait_for_load_state("load")

    @contextmanager
    def waiting(self) -> Iterator[None]:
        start = time.time()
        yield
        self.recorder.waits.append((start, time.time()))


def tour(page: Page, recorder: Recorder, base: str) -> tuple[float, float]:
    """Unos 90 segundos. Devuelve el tramo del GIF."""
    g, main = Guide(page, recorder), page.locator("main")
    menu = page.locator("aside")
    page.goto(base)
    g.say("Cauce hace solo el trabajo que repites entre tus programas", 3.5)
    g.click(page.get_by_role("link", name="Probar sin cuenta").first)
    g.say("Se prueba sin registrarse: cada visita recibe su propio espacio", 2.5)
    g.click(page.get_by_role("button", name="Abrir la demostración"))
    with g.waiting():  # los flujos de ejemplo terminan
        page.wait_for_timeout(3500)
        page.reload()
    g.say("Al entrar ves qué salió bien y qué necesita tu atención", 4)
    g.click(menu.get_by_role("link", name="Flujos"))
    g.click(main.get_by_role("link", name="Recorrido en vivo").first)
    g.say("Un flujo es una lista de pasos, con caminos distintos según el caso", 4)
    g.click(main.locator("#nodo-es_grande"))
    g.say("Tocas un paso y lo cambias ahí mismo, sin programar", 4.5)
    g.click(main.get_by_role("link", name="Ejecutar"))
    g.say("Puede empezar a mano, a cierta hora o cuando otro programa avisa", 3)
    start = time.time()
    g.click(main.get_by_role("button", name="Ejecutar ahora"))
    g.say("En vivo: un camino se hace y el otro se salta", 7.5)
    end = time.time()
    g.click(main.locator("#nodo-resumen"))
    g.say("De cada paso queda qué recibió y qué entregó", 4)
    g.click(menu.get_by_role("link", name="Historial"))
    g.say("Este otro falló: le faltaba una tabla", 2.5)
    g.click(main.get_by_role("row", name="Fallo y reintento").get_by_role("link").first)
    failed = page.url
    g.say("Se ve dónde se detuvo; lo anterior quedó guardado", 4.5)
    g.click(menu.get_by_role("link", name="Tablas"))
    name = page.locator("input[name=name]")
    g.point(name)
    g.say("Se corrige la causa…", 0.5)
    name.press_sequentially("pedidos_demo", delay=70)
    g.click(main.get_by_role("button", name="Crear tabla"))
    page.wait_for_timeout(1200)
    with g.waiting():
        page.goto(failed)
    g.say("…y se retoma donde falló, sin repetir lo ya hecho", 2)
    g.click(main.get_by_role("button", name=re.compile("^Reintentar")))
    page.wait_for_timeout(5500)
    g.click(menu.get_by_role("link", name="Flujos"))
    g.click(main.get_by_role("link", name="Alta de clientes").first)
    g.click(main.get_by_role("link", name="Arranque automático"))
    g.click(main.get_by_role("link", name="A cierta hora"))
    page.locator("input[name=name]").fill("Reporte semanal")
    for day in ("Miércoles", "Viernes"):
        g.click(main.get_by_label(day))
    g.say("Los horarios se eligen por día y hora", 2.5)
    g.click(main.get_by_role("button", name="Guardar horario"))
    # El registro de cambios no se graba: muestra la IP de quien graba.
    g.say("Desde ahí, el flujo se hace solo", 3.5)
    g.say("Pruébalo en cauce-beqh.onrender.com", 4)
    return start, end


def ffmpeg(*args: str, folder: Path) -> None:
    command = [FFMPEG, "-y", "-loglevel", "error", *args]
    subprocess.run(command, cwd=folder, check=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary, sync_playwright() as playwright:
        folder = Path(temporary)
        browser = playwright.chromium.launch(channel="chrome")
        context = browser.new_context(viewport=SIZE, locale="es-MX")
        context.add_init_script(OVERLAY)
        page = context.new_page()
        recorder = Recorder(context.new_cdp_session(page), folder)
        begin = time.time()
        try:
            gif_start, gif_end = tour(page, recorder, sys.argv[1])
        except Exception:
            page.screenshot(path=str(OUT.parents[1] / "var" / "grabar-error.png"))
            raise
        finish = time.time()
        video, clip = recorder.playlist(begin, finish), recorder.playlist(gif_start, gif_end)
        browser.close()
        source = ["-f", "concat", "-safe", "0", "-i"]
        scale = "scale=1280:-2:flags=lanczos"
        ffmpeg(*source, video.name, "-vf", f"fps=25,{scale}", "-c:v", "libx264", "-crf", "27",
               "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
               str(OUT / "cauce.mp4"), folder=folder)  # fmt: skip
        palette = "split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=none"
        ffmpeg(*source, clip.name, "-vf", f"fps=10,scale=960:-2:flags=lanczos,{palette}",
               str(OUT / "cauce.gif"), folder=folder)  # fmt: skip
        print(f"{finish - begin:.0f} s, {len(recorder.frames)} cuadros")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if not FFMPEG:
        sys.exit("No encuentro ffmpeg. Instálalo y comprueba que esté en el PATH.")
    main()

// Anima el ejemplo de la portada. Sin JavaScript o con «reducir movimiento» se ve terminado.
const flow = document.getElementById("ejemplo-pasos");
const calm = matchMedia("(prefers-reduced-motion: reduce)");

if (flow && !calm.matches) {
  const steps = [...flow.querySelectorAll(".show-step")];
  const lines = [...flow.querySelectorAll(".show-lines path")];
  const icons = document.getElementById("ejemplo-iconos").content;
  const result = document.getElementById("ejemplo-resultado");
  const again = document.getElementById("ejemplo-repetir");
  const TEXT = {
    ok: "Listo",
    run: "Trabajando",
    wait: "Lo intenta otra vez",
    fail: "No salió",
    idle: "En espera",
  };
  let timers = [];

  const icon = (state) => icons.querySelector(`[data-state="${state}"] svg`).cloneNode(true);
  const set = (index, state) => {
    steps[index].dataset.state = state;
    steps[index].querySelector(".show-state").replaceChildren(icon(state), TEXT[state]);
  };
  const link = (index) => lines[index].classList.remove("is-waiting");
  const finish = (state, text) => {
    result.className = `status status--${state}`;
    result.replaceChildren(icon(state), text);
  };

  const SCENES = [
    [700, () => { set(0, "ok"); link(0); set(1, "run"); }],
    [1500, () => { set(1, "ok"); link(1); link(2); set(2, "run"); set(3, "run"); }],
    [2300, () => { set(3, "ok"); link(4); }],
    [2700, () => set(2, "fail")],
    [3900, () => set(2, "wait")],
    [5200, () => set(2, "run")],
    [6100, () => { set(2, "ok"); link(3); set(4, "run"); }],
    [6900, () => { set(4, "ok"); finish("ok", "Listo, con un reintento"); }],
  ];

  const play = () => {
    timers.forEach(clearTimeout);
    lines.forEach((line) => line.classList.add("is-waiting"));
    steps.forEach((_, index) => set(index, index ? "idle" : "run"));
    finish("run", "Trabajando");
    timers = SCENES.map(([delay, scene]) => setTimeout(scene, delay));
  };

  again.hidden = false;
  again.addEventListener("click", play);
  play();
}

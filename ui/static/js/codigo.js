// Código de seis dígitos: un solo campo real con seis cuadros dibujados encima. Se envía solo al
// completarse. Sin JavaScript queda el campo normal con su botón.
const LENGTH = 6;
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
const rest = (ms) => new Promise((done) => setTimeout(done, calm ? Math.min(ms, 60) : ms));
// Solo si el texto entero es un código: nunca se extrae de otra cosa que la persona haya copiado.
const codeIn = (text) => (/^\s*\d{3}[ -]?\d{3}\s*$/.test(text) ? text.replace(/\D/g, "") : "");

const setUp = (root) => {
  const form = root.closest("form");
  const input = root.querySelector(".code-input");
  const boxes = [...root.querySelectorAll(".code-boxes span")];
  const status = root.querySelector(".code-status");
  const paste = root.querySelector(".code-paste");
  const send = form.querySelector(".code-send");
  const sent = root.dataset.sent;
  const tried = new Set();
  let busy = false;

  const say = (text) => { status.textContent = text; };
  const state = (name) => { root.dataset.state = name; };

  const draw = () => {
    const value = input.value;
    boxes.forEach((box, index) => {
      const digit = value[index] ?? "";
      if (box.textContent !== digit) box.textContent = digit;
      box.classList.toggle("is-full", Boolean(digit));
      box.classList.toggle("is-next", index === Math.min(value.length, LENGTH - 1));
    });
  };

  const caretToEnd = () => input.setSelectionRange(input.value.length, input.value.length);

  const clear = () => {
    input.value = "";
    draw();
    input.focus({ preventScroll: true });
  };

  const fail = async (message, spent) => {
    state("error");
    input.setAttribute("aria-invalid", "true");
    say(message);
    navigator.vibrate?.(60);
    await rest(650);
    if (spent) {
      state("spent");
      input.value = "";
      draw();
      input.disabled = true;
      document.querySelector("[data-resend]")?.dispatchEvent(new Event("spent"));
    } else {
      state("idle");
      clear();
    }
  };

  const check = async () => {
    const code = input.value;
    if (busy || code.length !== LENGTH) return;
    busy = true;
    tried.add(code);
    state("checking");
    input.removeAttribute("aria-invalid");
    say("Revisando…");
    const body = new FormData(form);
    input.readOnly = true;
    try {
      const [answer] = await Promise.all([
        fetch(form.action, { method: "POST", body, headers: { Accept: "application/json" } }),
        rest(450), // que se alcance a ver el último dígito antes de responder
      ]);
      const json = answer.headers.get("Content-Type")?.includes("json");
      if (!json && answer.redirected) { location.assign(answer.url); return; }
      if (!json) throw new Error("respuesta inesperada");
      const result = await answer.json();
      if (result.next) {
        state("ok");
        say("Código correcto");
        navigator.vibrate?.(20);
        await rest(700);
        location.assign(result.next);
        return;
      }
      input.readOnly = false;
      await fail(result.error, result.spent);
    } catch {
      input.readOnly = false;
      state("idle");
      say("No pudimos revisarlo. Mira tu conexión e inténtalo de nuevo.");
      send.hidden = false;
    }
    busy = false;
  };

  const fill = (code) => {
    if (busy || input.disabled) return;
    root.classList.add("is-pasted"); // los dígitos entran uno tras otro
    input.value = "";
    draw();
    input.value = code;
    requestAnimationFrame(() => { draw(); check(); });
    setTimeout(() => root.classList.remove("is-pasted"), 600);
  };

  input.addEventListener("input", () => {
    const digits = input.value.replace(/\D/g, "").slice(0, LENGTH);
    if (input.value !== digits) input.value = digits;
    if (digits && root.dataset.state !== "idle") state("idle");
    if (digits) { say(""); input.removeAttribute("aria-invalid"); }
    draw();
    check();
  });
  for (const name of ["focus", "click", "keyup"]) input.addEventListener(name, caretToEnd);

  // Pegar funciona en cualquier parte de la página, menos dentro de otro campo.
  document.addEventListener("paste", (event) => {
    const other = event.target.closest?.("input, textarea");
    if (other && other !== input) return;
    const code = codeIn(event.clipboardData.getData("text"));
    if (!code) return;
    event.preventDefault();
    fill(code);
  });

  if (navigator.clipboard?.readText) {
    paste.hidden = false;
    paste.addEventListener("click", async () => {
      try {
        const code = codeIn(await navigator.clipboard.readText());
        if (code) fill(code);
        else { say("Lo último que copiaste no es un código de 6 dígitos."); input.focus(); }
      } catch {
        say("Tu navegador no dejó leer lo copiado. Pégalo con Ctrl + V.");
        input.focus();
      }
    });
  }

  // Al volver del correo con el código copiado, entra solo. Solo si la persona ya dio permiso
  // con «Pegar código»; nunca se le pide por sorpresa.
  const KEY = `cauce-codigo:${sent}`;
  const notice = async () => {
    if (!sent || busy || input.disabled || input.value || !document.hasFocus()) return;
    try {
      const { state: permission } = await navigator.permissions.query({ name: "clipboard-read" });
      if (permission !== "granted") return;
      const code = codeIn(await navigator.clipboard.readText());
      const old = sessionStorage.getItem(KEY);
      // Lo que ya estaba copiado al llegar es de antes de este correo.
      if (old === null) { sessionStorage.setItem(KEY, code); return; }
      if (code && code !== old && !tried.has(code)) fill(code);
    } catch { /* este navegador no lo permite: quedan pegar y escribir */ }
  };
  window.addEventListener("focus", notice);
  document.addEventListener("visibilitychange", notice);

  root.classList.add("is-ready");
  send.hidden = true;
  state(input.getAttribute("aria-invalid") ? "error" : "idle");
  draw();
  notice();
  if (input.value) check(); // el teléfono lo pudo llenar antes de cargar
};

const setUpResend = (form) => {
  const button = form.querySelector("button");
  const label = button.lastChild;
  let until = Date.now() + Number(form.dataset.resend) * 1000;
  const text = label.textContent;
  const tick = () => {
    const left = Math.ceil((until - Date.now()) / 1000);
    button.disabled = left > 0;
    label.textContent = left > 0 ? `${text} en ${left} s` : text;
    if (left > 0) setTimeout(tick, 250);
  };
  tick();
  form.addEventListener("spent", () => { until = 0; tick(); button.focus(); }); // ya no hay qué esperar
  form.addEventListener("submit", () => { button.disabled = true; });
};

document.querySelectorAll("[data-code]").forEach(setUp);
document.querySelectorAll("[data-resend]").forEach(setUpResend);

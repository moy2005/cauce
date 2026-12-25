// Ayudas del editor. Sin este archivo todo sigue funcionando: solo se pierden los atajos.
const canvas = document.querySelector(".editor-canvas");
const chosen = canvas?.querySelector('.graph-link[aria-current="true"]');
if (chosen) {
  const box = chosen.getBoundingClientRect();
  const frame = canvas.getBoundingClientRect();
  canvas.scrollLeft += box.left - frame.left - (frame.width - box.width) / 2;
  canvas.scrollTop += box.top - frame.top - (frame.height - box.height) / 2;
}

for (const button of document.querySelectorAll("[data-add-row]")) {
  button.hidden = false;
  button.addEventListener("click", () => {
    const rows = button.closest("fieldset").querySelector("[data-rows]");
    const row = rows.lastElementChild.cloneNode(true);
    const [name, value] = row.children;
    const number = rows.children.length + 1;
    name.value = value.value = "";
    name.setAttribute("aria-label", `Nombre del dato ${number}`);
    value.setAttribute("aria-label", `Valor del dato ${number}`);
    rows.append(row);
    name.focus();
  });
}

// Un dato de otro paso se escribe donde estaba el cursor.
let last = null;
const writable = "input.input:not([inputmode]):not([name=key]):not([name$='-dato']), textarea.input";
document.addEventListener("focusin", (event) => {
  if (event.target.matches(writable)) last = event.target;
});
for (const chip of document.querySelectorAll("[data-insert]")) {
  chip.addEventListener("click", () => {
    const field = last?.isConnected ? last : [...chip.form.querySelectorAll(writable)].find((item) => !item.value);
    if (!field) return;
    const code = chip.dataset.insert;
    field.setRangeText("plain" in field.dataset ? code : `{{ ${code} }}`, field.selectionStart, field.selectionEnd, "end");
    const name = field.closest(".row-pair")?.querySelector("input");
    if (name && !name.value) name.value = code.split(".").at(-1);
    field.focus();
  });
}

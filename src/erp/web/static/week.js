const lines = document.querySelector("#entry-lines");
const template = document.querySelector("#entry-template");
const add = document.querySelector("#add-line");

function updateControls() {
  const count = lines.children.length;
  add.disabled = count >= 35;
  for (const button of lines.querySelectorAll(".remove-line")) {
    button.hidden = count === 1;
  }
}
updateControls();

add.addEventListener("click", () => {
  lines.append(template.content.cloneNode(true));
  updateControls();
  lines.lastElementChild.querySelector("select").focus();
});

lines.addEventListener("click", event => {
  if (event.target.matches(".remove-line") && lines.children.length > 1) {
    event.target.closest("fieldset").remove();
    updateControls();
    add.focus();
  }
});

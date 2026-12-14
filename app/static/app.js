const dialog = document.getElementById("note-dialog");
const dirtyEditor = () => dialog?.querySelector("form.editor[data-dirty]");
const discardOk = () => !dirtyEditor() || confirm("Discard your unsaved changes?");

// Open the note dialog whenever HTMX swaps content into it; inside an open
// dialog (View/Edit switch, tag edits) move focus where the new content wants it.
document.addEventListener("htmx:after:swap", (e) => {
  const target = e.detail.ctx.target;
  if (target === dialog) {
    if (!dialog.open) dialog.showModal();
    else dialog.querySelector("[autofocus]")?.focus();
  } else if (target?.matches?.(".tag-editor")) {
    dialog.querySelector(".tag-add input")?.focus();
  }
});

// Closing the dialog refreshes the list, which picks up new notes, edits and tags.
dialog?.addEventListener("close", () => {
  dialog.replaceChildren();
  htmx.ajax("GET", location.pathname + location.search, { target: "#listing" });
});
// Esc, the backdrop, Close/Cancel and the View switch all ask before throwing away edits.
dialog?.addEventListener("cancel", (e) => {
  if (!discardOk()) e.preventDefault();
});
document.addEventListener("click", (e) => {
  if (e.target === dialog) {
    if (discardOk()) dialog.close();
    return;
  }
  if (e.target.closest("[data-close-dialog]") && discardOk()) dialog.close();
});
// Capture phase, so a "no" stops the click before htmx sends the request
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-leave-editor]") && !discardOk()) {
    e.preventDefault();
    e.stopPropagation();
  }
}, true);
window.addEventListener("beforeunload", (e) => {
  if (dirtyEditor()) e.preventDefault();
});

// The editor is a plain <textarea>: Tab inserts a tab, Ctrl/Cmd+S saves, and
// the status line shows the cursor position.
function showCursor(ta) {
  const before = ta.value.slice(0, ta.selectionStart).split("\n");
  const status = ta.closest(".dialog-body").querySelector("[data-cursor]");
  status.textContent = `Ln ${before.length}, Col ${before.at(-1).length + 1}`;
}
document.addEventListener("keydown", (e) => {
  const ta = e.target.closest?.(".note-editor");
  if (!ta) return;
  if (e.key === "Tab" && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey) {
    e.preventDefault();
    // execCommand keeps the browser's undo history; setRangeText is the fallback
    if (!document.execCommand("insertText", false, "\t")) {
      ta.setRangeText("\t", ta.selectionStart, ta.selectionEnd, "end");
      ta.dispatchEvent(new Event("input", { bubbles: true }));
    }
  } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    ta.form.requestSubmit();
  }
});
document.addEventListener("input", (e) => {
  if (!e.target.matches(".note-editor")) return;
  e.target.form.dataset.dirty = "";
  showCursor(e.target);
});
for (const type of ["keyup", "click", "focusin"]) {
  document.addEventListener(type, (e) => {
    if (e.target.matches?.(".note-editor")) showCursor(e.target);
  });
}

// Tab in a tag box (Edit dialog, New note) completes the tag being typed (the text after the last
// comma) to the first existing tag starting with it. With nothing to complete,
// Tab moves focus as usual.
document.addEventListener("keydown", (e) => {
  const input = e.target.closest?.("input[data-tags]");
  if (!input || e.key !== "Tab" || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return;
  const cut = input.value.lastIndexOf(",") + 1;
  const typed = input.value.slice(cut).trim().toLowerCase();
  const tags = JSON.parse(input.dataset.tags);
  // Already a whole tag ("food", with "foodie" also existing): leave it and move on
  const match = typed && !tags.includes(typed) && tags.find((t) => t.startsWith(typed));
  if (!match) return;
  e.preventDefault();
  input.value = input.value.slice(0, cut) + (cut ? " " : "") + match;
});

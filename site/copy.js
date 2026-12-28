if (navigator.clipboard?.writeText) {
  const chinese = document.documentElement.lang.startsWith("zh");
  const labels = chinese
    ? { copy: "複製", copied: "已複製", failed: "文字已選取，請手動複製" }
    : { copy: "Copy", copied: "Copied", failed: "Text selected. Copy it manually." };

  const status = document.createElement("div");
  status.className = "sr-only";
  status.setAttribute("role", "status");
  document.body.append(status);

  for (const command of document.querySelectorAll(".command")) {
    const caption = command.querySelector("figcaption");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = labels.copy;
    button.setAttribute("aria-label", `${labels.copy} (${caption.textContent})`);
    caption.prepend(button);
    let reset;

    button.addEventListener("click", async () => {
      status.textContent = "";
      const code = command.querySelector("code");
      try {
        await navigator.clipboard.writeText(code.textContent);
        status.textContent = labels.copied;
        button.textContent = labels.copied;
        clearTimeout(reset);
        reset = setTimeout(() => { button.textContent = labels.copy; }, 1800);
      } catch {
        const range = document.createRange();
        range.selectNodeContents(code);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        status.textContent = labels.failed;
      }
    });
  }
}

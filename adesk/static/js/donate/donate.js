(function () {
  "use strict";

  const { texts } = window.ADesk;
  const text = texts.donate;
  const minute = 60 * 1000;
  const quarter = 15 * minute;
  const hour = 4 * quarter;
  const sleepGap = 5 * minute;
  const button = document.getElementById("donate-button");
  const reminder = document.getElementById("donate-reminder");
  const dialog = document.getElementById("donate-dialog");
  const close = document.getElementById("donate-close");
  const qr = document.getElementById("donate-qr");

  button.setAttribute("aria-label", text.button);
  close.setAttribute("aria-label", text.close);
  document.getElementById("donate-title").textContent = text.title;
  document.getElementById("donate-message").textContent = text.message;

  button.addEventListener("click", async () => {
    const image = document.createElement("img");
    image.hidden = true;
    image.alt = "";
    image.addEventListener("load", () => { image.hidden = false; });
    qr.textContent = "";
    qr.appendChild(image);
    dialog.showModal();
    let art;
    try {
      art = await window.pywebview?.api?.get_donation_art?.();
    } catch {
      return;
    }
    if (art?.kakaopay) image.src = art.kakaopay;
  });
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => button.focus());
  let pressedOutside = false;
  dialog.addEventListener("pointerdown", event => { pressedOutside = event.target === dialog; });
  dialog.addEventListener("click", event => {
    if (pressedOutside && event.target === dialog) dialog.close();
  });
  dialog.addEventListener("keydown", event => {
    if (event.key === "Escape") event.stopPropagation();
  });

  let startedAt = Date.now();
  let lastCheck = startedAt;
  let lastHour = 0;
  let hideReminder;
  function updateCup() {
    const now = Date.now();
    if (now < lastCheck || now - lastCheck > sleepGap) {
      startedAt = now;
      lastHour = 0;
    }
    lastCheck = now;
    const elapsed = now - startedAt;
    const hours = Math.floor(elapsed / hour);
    const quarters = Math.floor(elapsed % hour / quarter);
    const resting = hours > 0 && quarters === 0;
    button.setAttribute("data-level", String(resting ? 4 : quarters));
    button.classList.toggle("donate-resting", resting);
    button.setAttribute("data-tooltip", text.tooltip(hours, Math.floor(elapsed % hour / minute)));
    if (hours > lastHour) {
      lastHour = hours;
      reminder.textContent = text.reminder(hours);
      clearTimeout(hideReminder);
      hideReminder = setTimeout(() => { reminder.textContent = ""; }, 3000);
    }
    setTimeout(updateCup, minute - elapsed % minute)?.unref?.();
  }
  updateCup();
})();

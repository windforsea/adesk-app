(function () {
  "use strict";

  const { common, texts, donate } = window.ADesk;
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
  const links = document.getElementById("donate-links");
  const isKorean = document.documentElement.lang === "ko";
  qr.hidden = !isKorean;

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
    links.textContent = "";
    dialog.showModal();
    let art;
    try {
      art = await window.pywebview?.api?.get_donation_art?.();
    } catch {
      return;
    }
    if (!dialog.open || qr.querySelector("img") !== image) return;
    if (isKorean) {
      if (art?.kakaopay) image.src = art.kakaopay;
      return;
    }
    for (const { id, url } of art?.links ?? []) {
      const label = text.links[id];
      if (!label) continue;
      const link = document.createElement("a");
      link.className = "btn btn-primary";
      link.setAttribute("href", url);
      link.textContent = label;
      link.addEventListener("click", event => {
        event.preventDefault();
        common.invokeBridge("open_external", url).catch(common.showInputError);
      });
      links.appendChild(link);
    }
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

  let playCoffee;
  donate.configureReminder = play => { playCoffee = play; };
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
      playCoffee?.();
    }
    setTimeout(updateCup, minute - elapsed % minute)?.unref?.();
  }
  updateCup();
})();

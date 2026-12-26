(function () {
  "use strict";

  const { common } = window.ADesk;
  if (common.isRemoteScreen()) return;

  const SEND_DELAY = 500;
  const REPEAT_DELAY = 3000;
  let sending = null;
  let cooling = false;
  let queued = false;
  let pointer = null;

  async function send() {
    sending = null;
    const roomId = common.getCurrentState()?.active_room_id;
    if (!roomId) return;
    cooling = true;
    window.setTimeout(() => {
      cooling = false;
      if (!queued) return;
      queued = false;
      send();
    }, REPEAT_DELAY);
    try {
      await common.invokeBridge("remote_mark_seen", roomId);
    } catch (error) {
      console.debug("remote_mark_seen failed", error);
    }
  }

  function noteInput() {
    if (!document.hasFocus()) return;
    if (cooling) queued = true;
    else if (sending === null) sending = window.setTimeout(send, SEND_DELAY);
  }

  function noteMove(event) {
    const previous = pointer;
    pointer = { x: event.screenX, y: event.screenY };
    if (previous && (previous.x !== pointer.x || previous.y !== pointer.y)) noteInput();
  }

  const options = { capture: true, passive: true };
  for (const type of ["pointerdown", "keydown", "wheel"]) document.addEventListener(type, noteInput, options);
  document.addEventListener("pointermove", noteMove, options);
})();

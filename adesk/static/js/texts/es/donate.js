(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.donate = {
    button: "Donar al desarrollador",
    tooltip: (hours, minutes) => "Trabajando durante " + [hours && hours + " h", (minutes || !hours) && minutes + " min"]
      .filter(Boolean).join(" ") + "\nDonar al desarrollador",
    title: "Donar al desarrollador",
    close: "Cerrar",
    links: { ko_fi: "Donar en Ko-fi" },
    message: "Su donación se destina a mejorar la aplicación.",
    reminder: hours => "Lleva " + hours + (hours === 1 ? " hora" : " horas") + " trabajando\nTómese un descanso con un café"
  };
})();

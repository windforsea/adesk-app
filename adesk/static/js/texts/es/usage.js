(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.usageDock = {
    notUsed: "Sin usar",
    resetUnknown: "Hora de restablecimiento no disponible",
    resetPassed: "Hora de restablecimiento superada",
    afterDays: function (days, hours) { return "en " + days + " d " + hours + " h"; },
    afterHours: function (hours, mins) { return "en " + hours + " h " + mins + " min"; },
    afterMinutes: function (mins) { return "en " + mins + " min"; },
    remainingPercent: function (percent) { return percent + "% restante"; },
    expiryDate: function (month, day, time) { return day + "/" + month + " " + time; },
    fiveHour: "5 h",
    weekly: "Semanal",
    ambiguous: "Varios candidatos (neutral)",
    stale: "Caducado",
    unmeasured: "Sin medir",
    providerLabel: function (provider) { return "Uso de " + provider; },
    resetCredits: function (count) {
      return count === 1 ? "1 crédito de restablecimiento" : count + " créditos de restablecimiento";
    },
    resetExpiry: function (expiry) { return "Caduca: " + expiry; },
    earliestExpiry: function (expiry) { return "Primera caducidad: " + expiry; },
    noInstalledAi: "No hay ninguna IA disponible. Revise la instalación y el inicio de sesión en Configuración.",
    modelLabel: function (name) { return "Modelo de " + name; },
    currentModel: function (model) { return model + " (configuración actual)"; },
    effortLabel: function (name) { return "Nivel de razonamiento de " + name; },
    limitRow: function (label) { return "Límite de " + label; },
    defaultWindow: "Ventana",
    limitNotice: {
      failed: "No se pudo consultar el límite.",
      not_provided: "No hay información de límite disponible."
    }
  };
})();

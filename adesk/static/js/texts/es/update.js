(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.updatePrompt = {
    waiting: "Esperando a cerrar la aplicación para actualizar.",
    waitingClose: "Si presiona Cerrar, se cancelará la actualización y se cerrará la aplicación.",
    offer: function (version, current) {
      return "La nueva versión " + version + " está disponible. Versión actual: " + current + ".";
    },
    downloading: function (version, percent) {
      return "Descargando la nueva versión " + version + ". " + percent + "%";
    },
    failed: "No se pudo actualizar.",
    failedHint: "Vuelva a intentarlo o actualice más tarde. Puede seguir usando la aplicación.",
    installHint: "Cierre la aplicación y ejecute el siguiente comando en la terminal para instalar la nueva versión. La configuración y los registros se conservarán.",
    copyCommand: "Copiar comando",
    copied: "Copiado",
    copyFailed: "No se pudo copiar el comando.",
    retry: "Volver a intentar",
    start: "Actualizar",
    later: "Más tarde",
    close: "Cerrar"
  };
})();

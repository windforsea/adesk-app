(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.cliPanel = {
    stopRelayConfirm: "Al cerrar la CLI intermediaria también se cerrarán las CLI secundarias. ¿Desea cerrarla?",
    stopFailed: "No se pudo finalizar la CLI.",
    waveTitle: function (steps) { return "Pasos " + steps.join("·") + " en ejecución conjunta"; },
    wavePhases: { delegate: "Delegando", verify: "Verificando", report: "Informando" },
    waveStop: "Detener todo el lote"
  };

  texts.cliTree = {
    statuses: {
      running: "En ejecución",
      command_wait: "En espera en segundo plano",
      queued: "Preparando",
      relaying: "En espera",
      cleanup: "Limpiando",
      ended: "Limpiando"
    }
  };

  texts.managedPrograms = {
    role: "Programa",
    statuses: {
      starting: "Iniciando",
      running: "En ejecución",
      stopping: "Deteniendo",
      exited: "Finalizado",
      failed: "Error al iniciar",
      stop_failed: "Error al detener"
    },
    stop: "Detener",
    stopping: "Deteniendo",
    stopIcon: "×",
    stopTarget: function (name, action) { return ["Programa", name, action].filter(Boolean).join(" "); },
    stopFailed: "No se pudo detener el programa.",
    otherProject: function (project, room) { return [project, room].filter(Boolean).join(" · "); },
    requestKinds: {
      response_save_failed: "Error al guardar la respuesta",
      rejected: "Solicitud rechazada",
      duplicate: "Solicitud duplicada",
      failed: "Error al iniciar",
      invalid: "Error de formato de solicitud",
      expired: "Solicitud caducada",
      cancelled: "Solicitud cancelada"
    },
    reusedLabel: "Ya en ejecución",
    responseSaveFailedSuffix: "Error al guardar la respuesta",
    dismiss: "Cerrar",
    dismissLabel: function (kind, name) { return [kind, name, "Cerrar"].filter(Boolean).join(" "); },
    foldMore: function (count) { return "+" + count; },
    foldToggle: function (count, expanded) {
      return expanded
        ? "Contraer filas de programas"
        : "Expandir " + count + (count === 1 ? " fila de programa contraída" : " filas de programas contraídas");
    },
    tooltip: {
      origin: "Origen",
      purpose: "Propósito",
      executable: "Ejecutable",
      args: "Argumentos",
      cwd: "Carpeta de trabajo",
      pid: "PID",
      error: "Error",
      responseError: "Error al guardar la respuesta"
    }
  };
})();

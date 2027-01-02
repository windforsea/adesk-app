(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.resultCards = {
    stepUsagePending: "Consultando el uso de IA. Al terminar podrá elegir un ejecutor.",
    resultAction: "Revisar resultado",
    planChangedReason: "Plan modificado tras la aprobación",
    gitWarning: "Advertencia de Git: ",
    stoppedStatus: "Ejecución interrumpida · ",
    checkStates: { passed: "Éxito informado", failed: "Fallo informado", notRun: "Sin ejecutar" },
    preexistingWarning: "Advertencia de fallo previo: ",
    relayFailed: "Error de intermediación: ",
    relaySwitch: "Cambiar IA intermediaria",
    relaySwitchTitle: "Cambiar IA intermediaria",
    relaySwitchHint: "Seleccione la nueva IA intermediaria, el modelo y el nivel de razonamiento.",
    relaySwitchConfirm: "Cambiar y repetir la intermediación",
    relaySwitchEmpty: "No hay otra IA instalada disponible.",
    relayResetAt: function (time) { return " · Restablecimiento: " + time; },
    relayResetUnknown: " · Hora de restablecimiento sin verificar",
    stepIncomplete: function (numbers) { return "Pasos sin completar: " + numbers.join("·") + " · "; },
    stepReportHint: "Revise el informe del paso.",
    progressReportError: " · Error en el informe de progreso: ",
    nextStep: function (number) { return "Siguiente paso: " + number + " · "; },
    nextWave: function (numbers) { return "Siguientes pasos: " + numbers + " · Ejecutar juntos"; },
    chooseSteps: "Seleccione los pasos que desea ejecutar",
    proceed: "Ejecutar siguiente paso",
    chooseExecutor: "Elegir ejecución",
    redo: "Reintentar",
    forceAccept: "Forzar aceptación",
    accept: "Aceptar plan",
    relayCheckingRejection: "La IA intermediaria revisa el motivo del rechazo",
    relayOrganizing: "La IA intermediaria revisa la pregunta",
    commitFailedDone: "Completado · Error de commit",
    incompleteResult: "Resultado incompleto",
    answered: "Respuesta enviada",
    autoProcessing: "Procesamiento automático en curso",
    relayCheck: " · Revisar intermediación",
    stoppedWaiting: "Ejecución interrumpida · Pendiente de reanudación",
    questionWaiting: "Pregunta pendiente",
    previousQuestion: "Pregunta anterior",
    rejectionReason: "Motivo del rechazo",
    changedFiles: "Archivos modificados hasta ahora: "
  };

  texts.retryDialog = {
    label: "Confirmar reintento",
    close: "Cerrar",
    escalateResume: "Continuar con mayor esfuerzo",
    escalateNew: "Reiniciar con mayor esfuerzo",
    escalateLevel: function (level) { return "Recomendación para el siguiente nivel de dificultad (" + level + ")"; },
    previousSession: "Sesión actual",
    instructionHint: "Se enviarán también las instrucciones del cuadro de texto. Si lo deja vacío, se usará el fallo anterior para reintentar.",
    instructionLabel: "Instrucciones para reintentar",
    instructionPlaceholder: "Escriba instrucciones o deje el campo vacío para usar el fallo anterior",
    customRun: "Ejecutar con selección manual"
  };

  texts.proposals = {
    benchFailed: "Error al leer la tabla de rendimiento",
    confirmDirect: "Confirmar (autónomo)",
    confirmFirst: "Confirmar (intermediación automática con la primera opción)",
    direct: "Autónomo",
    directTooltip: "Deja la tarea a criterio de la IA.",
    customApprove: "Aprobar selección",
    noCandidate: " · Sin candidatos",
    applicantFallback: "IA solicitante",
    remainingStaging: "Ya hay archivos preparados. Si siguen en el área de preparación, se aplazará el commit de la tarea.",
    otherAttempts: count => `Archivos que coinciden con cambios pendientes de otros planes: ${count}. Se conservarán los cambios existentes.`,
    planFallback: "Plan",
    awaitingBadge: "Aprobación pendiente",
    expand: "Expandir",
    collapse: "Contraer",
    record: {
      pending: title => "Plan «" + title + "» pendiente de aprobación",
      approved: title => "✓ Plan «" + title + "» aprobado",
      rejected: title => "Solicitud del plan «" + title + "» cancelada",
      superseded: title => "Plan «" + title + "» modificado",
      cancelled: title => "Plan «" + title + "» cancelado"
    },
    targetStep: "Paso actual: ",
    stepWork: "Trabajo previsto",
    stepAcceptance: "Al terminar",
    executor: "IA de implementación: ",
    requestedStep: "Pasos por ejecutar: ",
    openPlan: "Ver plan",
    pathCheckTitle: "Revise los archivos para modificar · ",
    pathNewTitle: count => "Archivos por crear: " + count,
    pathSources: { git: "Preferir nombres de Git", files: "Archivos y carpetas reales" },
    pathStates: { new: "Posible archivo nuevo", case_mismatch: "Corregir mayúsculas y minúsculas",
      ambiguous: "Varios candidatos · Corregir", unknown: "Sin verificar" },
    pathCandidates: " · Candidatos reales: ",
    pathBlocked: "Modifique la propuesta para indicar la ruta exacta y el tipo de tarea. El alcance aprobado no cambia automáticamente."
  };

  texts.taskWait = {
    chatDisabled: function (agent) { return "La conversación de la IA solicitante (" + agent + ") está desactivada. No se puede enviar la respuesta."; },
    unknownAgent: "Desconocido",
    replyGuide: function (name, model) {
      return "IA destinataria: " + name + (model ? " · " + model : "") + ". En la conversación de abajo, seleccione " + (model ? "esa tarjeta y el modelo" : "esa tarjeta")
        + " y responda. Cuando lleguen a un acuerdo, presione [Reanudar] en la IA solicitante.";
    }
  };

  texts.blackboard = {
    unpushedCount: count => `Sin push: ${count}`,
    toggleTitle: "Haga clic para abrir o cerrar el tablero de progreso. Arrastre hacia los lados para ajustar el ancho.",
    steps: { verified: "Completado", user_accepted: "Aceptado por el usuario", running: "En curso",
      verification_pending: "Sin verificar", question: "Pregunta pendiente", interrupted: "Bloqueado",
      verification_failed: "Verificación fallida", pending: "En espera", skipped: "Omitido" },
    closeTitle: "Cierra el plan y conserva el documento y los archivos modificados.",
    closeLockedTitle: "No se puede cerrar un plan en curso. Interrumpa la ejecución antes de cerrarlo.",
    lockReason: "Tarea aprobada en curso",
    closeLabel: "Cerrar plan · ",
    emptySection: "Aún vacío",
    noAiLayer: "No hay niveles de IA confirmados.",
    planFileCleanup: "Se requiere limpiar el archivo del plan",
    defaultPlan: "Plan",
    retryCleanup: "Volver a intentar la limpieza"
  };

  texts.planCards = {
    discardNotEnded: "Interrumpa la ejecución y compruebe que se haya liberado el bloqueo antes de cerrar el plan.",
    uncommittedError: "\nError al consultar los cambios sin commit: ",
    uncommittedFiles: function (count) { return "\nArchivos modificados al ejecutar este plan que quedarán sin commit: " + count + "\n"; },
    moreFiles: function (count) { return "\nY " + count + " más"; },
    filePrefix: "Archivo: ",
    fileMissing: "Sin crear",
    closeConfirm: "Se cerrará el plan. Se conservarán el documento y los archivos modificados sin revertir los cambios. No podrá reanudar el plan una vez cerrado.",
    planPrefix: "\nPlan: ",
    issuesPrefix: "\nElementos pendientes: ",
    none: "Ninguno",
    defaultTitle: "Plan",
    step: function (number, title) { return "Paso " + number + " · " + title; },
    waveRunning: function (numbers) { return "Pasos " + numbers + " en ejecución conjunta"; },
    waveChoice: function (numbers) { return "Pasos " + numbers + " · Ejecutar juntos"; },
    waveSelectAll: "Seleccionar todo",
    waveClearAll: "Deseleccionar todo",
    waveSelected: function (count, total) { return count + "/" + total + " seleccionados"; },
    waveRunSteps: function (numbers) { return "Pasos " + numbers; },
    chooseExecutor: "Elegir ejecutor",
    required: "Obligatorio",
    optional: "Opcional",
    customInput: "Entrada manual",
    customInputLabel: function (question) { return question + " · Entrada manual"; },
    recommended: "Recomendado",
    reasonPrefix: "Motivo de la recomendación: ",
    note: "Instrucciones adicionales",
    notePlaceholder: "Indique los cambios que desea incluir en la implementación",
    blocked: "Falta una recomendación para una decisión obligatoria. Revise el plan antes de aprobarlo.",
    reject: "Cancelar",
    rejectConfirm: function (title) { return "Cancelar solicitud: " + title + "\nSe cerrará la solicitud. Podrá modificar el archivo conservado y volver a presentar la solicitud."; },
    approve: "Aprobar implementación",
    starting: "Preparando ejecución…"
  };

  texts.planFileTools = {
    loading: "Consultando",
    readFailed: "No se pudo leer la información del archivo del plan.",
    noFile: "Sin MD",
    gitFailed: "Error de consulta de Git",
    noGit: "Sin Git",
    uncommitted: function (changed) { return " · Cambios sin commit: " + (changed ? "sí" : "no"); },
    retainBlocked: "No se puede eliminar un archivo de plan marcado para conservar.",
    runningBlocked: "No se puede eliminar un plan en curso.",
    deleteConfirm: function (path, gitStatus, closesPlan) { return "¿Desea eliminar el archivo del plan?\n" + path + (gitStatus ? "\n" + gitStatus : "") + "\nConservar: desactivado" + (closesPlan ? "\nEl plan vinculado también se cierra y no podrá continuar." : "") + "\nSolo se eliminan el archivo del plan y su tablero. Si la aplicación hizo commit del plan, la eliminación también se registra en Git. No se revierten otros archivos modificados."; },
    changeFailed: "Error al modificar el archivo",
    changeFailedPrefix: "Error al modificar el archivo: ",
    infoFailed: "Error al consultar la información del archivo: "
  };

  texts.planWorkspace = {
    backToChat: "Volver a la conversación",
    selectPrompt: "Seleccione un plan.",
    noSelectedDocument: "Ningún documento seleccionado",
    noSelectedPlan: "Ningún plan seleccionado",
    defaultTitle: "Plan",
    hideSaveFailed: "Error al guardar la opción de ocultar planes completados: "
  };

  texts.planQueue = {
    queuedCount: count => `Planes en espera: ${count}`,
    next: "Próximos planes",
    waiting: "En espera",
    checking: "En revisión",
    decision: "Requiere decisión",
    kept: "Se conserva el turno. Vuelve a aprobar el plan.",
    cancel: "Cancelar la reserva sin borrar el plan.",
    after: "Iniciar tras el plan anterior",
    now: "Iniciar ahora",
    start: "Iniciar",
    enqueue: "Añadir a la cola",
    remove: "Quitar de la cola"
  };
  texts.planSchedules = {
    title: "Llamadas programadas",
    afterPlan: "Al finalizar el plan",
    cancel: "Cancelar llamada programada",
    count: count => `Llamadas programadas: ${count}`
  };
  texts.planPage = {
    workspace: "Espacio de trabajo de planes",
    badge: "Planes",
    refresh: "Actualizar lista y contenido de los planes",
    select: "Seleccionar plan",
    prevPage: "Lista anterior",
    nextPage: "Lista siguiente",
    hideClosed: "Ocultar planes completados",
    close: "Cerrar plan",
    body: "Contenido del plan",
    currentPlan: "Plan actual:",
    retain: "Conservar",
    delete: "Eliminar",
    chatReference: "Conversar sobre este plan"
  };

  texts.planSources = {
    untitled: "Sin título",
    incomplete: " · Requiere cambios",
    closed: " · Finalizado",
    sourceIdentity: "Plan original · ",
    closedNote: "Plan finalizado · Original conservado",
    listFailed: "No se pudo cargar la lista de planes.",
    listCursorStuck: "El cursor de la lista de planes no avanza.",
    errorSuffix: " (error)",
    noSourceId: "Falta el identificador del original.",
    listChanged: "La lista de planes cambió. Vuelva a consultarla.",
    hiddenReplaced: "Se abrió otro plan porque los planes completados están ocultos.",
    deletedReplaced: "Se abrió otro plan porque se eliminó el anterior.",
    refreshed: "Plan actualizado",
    sourceUnreadable: "No se puede leer el plan original.",
    noPlansGuide: "Aún no hay planes. Puede pedirle a la IA que redacte uno en la conversación.",
    onlyClosedPlans: "No hay planes en curso. Desactive «Ocultar planes completados» en la parte superior para verlos.",
    sourceCursorStuck: "El cursor de consulta del plan original no avanza.",
    notFound: "No se encontró el documento en la lista.",
    fileUnreadable: function (reason) { return "No se puede leer el archivo del plan: " + reason; },
    sourceFailed: function (message) { return "Error al consultar el original: " + message; }
  };

})();

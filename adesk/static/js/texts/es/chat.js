(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.statusBar = {
    phases: { cleanup: "Limpiando", command_wait: "En espera en segundo plano", answering: "Respondiendo" },
    interrupting: "Interrumpiendo",
    stopWaiting: "En pausa · Esperando instrucciones",
    thinking: "Pensando",
    noteTools: ["Leyendo", "Búsqueda", "Buscando", "Búsqueda web", "Lectura web"],
    api: "API",
    stop: "Interrumpir",
    stepCancel: "Cancelar paso",
    roles: { chat: "Conversación", relay: "Intermediación", task: "Implementación", delegate: "Delegación" },
    delegationQueued: "En espera",
    delegationEnded: "Finalizado · Esperando resultado",
    wait: function (name, more) { return "En espera: " + name + (more ? " y otros: " + more : ""); },
    stopCurrent: " · Solo se detiene la tarea actual",
    stopIcon: "×",
    stopTarget: function (role, name, action) { return [role, name, action].filter(Boolean).join(" "); },
    foldMore: function (count) { return "+" + count; },
    foldToggle: function (count, expanded) { return expanded ? "Contraer líneas de estado" : "Expandir líneas de estado ocultas: " + count; },
    elapsed: function (seconds) { return Math.floor(seconds / 60) + " min " + seconds % 60 + " s"; }
  };

  texts.resumeBar = {
    status: { failed: "Fallo", interrupted: "Reinicio de la aplicación", cancelled: "Cancelación" },
    stopped: "Detenido",
    runStopped: "Ejecución detenida",
    turns: function (turn, max) { return "(" + turn + "/" + max + " turnos)"; },
    resume: "Reanudar"
  };

  texts.cleanupBar = {
    label: "Verificar liberación de procesos",
    button: "Verificar liberación",
    firstCause: "Causa inicial: ",
    recentCause: " · Última: ",
    cause: "Causa: "
  };

  texts.delivery = {
    listLabel: "Estado de entrega por destinatario",
    calls: { queued: "En espera", running: "En curso", completed: "Completado", failed: "Fallido",
      cancelled: "Cancelado", interrupted: "Interrumpido" },
    scheduled: "Programado · ",
    sameTurn: "Entregado",
    nextTurn: "Procesar a continuación",
    queued: "En espera de envío",
    queuedFailed: "Error de entrega · En espera de envío",
    reasons: { unsupported: "No se admite la entrada durante la ejecución", turn_boundary: "Cambio de turno en curso",
      no_active_turn: "No hay turno en curso", interrupt_pending: "Interrupción en curso", stopped_by_user: "Detenido por el usuario",
      task_ended: "Tarea finalizada", stdin_closed: "Entrada cerrada durante la ejecución", process_ended: "Ejecución finalizada" }
  };

  texts.control = {
    status: { ignored: "Instrucción ignorada", stopped: "Implementación detenida", format_error: "Formato de instrucción no válido",
      processing: "Procesando instrucción", held: "Entregar al inicio", cancelled: "Cancelar instrucción pendiente", expired: "No entregar" },
    cancel: "Cancelar entrega"
  };

  texts.session = {
    reasons: { none: "Sin sesión de conversación previa", prompt_policy: "Cambio en la política de instrucciones de conversación", pc: "Sesión de otro equipo",
      boundary: "Contexto de conversación restablecido", model: "Cambio de modelo", cwd: "Cambio de ruta de trabajo",
      cursor: "Falta la ubicación de la conversación anterior", discussion: "Inicio de la síntesis del debate", discussion_draft: "Inicio de la propuesta de debate", resume_failed: "Error al reanudar la sesión",
      implementation_session_busy: "Sesión de implementación en uso" },
    newSession: "Nueva sesión",
    newPrefix: "Nueva sesión · ",
    estimated: "Aprox. "
  };

  texts.badges = {
    applicant: "Solicitud: "
  };

  texts.aiMessage = {
    sent: "Enviado",
    received: "Recibido",
    status: {
      saved: "Guardado",
      queued: "En espera",
      delivered: "Entregado",
      failed: "Fallido",
      unknown: "Sin verificar"
    }
  };

  texts.messageActions = {
    selectHint: "Incluye los mensajes seleccionados como referencia en el próximo envío.",
    liveProgressNoQuote: "Los informes provisionales en curso no se guardan y no se pueden citar.",
    delete: "Eliminar mensaje",
    copy: "Copiar mensaje",
    copyCode: "Copiar código"
  };

  texts.planReference = {
    titlePrefix: "Plan: ",
    viewSource: "Ver plan"
  };

  texts.messageBoxes = {
    delegationClasses: { done: "Finalizado", boundary_violation: "Fuera del alcance", run_error: "Error de ejecución",
      skipped: "Omitido", cancelled: "Cancelado", not_run: "Sin ejecutar" },
    attempt: " · Intento ",
    processingErrors: "Error de procesamiento:",
    executionError: "Error de ejecución:",
    markerValues: { "재개": "Instrucción de reanudación", "구현지시": "Instrucciones de implementación", "구현중지": "Detener implementación", "위임중지": "Detener delegación", "허브전송": "Enviado a la sala compartida" },
    hubForwardPending: "Enviar al conectar",
    unverified: "Elementos sin verificar:",
    userChecks: "Confirmación del usuario",
    gitCheck: "Revisar Git"
  };

  texts.feed = {
    noRoomTitle: "Ninguna sala seleccionada",
    selectRoom: "Seleccione una sala.",
    roomFallback: "Sala",
    emptyGuide: {
      title: "Cómo empezar",
      project: "Qué puede hacer con ADesk",
      computer: "Pregunte por este equipo.",
      hint: "Escriba un mensaje o adjunte archivos. Puede cambiar la IA destinataria y el modelo en la barra de IA inferior.",
      shortcuts: function (keys) {
        return "Atajos: " + keys.roomMove + " cambiar de sala · " + keys.cardSelect + " elegir IA · "
          + keys.effort + " nivel de razonamiento · " + keys.jumpBottom + " mensajes recientes · " + keys.find + " buscar en la conversación";
      },
      mentions: "Puede llamar a una IA con una mención en la conversación:",
      mentionMany: "Mencione a varias IA en un mensaje para llamarlas a la vez.",
      mentionExamples: { Claude: ["clo", "claude"], Codex: ["cdx", "codex", "gpt"], Antigravity: ["antigravity", "agy"], Grok: ["grok"] }
    },
    start: {
      services: { Codex: "ChatGPT", Antigravity: "Gemini" },
      title: "Dos pasos para empezar",
      aiTitle: "① Conectar una IA que ya usa",
      aiHint: "Basta con conectar una.",
      connect: "Conectar IA",
      connected: "Conectada",
      login: "Inicie sesión",
      install: "Requiere instalación",
      checking: "Verificando",
      instructions: "ADesk se encarga de la instalación. Si se abre una ventana de comandos, siga las instrucciones para iniciar sesión. Cierre la ventana si sigue abierta al terminar. No necesita memorizar comandos.",
      folderTitle: "② Conectar una carpeta de trabajo",
      folderHint: "Elija una carpeta con los archivos o el código que usará la IA. También puede elegir una vacía. Las conversaciones y los planes se guardarán allí.",
      open: "Elegir carpeta",
      tryComputer: "Probar sin carpeta",
      computerHint: "Pregunte directamente por este equipo."
    },
    taskCards: {
      compare: { label: "Preguntar a varias IA a la vez", hint: "Compare las respuestas sin copiar la pregunta de una conversación a otra.", prompt: "Pregunta:" },
      more: { label: "Conectar más IA", hint: "Conecte dos o más IA para comparar sus respuestas a una misma pregunta." },
      plan: { label: "Crear un plan y delegar", hint: "Al aprobar el plan, la IA trabaja por pasos y puede revisar cada resultado.", prompt: "Qué quiero crear:\nPrimero pregúnteme lo necesario y después redacte un plan." },
      create: { label: "Crear y ver un artefacto", hint: "Cree documentos, tablas o páginas web en la carpeta y ábralos en la aplicación.", prompt: "Qué crear:\nArchivos de referencia:\nAl terminar, deme un enlace para abrirlo aquí." },
      review: { label: "Pedir una segunda revisión", hint: "Otra IA revisa la respuesta de la primera.", prompt: "Identifique errores y omisiones en el siguiente contenido.\nContenido para revisar:" },
      resume: { label: "Retomar una tarea", hint: "Aunque cambie de IA, podrá continuar con la conversación y los registros de tareas anteriores.", prompt: "Revise las conversaciones y los registros de tareas recientes. Resuma lo que falta por terminar y los siguientes pasos." },
      large: { label: "Buscar carpetas grandes", hint: "Identifique qué ocupa más espacio.", prompt: "Enumere los 10 archivos y carpetas que más espacio ocupan en este equipo, de mayor a menor. No elimine ni mueva nada." },
      find: { label: "Buscar un archivo", hint: "Encuentre un archivo aunque solo recuerde parte del nombre o del contenido.", prompt: "Archivo que busco:\nContenido o fecha que recuerdo:\nBúsquelo en este equipo e indique su ubicación." },
      diagnose: { label: "Diagnosticar el equipo", hint: "Describa los síntomas para identificar la causa.", prompt: "Síntomas:\nDesde cuándo:\nPrimero explique la causa. No cambie la configuración ni elimine archivos." }
    },
    loadOlder: "Ver mensajes anteriores",
    loadingOlder: "Cargando mensajes anteriores...",
    archiveDivider: function (fileName) { return "Archivo anterior: " + fileName; },
    apiCredit: "Créditos de API"
  };

  texts.notices = {
    delegationDone: function (count) { return "Delegaciones solicitadas finalizadas: " + count; }
  };

  texts.progress = {
    deskLookups: function (count) { return "Consultas a Desk: " + count; },
    denied: function (count) { return "Rechazos: " + count; },
    deskPrefix: "Desk ",
    memoryWrites: function (count) { return "Escrituras en memoria: " + count; }
  };

  texts.taskReport = {
    relayIncomplete: "✕ Resultado incompleto · Respuesta de la IA intermediaria",
    relayDone: "✓ Informe final · Respuesta de la IA intermediaria",
    stopped: "Ejecución interrumpida",
    verified: "Completado · Verificación superada",
    reported: "Informe final",
    relayChecking: "La IA intermediaria verifica el resultado",
    boardFailed: "✕ Error al preparar el tablero de trabajo",
    boardDone: "✓ Tablero de trabajo listo",
    implemented: "Implementación completada",
    commitFailed: " · Error de commit",
    commitDone: " · Commit realizado",
    commitNone: " · Sin commit",
    relayFailed: " · Error de intermediación",
    relayCompleted: " · Intermediación completada",
    relayStopped: " · Intermediación interrumpida por el usuario",
    openIssuesCount: function (count) { return " · Problemas pendientes: " + count; },
    count: function (label, count) { return label + " " + count; },
    mapAudit: { new_files: "Archivos nuevos sin fila en el mapa", stale_rows: "Filas de archivos eliminados",
      unchanged_rows: "Filas posiblemente desactualizadas", misplaced_rows: "Filas en una sección incorrecta" },
    committedFiles: "Archivos del commit",
    preexistingChanges: "Cambios previos al inicio",
    planDone: "Plan completado",
    checks: "Comprobaciones",
    noStartBlob: " — Sin blob inicial · No se pueden consultar las diferencias",
    diffSinceStart: " — Diferencias desde el inicio: git diff ",
    startContent: " — Contenido inicial: git show ",
    noCommit: " · Sin commit",
    details: { files: "Archivos modificados y motivos", deviations: "Diferencias respecto al plan", open_issues: "Problemas pendientes" },
    rawText: "Informe original completo",
    rawTextLoading: "Cargando el original.",
    rawTextFailed: "No se pudo cargar el original: ",
    commitErrorTitle: "Tarea completada · Error de commit",
    gitIdentityHint: 'En la carpeta del proyecto, configure git config --local user.name "nombre" y git config --local user.email "correo".',
    assertionChanges: function (count) { return "Líneas modificadas en pruebas existentes: " + count; },
    assertionCheckNeeded: "Revisar cambios en las pruebas",
    assertionPreExisting: " · Incluye cambios previos a la tarea",
    assertionOmitted: function (count) { return "Otras líneas omitidas: " + count + " (consulte git diff)"; },
    assertionCheckFailed: "Error al consultar cambios en las pruebas: "
  };

  texts.taskCost = {
    roles: { implement: "Implementación", relay: "Intermediación", delegate: "Subdelegación" },
    title: "Costo",
    total: "Total aprox. $",
    unpriced: function (count) { return " + Sin precio unitario: " + count; },
    partlyUnknown: "Datos parciales",
    unknown: "Sin verificar",
    longContext: " · Tarifa de contexto largo",
    cache: "Caché ",
    input: "Entrada ",
    output: "Salida ",
    noPrice: "Sin precio unitario"
  };

  texts.sessionRecommendation = {
    discussionPrefix: "El debate terminó y generó mucho contexto. ",
    taskPrefix: "La tarea terminó. ",
    ownerSuffix: ": ",
    autoReset: "Se inició una sesión nueva automáticamente",
    started: "Se inició una sesión nueva",
    button: "Nueva sesión",
    suffix: " (recomendado)"
  };

  texts.chatJump = {
    label: "Ir al último mensaje",
    labelNew: "Hay mensajes nuevos. Ir al último mensaje",
    tooltip: function (label, keys) { return keys ? label + " (" + keys.jumpBottom + ")" : label; }
  };

  texts.chatFind = {
    region: "Buscar en la conversación",
    inputLabel: "Texto para buscar",
    placeholder: "Buscar en la conversación",
    prev: "Resultado anterior (más antiguo)",
    next: "Resultado siguiente (más reciente)",
    close: "Cerrar búsqueda",
    searching: "Buscando...",
    noResults: "Sin resultados",
    failed: "Error de búsqueda",
    notFoundInView: "No se encontró en pantalla",
    atOldest: " · Primer resultado",
    atNewest: " · Más reciente",
    position: function (current, total) { return current + " / " + total; },
    unreadable: function (count) { return " · Archivos que no se pudieron leer: " + count; }
  };

  texts.copyMenu = {
    failed: "No se pudo copiar. Seleccione el texto y presione Ctrl+C.",
    selection: "Copiar selección",
    message: "Copiar este mensaje",
    quoteAdd: "Agregar a la cita",
    quoteRemove: "Quitar de la cita"
  };

  texts.composer = {
    autoTips: { on: "Elige la IA ejecutora automáticamente. Al terminar un paso, ejecuta el siguiente si se cumplen las condiciones de uso.",
      off: "Usted elige la IA ejecutora y decide si continúa. Al terminar el paso actual, la ejecución queda en espera." },
    mentionPrefix: "Este mensaje: ",
    recipientTooltip: function (keys) {
      const base = "Haga clic para abrir o cerrar el panel de uso y modelos de cada IA.";
      return keys ? base + " (" + keys.cardSelect + " elegir IA · " + keys.effort + " nivel de razonamiento)" : base;
    },
    shortcutPlaceholder: function (keys) {
      return keys.cardSelect + " elegir IA · " + keys.effort + " nivel de razonamiento · "
        + keys.roomMove + " cambiar de sala · " + keys.jumpBottom + " mensajes recientes";
    },
    noAgent: "Sin IA",
    noAgentTooltip: "No hay IA disponibles.",
    planFallback: "Plan",
    quoteChip: function (total, other) { return "Citas seleccionadas: " + total + (other ? " · De otras salas: " + other : ""); },
    currentRoom: "Sala actual",
    roomCount: function (title, count) { return title + " " + count; },
    sendModes: { perTarget: "Enviar por destinatario", sameTurn: "Entregar ahora", nextTurn: "Procesar a continuación", afterRun: "Enviar tras la tarea", send: "Enviar" }
  };

  texts.quote = {
    deletedRoom: "Sala eliminada",
    projectPrefix: " · Proyecto: ",
    roomPrefix: " · Sala: ",
    header: "Conversación anterior seleccionada:"
  };

  texts.attachments = {
    preview: function (name) { return name + " · Ampliar"; },
    openFile: function (name) { return "Abrir adjunto " + name; },
    resized: " · Tamaño reducido",
    deleted: " (eliminado)",
    receiving: " · Recibiendo",
    failed: " · Error de recepción",
    remove: function (name) { return name + " · Eliminar adjunto"; },
    readFailed: "No se pudo leer el adjunto.",
    imageUnreadable: "No se puede leer la imagen.",
    imageTooLarge: "La imagen reducida supera los 5 MB.",
    imageReadLimit: "La imagen no puede superar los 50 MB.",
    thumbTooLarge: "La miniatura supera el tamaño máximo.",
    fileTooLarge: "El archivo no puede superar los 20 MB.",
    tooMany: "Puede adjuntar hasta 10 archivos por mensaje.",
    projectChanged: "El proyecto cambió. Vuelva a seleccionar los adjuntos.",
    uploading: "Subiendo adjuntos",
    uploadFailed: "No se pudo enviar el adjunto."
  };

  texts.discussion = {
    noTopic: "Indique el tema del debate.",
    notEnoughAgents: "Para iniciar un debate se necesitan al menos dos IA instaladas y activadas.",
    contextChanged: "La sala o el proyecto cambió. Vuelva a abrir la ventana de debate.",
    summary: function (count, calls) { return count + " participantes · Llamadas en total: " + calls; },
    quoted: function (count) { return " · Mensajes seleccionados incluidos: " + count; },
    needTwo: " · Seleccione al menos dos participantes",
    startFailed: "Error al iniciar el debate: "
  };

  texts.contextBudget = {
    chipLabel: function (agent, tokens) { return agent + " · Contexto: " + tokens + " tokens"; },
    resetFailed: "Error al restablecer el contexto: ",
    total: function (agent, tokens) { return agent + " · Contexto total: " + tokens + " tokens"; },
    fields: { input_tokens: "Entrada", cache_read_tokens: "Lectura de caché", output_tokens: "Salida" },
    tokens: " tokens",
    notProvided: "Sin datos",
    cacheWrite: "Creación de caché: ",
    clickToReset: "Haga clic para restablecer",
    confirmReset: function (agent) { return agent + ": ¿desea restablecer el contexto?"; }
  };

  texts.imageViewer = {
    label: function (name) { return name + " · Ver imagen"; },
    close: "Cerrar",
    expired: "El original caducó. Se muestra la miniatura."
  };

  texts.gallery = {
    open: function (name) { return name + " · Ver artefacto"; },
    readFailed: "Error de lectura",
    more: function (count) { return "Y " + count + " más"; },
    view: function (count) { return "Artefactos: " + count + " · Abrir visor"; }
  };
})();

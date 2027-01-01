(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.confirm = {
    title: "Confirmación",
    ok: "Aceptar",
    cancel: "Cancelar",
    deleteRoom: "Se eliminarán las conversaciones, los adjuntos, las solicitudes, los registros de ejecución y delegación y los archivos temporales de esta sala. No se podrán recuperar. ¿Desea continuar?",
    deleteProject: "Se quitará el proyecto de la lista y se eliminarán el historial de conversaciones, los adjuntos y los registros de ejecución de todas las salas (adk/chat). No se podrán recuperar.",
    deleteAll: "Eliminar todos los datos de ADesk (carpeta adk completa)",
    deleteAllWarning: "Se eliminarán los planes, el mapa de módulos, la lista de tareas y los archivos que haya agregado a esta carpeta. No se podrán recuperar. ¿Desea eliminar toda la carpeta?"
  };

  texts.validation = {
    urlWhitespace: "No se permiten espacios ni caracteres de control.",
    urlFormat: "El formato de la URL no es válido.",
    urlProtocol: "Solo se admiten direcciones HTTP o HTTPS.",
    urlHost: "Se requiere el nombre del anfitrión.",
    urlPort: "El número de puerto no es válido."
  };

  texts.cardParts = {
    sectionSaveFailed: "Error al guardar las secciones expandidas: "
  };

  texts.defaults = {
    worker: "Operador"
  };

  texts.input = {
    newChatTitle: "Nueva conversación",
    noRoom: "No se ha seleccionado ninguna sala.",
    noRecipient: "Seleccione la IA destinataria o agregue una @mención."
  };

  texts.markdown = {
    openProjectFile: "Abrir archivo del proyecto: "
  };

  texts.executorPick = {
    first: "Primera opción",
    second: "Segunda opción",
    custom: "Selección manual",
    company: "Empresa",
    model: "Modelo",
    effort: "Nivel",
    newModel: "Nuevo modelo",
    cancel: "Cancelar"
  };

  texts.bridge = {
    notReady: "Vuelva a intentarlo cuando se establezca la conexión con el backend.",
    missingMethod: function (method) { return "El backend de esta función aún no está conectado: " + method; },
    requestFailed: function (method) { return "No se pudo procesar la solicitud: " + method; },
    connected: "Backend conectado",
    connecting: "Esperando conexión...",
    connectFailedStatus: "Error de conexión (volver a intentar)",
    retry: "Volver a intentar",
    connectFailed: "Error de conexión con el backend: ",
    renderFailed: "No se pudo mostrar la pantalla: "
  };

  texts.layout = {
    restore: "Restaurar",
    maximize: "Maximizar"
  };

  texts.app = {
    recoveryLabel: "Recuperar el estado dañado del proyecto",
    recoveryText: "No se pudieron separar por sala los registros dañados. Al abrir con un estado nuevo, se guardará una copia del archivo original en adk/chat/runtime/backups/state.damaged-<fecha-hora>.bak.json. Las carpetas de salas y adjuntos se conservarán en rooms/ y attachments/ dentro de adk/chat/runtime/backups/reset-<fecha-hora>/. Para recuperar los registros, copie la copia de seguridad en adk/chat/state.json y mueva las carpetas de rooms/ a adk/chat/ y las de attachments/ a adk/chat/attachments/. La copia y las carpetas conservadas se eliminarán al vencer el plazo de conservación de los registros de ejecución.",
    recoveryOpen: "Conservar las salas y abrir con un estado nuevo",
    cancel: "Cancelar",
    olderStateLabel: "Se detectó un archivo de estado anterior",
    olderStateText: function (project, answers) {
      return (project ? "Proyecto: " + project + ". " : "")
        + "Se detectó un archivo de estado anterior. Puede conservar el contenido actual y guardar una copia del archivo del disco o usar el contenido del disco y volver al estado anterior de la conversación."
        + (answers > 0 ? " También se perderán las respuestas sin guardar (" + answers + ")." : "");
    },
    keepCurrent: "Conservar contenido actual",
    useDisk: "Usar contenido del disco",
    storageStopped: "Se interrumpió el guardado. Las conversaciones y los cambios están bloqueados temporalmente. Revise el espacio en disco y vuelva a cargar el estado. Consulte storage_error.log en la carpeta de datos de la aplicación.",
    storageReload: "Volver a cargar el estado",
    closeFailed: "No se pudo cerrar la aplicación.",
    forceClose: "\n\n¿Desea cerrarla de todos modos? Se perderán los datos sin guardar.",
    quarantine: function (message, backupPath, quarantinePath) {
      return message + "\nCopia de seguridad del original: " + backupPath + "\nDatos en cuarentena: " + quarantinePath + "\nPara restaurar los datos, copie la copia de seguridad en state.json.";
    },
    webUnsupported: "Este entorno no admite el espacio de trabajo web.",
    webUnsupportedSlot: "Espacio de trabajo web no disponible",
    webLoading: "Cargando..."
  };

  texts.page = {
    viewLabel: "Vista",
    viewWorkspace: "Espacio de visualización",
    planLabel: "Plan",
    badges: { Auto: "Auto", Reset: "Reiniciar", Hub: "Hub", Keep: "Conservar" },
    devVersion: "Versión de desarrollo",
    toggleLeft: "Alternar panel izquierdo",
    toggleLeftTip: "Contrae o expande la lista de conversaciones.",
    roomTitleEdit: "Cambiar nombre de la conversación",
    webControls: "Controles web",
    planControls: "Controles del plan",
    planButton: "Plan",
    mockPreview: "Vista previa de Mock",
    windowControls: "Controles de ventana",
    minimize: "Minimizar",
    close: "Cerrar",
    webWorkspace: "Espacio de trabajo web",
    artifactToolbar: "Explorar artefactos",
    reload: "Recargar",
    home: "Inicio",
    back: "Atrás",
    forward: "Adelante",
    artifactAddress: "Dirección o ruta del archivo del proyecto",
    artifactReveal: "Abrir ubicación",
    artifactExternal: "Abrir en navegador externo",
    artifactDock: "Explorar bocetos",
    artifactPrev: "Archivo anterior",
    artifactNext: "Archivo siguiente",
    leftPanel: "Explorar salas",
    computerToggle: "Este equipo",
    computerToggleTip: "Permite trabajar en todo el equipo sin un proyecto. Atención: el alcance de la tarea no tiene límites.",
    sidebarTitle: "Salas",
    addProjectTip: "Agrega una carpeta de proyecto a la lista de conversaciones.",
    addProject: "+ Proyecto",
    settingsTip: "Administra la configuración de la aplicación y de ejecución de IA.",
    settings: "Configuración",
    newChatPlaceholder: "Título de la conversación (Enter)",
    cancel: "Cancelar",
    create: "Crear",
    roomList: "Lista de salas",
    chatPanel: "Contenido de la conversación",
    actions: "Tareas pendientes",
    actionsResizer: "Ajustar altura de las tareas pendientes",
    actionsResizerTip: "Arrastre para cambiar la altura. Arrastre hasta abajo para ver todas las tarjetas.",
    planReference: "Plan de referencia:",
    clearPlanReference: "Quitar referencia al plan",
    clearQuote: "Desmarcar citas seleccionadas",
    attachments: "Adjuntos pendientes",
    composerLabel: "Entrada de mensajes",
    composerPlaceholder: "Llame a una IA con @cod, @clo, @agy o @grok",
    attachInput: "Seleccionar archivo adjunto",
    attachTip: "Adjunta un archivo a la conversación (20 MB).",
    attach: "Adjuntar archivo",
    recipient: "IA destinataria",
    resetTip: "Restablece la sesión al terminar la tarea o el debate.",
    send: "Enviar",
    discussion: "Debate entre varias IA",
    storageError: "Se interrumpió el guardado. Las conversaciones y los cambios están bloqueados temporalmente. Revise el espacio en disco o reinicie la aplicación. Consulte storage_error.log en la carpeta de datos de la aplicación.",
    blackboardStrip: "Ajusta la visibilidad de la pizarra y el ancho del panel.",
    blackboard: "Pizarra",
    planClose: "Cerrar plan",
    projectTree: "Estructura del proyecto",
    usageBar: "Uso de IA",
    discussionTitle: "Seleccionar IA participantes",
    synthesizer: "Responsable de la síntesis (paso 4)",
    startDiscussion: "Iniciar debate"
  };
})();

(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.projectTree = {
    readFailed: "No se pudo leer la estructura",
    noProject: "Seleccione primero un proyecto",
    noMap: "No existe mapping.adesk.md. Todos los archivos se muestran como no registrados.",
    truncated: "Hay muchos archivos, por lo que solo se muestra una parte.",
    warnings: function (count) {
      return count === 1 ? "1 advertencia de formato del mapa" : count + " advertencias de formato del mapa";
    }
  };

  texts.rooms = {
    noProject: "Ningún proyecto seleccionado",
    defaultProject: "Proyecto predeterminado",
    defaultRoom: "Sala",
    runningBlocked: "No se pueden eliminar elementos relacionados con una conversación en curso.",
    processUnknown: "No se pudo confirmar la propiedad ni el estado de finalización del proceso relacionado, por lo que no se puede eliminar.",
    refreshFailed: "Error al actualizar la lista de proyectos: ",
    gitInitFailed: "Error al inicializar Git: ",
    empty: "No hay salas.",
    archivedCount: function (count) {
      return count === 1 ? "1 conversación archivada" : count + " conversaciones archivadas";
    },
    titleLabel: "Nombre de la conversación",
    selectFailed: "No se pudo seleccionar la sala."
  };

  texts.roomTree = {
    failureRooms: function (count) {
      return count === 1
        ? "1 conversación detenida que requiere revisión"
        : count + " conversaciones detenidas que requieren revisión";
    },
    decisionRooms: function (count) {
      return count === 1
        ? "1 conversación esperando decisión"
        : count + " conversaciones esperando decisión";
    },
    unreadRooms: function (count) {
      return count === 1
        ? "1 conversación con mensajes nuevos"
        : count + " conversaciones con mensajes nuevos";
    },
    signalFailure: "Ejecución detenida; requiere revisión",
    signalQuestion: "Pregunta pendiente",
    signalBoundary: "Esperando selección del siguiente paso",
    signalPlan: "Aprobación pendiente",
    gitInitLabel: function (name) { return "Inicializar Git en el proyecto " + name; },
    gitInitBlocked: "No se puede crear un repositorio Git mientras el proyecto se ejecuta o se inicializa.",
    gitInitHint: "Crea un repositorio Git en la carpeta de este proyecto.",
    addChatComputer: "Agregar nueva conversación en este equipo",
    addChatProject: "Agregar nueva conversación a este proyecto",
    addChatComputerTip: "Abre una nueva sala en este equipo.",
    addChatProjectTip: "Abre una nueva sala en este proyecto.",
    testBadgeTip: "La opción de pruebas está activada. La IA verifica su trabajo con pruebas antes de terminar.",
    projectMenu: "Menú del proyecto",
    testToggle: "Pruebas",
    testToggleTip: "Al activarlo, la IA escribe y ejecuta pruebas para los cambios realizados. Si una modificación posterior rompe ese comportamiento, el fallo de la prueba lo detectará.",
    archiveList: "Archivadas",
    delete: "Eliminar",
    roomsToggle: function (name, expanded) {
      return (expanded ? "Contraer conversaciones de " : "Expandir conversaciones de ") + name;
    },
    roomMenu: "Menú de la sala",
    archive: "Archivar",
    unarchive: "Desarchivar",
    quoteCount: function (count) {
      return count === 1 ? "1 cita seleccionada" : count + " citas seleccionadas";
    },
    autoHint: "Al completar cada paso, se revisan el uso y la IA ejecutora para continuar automáticamente. Si surgen preguntas durante la implementación, la IA intermediaria decide dentro del alcance aprobado, continúa e informa. Si está desactivado, muestra una respuesta recomendada y pregunta si desea continuar.",
    archivedHint: "Esta conversación está archivada.",
    splitDamagedHint: "Se detectaron daños durante la división. Archive esta sala y abra una nueva.",
    branchTip: function (name) { return "Rama: " + name; },
    deleteRunning: "¿Interrumpir la tarea en curso y eliminar?",
    deletePending: function (count) {
      return count === 1
        ? "¿Rechazar 1 solicitud pendiente y eliminar?"
        : "¿Rechazar " + count + " solicitudes pendientes y eliminar?";
    }
  };
})();

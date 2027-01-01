(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.artifacts = {
    statuses: {
      missing: "El archivo se eliminó o aún no se creó.",
      preview_missing: "Falta el archivo de vista previa en la carpeta del archivo original.",
      preview_stale: "La vista previa es anterior al original. No se confirmó que el contenido coincida.",
      directory: "No se puede mostrar una carpeta como vista previa.",
      error: "No se puede leer el archivo."
    },
    loading: "Cargando",
    original: "Original: ",
    compare: "Comparar",
    compareOnTooltip: "Termina la comparación y muestra únicamente la imagen seleccionada.",
    compareOffTooltip: "En este modo, las imágenes seleccionadas en la ventana principal se agregan a la lista de comparación.",
    compareEmpty: "Haga clic en los enlaces de imagen de la ventana principal para agregarlas a la comparación.",
    zoomIn: "Acercar imagen",
    zoomOut: "Alejar imagen",
    zoomInTooltip: "Acercar (rueda del ratón hacia arriba)\nArrastre para mover · Doble clic para ajustar",
    zoomOutTooltip: "Alejar (rueda del ratón hacia abajo)\nArrastre para mover · Doble clic para ajustar",
    removeCompare: "Quitar de la comparación",
    addressUnsupported: "Este formato no se puede mostrar desde la barra de direcciones.",
    compareLimit: "La comparación de imágenes admite hasta 64 imágenes."
  };

  texts.remoteViewer = {
    button: "Ver artefactos",
    title: "Artefactos",
    list: "Lista de artefactos",
    zoomIn: "Acercar",
    zoomOut: "Alejar",
    retry: "Volver a intentar",
    empty: "No hay artefactos disponibles en esta conversación.",
    unsupported: "Este formato no se puede abrir en la pantalla remota."
  };

  texts.webWorkspace = {
    layoutFailed: "Error al organizar la vista web",
    geminiButton: "Gemini"
  };
})();

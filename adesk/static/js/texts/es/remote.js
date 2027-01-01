(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.remote = {
    cliLoginNotice: "La ventana de inicio de sesión se abre en el equipo remoto.",
    disconnected: "Se perdió la conexión con el equipo. Reconectando.",
    revoked: "Se anuló el registro de este dispositivo. Vuelva a registrarlo desde el equipo.",
    requestFailed: "No se pudo enviar la solicitud al equipo.",
    sendMenu: "Menú de envío",
    openHere: "Abrir en este dispositivo",
    folders: {
      title: "Seleccionar carpeta",
      path: "Ruta de la carpeta",
      go: "Ir",
      up: "Carpeta superior",
      empty: "No hay subcarpetas.",
      choose: "Seleccionar esta carpeta",
      cancel: "Cancelar"
    },
    settings: {
      disconnectWarning: "Esta acción puede interrumpir la conexión actual.",
      tab: "Remoto",
      access: "Acceso remoto",
      enable: "Activar acceso remoto",
      warning: "Un dispositivo registrado puede asignar tareas a la IA de este equipo.",
      awake: "Mientras esté activado, el equipo no entrará en suspensión.",
      status: "Estado",
      off: "Desactivado",
      opening: "Abriendo",
      ready: "Listo para conectar",
      error: "Error",
      pairing: "Registrar dispositivo",
      pairingHint: "El código de registro solo funciona una vez. Escanee el código QR desde la aplicación del teléfono o pegue la cadena copiada.",
      newCode: "Crear código de registro",
      copy: "Copiar",
      copied: "Copiado",
      copyFailed: "No se pudo copiar.",
      qr: "Código QR de registro",
      qrMissing: "No se pudo crear el código QR. Use el botón Copiar.",
      remaining: function (text) { return "Tiempo restante " + text; },
      pcKey: "Clave del equipo",
      pcKeyHint: "Clave para registrar más tarde un equipo que lleve con usted. Funciona una vez en 7 días y se mantiene tras reiniciar la aplicación. Al crear una nueva o desactivar el acceso remoto, la clave anterior deja de ser válida.",
      pcKeyWarning: "Quien tenga esta clave puede administrar este equipo por completo.",
      pcKeyCopyHint: "Solo puede copiarla justo después de crearla. Tras cerrar Configuración, deberá crear una nueva.",
      pcKeyRegistered: "Un equipo ya registrado no necesita la clave de nuevo.",
      newPcKey: "Crear clave",
      cancelPcKey: "Cancelar clave",
      duration: function (days, hours, minutes) {
        return days ? days + " d " + hours + " h" : hours ? hours + " h " + minutes + " min" : minutes + " min";
      },
      devices: "Dispositivos registrados",
      empty: "No hay dispositivos registrados.",
      phone: "Teléfono",
      pc: "Equipo",
      connected: "Conectado",
      offline: "Desconectado",
      lastSeen: function (text) { return "Última conexión " + text; },
      revoke: "Anular registro",
      revokeAll: "Anular todos los registros",
      revokeAllConfirm: "Se anulará el registro de todos los dispositivos y se creará una nueva dirección remota. Deberá volver a registrar todos los dispositivos. Los equipos a los que se conecta desde aquí permanecerán en la lista.",
      regionConfirm: "Al cambiar la región de retransmisión, se creará una nueva dirección remota. Deberá volver a registrar todos los dispositivos.",
      client: "Conectar a otro ADesk",
      clientName: "Nombre de este dispositivo",
      clientNameHint: "Este nombre se mostrará en otros dispositivos.",
      invite: "Cadena de registro",
      clientHint: "Pegue la cadena copiada en la pestaña «Remoto» del otro equipo. Solo se puede conectar a un equipo a la vez.",
      connectNew: "Registrar y conectar",
      connecting: "Conectando.",
      open: "Conectar",
      targetRevoked: "Registro anulado en el otro equipo"
    }
  };
})();

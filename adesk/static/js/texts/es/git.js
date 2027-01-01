(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.gitPush = {
    diverged: function (ahead, behind, notice) { return "Commits: ↑" + ahead + " locales, ↓" + behind + " remotos: " + notice; },
    behind: function (count) { return "Nuevos commits remotos: " + count + " · Commits para pull: " + count; },
    ahead: function (newBranch, target, count) { return (newBranch ? "Nueva rama " : "") + target + ": commits para push: " + count; },
    upToDate: function (target) { return target + ": sin commits para push"; },
    locked: " · Tarea aprobada en curso",
    fetchFailed: " (error al consultar el remoto)",
    uncommitted: function (count) { return " · Archivos sin commit: " + count; },
    divergence: "Hay commits nuevos tanto en local como en el remoto. Se requiere una fusión o un rebase.",
    nothingToPull: "No hay origen para el pull.",
    moreCommits: function (count) { return "  y " + count + " más"; },
    newBranchIntro: function (branch, remote) { return "Se publicará la nueva rama " + branch + " por primera vez en " + remote + " y se configurará el seguimiento.\n"; },
    commitCount: function (pulling, count) { return (pulling ? "Commits para pull: " : "Commits para push: ") + count + "\n"; },
    confirmPull: "\n\n¿Desea hacer pull?",
    confirmPush: "\n\n¿Desea hacer push al repositorio remoto?"
  };

  texts.worktrees = {
    menu: "Crear árbol de trabajo",
    dialogTitle: "Crear árbol de trabajo",
    reuseTitle: "Reutilizar en la siguiente tarea",
    source: "Origen",
    sources: { local: "Rama local", worktree: "Conectar árbol de trabajo existente", remote: "Rama remota", github: "PR de GitHub" },
    branch: "Rama inicial",
    folder: "Rama del árbol de trabajo",
    advanced: "Configuración avanzada",
    choose: "Seleccione una opción",
    noBranches: "No hay ramas locales. Cambie el origen o cree una rama primero.",
    noTarget: "No hay destino para la fusión. Abra desde una carpeta que use otra rama.",
    unavailable: "Árboles de trabajo no disponibles y motivos",
    manualHint: "Puede introducir el valor en la configuración avanzada.",
    invalidNumber: "Indique un número de PR entero positivo.",
    unknownBase: "El número de PR no basta para verificar el destino.",
    author: function (name) { return "Autor · " + name; },
    linkAi: "Conectar e iniciar tarea de IA",
    remote: "Remoto",
    remoteBranch: "Rama remota",
    pull: "PR",
    pullNumber: "Introducir número de PR",
    refInput: "Introducir referencia de origen (p. ej., refs/merge-requests/3/head)",
    morePulls: "Cargar más PR",
    noRemote: "No hay remotos disponibles.",
    noGithub: "No hay remotos de GitHub disponibles.",
    emptyPulls: "No hay PR abiertas.",
    pullsFailed: function (reason) { return "No se pudo cargar la lista de PR: " + reason; },
    emptyBranches: "No hay ramas remotas.",
    branchesFailed: function (reason) { return "No se pudieron cargar las ramas remotas: " + reason; },
    emptyWorktrees: "No hay árboles de trabajo disponibles para conectar. Cambie el origen.",
    pullLabel: function (number, title, base) { return "#" + number + " " + title + " → " + base; },
    pullTitle: function (number, title) { return "PR #" + number + " " + title; },
    reasons: { current: "Carpeta actual", hub: "Carpeta base de la sala compartida", missing: "Falta la carpeta", locked: "Bloqueado", detached: "Sin rama",
      bare: "Falta la carpeta de trabajo", linked: "Ya conectado" },
    target: "Destino de la fusión (mi rama)",
    targetLabel: function (branch, path) { return branch + " · " + path; },
    targetDiffers: function (base, mine) { return "Destino de la PR: " + base + ". Destino de la fusión: " + mine + "."; },
    newBranch: "Nombre de la nueva rama",
    path: "Carpeta de trabajo",
    title: "Nombre de la sala",
    dependencies: "Compartir carpeta de dependencias",
    dependencyNote: "Al vincularlas, los cambios de paquetes se aplican a ambas carpetas.",
    dependencyReasons: { differs: "No se puede vincular: los manifiestos o archivos de bloqueo difieren", not_ignored: "No se puede vincular: Git no lo ignora",
      unknown: "No se puede comparar", exists: "Ya existe", folder: "Ya hay una carpeta con ese nombre", tracked: "Ruta bajo control de Git",
      outside: "Apunta fuera del proyecto", unsupported: "No se pueden crear enlaces en este equipo" },
    summary: function (source, commit, subject, target) {
      return "Inicio · " + source + " @ " + commit + " " + subject + "\nDestino de la fusión · " + target;
    },
    checking: "Verificando…",
    preparing: "Verificando commit inicial…",
    creating: "Creando árbol de trabajo…",
    linking: "Conectando árbol de trabajo…",
    reusing: "Reutilizando árbol de trabajo…",
    create: "Crear",
    link: "Conectar",
    reuse: "Reutilizar",
    close: "Cerrar",
    changed: "El commit de la base seleccionada cambió. Revise el nuevo commit y vuelva a presionar el botón.",
    branchRequired: "Indique el nombre de la nueva rama.",
    skipped: function (names) { return "Dependencias que no se pudieron vincular: " + names; },
    requestTitle: function (kind) { return "Solicitud de árbol de trabajo de la IA · " + kind; },
    requestKinds: { new: "Nueva tarea", linked: "Conectar existente", remote: "Revisión remota" },
    requestTask: "Tarea para transferir",
    requestFolder: "Carpeta de ejecución",
    requestChoose: "Seleccionar",
    requestCancel: "Cancelar solicitud",
    fetchOnly: "Solo importar",
    startAi: "Crear e iniciar tarea de IA",
    requestPhases: { cancelled: "Solicitud cancelada.", expired: "La solicitud caducó.", opened: "Se abrió el árbol de trabajo.",
      started: "Se inició la tarea en la sala exclusiva.", starting: "Creando el árbol de trabajo." },
    requestFailed: function (error) { return "Se abrió la sala exclusiva, pero no se pudo iniciar la tarea: " + error; },
    openRoom: "Abrir sala exclusiva",
    panelTitle: function (branch) { return "Árbol de trabajo · " + branch; },
    panelPath: function (path) { return "Carpeta de trabajo: " + path; },
    panelTarget: function (branch, path) { return "Mi rama: " + branch + " · " + path; },
    panelUnlinked: "La desconexión impide ejecutar la IA. Puede leer los registros.",
    pullMine: "Traer de mi rama",
    mergeMine: "Fusionar en mi rama",
    unlink: "Desconectar",
    relink: "Reconectar",
    cleanup: "Limpiar",
    buttonHelp: {
      pull: "Fusiona los nuevos commits de mi rama en el árbol de trabajo sin hacer push.",
      push: "Fusiona los nuevos commits del árbol de trabajo en mi rama sin hacer push.",
      reuse: "Inicia la siguiente tarea en la misma carpeta. Seleccione el commit inicial y la nueva rama.",
      unlink: "Conserva la carpeta y la rama. Puede leer la conversación. Hasta que vuelva a conectar, no podrá iniciar tareas de IA ni fusionar.",
      relink: "Verifica la carpeta y la rama existentes. Al reconectar podrá ejecutar tareas de IA y fusionar desde la sala anterior.",
      cleanup: "Mueve la conversación al proyecto principal y elimina toda la carpeta de trabajo, incluidos los cambios sin commit. Conserva la rama.",
      forget: "Solo elimina el registro de conexión de esta aplicación. Conserva la rama y el registro de Git."
    },
    mergeDisabled: {
      loading: "Verificando el estado de los commits.",
      error: "No se pudo verificar el estado de los commits.",
      unavailable: "No se puede fusionar sin verificar el estado de la rama.",
      busy: "No se puede fusionar durante una ejecución o un commit.",
      dirty: "No se puede fusionar porque hay cambios sin commit en la carpeta de destino.",
      in_progress: "No se puede fusionar porque hay una operación de Git en curso en la carpeta de destino.",
      pull_no_commits: "El árbol de trabajo ya incluye los commits de mi rama.",
      push_no_commits: "Mi rama ya incluye los commits del árbol de trabajo."
    },
    localOnly: "La fusión es local. No se hará push.",
    mergePreview: function (sourceBranch, sourcePath, sourceCommit, subject, targetBranch, targetPath, targetCommit) {
      return "Origen: " + sourceBranch + " (" + sourcePath + ") @ " + sourceCommit + " " + subject +
        "\nDestino: " + targetBranch + " (" + targetPath + ") @ " + targetCommit; },
    mergeContained: "Ya se incorporaron los cambios. No hay nada que fusionar.",
    mergeConfirm: "\n\n¿Desea fusionar en local? No se ejecutarán pruebas ni se hará push.",
    mergeProblem: function (path) { return path + ": hay cambios sin commit o una fusión en curso. No se puede fusionar."; },
    mergeSourceFiles: function (count, files) {
      const extra = count > files.length ? " (y " + (count - files.length) + " más)" : "";
      return "\n\nCambios sin commit en el origen: " + count + ". Se excluirán de la fusión:\n" + files.join("\n") + extra;
    },
    mergeDone: function (branch, commit) { return branch + ": fusión completada (" + commit + "). No se hizo push."; },
    mergeCurrent: function (branch) { return branch + ": ya contiene los cambios."; },
    mergeConflict: function (branch) { return branch + ": se revirtió la fusión por conflictos. Archivos en conflicto:"; },
    unlinkConfirm: "Solo se desconectará el árbol. Se conservarán la carpeta y la rama. Podrá leer el historial de la conversación. La ejecución de IA quedará bloqueada hasta que vuelva a conectar.\n\n¿Desea desconectar?",
    cleanupPreview: function (path, branch, target) {
      return "Carpeta que se eliminará: " + path + "\nRama que se conservará: " + branch + " · " + target + " (la limpieza no elimina la rama)"; },
    cleanupUnmerged: function (branch) { return "\nLos commits aún no fusionados en mi rama permanecerán en la rama " + branch + "."; },
    cleanupRecords: function (path) { return "\nEl historial de la conversación se moverá a " + path + "."; },
    cleanupDependencies: function (names) { return "\nSolo se eliminarán los enlaces a dependencias. Se conservarán las carpetas originales: " + names; },
    cleanupScope: function (modified, untracked, ignored, files, total) {
      const parts = [];
      if (modified) parts.push("Cambios sin commit: " + modified);
      if (untracked) parts.push("Archivos sin seguimiento: " + untracked);
      if (ignored) parts.push("Archivos ignorados por Git: " + ignored);
      if (!parts.length) return "";
      const extra = total > files.length ? "\nY " + (total - files.length) + " más" : "";
      return "\n\nTambién se eliminarán estos elementos (difíciles de recuperar): " + parts.join(", ") +
        (files.length ? "\n" + files.join("\n") + extra : "");
    },
    cleanupChanged: "El destino de la limpieza o el alcance de la eliminación cambió. Revise los datos de nuevo.\n\n",
    cleanupPreserved: function (path) { return "No se pudo devolver la conversación a su ubicación original. Se conservó aquí: " + path; },
    cleanupConfirm: "\n\n¿Desea realizar la limpieza?",
    cleanupBlocked: function (reasons) { return "No se puede realizar la limpieza: " + reasons; },
    cleanupReasons: { mismatch: "La carpeta o la rama no coincide con el registro de conexión", unmerged: "Falta fusionar en mi rama",
      unavailable: "No se puede verificar", files: "Quedan archivos", submodules: "Hay submódulos", dirty: "Hay cambios sin commit",
      protected: "No se puede eliminar la ruta", busy: "Hay una tarea en curso. Interrúmpala o espere a que termine y vuelva a intentar la limpieza",
      dependencies: "No se pueden quitar los enlaces a dependencias de forma segura",
      records: "Se canceló la limpieza porque hay registros de conversación nuevos" },
    cleanupLeftover: function (path, branch) {
      return "Carpeta sin registro en Git: " + path + "\nRama que se conservará: " + branch + "\nSolo se eliminará el registro de conexión. Se conservará la carpeta."; },
    cleanupPartial: function (path, records) {
      return "Queda parte de la carpeta. Se eliminó el registro de conexión. Revise la carpeta restante: " + path
        + (records ? "\nUbicación del historial de la conversación: " + records : ""); },
    missingTitle: "Árboles de trabajo sin carpeta localizable",
    missingEntry: function (branch, path) { return branch + " · " + path; },
    forget: "Eliminar registro de conexión",
    forgetLabel: function (branch, path) { return "Eliminar registro de conexión: " + branch + " · " + path; },
    forgetConfirm: function (path, branch) {
      return "No se encontró la carpeta del árbol de trabajo: " + path +
        "\nSi elimina el registro de conexión, ya no podrá ver las conversaciones de esa carpeta en esta aplicación." +
        "\nSi desconectó la unidad, vuelva a conectarla y compruebe de nuevo." +
        "\nSe conservará la rama " + branch + ".\n\n¿Desea eliminar el registro de conexión?"; },
    forgetDone: function (path) { return path + ": registro de conexión eliminado."; },
    madeBefore: function (branch, path) { return "El árbol de trabajo creado antes difiere de la selección actual: " + branch + " · " + path; },
    openMade: "Abrir carpeta anterior",
    makeNew: "Crear con otro nombre",
    cleanupDone: function (path) { return path + ": limpieza completada."; },
    reuseDone: function (previous, branch) { return previous + " se reutilizó como " + branch + "."; },
    folderMissing: function (path) { return "Falta la carpeta del árbol de trabajo: " + path; },
    unlinkedTip: function (path) { return "Árbol de trabajo desconectado: " + path; },
    roomTip: function (branch, path) { return branch + " · Árbol de trabajo · " + path; }
  };
})();

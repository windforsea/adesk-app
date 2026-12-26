(function () {
  "use strict";

  const { texts } = window.ADesk;

  texts.artifacts = {
    statuses: { missing: "The file was deleted or is not created yet.",
      preview_missing: "The preview file is missing from the folder of the original.",
      preview_stale: "The preview is older than the original. It is not confirmed that the content matches.",
      directory: "A folder cannot be shown as a preview.", error: "Cannot read the file." },
    loading: "Loading",
    original: "Original: ",
    compare: "Compare",
    compareOnTooltip: "Ends the comparison and shows the one selected image.",
    compareOffTooltip: "In this mode, images you select in the main window go to the comparison list.",
    compareEmpty: "Click image links in the main window to add them to the comparison.",
    zoomIn: "Zoom in image",
    zoomOut: "Zoom out image",
    zoomInTooltip: "Zoom in (scroll wheel up)\nDrag to pan · Double-click to fit",
    zoomOutTooltip: "Zoom out (scroll wheel down)\nDrag to pan · Double-click to fit",
    removeCompare: "Remove from comparison",
    addressUnsupported: "This format cannot be shown from the address bar.",
    compareLimit: "Image comparison supports up to 64 images."
  };

  texts.remoteViewer = {
    button: "View results",
    title: "Results",
    list: "Result list",
    zoomIn: "Zoom in",
    zoomOut: "Zoom out",
    retry: "Retry",
    empty: "This chat has no results to show.",
    unsupported: "This format cannot be opened on the remote screen."
  };

  texts.webWorkspace = {
    layoutFailed: "Web view layout failed",
    geminiButton: "Gemini"
  };
})();

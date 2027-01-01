(function () {
  "use strict";

  const { common } = window.ADesk;

  const IMAGE_PATH = /\.(png|jpe?g|webp|gif|svg|bmp|ico)$/i;

  function imagePathKey(path) {
    let key = common.normalizePath(path).toLowerCase();
    const base = common.normalizePath(common.projectRoot()).toLowerCase() + "/";
    if (key.startsWith(base)) key = key.slice(base.length);
    return key.replace(/^\.\//, "");
  }

  function imagePathList(paths, pattern) {
    const seen = new Set();
    return (paths || []).map(function (path) {
      if (typeof path !== "string") return path;
      const line = /:\d+(-\d+|:\d+)?$/;
      const clean = path.trim().replace(line, "");
      return (pattern || IMAGE_PATH).test(clean) ? clean : clean.replace(/#[^#]*$/, "").replace(line, "");
    }).filter(function (path) {
      if (typeof path !== "string" || !(pattern || IMAGE_PATH).test(path) || /^[a-z][a-z0-9+.-]*:\/\//i.test(path)) return false;
      const key = imagePathKey(path);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }

  function loadImage(url) {
    return new Promise(function (resolve, reject) {
      if (typeof window.Image !== "function") { reject(new Error("Image unavailable")); return; }
      const image = new window.Image();
      image.onload = function () { resolve(image); };
      image.onerror = function () { reject(new Error("Image load failed")); };
      image.src = url;
    });
  }

  function imageSize(image) {
    return { width: image.naturalWidth || image.width, height: image.naturalHeight || image.height };
  }

  function imageCanvas(image, side) {
    const size = imageSize(image);
    const scale = Math.min(1, side / Math.max(size.width, size.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(size.width * scale));
    canvas.height = Math.max(1, Math.round(size.height * scale));
    canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
    return canvas;
  }

  common.imagePathKey = imagePathKey;
  common.imagePathList = imagePathList;
  common.loadImage = loadImage;
  common.imageSize = imageSize;
  common.imageCanvas = imageCanvas;
})();

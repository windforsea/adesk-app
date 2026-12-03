(function () {
  "use strict";

  const { web } = window.ADesk;

  const DEFAULT_WEB_URLS = {
    left: "https://chatgpt.com/",
    right: "https://gemini.google.com/app"
  };

  web.DEFAULT_WEB_URLS = DEFAULT_WEB_URLS;
})();

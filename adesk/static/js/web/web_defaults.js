(function () {
  "use strict";

  const { web } = window.ADesk;

  const DEFAULT_WEB_URLS = {
    left: "https://chatgpt.com/",
    right: "https://gemini.google.com/app"
  };

  const DEFAULT_WEB_NAMES = {
    left: "ChatGPT",
    right: "Gemini"
  };

  web.DEFAULT_WEB_URLS = DEFAULT_WEB_URLS;
  web._DEFAULT_WEB_NAMES = DEFAULT_WEB_NAMES;
})();

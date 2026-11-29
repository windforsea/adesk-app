(function () {
  "use strict";

  const { common, texts } = window.ADesk;

  const GEMINI_LOGO_SVG = `<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" class="svg-gemini"><path d="M12 0C12 6.627 6.627 12 0 12c6.627 0 12 5.627 12 12 0-6.627 5.627-12 12-12-6.627 0-12-5.627-12-12z"/></svg>`;

  const CODEX_LOGO_SVG = `<svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" class="svg-provider svg-codex"><path d="M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 .3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.8956zm16.0993 3.8558L12.5973 8.3829l2.02-1.1638a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 0-.402-.686zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.407 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813v6.7227zm1.1458-1.9213l2.5484-1.4674 2.5484 1.4674v2.9348l-2.5484 1.4674-2.5484-1.4674z"/></svg>`;
  const ANTIGRAVITY_LOGO_SVG = `<svg width="22" height="22" viewBox="0 0 180 180" fill="none" xmlns="http://www.w3.org/2000/svg">
<defs>
<linearGradient id="antigravity-color" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#EC8533"/><stop offset="0.45" stop-color="#49A4C2"/><stop offset="0.75" stop-color="#3482FB"/><stop offset="1" stop-color="#007EF2"/></linearGradient>
<linearGradient id="antigravity-top" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#51AE88"/><stop offset="0.5" stop-color="#51AE88" stop-opacity="0"/><stop offset="1" stop-color="#DF4948"/></linearGradient>
<clipPath id="antigravity-upper"><rect x="0" y="0" width="180" height="90"/></clipPath>
<path id="antigravity-shape" d="M144.248 149.062C151.748 154.688 162.998 150.938 152.685 140.625C121.748 110.625 128.31 28.125 89.8727 28.125C51.4352 28.125 57.9977 110.625 27.0602 140.625C15.8102 151.875 27.9977 154.688 35.4977 149.062C64.5602 129.375 62.6852 94.6875 89.8727 94.6875C117.06 94.6875 115.185 129.375 144.248 149.062Z"/>
</defs>
<use href="#antigravity-shape" fill="url(#antigravity-color)"/>
<use href="#antigravity-shape" fill="url(#antigravity-top)" clip-path="url(#antigravity-upper)"/>
</svg>`;

  const CLAUDE_LOGO_SVG = `<svg width="22" height="22" viewBox="0 0 24 24" fill="#D97757" class="svg-provider svg-claude"><path d="m4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275h-.2307l-.7893-.0486-2.6956-.0729-2.3375-.0971-2.2646-.1214-.5707-.1215-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 2.2767.1578 1.6514.0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356l-2.55-1.6879-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225.8803.0607.2246.0607.8925.686 1.9064 1.4754 2.4893 1.8336.3643.3035.1457-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893-.6435-1.032-.17-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336.419.3642.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091.255h.1579v-.1457l.1275-1.706.2368-2.0947.2307-2.6957.0789-.7589.3764-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517-.5586 2.9021-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85-.9046.5464-.4311h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 2.8535-.607 1.5421-.2794 1.8396-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522.4736.6376-.079.4857-1.2142.6193-1.6393-.3886-3.825-.9107-1.3113-.3279h-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768-.3218.4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432.6496 2.3436 3.5214.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079-.674 7.2552-.3156.3703-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53.2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446-1.7243 1.8456-.4128.164-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357 1.4389-1.882.929-1.0868-.0062-.1579h-.0546l-6.3385 4.1164-1.1293.1457-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z"/></svg>`;

  let argonLogoId = 0;
  let antigravityLogoId = 0;
  let fableLogoId = 0;
  function getProviderLogoSvg(providerName) {
    if (!providerName) return "";
    const p = String(providerName).toLowerCase();
    const isArgon = p === "argon" || p === "aragon";
    const logoId = isArgon ? ++argonLogoId : 0;
    if (isArgon) return `<svg width="20" height="20" viewBox="0 0 24 24" class="svg-provider svg-argon" aria-hidden="true"><defs><linearGradient id="argon-color-${logoId}" x1="0" y1="0" x2="1" y2="0.65"><stop stop-color="#E5A328"/><stop offset="0.55" stop-color="#3285FF"/><stop offset="1" stop-color="#38A9A5"/></linearGradient><linearGradient id="argon-green-${logoId}" x1="0" y1="0" x2="0" y2="1"><stop offset="0.45" stop-color="#B0CF48" stop-opacity="0"/><stop offset="1" stop-color="#B0CF48"/></linearGradient></defs><path fill="url(#argon-color-${logoId})" d="M12 0C12 6.627 6.627 12 0 12c6.627 0 12 5.627 12 12 0-6.627 5.627-12 12-12-6.627 0-12-5.627-12-12z"/><path fill="url(#argon-green-${logoId})" d="M12 0C12 6.627 6.627 12 0 12c6.627 0 12 5.627 12 12 0-6.627 5.627-12 12-12-6.627 0-12-5.627-12-12z"/></svg>`;
    if (p.includes("codex") || p.includes("openai") || p.includes("chatgpt")) return CODEX_LOGO_SVG;
    if (p.includes("fable")) {
      const id = "fable-color-" + (++fableLogoId);
      return CLAUDE_LOGO_SVG.replace('fill="#D97757" class="svg-provider svg-claude"', 'fill="url(#' + id + ')" class="svg-provider svg-fable" aria-hidden="true"')
        .replace("><path", '><defs><linearGradient id="' + id + '" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#FF7A45"/><stop offset="1" stop-color="#C81E3A"/></linearGradient></defs><path');
    }
    if (p.includes("claude") || p.includes("anthropic")) return CLAUDE_LOGO_SVG;
    if (p.includes("antigravity") || p.includes("google") || p.includes("agy")) return ANTIGRAVITY_LOGO_SVG.replaceAll("antigravity-", "antigravity-" + (++antigravityLogoId) + "-");
    return `<span class="provider-fallback-text">${common.escapeHTML(providerName.slice(0, 3))}</span>`;
  }

  const MODEL_CATALOG = JSON.parse(`{
    "Codex": [
      { "id": "gpt-6.2-sol", "label": "Sol 6.2", "efforts": ["low", "medium", "high", "xhigh", "max", "ultra"], "discussion": true },
      { "id": "gpt-6.1-terra", "label": "Terra 6.1", "efforts": ["low", "medium", "high", "xhigh", "max", "ultra"], "discussion": true },
      { "id": "gpt-6.2-astra", "label": "Astra 6.2", "efforts": ["low", "medium", "high", "xhigh", "max", "ultra"], "discussion": true },
      { "id": "gpt-6-luna", "label": "Luna 6", "efforts": ["low", "medium", "high", "xhigh", "max"], "discussion": false }
    ],
    "Claude": [
      { "id": "claude-opus-5-5", "label": "Opus 5.5", "efforts": ["low", "medium", "high", "xhigh", "max"], "discussion": true },
      { "id": "claude-sonnet-5-5", "label": "Sonnet 5.5", "efforts": ["low", "medium", "high", "xhigh", "max"], "discussion": true },
      { "id": "claude-fable-5-2", "label": "Fable 5.2", "efforts": ["low", "medium", "high", "xhigh", "max"], "discussion": true },
      { "id": "claude-haiku-5-5", "label": "Haiku 5.5", "efforts": ["low", "medium", "high", "xhigh", "max"], "discussion": false }
    ],
    "Antigravity": [
      { "id": "gemini-4-argon", "label": "Argon", "efforts": ["low", "medium", "high"], "discussion": true },
      { "id": "gemini-4-hydrogen", "label": "Hydrogen", "efforts": ["low", "medium", "high", "xhigh"], "discussion": true },
      { "id": "gemini-4-carbon", "label": "Carbon", "efforts": ["low", "medium", "high"], "discussion": true },
      { "id": "gemini-4-neon", "label": "Neon", "efforts": ["low", "medium", "high", "xhigh"], "discussion": true }
    ]
  }`);

  function shortModelName(modelId) {
    if (!modelId) return "";
    const catalogEntry = Object.values(MODEL_CATALOG).flat().find(m => m.id === modelId);
    if (catalogEntry && catalogEntry.label) return catalogEntry.label;
    const stripped = String(modelId).trim().replace(/^(?:claude|gpt|gemini)-/i, "");
    const parts = stripped.split("-").filter(Boolean);
    const nameParts = [], versionParts = [];
    parts.forEach(function (part) {
      if (/^\d+(?:\.\d+)*$/.test(part)) versionParts.push(part);
      else nameParts.push(part);
    });
    if (!nameParts.length) return versionParts.join(".");
    if (!versionParts.length) return nameParts.join(" ");
    return nameParts.join(" ") + " " + versionParts.join(".");
  }

  const EFFORT_TIERS = { none: 1, minimal: 1, low: 1, medium: 2, high: 3, xhigh: 4, max: 5, ultra: 5 };

  function modelTier(st, model, effort) {
    const tiers = (st && st.model_tiers) || {};
    const benchTier = tiers[model + "|" + (effort || "")];
    return Number.isInteger(benchTier) ? benchTier : EFFORT_TIERS[effort] || 0;
  }

  function createModelBadge(st, model, effort) {
    if (!model) return null;
    const modelBadge = document.createElement("span");
    const tier = modelTier(st, model, effort);
    modelBadge.className = "model-info-badge" + (tier ? " is-tier-" + tier : "");
    modelBadge.textContent = (shortModelName(model) || model) + (effort ? " (" + effort + ")" : "");
    return modelBadge;
  }

  function shortEffortLabel(effort) {
    if (!effort) return "";
    return effort === "medium" ? "med" : String(effort);
  }

  function catalogModelIds(agentName, forDiscussion) {
    return (MODEL_CATALOG[agentName] || []).filter(function (m) {
      return !forDiscussion || m.discussion;
    }).map(function (m) { return m.id; });
  }

  function modelEfforts(agentName, modelId) {
    const models = MODEL_CATALOG[agentName] || [];
    const entry = models.find(function (m) { return m.id === modelId; });
    if (entry) return entry.efforts;
    return models.reduce(function (widest, m) {
      return m.efforts.length > widest.length ? m.efforts : widest;
    }, ["low", "medium", "high"]);
  }

  function appendOption(selectEl, value, label) {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = label;
    selectEl.appendChild(opt);
  }

  function fillEffortSelect(selectEl, agentName, modelId, preferred) {
    const efforts = modelEfforts(agentName, modelId);
    selectEl.innerHTML = "";
    efforts.forEach(function (e) { appendOption(selectEl, e, e); });
    const chosen = efforts.indexOf(preferred) !== -1 ? preferred : (efforts.indexOf("medium") !== -1 ? "medium" : efforts[0]);
    selectEl.value = chosen;
    return chosen;
  }

  function fillModelEffortSelects(modelSel, effortSel, agentName, models, preferredModel, preferredEffort) {
    const catalog = MODEL_CATALOG[agentName] || [];
    const list = Array.isArray(models) ? models : [];
    modelSel.innerHTML = "";
    if (preferredModel && list.indexOf(preferredModel) === -1) {
      appendOption(modelSel, preferredModel, texts.usageDock.currentModel(preferredModel));
    }
    list.forEach(function (id) {
      const entry = catalog.find(function (m) { return m.id === id; });
      appendOption(modelSel, id, (entry && entry.label) ? entry.label : id);
    });
    const model = preferredModel || list[0] || "";
    modelSel.value = model;
    const effort = effortSel ? fillEffortSelect(effortSel, agentName, model, preferredEffort) : "";
    return { model: model, effort: effort };
  }

  function normalizeProvidersList(snapshot) {
    if (!snapshot) return [];
    if (Array.isArray(snapshot.providers)) return snapshot.providers;
    if (typeof snapshot.providers === "object" && snapshot.providers !== null) {
      return Object.keys(snapshot.providers).map(function (k) {
        const v = snapshot.providers[k];
        return Object.assign({ provider: v.provider || v.name || k, installed: v.installed !== undefined ? v.installed : true }, v);
      });
    }
    return [];
  }

  function cardModelAvailable(snapshot, agent, model, effort) {
    const cli = { Codex: "codex", Claude: "claude", Antigravity: "agy" }[agent.name];
    const summary = (snapshot && snapshot.model_availability) || {};
    const effective = cli === "agy" ? model + "-" + effort : model;
    if ((summary.failures || []).some(f => f.cli === cli && [model, effective].includes(f.model))) return false;
    const models = (summary[cli] || {}).models;
    return !models || Object.prototype.hasOwnProperty.call(models, effective) &&
      (cli !== "codex" || (models[effective] || []).includes(effort));
  }

  const DEDICATED_USAGE_GROUP = { Claude: { "claude-fable-5-2": "fable" } };

  function modelAvailable(snapshot, agentName, modelId) {
    const group = (DEDICATED_USAGE_GROUP[agentName] || {})[modelId];
    if (group) {
      const provider = normalizeProvidersList(snapshot).find(p => p.provider === agentName);
      if (provider && provider.collection_status === "fresh" && !(provider.usage_groups || {})[group]) return false;
    }
    return modelEfforts(agentName, modelId).some(effort =>
      cardModelAvailable(snapshot, { name: agentName }, modelId, effort));
  }

  function usageCardGroups(snapshot, provider, agent) {
    return Object.entries(provider.usage_groups || {}).filter(([key, group]) =>
      Array.isArray(group.models) && group.models.length && group.models.some(model =>
        cardModelAvailable(snapshot, agent, model, agent.card_profiles?.[key]?.effort || agent.effort || "medium")));
  }

  function usageCardKeys(snapshot, agent) {
    const provider = normalizeProvidersList(snapshot).find(p => p.provider === agent.name && p.installed === true);
    return provider ? usageCardGroups(snapshot, provider, agent).map(entry => entry[0]) : [];
  }

  function dedicatedUsageGroup(agentName, modelId) {
    return (DEDICATED_USAGE_GROUP[agentName] || {})[modelId] || "";
  }

  function baseCardModelIds(snapshot, agentName) {
    const dedicated = DEDICATED_USAGE_GROUP[agentName] || {};
    return catalogModelIds(agentName, false).filter(function (id) {
      return !Object.prototype.hasOwnProperty.call(dedicated, id) && modelAvailable(snapshot, agentName, id);
    });
  }

  const EXECUTOR_CLI_IDS = { Codex: "codex", Claude: "claude", Antigravity: "agy" };

  function createExecutorSelects(parent, companyNames, getUsageSnapshot) {
    const labels = texts.executorPick;
    const allowed = (companyNames || []).filter(function (name) { return MODEL_CATALOG[name]; });
    const companies = allowed.length ? allowed : Object.keys(EXECUTOR_CLI_IDS);
    function select(kind, label) {
      const node = common.createNode(parent, "select", null, "form-select executor-" + kind);
      node.setAttribute("aria-label", label);
      return node;
    }
    const company = select("company", labels.company), model = select("model", labels.model);
    const effort = select("effort", labels.effort);
    companies.forEach(function (name) { appendOption(company, name, name); });
    company.value = companies[0];
    function fillModels() {
      model.innerHTML = "";
      const models = (MODEL_CATALOG[company.value] || []).filter(function (m) {
        return modelAvailable(getUsageSnapshot(), company.value, m.id);
      });
      models.forEach(function (m) { appendOption(model, m.id, m.label || m.id); });
      model.value = models.length ? models[0].id : "";
      fillEffortSelect(effort, company.value, model.value, "medium");
    }
    company.addEventListener("change", fillModels);
    model.addEventListener("change", function () { fillEffortSelect(effort, company.value, model.value, effort.value); });
    fillModels();
    return {
      company: company, model: model, effort: effort,
      selection: function () { return { cli: EXECUTOR_CLI_IDS[company.value], model: model.value, effort: effort.value }; }
    };
  }

  common.GEMINI_LOGO_SVG = GEMINI_LOGO_SVG;
  common.getProviderLogoSvg = getProviderLogoSvg;
  common.MODEL_CATALOG = MODEL_CATALOG;
  common.catalogModelIds = catalogModelIds;
  common.modelEfforts = modelEfforts;
  common.shortModelName = shortModelName;
  common.runnerName = function (model, identity) {
    return shortModelName(model) || common.agentDisplayName(identity);
  };
  common.shortEffortLabel = shortEffortLabel;
  common.createModelBadge = createModelBadge;
  common.appendOption = appendOption;
  common.fillEffortSelect = fillEffortSelect;
  common.fillModelEffortSelects = fillModelEffortSelects;
  common.createExecutorSelects = createExecutorSelects;
  common.cardModelAvailable = cardModelAvailable;
  common.modelAvailable = modelAvailable;
  common.baseCardModelIds = baseCardModelIds;
  common.dedicatedUsageGroup = dedicatedUsageGroup;
  common.usageCardGroups = usageCardGroups;
  common.usageCardKeys = usageCardKeys;
  common.normalizeProvidersList = normalizeProvidersList;
  common.CONTEXT_WARN_DEFAULT = 250000;
})();

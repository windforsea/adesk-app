(function () {
  "use strict";

  const { common, texts } = window.ADesk;

  const MODEL_CATALOG = JSON.parse(`{
    "Codex": [
      { "id": "gpt-6.2-sol", "label": "Sol 6.2", "efforts": ["low", "medium", "high", "xhigh", "max", "ultra"], "discussion": true },
      { "id": "gpt-6.1-terra", "label": "Terra 6.1", "efforts": ["low", "medium", "high", "xhigh", "max", "ultra"], "discussion": true },
      { "id": "gpt-6.3-astra", "label": "Astra 6.3", "efforts": ["low", "medium", "high", "xhigh", "max", "ultra"], "discussion": true },
      { "id": "gpt-6-luna", "label": "Luna 6", "efforts": ["low", "medium", "high", "xhigh", "max"], "discussion": false }
    ],
    "Claude": [
      { "id": "claude-opus-5-6", "label": "Opus 5.6", "efforts": ["low", "medium", "high", "xhigh", "max"], "discussion": true },
      { "id": "claude-sonnet-5-6", "label": "Sonnet 5.6", "efforts": ["low", "medium", "high", "xhigh", "max"], "discussion": true },
      { "id": "claude-fable-5-2", "label": "Fable 5.2", "efforts": ["low", "medium", "high", "xhigh", "max"], "discussion": true },
      { "id": "claude-haiku-5-5", "label": "Haiku 5.5", "efforts": ["low", "medium", "high", "xhigh", "max"], "discussion": false }
    ],
    "Antigravity": [
      { "id": "gemini-helium", "label": "Helium", "efforts": ["low", "medium", "high", "xhigh"], "discussion": true },
      { "id": "gemini-4-carbon", "label": "Carbon", "efforts": ["low", "medium", "high"], "discussion": true },
      { "id": "gemini-4-neon", "label": "Neon", "efforts": ["low", "medium", "high", "xhigh"], "discussion": true }
    ],
    "Grok": [
      { "id": "grok-4.7", "label": "Grok 4.7", "efforts": ["medium"], "discussion": true }
    ]
  }`);

  let modelChoices = MODEL_CATALOG;

  function isChoiceRow(row) {
    return !!row && typeof row.id === "string" && Array.isArray(row.efforts);
  }

  function setModelChoices(choices) {
    modelChoices = Object.fromEntries(Object.entries(MODEL_CATALOG).map(function ([name, base]) {
      const rows = choices?.[name];
      return [name, Array.isArray(rows) && rows.length && rows.every(isChoiceRow) ? rows : base];
    }));
  }

  function findModel(agentName, modelId) {
    return (modelChoices[agentName] || []).find(m => m.id === modelId) ||
      (MODEL_CATALOG[agentName] || []).find(m => m.id === modelId);
  }

  function modelOptionLabel(entry) {
    const label = entry.label || entry.id;
    return entry.new ? label + " · " + texts.executorPick.newModel : label;
  }

  function shortModelName(modelId) {
    if (!modelId) return "";
    const catalogEntry = Object.keys(MODEL_CATALOG).map(name => findModel(name, modelId)).find(Boolean);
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
    return (modelChoices[agentName] || []).filter(function (m) {
      return !forDiscussion || m.discussion;
    }).map(function (m) { return m.id; });
  }

  function modelEfforts(agentName, modelId) {
    const entry = findModel(agentName, modelId);
    if (entry) return entry.efforts;
    return (modelChoices[agentName] || []).reduce(function (widest, m) {
      return m.efforts.length > widest.length ? m.efforts : widest;
    }, ["low", "medium", "high"]);
  }

  function appendOption(selectEl, value, label, className) {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = label;
    if (className) opt.className = className;
    selectEl.appendChild(opt);
  }

  function fillEffortSelect(selectEl, agentName, modelId, preferred) {
    const efforts = modelEfforts(agentName, modelId);
    const state = common.getCurrentState ? common.getCurrentState() : null;
    selectEl.replaceChildren();
    efforts.forEach(function (e) {
      const tier = modelTier(state, modelId, e);
      appendOption(selectEl, e, e, tier ? "is-tier-" + tier : "");
    });
    const chosen = efforts.indexOf(preferred) !== -1 ? preferred : (efforts.indexOf("medium") !== -1 ? "medium" : efforts[0]);
    selectEl.value = chosen;
    return chosen;
  }

  function fillModelEffortSelects(modelSel, effortSel, agentName, models, preferredModel, preferredEffort) {
    const list = Array.isArray(models) ? models : [];
    modelSel.replaceChildren();
    if (preferredModel && list.indexOf(preferredModel) === -1) {
      appendOption(modelSel, preferredModel, texts.usageDock.currentModel(preferredModel));
    }
    list.forEach(function (id) {
      appendOption(modelSel, id, modelOptionLabel(findModel(agentName, id) || { id: id }));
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

  const EXECUTOR_CLI_IDS = { Codex: "codex", Claude: "claude", Antigravity: "agy", Grok: "grok" };

  function executorCli(value) {
    const name = String(value || "").split("(")[0].trim().toLowerCase();
    const company = Object.keys(EXECUTOR_CLI_IDS).find(key => key.toLowerCase() === name);
    if (company) return EXECUTOR_CLI_IDS[company];
    return Object.values(EXECUTOR_CLI_IDS).includes(name) ? name : "";
  }

  function cardModelAvailable(snapshot, agent, model, effort) {
    const cli = EXECUTOR_CLI_IDS[agent.name];
    const summary = (snapshot && snapshot.model_availability) || {};
    const effective = cli === "agy" ? model + "-" + effort : model;
    if ((summary.failures || []).some(f => f.cli === cli && [model, effective].includes(f.model))) return false;
    const models = (summary[cli] || {}).models;
    return !models || Object.prototype.hasOwnProperty.call(models, effective) &&
      (!["codex", "grok"].includes(cli) || (models[effective] || []).includes(effort));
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

  function createExecutorSelects(parent, companyNames, getUsageSnapshot) {
    const labels = texts.executorPick;
    const allowed = (companyNames || []).filter(function (name) { return modelChoices[name]; });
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
      const ids = (modelChoices[company.value] || []).map(function (m) { return m.id; }).filter(function (id) {
        return modelAvailable(getUsageSnapshot(), company.value, id);
      });
      fillModelEffortSelects(model, effort, company.value, ids, "", "medium");
    }
    company.addEventListener("change", fillModels);
    model.addEventListener("change", function () { fillEffortSelect(effort, company.value, model.value, effort.value); });
    fillModels();
    return {
      company: company, model: model, effort: effort,
      selection: function () { return { cli: EXECUTOR_CLI_IDS[company.value], model: model.value, effort: effort.value }; }
    };
  }

  common.MODEL_CATALOG = MODEL_CATALOG;
  common.setModelChoices = setModelChoices;
  common.modelOptionLabel = modelOptionLabel;
  common.catalogModelIds = catalogModelIds;
  common.modelEfforts = modelEfforts;
  common.shortModelName = shortModelName;
  common.runnerName = function (model, identity) {
    return shortModelName(model) || common.agentDisplayName(identity);
  };
  common.shortEffortLabel = shortEffortLabel;
  common.modelTier = modelTier;
  common.createModelBadge = createModelBadge;
  common.appendOption = appendOption;
  common.fillEffortSelect = fillEffortSelect;
  common.fillModelEffortSelects = fillModelEffortSelects;
  common.createExecutorSelects = createExecutorSelects;
  common.cardModelAvailable = cardModelAvailable;
  common.executorCli = executorCli;
  common.modelAvailable = modelAvailable;
  common.baseCardModelIds = baseCardModelIds;
  common.dedicatedUsageGroup = dedicatedUsageGroup;
  common.usageCardGroups = usageCardGroups;
  common.usageCardKeys = usageCardKeys;
  common.normalizeProvidersList = normalizeProvidersList;
  common.CONTEXT_WARN_DEFAULT = 270000;
})();

// ЕДИНСТВЕННОЕ место, где описаны пути API.
//
// Маршруты из ТЗ (auth, ml) зафиксированы как есть. Остальные пути выведены
// по REST-конвенциям, т.к. OpenAPI при разработке был недоступен, и помечены `ASSUMED`.
// Перед приёмкой сверьте их с /api/openapi.json и поправьте здесь — экраны менять не придётся.

const enc = encodeURIComponent;

export const endpoints = {
  // --- из ТЗ ---
  auth: {
    login: '/auth/login',
    me: '/auth/me',
    logout: '/auth/logout',
  },
  ml: {
    capabilities: '/ml-capabilities',
    datasets: '/ml/datasets',
    models: '/ml/models',
    train: '/ml/models/train',
    publish: (id: string) => `/ml/models/${enc(id)}/publish`,
    predictions: (id: string) => `/ml/models/${enc(id)}/predictions`,
  },

  // --- ASSUMED ---
  health: '/health/ready',
  models: {
    list: '/models',
    one: (id: string) => `/models/${enc(id)}`,
    components: (id: string) => `/models/${enc(id)}/components`,
    dependencies: (id: string) => `/models/${enc(id)}/dependencies`,
    validate: (id: string) => `/models/${enc(id)}/validate`,
    submit: (id: string) => `/models/${enc(id)}/submit`,
    publish: (id: string) => `/models/${enc(id)}/publish`,
    archive: (id: string) => `/models/${enc(id)}/archive`,
    nextVersion: (id: string) => `/models/${enc(id)}/versions`,
  },
  scenarios: { list: '/scenarios', one: (id: string) => `/scenarios/${enc(id)}` },
  parameterSets: { list: '/parameter-sets', one: (id: string) => `/parameter-sets/${enc(id)}` },
  controlSets: { list: '/control-sets', one: (id: string) => `/control-sets/${enc(id)}` },
  runs: {
    list: '/simulation-runs',
    one: (id: string) => `/simulation-runs/${enc(id)}`,
    cancel: (id: string) => `/simulation-runs/${enc(id)}/cancel`,
    result: (id: string) => `/simulation-runs/${enc(id)}/result`,
  },
} as const;

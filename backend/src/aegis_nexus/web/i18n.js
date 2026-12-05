"use strict";

/* Языковое ядро встроенного UI: RU (по умолчанию) / EN / KK.
 * Без зависимостей и без inline-скриптов (CSP). Ключ хранения совпадает с React SPA. */
(function () {
  const STORAGE_KEY = "aegis.lang";
  const LANGS = ["ru", "en", "kk"];
  const DEFAULT_LANG = "ru";
  const LOCALES = { ru: "ru-RU", en: "en-GB", kk: "kk-KZ" };

  const messages = {
    ru: {
      "title.draft": "AEGIS NEXUS — черновик из текста (ИИ)",
      "lang.label": "Язык интерфейса",
      "login.tagline": "Моделирование каскадных киберрисков",
      "login.username": "Пользователь",
      "login.password": "Пароль",
      "login.submit": "Войти",
      "nav.overview": "Обзор",
      "nav.models": "Модели",
      "nav.runs": "Запуски",
      "nav.comparison": "Сравнение",
      "header.refresh": "Обновить",
      "header.logout": "Выйти",
      "toast.refreshed": "Данные обновлены",
      "metric.models": "Модели",
      "metric.modelsNote": "в организации",
      "metric.runs": "Запуски",
      "metric.runsNote": "всего",
      "metric.completed": "Завершено",
      "metric.completedNote": "результаты готовы",
      "metric.treated": "С контролями",
      "metric.mlModels": "ML-модели",
      "metric.mlModelsNote": "локальные версии",
      "models.title": "Модели",
      "models.chip": "актуально",
      "col.name": "Название",
      "col.version": "Версия",
      "col.status": "Статус",
      "runs.title": "Последние запуски",
      "runs.chip": "до 50",
      "col.created": "Создан",
      "col.mode": "Режим",
      "col.control": "Контроль",
      "runs.viewResult": "Результат",
      "runs.deterministic": "Deterministic",
      "result.title": "Результат запуска",
      "result.fullDocument": "Полный документ",
      "result.mode": "Режим",
      "result.publication": "Публикация",
      "result.control": "Контроль",
      "comparison.selectBaseline": "Выберите baseline",
      "comparison.selectTreated": "Выберите treated",
      "comparison.submit": "Сравнить",
      "comparison.exportJson": "Экспорт JSON",
      "comparison.exportCsv": "Экспорт CSV",
      "comparison.reduction": "Снижение",
      "comparison.effectiveness": "Эффективность",
      "comparison.exportFailed": "Ошибка экспорта: HTTP {status}",
      "ml.capLocal": "локальный контур",
      "ml.capCloud": "облако",
      "ml.datasets": "Датасеты",
      "ml.models": "Модели",
      "ml.rows": "Строк",
      "ml.schema": "Схема",
      "ml.note": "Обучение и inference выполняются внутри AEGIS NEXUS. Источник данных — только синтетические результаты симуляций.",
      "draft.eyebrow": "ЭКСПЕРИМЕНТАЛЬНО",
      "draft.title": "Черновик графа зависимостей из текста",
      "draft.intro": "Опишите контур обычным текстом. Локальная модель предложит компоненты и связи. Результат создан ИИ и не загружается автоматически: проверьте его и загрузите через обычный импорт.",
      "draft.back": "← К основному интерфейсу",
      "draft.name": "Название черновика (необязательно)",
      "draft.namePlaceholder": "Платёжный контур, синтетический пример",
      "draft.text": "Текст описания",
      "draft.submit": "Создать черновик (ИИ)",
      "draft.example": "Подставить пример",
      "draft.exampleText": "Платёжный шлюз зависит от процессинга. Процессинг использует основную базу данных процессинга. Без HSM процессинг работать не может. Межсетевой экран обеспечивает работу платёжного шлюза. Антифрод-система использует очередь сообщений. Процессинг использует антифрод-систему.",
      "draft.busy": "Модель работает, это может занять до нескольких минут…",
      "draft.result": "Результат",
      "draft.chip": "Создано ИИ — проверьте перед загрузкой",
      "draft.validation": "Проверка",
      "draft.componentsCount": "Компонентов",
      "draft.dependenciesCount": "Зависимостей",
      "draft.model": "Модель",
      "draft.components": "Компоненты",
      "draft.dependencies": "Зависимости (поставщик → зависимый)",
      "draft.defaults": "Значения по умолчанию, добавленные системой",
      "draft.warnings": "Предупреждения",
      "col.type": "Тип",
      "col.criticality": "Критичность",
      "col.provider": "Поставщик",
      "col.dependent": "Зависимый",
      "draft.download": "Скачать JSON",
      "draft.footnote": "Все элементы помечены как непроверенные (unverified). Загрузите JSON через стандартный импорт и подтвердите связи вручную.",
      "draft.none": "Нет",
      "draft.needLogin": "Нужен вход: откройте /ui/, войдите и вернитесь на эту страницу.",
      "draft.httpError": "Ошибка HTTP {status}",
    },
    en: {
      "title.draft": "AEGIS NEXUS — draft from text (AI)",
      "lang.label": "Interface language",
      "login.tagline": "Cascading cyber risk modelling",
      "login.username": "User",
      "login.password": "Password",
      "login.submit": "Sign in",
      "nav.overview": "Overview",
      "nav.models": "Models",
      "nav.runs": "Runs",
      "nav.comparison": "Comparison",
      "header.refresh": "Refresh",
      "header.logout": "Sign out",
      "toast.refreshed": "Data refreshed",
      "metric.models": "Models",
      "metric.modelsNote": "in the organization",
      "metric.runs": "Runs",
      "metric.runsNote": "total",
      "metric.completed": "Completed",
      "metric.completedNote": "results ready",
      "metric.treated": "With controls",
      "metric.mlModels": "ML models",
      "metric.mlModelsNote": "local versions",
      "models.title": "Models",
      "models.chip": "up to date",
      "col.name": "Name",
      "col.version": "Version",
      "col.status": "Status",
      "runs.title": "Recent runs",
      "runs.chip": "up to 50",
      "col.created": "Created",
      "col.mode": "Mode",
      "col.control": "Controls",
      "runs.viewResult": "Result",
      "runs.deterministic": "Deterministic",
      "result.title": "Run result",
      "result.fullDocument": "Full document",
      "result.mode": "Mode",
      "result.publication": "Publication",
      "result.control": "Controls",
      "comparison.selectBaseline": "Select baseline",
      "comparison.selectTreated": "Select treated",
      "comparison.submit": "Compare",
      "comparison.exportJson": "Export JSON",
      "comparison.exportCsv": "Export CSV",
      "comparison.reduction": "Reduction",
      "comparison.effectiveness": "Effectiveness",
      "comparison.exportFailed": "Export failed: HTTP {status}",
      "ml.capLocal": "local only",
      "ml.capCloud": "cloud",
      "ml.datasets": "Datasets",
      "ml.models": "Models",
      "ml.rows": "Rows",
      "ml.schema": "Schema",
      "ml.note": "Training and inference run inside AEGIS NEXUS. The only data source is synthetic simulation results.",
      "draft.eyebrow": "EXPERIMENTAL",
      "draft.title": "Dependency graph draft from text",
      "draft.intro": "Describe the infrastructure in plain text. A local model will suggest components and links. The result is generated by AI and is not loaded automatically: review it and load it through the regular import.",
      "draft.back": "← Back to the main interface",
      "draft.name": "Draft name (optional)",
      "draft.namePlaceholder": "Payment perimeter, synthetic example",
      "draft.text": "Description text",
      "draft.submit": "Create draft (AI)",
      "draft.example": "Insert example",
      "draft.exampleText": "The payment gateway depends on processing. Processing uses the main processing database. Processing cannot work without the HSM. The firewall keeps the payment gateway running. The anti-fraud system uses a message queue. Processing uses the anti-fraud system.",
      "draft.busy": "The model is working, this may take up to a few minutes…",
      "draft.result": "Result",
      "draft.chip": "AI-generated: review before loading",
      "draft.validation": "Validation",
      "draft.componentsCount": "Components",
      "draft.dependenciesCount": "Dependencies",
      "draft.model": "Model",
      "draft.components": "Components",
      "draft.dependencies": "Dependencies (provider → dependent)",
      "draft.defaults": "Defaults added by the system",
      "draft.warnings": "Warnings",
      "col.type": "Type",
      "col.criticality": "Criticality",
      "col.provider": "Provider",
      "col.dependent": "Dependent",
      "draft.download": "Download JSON",
      "draft.footnote": "All items are marked as unverified. Load the JSON through the standard import and confirm the links manually.",
      "draft.none": "None",
      "draft.needLogin": "Sign-in required: open /ui/, sign in and come back to this page.",
      "draft.httpError": "HTTP error {status}",
    },
    kk: {
      "title.draft": "AEGIS NEXUS — мәтіннен жоба (ЖИ)",
      "lang.label": "Интерфейс тілі",
      "login.tagline": "Каскадты киберқауіптерді модельдеу",
      "login.username": "Пайдаланушы",
      "login.password": "Құпиясөз",
      "login.submit": "Кіру",
      "nav.overview": "Шолу",
      "nav.models": "Модельдер",
      "nav.runs": "Іске қосулар",
      "nav.comparison": "Салыстыру",
      "header.refresh": "Жаңарту",
      "header.logout": "Шығу",
      "toast.refreshed": "Деректер жаңартылды",
      "metric.models": "Модельдер",
      "metric.modelsNote": "ұйымда",
      "metric.runs": "Іске қосулар",
      "metric.runsNote": "барлығы",
      "metric.completed": "Аяқталған",
      "metric.completedNote": "нәтижелер дайын",
      "metric.treated": "Қорғау шараларымен",
      "metric.mlModels": "ML-модельдер",
      "metric.mlModelsNote": "жергілікті нұсқалар",
      "models.title": "Модельдер",
      "models.chip": "өзекті",
      "col.name": "Атауы",
      "col.version": "Нұсқа",
      "col.status": "Күйі",
      "runs.title": "Соңғы іске қосулар",
      "runs.chip": "50-ге дейін",
      "col.created": "Жасалған",
      "col.mode": "Режим",
      "col.control": "Қорғау шаралары",
      "runs.viewResult": "Нәтиже",
      "runs.deterministic": "Детерминистік",
      "result.title": "Іске қосу нәтижесі",
      "result.fullDocument": "Толық құжат",
      "result.mode": "Режим",
      "result.publication": "Жариялау",
      "result.control": "Қорғау шаралары",
      "comparison.selectBaseline": "Baseline таңдаңыз",
      "comparison.selectTreated": "Treated таңдаңыз",
      "comparison.submit": "Салыстыру",
      "comparison.exportJson": "JSON экспорты",
      "comparison.exportCsv": "CSV экспорты",
      "comparison.reduction": "Төмендеу",
      "comparison.effectiveness": "Тиімділік",
      "comparison.exportFailed": "Экспорт қатесі: HTTP {status}",
      "ml.capLocal": "жергілікті контур",
      "ml.capCloud": "бұлт",
      "ml.datasets": "Деректер жинақтары",
      "ml.models": "Модельдер",
      "ml.rows": "Жолдар",
      "ml.schema": "Схема",
      "ml.note": "Оқыту мен inference AEGIS NEXUS ішінде орындалады. Деректер көзі — тек симуляциялардың синтетикалық нәтижелері.",
      "draft.eyebrow": "ЭКСПЕРИМЕНТТІК",
      "draft.title": "Мәтіннен тәуелділіктер графының жобасы",
      "draft.intro": "Контурды қарапайым мәтінмен сипаттаңыз. Жергілікті модель компоненттер мен байланыстарды ұсынады. Нәтижені жасанды интеллект жасады, ол автоматты түрде жүктелмейді: оны тексеріп, әдеттегі импорт арқылы жүктеңіз.",
      "draft.back": "← Негізгі интерфейске",
      "draft.name": "Жоба атауы (міндетті емес)",
      "draft.namePlaceholder": "Төлем контуры, синтетикалық мысал",
      "draft.text": "Сипаттама мәтіні",
      "draft.submit": "Жоба жасау (ЖИ)",
      "draft.example": "Мысалды қою",
      "draft.exampleText": "Төлем шлюзі процессингке тәуелді. Процессинг процессингтің негізгі дерекқорын пайдаланады. HSM болмаса, процессинг жұмыс істей алмайды. Желіаралық экран төлем шлюзінің жұмысын қамтамасыз етеді. Антифрод жүйесі хабарламалар кезегін пайдаланады. Процессинг антифрод жүйесін пайдаланады.",
      "draft.busy": "Модель жұмыс істеп жатыр, бұл бірнеше минутқа дейін созылуы мүмкін…",
      "draft.result": "Нәтиже",
      "draft.chip": "ЖИ жасаған: жүктемес бұрын тексеріңіз",
      "draft.validation": "Тексеру",
      "draft.componentsCount": "Компоненттер",
      "draft.dependenciesCount": "Тәуелділіктер",
      "draft.model": "Модель",
      "draft.components": "Компоненттер",
      "draft.dependencies": "Тәуелділіктер (жеткізуші → тәуелді)",
      "draft.defaults": "Жүйе қосқан әдепкі мәндер",
      "draft.warnings": "Ескертулер",
      "col.type": "Түрі",
      "col.criticality": "Маңыздылығы",
      "col.provider": "Жеткізуші",
      "col.dependent": "Тәуелді",
      "draft.download": "JSON жүктеп алу",
      "draft.footnote": "Барлық элементтер расталмаған (unverified) деп белгіленген. JSON файлын стандартты импорт арқылы жүктеп, байланыстарды қолмен растаңыз.",
      "draft.none": "Жоқ",
      "draft.needLogin": "Кіру қажет: /ui/ бетін ашып, кіріңіз де, осы бетке оралыңыз.",
      "draft.httpError": "HTTP қатесі {status}",
    },
  };

  let current = DEFAULT_LANG;
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (LANGS.indexOf(stored) !== -1) current = stored;
  } catch (_) { /* localStorage недоступен: остаётся язык по умолчанию */ }

  function t(key, params) {
    const dict = messages[current] || messages[DEFAULT_LANG];
    let text = dict[key];
    if (text === undefined) text = messages[DEFAULT_LANG][key];
    if (text === undefined) return key;
    if (params) {
      text = text.replace(/\{(\w+)\}/g, (match, name) => (params[name] === undefined ? match : String(params[name])));
    }
    return text;
  }

  function getLang() { return current; }

  function locale() { return LOCALES[current]; }

  function apply(root) {
    const scope = root || document;
    const mark = (selector, handler) => scope.querySelectorAll(selector).forEach(handler);
    mark("[data-i18n]", (node) => { node.textContent = t(node.getAttribute("data-i18n")); });
    mark("[data-i18n-placeholder]", (node) => { node.setAttribute("placeholder", t(node.getAttribute("data-i18n-placeholder"))); });
    mark("[data-i18n-title]", (node) => { node.setAttribute("title", t(node.getAttribute("data-i18n-title"))); });
    mark("[data-i18n-aria-label]", (node) => { node.setAttribute("aria-label", t(node.getAttribute("data-i18n-aria-label"))); });
    mark("[data-lang]", (button) => {
      const active = button.getAttribute("data-lang") === current;
      button.setAttribute("aria-pressed", active ? "true" : "false");
      button.classList.toggle("active", active);
    });
  }

  function setLang(lang) {
    if (LANGS.indexOf(lang) === -1) return;
    current = lang;
    try { window.localStorage.setItem(STORAGE_KEY, lang); } catch (_) { /* не критично */ }
    document.documentElement.lang = lang;
    apply(document);
    document.dispatchEvent(new CustomEvent("aegis:langchange", { detail: { lang } }));
  }

  document.addEventListener("click", (event) => {
    const button = event.target.closest ? event.target.closest("[data-lang]") : null;
    if (button) setLang(button.getAttribute("data-lang"));
  });

  window.AegisI18n = { t, getLang, setLang, apply, locale };

  document.documentElement.lang = current;
  apply(document);
})();

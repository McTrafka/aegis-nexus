// Переключатель языка интерфейса: RU / EN / KK. Выбор хранится в браузере.

import { LANG_NAME, LANG_SHORT, LANGS, setLang, t, useLang } from '../i18n/core';

export function LangSwitch() {
  const lang = useLang();
  return (
    <div className="lang-switch" role="group" aria-label={t('shell.language')}>
      {LANGS.map((l) => (
        <button
          key={l}
          type="button"
          lang={l}
          className={`lang-switch__btn ${l === lang ? 'lang-switch__btn--current' : ''}`}
          aria-pressed={l === lang}
          title={LANG_NAME[l]}
          onClick={() => setLang(l)}
        >
          {LANG_SHORT[l]}
        </button>
      ))}
    </div>
  );
}

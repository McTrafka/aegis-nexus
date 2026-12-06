import { useEffect, useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Navigate, useNavigate, useSearchParams } from 'react-router';
import { useAuth } from '../auth/AuthProvider';
import { isApiError } from '../api/problem';
import { ErrorPanel } from '../components/ErrorPanel';
import { Field, Notice, Spinner } from '../components/ui';
import { t } from '../i18n/core';
import { LangSwitch } from '../components/LangSwitch';

/** Сообщения проверки зависят от языка, поэтому схема строится при рендере. */
const makeSchema = () => z.object({
  username: z.string().trim().min(1, t('common.loginNeedUser')),
  password: z.string().min(1, t('common.loginNeedPass')),
});
type Form = z.infer<ReturnType<typeof makeSchema>>;

/** Разрешаем возврат только на внутренний путь (защита от open redirect). */
function safeNext(raw: string | null): string {
  if (!raw) return '/';
  try {
    const v = decodeURIComponent(raw);
    return v.startsWith('/') && !v.startsWith('//') && !v.startsWith('/login') ? v : '/';
  } catch {
    return '/';
  }
}

export function LoginPage() {
  const { state, login, reason } = useAuth();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [error, setError] = useState<unknown>(null);
  const next = safeNext(params.get('next'));
  const schema = useMemo(makeSchema, []);

  const { register, handleSubmit, formState, setFocus, resetField } = useForm<Form>({
    resolver: zodResolver(schema),
    defaultValues: { username: '', password: '' },
  });

  useEffect(() => setFocus('username'), [setFocus]);
  useEffect(() => {
    document.title = t('common.loginDocTitle');
  }, []);

  if (state === 'authenticated') return <Navigate to={next} replace />;

  const onSubmit = handleSubmit(async (v) => {
    setError(null);
    try {
      await login(v.username, v.password);
      navigate(next, { replace: true });
    } catch (e) {
      resetField('password');
      setError(e);
    }
  });

  /** Связывает поле с текстом ошибки поля и общей ошибкой входа. */
  const describedBy = (fieldError: boolean, fieldErrorId: string) =>
    [fieldError ? fieldErrorId : null, error ? 'login-error' : null].filter(Boolean).join(' ') || undefined;
  const invalidCreds = isApiError(error) && (error.status === 401 || error.status === 400);

  return (
    <div className="login">
      <div className="login__lang">
        <LangSwitch />
      </div>
      <form className="login__card" onSubmit={onSubmit} noValidate aria-labelledby="login-title">
        <div className="brand brand--center">
          <img src="/favicon.svg" alt="" width={40} height={40} />
          <div>
            <div className="brand__name" id="login-title">AEGIS NEXUS</div>
            <div className="brand__sub">{t('common.loginSub')}</div>
          </div>
        </div>

        {reason === 'expired' && <Notice tone="warn">{t('common.loginExpired')}</Notice>}
        {invalidCreds ? <div id="login-error"><Notice tone="error">{t('common.loginBad')}</Notice></div> : error ? <div id="login-error"><ErrorPanel error={error} compact /></div> : null}

        <Field label={t('common.loginUser')} htmlFor="username" error={formState.errors.username?.message}>
          <input id="username" autoComplete="username" {...register('username')} aria-invalid={!!formState.errors.username} aria-describedby={describedBy(!!formState.errors.username, 'username-error')} />
        </Field>
        <Field label={t('common.loginPass')} htmlFor="password" error={formState.errors.password?.message}>
          <input id="password" type="password" autoComplete="current-password" {...register('password')} aria-invalid={!!formState.errors.password} aria-describedby={describedBy(!!formState.errors.password, 'password-error')} />
        </Field>

        <button type="submit" className="btn btn--primary btn--block" disabled={formState.isSubmitting || state === 'loading'}>
          {formState.isSubmitting ? <Spinner inline label={t('common.loginBusy')} /> : t('common.signIn')}
        </button>
      </form>
    </div>
  );
}

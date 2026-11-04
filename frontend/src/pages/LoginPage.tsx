import { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Navigate, useNavigate, useSearchParams } from 'react-router';
import { useAuth } from '../auth/AuthProvider';
import { isApiError } from '../api/problem';
import { ErrorPanel } from '../components/ErrorPanel';
import { Field, Notice, Spinner } from '../components/ui';

const schema = z.object({
  username: z.string().trim().min(1, 'Введите логин'),
  password: z.string().min(1, 'Введите пароль'),
});
type Form = z.infer<typeof schema>;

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

  const { register, handleSubmit, formState, setFocus, resetField } = useForm<Form>({
    resolver: zodResolver(schema),
    defaultValues: { username: '', password: '' },
  });

  useEffect(() => setFocus('username'), [setFocus]);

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

  const invalidCreds = isApiError(error) && (error.status === 401 || error.status === 400);

  return (
    <div className="login">
      <form className="login__card" onSubmit={onSubmit} noValidate aria-labelledby="login-title">
        <div className="brand brand--center">
          <img src="/favicon.svg" alt="" width={40} height={40} />
          <div>
            <div className="brand__name" id="login-title">AEGIS NEXUS</div>
            <div className="brand__sub">Операторский интерфейс</div>
          </div>
        </div>

        {reason === 'expired' && <Notice tone="warn">Сессия истекла. Войдите снова.</Notice>}
        {invalidCreds ? <Notice tone="error">Неверный логин или пароль.</Notice> : error ? <ErrorPanel error={error} compact /> : null}

        <Field label="Логин" htmlFor="username" error={formState.errors.username?.message}>
          <input id="username" autoComplete="username" {...register('username')} aria-invalid={!!formState.errors.username} />
        </Field>
        <Field label="Пароль" htmlFor="password" error={formState.errors.password?.message}>
          <input id="password" type="password" autoComplete="current-password" {...register('password')} aria-invalid={!!formState.errors.password} />
        </Field>

        <button type="submit" className="btn btn--primary btn--block" disabled={formState.isSubmitting || state === 'loading'}>
          {formState.isSubmitting ? <Spinner inline label="Вход…" /> : 'Войти'}
        </button>
      </form>
    </div>
  );
}

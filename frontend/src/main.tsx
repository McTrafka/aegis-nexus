import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryCache, QueryClient, QueryClientProvider, MutationCache } from '@tanstack/react-query';
import { isApiError } from './api/problem';
import { App } from './App';
import './styles/global.css';

const NO_RETRY = new Set([400, 401, 403, 404, 409, 412, 422, 428]);

const queryClient = new QueryClient({
  queryCache: new QueryCache(),
  mutationCache: new MutationCache(),
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
      retry: (count, err) => {
        if (isApiError(err) && NO_RETRY.has(err.status)) return false;
        return count < 2;
      },
      retryDelay: (attempt, err) =>
        isApiError(err) && err.retryAfter ? err.retryAfter * 1000 : Math.min(1000 * 2 ** attempt, 8000),
    },
    mutations: { retry: false },
  },
});

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);

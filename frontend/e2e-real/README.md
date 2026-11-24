# Real-backend E2E (V14.6)

Browser test of the external-dataset approval workflow against a real PostgreSQL 17 + uvicorn stack.
Nothing is mocked; data is synthetic. Requires Docker.

    bash scripts/run_e2e_real_stack.sh

The script starts PostgreSQL 17 and the API in throw-away containers, applies migrations 0001–0014,
creates three synthetic accounts (Analyst + two Admins; random passwords in `.e2e-work/`, git-ignored),
builds the frontend inside the Playwright container and runs `playwright.real.config.ts`.
Results and traces: `.e2e-work/results/`.

# LF-004B | Browser sign-in and workspace selection

LedgerFlow has a standalone Vite entry point on localhost port 5174. It has no legacy routes. The existing InvoiceGuard development server is unchanged. Use synthetic test accounts that you control.

## One-time setup

1. Use Node 24 and run `npm ci` at the repository root for a clean checkout. Copy frontend/ledgerflow/.env.example to frontend/ledgerflow/.env.local and supply the public project URL and publishable key only. Never put a service key, database password or migration URL in Vite. This checkout is already configured.
2. Complete [LF-004A](LF-004A_SUPABASE.md) on new projects. If already enrolled, leave the existing workspace and accounts in place. From the root with the backend virtual environment active, run `python -m scripts.ledgerflow_supabase upgrade`. Confirm the project reference and enter the owner password privately. This advances 0002 through 0005 to 0006_document_audit and grants restricted function access. The upgrade can be retried at 0006 if grants failed. It never enrolls another workspace.
3. In Supabase Authentication → URL Configuration, allow exactly http://localhost:5174/confirmed and http://localhost:5174/reset for local email links. Keep email confirmation enabled. Open links in the original browser and profile so the PKCE verifier is available. See [redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls) and [PKCE](https://supabase.com/docs/guides/auth/sessions/pkce-flow).

## Run and verify

From the repository root run `python -m scripts.ledgerflow_supabase serve` with the restricted password. In another terminal run `npm run dev:ledgerflow --workspace frontend`. Open http://localhost:5174/login. Only /api/v2 is proxied to 127.0.0.1:8001. Hosted deployment requires SPA fallback routing and a same-origin /api/v2 proxy before serving this build.

- Sign in as the Atlas administrator. Select Atlas Demo and check roles. Refresh the page and verify persistence. Sign out, then revisit the protected URL and expect the sign-in form.
- Use the second account. Expect no active workspaces. A direct Atlas link must display an unavailable workspace. Signing up never grants a role. Membership changes remain admin-controlled.
- Use an inbox you control to check confirmation and password reset. Verify that the new password works. Do not share credentials or email callback links.
- Troubleshooting. Confirm both processes are running and the database is at 0006_document_audit. Use localhost consistently for the browser. Stop servers with Ctrl+C.

## How access works

The Supabase client manages browser sessions. FastAPI verifies each bearer token and sets its subject transaction-locally. GET /api/v2/me/workspaces calls a fixed-search-path database function that returns only IDs and names for active memberships of that subject. It accepts no user ID. Direct workspace requests recheck membership and return server-authorized roles and permissions. Browser routing is for navigation only. The app stores no database credentials. Local sign-out ends the current browser session. An already issued access token may remain valid until expiry.

Run `npm run build:ledgerflow --workspace frontend` for strict type checking and a separate build. Run `npm run test --workspace frontend -- --run` for frontend tests. Use only disposable local databases for backend integration tests.

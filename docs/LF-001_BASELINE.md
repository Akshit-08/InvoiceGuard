# LF-001 | InvoiceGuard baseline before LedgerFlow

[Phase 0 plan](LEDGERFLOW_BLUEPRINT.md#12-implementation-plan) · 30–31 December 2026 · Windows x64 · source `dc29f668d835bdd634ca14f23550bbce9fd7f84e`

**Purpose.** Establish what works on a clean checkout before changing the application. Compare future results using the same source fixtures, interpreter, dependency versions and model cache state. This is local verification, not a GitHub Actions result or a production readiness claim.

## Backend results

**Baseline recorded with a dependency on cached model weights.** A local clone and a clean Git archive of the same commit kept runtime tests separate from the working database. The trial with the cached model used a clean archive on Python 3.11. The empty-cache check reproduced the failure in the clone with separate database and upload paths. No feature changes or mocked model responses.

| Check | Result |
|---|---|
| Python 3.11.18, uv 0.14.0 | 101 installed packages passed uv pip check. [Windows version snapshot](LF-001-windows-py311.txt) for comparisons only. This is not a cross-platform lockfile. |
| Ruff 0.17.8 | Passed on committed source. |
| pytest 8.4.2, model cached, Hub offline | 95 passed in 94.04 s. Includes full API lifecycle and high/low score band assertions. |
| Same interpreter, empty model cache, Hub offline | 93 passed, 2 failed in 44.10 s. Both expected HTTP 200 from analysis and received 500. |
| Secondary check, existing Python 3.10.11 environment | 93/95 with empty cache, 95/95 with weights. Different package versions. Do not compare suite runtimes as a speed test. |

**Failure path.** The golden hero scoring test and complete API lifecycle test fail at the same stage. A separate FastAPI TestClient probe returned health 200 with fastembed true and upload 201. Analysis returned ANALYSIS_FAILED because BAAI/bge-small-en-v1.5 could not load. The duplicate engine catches ImportError during initialization but an installed package can still lack model files. A prepared cache worked without Hub access. This does not show that every first online request will fail.

**Resource observation.** One fresh Windows process, Python 3.11, TestClient, no cached embedding weights. Measured wall time with perf_counter and process working set with GetProcessMemoryInfo. Importing backend.app.main took 13.55 s and reached 404.7 MiB with torch and transformers loaded. First GET /api/v1/health took 3.70 s and brought the process to 668.0 MiB with ONNX Runtime, OpenCV, SHAP, XGBoost and FastEmbed imported. Peak through failed analysis was 738.4 MiB. These are single local observations, not Linux deployment forecasts or successful invoice processing times.

### Existing issues to address before release

1. **Offline model readiness.** Prepare versioned weights before processing, report usable model readiness independently of package availability and test a clearly labeled degraded mode when the optional semantic check is unavailable. Keep the exact and rules-based checks active.
2. **Model compatibility.** Outside pytest, scikit-learn 1.9.1 warned about calibration objects saved with 1.7.2. XGBoost also warned about serialization compatibility. Reproduce the training environment or re-export and validate reference predictions before relying on score parity. Pytest suppresses UserWarning. The standalone probe also reported the legacy fitz import warning.
3. **Heavy startup.** Move optional imports from the LayoutLM extractor and health probe behind worker boundaries. Repeat the profile on target hardware before approving hosting.
4. **Test isolation.** Move demo data regeneration and DB reset into per-test temporary paths before normalizing in-place test runs. Add component and browser tests for review and approval when those flows change.

## Safe reproduction

**Only run the backend suite in a disposable checkout with an isolated database.** The golden test calls `/api/v1/demo/reset` and `/api/v1/demo/seed`. The former deletes records in the configured database. The latter regenerated all eight tracked sample PDFs during this run. Never point these commands at a shared database or copy your real .env file.

Use a fresh PowerShell session at the original repository root with Git, uv, Python 3.11 and Node available. The clone uses only committed files. Choose a new destination on each run. The explicit checkout below reproduces this baseline. Substitute a new commit for future comparisons.

```powershell
$run = Join-Path $env:TEMP ("lf001-" + [guid]::NewGuid().ToString("N"))
git clone --local --no-hardlinks . $run
if ($LASTEXITCODE -ne 0) { throw "Clone failed" }
Set-Location -LiteralPath $run
git switch --detach dc29f668d835bdd634ca14f23550bbce9fd7f84e
if ($LASTEXITCODE -ne 0) { throw "Checkout failed" }
git status --short
$env:DATABASE_URL = "sqlite:///./lf001-only.db"
$env:UPLOAD_DIR = "./lf001-uploads"
$env:EXTRACTOR_LLM = "0"
$env:PYTHONUTF8 = "1"
$env:HF_HOME = "$run/.venv/hf"
$env:FASTEMBED_CACHE_PATH = "$run/.venv/models"
uv venv --python 3.11 .venv
uv pip install -r backend/requirements.txt
$py = ".\.venv\Scripts\python.exe"
& $py -V
& $py -m ruff check .
```

Stop on failed installation. Keep test logs and installed package versions outside the source tree. On macOS/Linux use the same Git and uv commands, shell exports for the environment and `.venv/bin/python`. Other operating systems were not validated here.

**Two model conditions.** First set an empty dedicated cache and disable Hub downloads. Then provision only the public embedding model and run again on a new database. Model availability matters even though no LLM key is required.

```powershell
$env:HF_HUB_OFFLINE = "1"
& $py -m pytest backend/tests -q --durations=5
git status --short
Remove-Item Env:HF_HUB_OFFLINE
& $py -c "from fastembed import TextEmbedding; print(next(TextEmbedding(model_name='BAAI/bge-small-en-v1.5').embed(['test'])).shape)"
if ($LASTEXITCODE -ne 0) { throw "Embedding model unavailable" }
$env:HF_HUB_OFFLINE = "1"
$env:DATABASE_URL = "sqlite:///./lf001-warm.db"
$env:UPLOAD_DIR = "./lf001-warm-uploads"
& $py -m pytest backend/tests -q --durations=5
```

For a controlled rerun, start each condition from a pristine source snapshot and point the warm run to the populated cache. The golden test generates sample data again. Do not commit generated PDFs or databases.

```powershell
Set-Location frontend
node --version
npm --version
npm ci --no-audit --no-fund
npm ls react react-dom vite typescript --depth=0
npm run lint
npx --no-install tsc --noEmit
npm run test -- --run
npm run build
```

## Frontend results

| Check | Observed |
|---|---|
| Toolchain | Node 24.16.0, npm 11.13.0, React and React DOM 19.3.0, TypeScript 6.0.3, Vite 8.3.2 |
| Locked install | Passed, 310 packages added. npm identified the root workspace when invoked in frontend. |
| Oxlint | Exit 0 with 11 warnings across six files. Two constant expressions in utils.test.ts, one Fast Refresh issue in useTheme, one effect warning in useMotion, two memoization/library warnings in HistoryPage, three purity/dependency warnings in VendorsPage and two purity warnings in DashboardPage. |
| Type check | Passed with no emitted files. |
| Vitest | 12/12 passed. Only one test file, src/lib/utils.test.ts. This does not exercise the review UI. |
| Production build | Passed. Largest minified JS chunk 651.40 kB, 208.07 kB gzip. Vite warned above 500 kB. Measure before splitting routes. |

## Environment and coverage notes

- Backend CI selects Python 3.11. The installed default here is Python 3.10.11. Project metadata still allows 3.10. Standardize future work on 3.11 for parity. Backend dependency ranges allow changes between installs.
- CI specifies Node 20. The installed Vite package accepts ^20.19.0 or >=22.12.0. The tested Node 24 release satisfies this. Root and frontend lockfiles coexist. Verify which one the CI cache tracks before changing workspace configuration.
- Repository guidance specifies React 18. The current manifest and clean install use React 19. Preserve the existing version for baseline verification and reconcile the guidance before UI work. No framework migration was made.
- Configuration inventory by name only, matching .env.example and local .env. Application settings are PROJECT_NAME, ENVIRONMENT, DEBUG, API_V1_STR, CORS_ORIGINS, UPLOAD_DIR, MAX_UPLOAD_SIZE_MB, MAX_PAGES_TO_PROCESS, EXTRACTOR_LLM, LAYOUTLM_MODEL_ID and FUSION_MODE. Treat DATABASE_URL, LLM_API_KEY and HF_TOKEN as sensitive. No private values are needed for this run.
- Test inventory includes 12 backend unit files, two integration files and one golden file. The complete API lifecycle test checks upload, extraction, analysis, findings, history, dashboard, review, audit trail and PDF download through FastAPI TestClient.

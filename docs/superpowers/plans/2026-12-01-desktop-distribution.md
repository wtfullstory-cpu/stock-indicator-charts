# Desktop Distribution (Stage 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the app as a double-click program for Windows x64 and macOS arm64 where each user enters their own API keys in the UI.

**Architecture:** The existing FastAPI app gains a key store (OS credential store via `keyring`), a settings API, a local-request guard, and static serving of the built frontend. A launcher starts uvicorn on `127.0.0.1:47600` and opens the browser; PyInstaller bundles it; GitHub Actions builds both OSes with no secrets.

**Tech Stack:** Python 3.12, FastAPI, uvicorn, keyring, PyInstaller, React + TypeScript + Vitest, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-01-desktop-distribution-design.md`

## Global Constraints

- Never read, print, log or copy the repo-root `.env`. Tests and scripts get settings only through `app.config` functions and never print key values.
- Tests must never touch the real OS credential store: always inject `MemoryKeyStore`.
- No test or script may make a live network call (Alpha Vantage quota is 25/day).
- Key values never appear in any API response, log line, or error message.
- The server binds `127.0.0.1` only. The packaged app always opens `http://127.0.0.1:<port>` (never `localhost`).
- Fixed port `47600`. App identity string `stock-indicator-charts`. Credential-store service name and user-data folder name `StockIndicatorCharts`.
- Existing dev flow (`./dev.sh`, `.env`, port 8000/5173) and all existing tests keep working. `create_app(service)` with no other arguments behaves as today.
- User-facing text is Korean, plain wording.
- Commit after each task; end commit messages with `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.
- Shell: `export PATH="$HOME/.local/bin:$PATH"`. Backend tests: `cd backend && uv run pytest -q`. Frontend: `cd frontend && npx vitest run && npm run build`.

## Review Focus

1. A web page on another origin sends `PUT /api/settings` or `POST /api/shutdown` to the local server → must be rejected (Origin missing, `null`, or foreign; non-JSON content type). Task 2 tests.
2. A request arrives with a foreign `Host` (DNS rebinding) → 403. Task 2 tests.
3. User saves a key right after a failed keyless fetch → next detail request refetches at once, not after 10 minutes. Task 1 test.
4. Credential store unavailable (read or write fails) → app still starts, reports keys as not set, save returns a clear error; no crash. Task 1 tests.
5. Static serving: a path like `/../../.env` or `/api/unknown` must not return a file outside the web folder nor `index.html` for `/api/*`. Task 2 tests.

---

### Task 1: Key store, settings API, hot apply

**Files:**
- Create: `backend/app/keys.py`, `backend/tests/test_keys.py`, `backend/tests/test_settings_api.py`
- Modify: `backend/app/__init__.py`, `backend/app/config.py`, `backend/app/main.py`, `backend/app/api.py`, `backend/app/service.py`, `backend/app/providers/dart.py`, `backend/app/providers/alphavantage.py`, `backend/pyproject.toml` (add `keyring`), tests that assert the old no-key messages (`test_dart.py`, `test_alphavantage.py`), `backend/tests/test_config.py`, `backend/tests/test_service.py`

**Interfaces — Produces:**
- `app.__version__: str` equal to `[project].version` in `backend/pyproject.toml` (a test enforces equality).
- `app/keys.py`:
  - `KEY_NAMES = ("dart", "alphavantage")`
  - `class KeyStoreError(Exception)` — message is user-facing Korean.
  - `class KeyStore(Protocol)`: `get(name: str) -> str | None`, `set(name: str, value: str) -> None`, `delete(name: str) -> None` (deleting a missing key is not an error).
  - `class MemoryKeyStore` (dict-backed; optional `fail: bool` making `set`/`delete` raise `KeyStoreError`).
  - `class KeyringStore(service: str = "StockIndicatorCharts")`: `get` returns `None` on any backend failure; `set`/`delete` raise `KeyStoreError("이 컴퓨터의 보안 저장소를 사용할 수 없어 키를 저장하지 못했습니다.")` on failure. `import keyring` lazily inside methods.
  - `resolve_keys(settings: Settings, store: KeyStore) -> dict[str, str | None]`: stored value first, else `settings.dart_api_key` / `settings.alphavantage_api_key`.
- `app/config.py`: `is_frozen() -> bool` (`getattr(sys, "frozen", False)`); `user_data_dir() -> Path` (env `SIC_DATA_DIR` if set; macOS `~/Library/Application Support/StockIndicatorCharts`; Windows `%APPDATA%\StockIndicatorCharts`; else `~/.local/share/StockIndicatorCharts`; created if missing); `load_settings(env_file: Path | None, db_path: Path | None = None)`; `get_settings()` → frozen: `env_file=None`, db in `user_data_dir()`; otherwise unchanged.
- `app/main.py`: `build_fundamentals(keys: dict[str, str | None])`; `create_app(service=None, *, key_store: KeyStore | None = None, settings: Settings | None = None, make_fundamentals=build_fundamentals, packaged: bool = False)`. `key_store=None` → a lazily created `KeyringStore()` (never created unless a settings route or the lazy service build needs it).
- `StockService.set_fundamentals(fundamentals) -> None`: swap providers under `_guard` and clear `_attempts`. Store, `_probed`, locks untouched.
- Routes (in `build_router` or a second router, same `/api` prefix):
  - `GET /api/app` → `{"app": "stock-indicator-charts", "version": __version__, "packaged": bool}`
  - `GET /api/settings` → `{"keys": {"dart": {"set": bool}, "alphavantage": {"set": bool}}}` (`set` = resolved value exists from any source)
  - `PUT /api/settings` body `{"keys": {"<name>": "<value>" | null}}`: omitted = keep, string = save (stripped), `null` = delete. Unknown name → 422 `"알 수 없는 키입니다: <name>"`. Non-string/non-null or blank string → 422 `"키 값이 비어 있습니다."`. `KeyStoreError` → 503 with its message. On success: `service.set_fundamentals(make_fundamentals(resolve_keys(...)))` and return the GET shape.
- No-key messages: DART `"한국 종목을 보려면 설정에서 DART 키를 넣어 주세요. opendart.fss.or.kr에서 무료로 발급받을 수 있습니다."`; Alpha Vantage `"미국 종목을 보려면 설정에서 Alpha Vantage 키를 넣어 주세요. alphavantage.co에서 무료로 발급받을 수 있습니다."`

- [ ] **Step 1: Write failing tests**
  - `test_keys.py`: MemoryKeyStore set/get/delete, delete-missing ok; `resolve_keys` prefers stored over settings, falls back to settings, `None` when neither; `KeyringStore` with `keyring` monkeypatched to raise → `get` returns `None`, `set` raises `KeyStoreError`; `app.__version__` equals pyproject version (parse with `tomllib`).
  - `test_config.py` additions: `user_data_dir()` honors `SIC_DATA_DIR` and creates it; `load_settings(None)` reads only process env.
  - `test_service.py`: after a fetch attempt, `needs_refresh` is False inside 10 minutes; after `set_fundamentals(...)` it is True again and the new provider is used.
  - `test_settings_api.py` (TestClient, `create_app(svc, key_store=MemoryKeyStore(), settings=Settings(None, None, None, db), make_fundamentals=fake)`): GET shape with nothing set; PUT a key → `set: true`, response body and `repr` contain no key value, `make_fundamentals` called with the resolved keys; PUT `null` deletes; omitted key kept; unknown name 422; blank 422; failing store → 503 with the Korean message and `set` unchanged; `settings` env value shows `set: true` without a stored key; `GET /api/app` shape with `packaged` false/true.
- [ ] **Step 2: Run them, see them fail** — `cd backend && uv run pytest -q tests/test_keys.py tests/test_settings_api.py`
- [ ] **Step 3: Implement** the interfaces above; `uv add keyring`.
- [ ] **Step 4: Update the old no-key message assertions**, run the full backend suite — expected: all pass.
- [ ] **Step 5: Commit** — `feat: key store and settings API`

### Task 2: Local-request guard, static web, shutdown

**Files:**
- Create: `backend/app/guard.py`, `backend/app/web.py`, `backend/tests/test_guard.py`, `backend/tests/test_web.py`
- Modify: `backend/app/main.py`, `backend/app/api.py`, `backend/tests/test_settings_api.py`

**Interfaces — Consumes:** Task 1's `create_app`.
**Produces:**
- `create_app(..., allowed_hosts: Iterable[str] | None = None, static_dir: Path | None = None, shutdown: Callable[[], None] | None = None)`.
- `app/guard.py`: `DEV_HOSTS = ("127.0.0.1:8000", "localhost:8000", "127.0.0.1:5173", "localhost:5173")`; `local_hosts(port: int) -> tuple[str, str]` → `("127.0.0.1:<port>", "localhost:<port>")`; a middleware applied only when `allowed_hosts` is not `None`:
  - `Host` header not in the list → 403 `{"detail": "허용되지 않은 주소입니다."}`.
  - Method other than GET/HEAD/OPTIONS: `Origin` must equal `http://<one of allowed>` (missing or `null` → 403 same body); `Content-Type` must start with `application/json` → else 415 `{"detail": "허용되지 않은 요청 형식입니다."}`.
- Module-level `app` in `main.py` (dev run) is created with `allowed_hosts=DEV_HOSTS`. CORS stays as is (GET only, `http://localhost:5173`).
- `app/web.py`: mounts `static_dir` after the API routes: existing file → that file; any other non-`/api` GET → `index.html`; `/api/*` never falls back (stays JSON 404); resolved path must stay inside `static_dir`.
- `POST /api/shutdown`: registered only when `shutdown` is given (otherwise 404). Responds `{"ok": true}`, then calls `shutdown()` after the response (background task).

- [ ] **Step 1: Write failing tests**
  - `test_guard.py`: with `allowed_hosts=local_hosts(47600)`: GET with good Host 200; Host `evil.example` 403; Host `127.0.0.1:9999` 403; PUT with good Host and Origin `http://127.0.0.1:47600` + JSON → passes to the route; PUT with no Origin 403; Origin `null` 403; Origin `http://evil.example` 403; PUT with `text/plain` 415; with `allowed_hosts=None` a `testserver` Host works (existing tests unchanged); `DEV_HOSTS` allows Host `localhost:5173` with Origin `http://localhost:5173`.
  - `test_web.py` (tmp static dir with `index.html` and `assets/a.js`): `/` → index; `/assets/a.js` → file; `/some/route` → index; `/api/nope` → 404 JSON not HTML; `/..%2f..%2fsecret.txt` and `/%2e%2e/secret.txt` (file placed next to the static dir) never return its content; without `static_dir`, `/` is 404.
  - shutdown: with a recording callable, POST → `{"ok": true}` and the callable ran once; without it → 404; with the guard on and a foreign Origin → 403 and not called.
- [ ] **Step 2: Run, see fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Full backend suite passes**; start `./dev.sh` is NOT required here (controller verifies dev flow later).
- [ ] **Step 5: Commit** — `feat: local request guard, static web serving, shutdown endpoint`

### Task 3: Settings dialog, first-run welcome, disclaimer

**Files:**
- Create: `frontend/src/components/SettingsDialog.tsx`, `SettingsDialog.css`, `SettingsDialog.test.tsx`, `frontend/src/components/Welcome.tsx`, `Welcome.test.tsx`
- Modify: `frontend/src/api.ts`, `frontend/src/App.tsx`, `frontend/src/App.css`, `frontend/src/App.test.tsx`

**Interfaces — Consumes:** `GET /api/app`, `GET/PUT /api/settings`, `POST /api/shutdown` from Tasks 1–2.
**Produces (api.ts):**
- `type KeyName = "dart" | "alphavantage"`; `interface KeyStatus { keys: Record<KeyName, { set: boolean }> }`; `interface AppInfo { app: string; version: string; packaged: boolean }`
- `getAppInfo(): Promise<AppInfo>`, `getSettings(): Promise<KeyStatus>`, `saveKeys(keys: Partial<Record<KeyName, string | null>>): Promise<KeyStatus>` (PUT, JSON body `{keys}`), `shutdownApp(): Promise<void>` (POST with `Content-Type: application/json`, body `{}`). Errors surface the server's `detail` text like existing `request`.

**Behavior:**
- Header gets a "설정" button opening `SettingsDialog` (`role="dialog"`, labelled "설정", closable with a "닫기" button and Escape).
- Per key (labels "DART 키 (한국 종목)", "Alpha Vantage 키 (미국 종목)"): status text "저장됨" / "없음"; a `type="password"` input (never prefilled); "저장" (disabled while input is blank); "삭제" (only when set); a link "발급 방법" → `https://opendart.fss.or.kr/` and `https://www.alphavantage.co/support/#api-key` (`target="_blank" rel="noreferrer"`). After a successful save the input is cleared and status updates. Server error text is shown under that key.
- Dialog footer: "버전 <version>"; "프로그램 종료" button only when `packaged` is true → after success the dialog shows "프로그램을 종료했습니다. 이 창을 닫아 주세요."; "처음 안내 다시 보기" button reopens Welcome.
- `Welcome`: shown on load when `localStorage["welcome:v1"] !== "done"` and neither key is set. Content: one-sentence description of the app; why the two keys are needed (한국 종목 = DART, 미국 종목 = Alpha Vantage, both free, Alpha Vantage is 25 requests/day); the same key inputs and "발급 방법" links; the disclaimer; buttons "시작하기" (after at least one key saved) and "나중에". Either button stores `"done"`. Storage failures are ignored.
- Page footer, always visible: `"투자 권유가 아닙니다. 데이터는 각자 발급받은 키로 출처에서 직접 받으며 정확성을 보장하지 않습니다."`
- If `getSettings`/`getAppInfo` fail, the main page still works; the dialog shows the error text.

- [ ] **Step 1: Write failing tests** (mock `../api` as existing tests do): settings dialog shows "없음"/"저장됨" from `getSettings`; save calls `saveKeys({dart: "abc"})`, clears the input, shows "저장됨"; delete calls `saveKeys({dart: null})`; server error text shown; input is `type="password"` and empty when a key is set; shutdown button absent when `packaged` false, present when true and shows the closed message after click; Welcome appears when no keys and no flag, not when flag is `"done"`, not when a key is set; "나중에" sets the flag and hides it; App always renders the disclaimer; App still renders search when `getSettings` rejects.
- [ ] **Step 2: Run, see fail** — `cd frontend && npx vitest run`
- [ ] **Step 3: Implement**
- [ ] **Step 4: `npx vitest run && npm run build` pass**
- [ ] **Step 5: Commit** — `feat: settings dialog, first-run welcome, disclaimer`

### Task 4: Launcher, logging, bundle build and checks

**Files:**
- Create: `backend/app/launcher.py`, `backend/app/logsetup.py`, `backend/tests/test_launcher.py`, `backend/tests/test_logsetup.py`, `backend/scripts/build_app.py`, `backend/scripts/check_bundle.py`, `backend/scripts/smoke_app.py`, `backend/tests/test_check_bundle.py`
- Modify: `backend/pyproject.toml` (dependency group `build = ["pyinstaller"]`; remove `pykrx` if `grep -rn pykrx backend/app backend/scripts` finds no import), `.gitignore` (`build/`, `*.spec` if generated)

**Interfaces — Consumes:** `create_app(..., allowed_hosts, static_dir, shutdown, packaged)`, `local_hosts`, `user_data_dir`, `__version__`.
**Produces:**
- `logsetup.configure(log_file: Path) -> None`: rotating file handler (1 MB × 3); if `sys.stdout`/`sys.stderr` is `None` replace them with the log stream; loggers `httpx`, `httpcore`, `yfinance`, `urllib3`, `peewee` at WARNING; uvicorn access log disabled by the launcher.
- `launcher.py`:
  - `PORT = 47600`; env overrides `SIC_PORT` (int), `SIC_NO_BROWSER=1`, `SIC_DATA_DIR`.
  - `probe(port) -> "ours" | "other" | "free"`: connect to `127.0.0.1:port`; refused → `"free"`; `GET /api/app` JSON with `app == "stock-indicator-charts"` → `"ours"`; anything else → `"other"`. Timeout 1 s.
  - `choose_port(preferred, probe_fn, free_port_fn) -> tuple[int | None, bool]`: `"ours"` → `(preferred, True)` meaning "already running, just open the browser"; `"free"` → `(preferred, False)`; `"other"` → `(free_port_fn(), False)`.
  - `web_dir() -> Path`: `Path(sys._MEIPASS) / "web"` when frozen, else `REPO_ROOT / "frontend" / "dist"`.
  - `main()`: configure logging to `user_data_dir() / "app.log"`; choose port; if already running open `http://127.0.0.1:<port>/` and return; build the app object with `allowed_hosts=local_hosts(port)`, `static_dir=web_dir()`, `packaged=True`, `shutdown=` a callable that sets `server.should_exit = True`; run `uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_config=None))`; a daemon thread polls `/api/app` until it answers (max 30 s) then `webbrowser.open` unless `SIC_NO_BROWSER`. Close the Store on exit (add `Store.close()` if absent).
- `scripts/build_app.py`: `npm ci && npm run build` in `frontend/`; run PyInstaller (onedir, windowed, name `StockIndicatorCharts`, entry `app/launcher.py`, add-data `frontend/dist` → `web`, `--collect-all keyring`, `--collect-all yfinance`, `--collect-data certifi`, `--collect-data tzdata`, `--collect-submodules uvicorn`, plus whatever the build proves is needed) into `backend/build/dist`; on macOS ad-hoc sign the `.app` (`codesign --force --deep -s -`); zip to `backend/build/StockIndicatorCharts-<version>-<macos-arm64|windows-x64>.zip`; then run `check_bundle` on the unpacked output; print the zip path.
- `scripts/check_bundle.py <dir>` → exit 0/1; `check(root: Path, secrets: list[bytes]) -> list[str]` returns problems: any file named `.env` or starting `.env.`; any `*.db`; any file containing one of `secrets` as bytes (each secret ≥ 8 bytes). The CLI gets secrets from `get_settings()` (the three values that are set) and prints only counts and offending relative paths — never values.
- `scripts/smoke_app.py <executable>`: start it with `SIC_NO_BROWSER=1`, `SIC_PORT=<free>`, `SIC_DATA_DIR=<tmp>`; within 60 s `GET /api/app` returns the identity, `GET /api/settings` returns the shape, `GET /` returns HTML containing `<div id="root"`; `POST /api/shutdown` with correct `Origin` and JSON; process exits within 15 s; exit code 0. Prints one line per check.

- [ ] **Step 1: Write failing tests**
  - `test_launcher.py`: `choose_port` three cases with fake probe; `probe` against a tiny local `http.server` returning the identity → `"ours"`, returning other JSON/HTML → `"other"`, closed port → `"free"`; `web_dir()` non-frozen path.
  - `test_logsetup.py`: after `configure(tmp)`, an INFO record on logger `httpx` containing `apikey=SECRETVALUE123` is not in the file; a WARNING on logger `app` is; with `sys.stdout = None` (monkeypatched) `print("x")` does not raise after configure.
  - `test_check_bundle.py`: clean dir → no problems; `.env`, `x/.env.local`, `a/stocks.db`, a binary file containing the secret bytes → each reported by relative path; secret shorter than 8 bytes ignored; the returned strings never contain the secret.
- [ ] **Step 2: Run, see fail**
- [ ] **Step 3: Implement**; full backend suite passes.
- [ ] **Step 4: Build on this Mac** — `cd backend && uv run --group build python scripts/build_app.py`, then `uv run python scripts/smoke_app.py build/dist/StockIndicatorCharts.app/Contents/MacOS/StockIndicatorCharts`. Expected: check passes, every smoke line OK. Fix PyInstaller options until it does. Report the zip size.
- [ ] **Step 5: Commit** — `feat: launcher and app bundle build` (do not commit `build/`).

### Task 5: Release workflow and user guide

**Files:**
- Create: `.github/workflows/release.yml`, `docs/user-guide.md`
- Modify: `README.md`

**Decisions:**
- Triggers: `push` tags `v*`, and `workflow_dispatch`.
- Job `build` matrix `windows-latest`, `macos-latest`; `permissions: contents: read`; no `secrets.*` and no `env` keys anywhere. Steps: checkout; setup uv (`astral-sh/setup-uv`, pinned major) and Node 22; on tag builds fail if `${GITHUB_REF_NAME#v}` ≠ `app.__version__`; backend tests; frontend tests; `build_app.py`; `smoke_app.py` on the built executable (Windows: `build/dist/StockIndicatorCharts/StockIndicatorCharts.exe`); upload the zip as an artifact.
- Job `release` (only on tags, `needs: build`, `permissions: contents: write`): download artifacts, `gh release create "$GITHUB_REF_NAME" --generate-notes <zips>` with `GH_TOKEN: ${{ github.token }}`.
- `docs/user-guide.md` (Korean, for non-developers): what it is; download and unzip; first run on Windows ("추가 정보 → 실행") and macOS (시스템 설정 → 개인정보 보호 및 보안 → "그래도 열기"), supported systems (Windows 64비트, Apple Silicon Mac); getting the DART key and the Alpha Vantage key step by step; entering keys; daily limits (Alpha Vantage 25/day, about 6 new US stocks a day); where data is stored and how to remove it; quitting; known limits (unsigned, keychain re-prompt after updates on Mac, Yahoo prices are unofficial and may stop working, no auto-update); the disclaimer.
- `README.md`: add a short "내려받아 쓰기" section linking the guide, and a "배포 파일 만들기" section (local build command, tag-to-release flow, the rule that release files come only from the automated build).

- [ ] **Step 1: Write the workflow**; validate it parses: `python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/release.yml'))"` (use `uv run --with pyyaml`). Grep proves no `secrets.` other than `github.token`.
- [ ] **Step 2: Write the guide and README sections.**
- [ ] **Step 3: Commit** — `ci: release workflow; docs: user guide`

# Central de Reportes

**Central de Reportes** — web application (Django) for Grupo Fonda Argentina: a library of reports and automations, on demand by branch(es) and period. It will:

1. **Show** report information to authorized users.
2. **Generate** reports as Excel, PDF or both.
3. **Send** reports by email to configurable recipients, in a configurable format, on a configurable schedule (daily, weekly, monthly, semiannual, annual).

Report data comes from Odoo and the productive Wansoft MySQL. Executive reports use the standard Fonda Argentina branded template (see `scripts/`).

## Status

| Phase | What | State |
|---|---|---|
| 1 | Django skeleton, users, roles (Director, Administrador general, Gerente, Usuario), login | **Done in dev** (skeleton, models, roles, login; local database created and migrated, server verified on :8040). Pending: create the owner's superuser and assign branches |
| 2 | Report catalog (definition per report) | **Done in dev** (`reportes` app: model, admin, seed command, catalog/detail pages, 7 tests). Pending: assign profiles to each report in the admin |
| 3 | Generation engine (PDF + Excel), standard and financial-report templates | **In progress**: read-only data layer, open periods, metrics/consolidation, indicators table, rule-based Lectura, footnotes, charts, the two-page PDF (report + detail with the rules), the Excel workbook, the cost band (37% to below 39%, on the Semáforos scorecard's cost limits), the estimated total cost while Odoo invoicing is behind, the "Incluir costos" option and the on-demand web screen done; automations next (monthly PDFs still come from the standalone scripts) |
| 4 | Report viewing in the web app | Not started |
| 5 | Scheduled email delivery (subscriptions + dispatcher) | **In progress**: automation model (`Automatizacion`: one period kind, days after the close + hour, branches, consolidated and/or per branch, format, report options, recipients with "each one only their branch"), send log (`EnvioAutomatico`), permission `gestionar_envios` (Director, Administrador general), schedule logic, the "Automatizaciones" section on each report page (list, create, edit, pause) with separate recipients for the consolidated and the per-branch files, each branch's default recipients (one list for every report, in the admin), an "Enviar por correo" option on the generation screen for one-off e-mails (audited), and the dispatcher `enviar_automatizaciones` (every 15 min via Task Scheduler; one e-mail per recipient with all their files; retries; Microsoft 365 SMTP, or .eml files in dev) done; pending: SMTP credentials in production and the weekly send day |
| 6 | Analysis with Copilot (paid account) | Deferred to last, feasibility unverified |
| 7 | Production deployment | **Live since 2026-10-06** (`http://187.251.203.223:8088/central_reportes/`); e-mail working (Microsoft 365, `inteligencia@gruporodiva.com`). Kit: deploy kit ready (`deploy/update.ps1`, `deploy/windows/`; daily 06:00 auto-update from GitHub, task "Central de Reportes - Actualizar"), guide in `docs/PRODUCTION_SETUP.md` (app VM next to Presupuestos AP, port 8040, DB `centraldereportes` on 187.251.203.223, `/central_reportes/` behind Apache) |

Implemented: the commercial report and the waiters' report (`meseros`) for managers, and the two CEDIS workbooks. Initial reports planned: weekly commercial report for managers, monthly short investor report, monthly Financial & Operational report for partners (PDF), the two weekly purchase-order Excel reports (Bodegón / Empanadas: modifications and by-hour), the weekly Operating Indicators report (Carlos's Power BI table, with traffic-light rules), the monthly profitability-by-delivery-platform report (Uber, Didi, etc.), the payroll incidents report from Buk for the payroll staff (pending: Buk API token and documentation), and more later.

**Rollout:** everything is built and tested locally first (owner's PC, local database). Production comes once a few reports are validated; there it will run a scheduled script that updates the code daily and restarts the app. Users get their own report view and can generate reports by hand. See `docs/DECISIONS.md`.

## Help

In-app user manual at `/ayuda/` (link "Ayuda" in the header and in the admin), in the same style as ControlPresupuestos_AP's; its thresholds are read from the engine's constants.

## Structure

- `config/` — Django project (settings, urls, wsgi). Settings are env-driven; see `config/.env.example`.
- `cuentas/` — users: `Sucursal`, `PerfilUsuario` (branch scope per user), role bootstrap command.
- `central/` — the report library (Django app `central`): report catalog: `Reporte` model (category, periodicity, template, data source, scope, formats, state, allowed profiles), `cargar_catalogo` seed command, catalog/detail pages.
- `central/motor/` — engine building blocks shared by every report (pure, tested): `periodos.py` / `periodo.py` (open periods: week, month, bimester, quarter, semester, year or free range, each with its previous period and same period last year), `comparativos.py` (arrow rule +-1%, and the project rule **s/cf = sin comparativo fiable** when either period has data on less than 90% of its expected days), `metricas.py` (batched read of all branches of a period, consolidation with explicit coverage, and the **comparable-branches rule**: a branch without full data in a comparison period is left out of both sides of that comparison), `tabla_comercial.py` (indicators table), `lectura.py` (rule-based "Lectura del periodo" box), `notas.py` (report footnotes: coverage notes plus every rule and threshold the report applies, built from the code's own constants), `graficas.py` (chart data, gross sales: per day / 7-day block / month by period length, matched by position to the comparison period; a month instead gets its sales per day alone plus a 12-month calendar trend vs the previous year) and `graficas_png.py` (draws them as PNG with matplotlib for the PDF), `formato.py`.
- `central/motor/reporte_comercial.py` — assembles the commercial report (Lectura, table, charts, footnotes) for a branch selection and a period, per branch or consolidated; the console check, the PDF, the web and the automations all use it. Since 2026-10-14 it compares against the same period last year (header "Contra: ...", table, charts of sales and guests per day, detail); the Lectura has two blocks, vs last year and vs the immediately previous period, each naming its period. Monthly reports add an inflation addendum (`inflacion.py`, `pdf_inflacion.py`, `fuentes/banxico.py`, model `Inflacion`: nominal vs real growth of the last month with published INPC). Page 3 is the sales composition (`composicion.py`, `pdf_composicion.py`: time bands by closing hour, payment methods, platforms, weekday and hour vs last year) and the table has a Productividad section (active waiters, sales per waiter and per day worked, and since 2026-10-29 the tip share, as in the waiters' report: since 2026-11-17 over the dining-room card payments). Page 2 is the butchery shrinkage (`tablajeria.py`, `pdf_tablajeria.py`: one piece counted once, % merma vs every branch and last year). The consolidated adds ticket and check per branch format (fondas / taquerías / La Esquina, `Sucursal.formato`). Since 2026-10-29 the table carries the Semáforos scorecard's lights (`scorecard.py`): gross sales, guests, check and ticket against the same period last year +5% (previous period +5% without last year; comparable branches only, no light without a reliable comparison), the drinks mix against 30% / 26%, and both costs against the 37%-39% band (below 37% orange); a highlighted box under the table says what each dot means; the Lectura names the KPIs in red. The waiters' report (`reporte_meseros.py`) keeps the previous-period comparison (many waiters are new) and adds a top panel of cards, discounts and courtesies per waiter, and an apps / take-away section. Since 2026-11-17 the platform / take-away users that capture "Restaurant" tickets (Apps Llevar, APLICACIONES, DELIVERY, UBER/RAPPI, Llevar, CUENTAS PARA LLEVAR) are not waiters: their tickets go to that section; the tip % is the tips of the card payments (credit, debit, Amex, CLIP) over what was paid by card. Since 2026-11-19 the consolidated's per-branch table shows the branch's gross sales next to the dining room's.
- **On-demand generation (web):** `/reportes/<clave>/generar/` — pick branches (only the user's: `cuentas.models.sucursales_de`), period kind and date (or a free range up to 366 days), per branch or consolidated as the report's `alcance` allows; format PDF, Excel or both (only those the report admits); downloads the file. Several branches per branch always ask (no default) for one file or one file per branch; several files are delivered together in a .zip. Needs the `cuentas.generar_reportes` permission (or superuser) and a generator registered in `central/generadores.py` (`comercial-semanal-gerentes`, `meseros`, the two CEDIS workbooks, `semaforos-scorecard-semanal` and `flujo-efectivo-odoo`).
- **CEDIS reports:** `central/motor/reporte_cedis.py` + `central/motor/fuentes/odoo.py` (read-only XML-RPC client) + `central/salidas/excel_cedis.py` — the Bodegón/Empanadas workbooks (modificaciones, por hora) from Odoo, from the providers' side so every branch appears: branch purchase orders for the branches on Odoo (each from its Odoo purchases start, Wansoft `dim_company_analytical`), the providers' sales orders for the rest, mapped to branches by `ClienteCedis` (admin; seed with `python manage.py cargar_clientes_cedis`); every change says whether the branch or the CEDIS made it. `reporte_cedis.leer` also works outside Central's apps: the mapping (`FilaCliente` rows, branches by `clave`) and the active branches can be passed in, read read-only from Central's database with `CONSULTA_CLIENTES` / `CONSULTA_ACTIVAS` (used by Dashboards Fonda). **CEDIS metrics** (engine only, no report yet): `central/motor/fill_rate.py` (fill rate to the branches, El Bodegón director's definition: the original order -- quantity at confirmation -- vs what the branch received and validated, or what the CEDIS delivered when there is no validated receipt; per unit of measure, uncapped; total, provider, branch, category and product, % complete orders, % on time against the purchase order's committed arrival, shortfalls with their value; green >= 98%, orange >= 95%) and `central/motor/inflacion_insumos.py` (price inflation of the top-20 inputs by spend of the previous 12 months, Laspeyres vs the same period last year, from the unified purchase lines; light vs the INPC, +2 pp orange). See `docs/DECISIONS.md` 2026-11-19.
- **Cash-flow report (in progress, category Contabilidad):** `central/motor/flujo_efectivo.py` (pure classification and assembly) + `central/motor/fuentes/odoo_flujo.py` (read-only Odoo queries) -- bank and investment balances (chart codes 102/103; cash on hand 101 out) and every bank movement of the period classified by what it was reconciled with (ticket sales by payment method plus the change of the 106.01 "CxC bancos" = real deposits, invoices, group companies, suppliers by expense group with rentas apart, payroll, social security, taxes, commissions, shareholder contributions, transfers), per company or consolidated, against the previous period; the seven branches with accounting in Odoo plus El Bodegón, Las Empanadas and Rodiva. Outputs: `central/salidas/pdf_flujo.py` (Lectura and statement; per company and per account; largest suppliers; notes) and `central/salidas/excel_flujo.py` (the same plus a "Movimientos" sheet with every classified bank movement). Registered in `central/generadores.py` (web generation and automations; El Bodegón, Las Empanadas and Rodiva always included, per-branch automation files only for the branches) and in the catalog (profiles Contabilidad and Director); help section 9b. A month plus the previous one takes about 3 minutes to read from Odoo (190 s measured on the web for September); the read is reused for 10 minutes so an automation's consolidated and per-branch files read once.
- **Semáforos scorecard:** `central/motor/semaforos.py` (traffic-light rules shared by scorecard-style reports: fixed thresholds, share of target, zero is green, sign, target with 5% tolerance; no light without data) and `central/motor/scorecard.py` (the "Semáforos scorecard" KPIs, targets and lights, replicating the Power BI SemaforosKPIs model read from its .pbix; also its periods -- month to date up to the Sunday, the whole previous month on a month's first Monday -- the five sales KPIs with their historic targets, and the cost of sales and seven expenses from the unified supplier invoices plus bread and tortillas from Wansoft entries and Odoo purchases) and `central/motor/reporte_scorecard.py` (reads them for a branch selection; `armar` gives one scorecard, `armar_varios` the consolidated or one per branch from a single read; its cut is the period's last day, so a week gives the month to date up to its Sunday) and `central/salidas/pdf_scorecard.py` (the scorecard with where each cost and expense comes from, then the rules and notes) and `central/salidas/excel_scorecard.py` (sheets Scorecard, Desglose, Reglas). Generated from the web and sent by the automations (`generadores.py`). The CGI audit and brand standards come from the hand-filled Excel in `SEMAFOROS_KPIS_DIR` (`central/motor/fuentes/excel_kpis.py`; blank = "sin fuente"). Pending: the two Zenput KPIs, meat yield, the inventory KPIs and the other SharePoint ones.
- `central/salidas/` — outputs: every PDF page and Excel sheet carries the shared automatic-generation footer (`AVISO_AUTOMATICO` in `central/salidas/__init__.py`); `excel_comercial.py` (workbook per report: Resumen with real numbers and arrow columns, the data behind each chart with a native Excel chart, Detalle, Notas; one sheet group per branch when several share a workbook), `pdf_comercial.py` (two letter pages per report on the Fonda template -- the report, then the detail per branch or per day and the rules: brand background in `recursos/fondo_fonda.jpeg`, DejaVu Sans font bundled with matplotlib).
- `central/motor/fuentes/` — read-only data access: `wansoft.py` (deduplicated daily cash closings by operating day, channel, mix; one batched query per period for all branches), `presupuestos.py` (Costo de Ventas budget vs real from ControlPresupuestos_AP), `odoo.py` (read-only XML-RPC: CEDIS orders, and the invoiced sales behind the estimated total cost), `conexiones.py` (read-only sessions, 120 s server-side cap per statement). **`FUENTES_ENV`** in `config/.env` chooses where report data is read from (`prod` or `dev`, defaults to `ENV`), independently of the app's own database. Verify with `python manage.py probar_reporte <branches|todas> --tipo <kind> [--fecha | --desde --hasta] [--consolidado]` (prints the Lectura, the table and the footnotes; `--graficas <folder>` also saves the charts as PNG, `--pdf <folder>` the PDF, `--excel <folder>` the workbook, `--sin-costos` leaves every cost out). Branch mapping across systems: `python manage.py cargar_sucursales`.
- `templates/` — shared templates (`base.html`, login, admin branding). Same look as ControlPresupuestos_AP: brand green `#035953`, dark green `#023f3b`, cream `#f0e9d8`, gradient login card, Fonda Argentina logo.
- `static/ejecutivos/` — logo and admin theme CSS (copied from ControlPresupuestos_AP so both apps stay visually consistent).
- `scripts/` — standalone report generators (pre-Django). `build_executive_pdf_all.py` is the current standard (19 branches); `build_executive_pdf.py` and `build_executive_pdf_multi.py` are historical.
- **Source checks:** `python manage.py verificar_fuentes [--hoy YYYY-MM-DD] [--sin-tickets]` — read-only PASS/WARN/FAIL check that every table/column the engine reads exists (declared as `COLUMNAS_REQUERIDAS` next to the queries in `central/motor/fuentes/`), that the configured accounts cannot write, that the 2026-10-01 cutover migration is applied, and that cash closings and ticket detail are fresh for every active branch. Run it after any change on the source side.
- `deploy/sql/create_central_reportes_readonly_user.sql` — the dedicated read-only database user for this app (SELECT on the documented `wansoft` tables and the 5 `presupuestos_ap` tables it reads; 4 connections, 5 min per query). Run by the owner as root; password only in `config/.env`.
- `docs/` — documentation (`docs/PRODUCTION_SETUP.md`, `docs/DECISIONS.md`), example reports (`docs/Ejemplos/`) and generated monthly PDFs (`docs/Mensuales/<year>/<Month>/`, gitignored).

## Conventions (mirrors ControlPresupuestos_AP)

- Django `>=4.2,<5.0` (the dev/prod MariaDB is 10.4.32; Django 5 needs 10.5+).
- `.env` driven, with a `_DEV` suffix for the dev database variables. **One deliberate difference:** the `.env` lives at `config/.env`, not `core/config/.env`, because this repo has no `core` package (the scripts import the Wansoft repo's own `core`; two packages with that name would collide).
- Production: Waitress + WhiteNoise on the app machine, behind the Apache reverse proxy under the URL prefix `/central_reportes/`.
- **Port 8040** (dev and production). Do not use 8000 (XAMPP), 8010/8020 (ControlPresupuestos_AP).
- The app's own database (users, profiles, subscriptions, send log) lives on the **separate database server**, not on the app machine.

## Roles and permissions

A user's role is a Django **Group**; what each role may do is editable from the admin (Groups) without code changes. Custom permissions: `ver_reportes`, `generar_reportes`, `gestionar_envios`, `gestionar_usuarios`. `PerfilUsuario` adds branch scope (a manager only sees their branches unless `todas_las_sucursales`). Area groups -- **Nominista** (payroll), **CEDIS** (El Bodegón) and **Contabilidad** -- only see the reports assigned to them.

Create the base roles -- Director, Administrador general, Gerente, Usuario, Nominista, CEDIS, Contabilidad (idempotent, never overwrites admin edits to existing groups):

```
python manage.py crear_perfiles
```

## Report catalog

Each report is a `Reporte` row (admin: *Reportes*). **Access rule:** a report is visible only to users whose group (profile) is assigned to it in the report's `perfiles`; a report with no profiles is visible to nobody except staff, and a report you may not see returns 404. The catalog page filters by category (only the user's categories are offered). Load the initial reports (idempotent, never overwrites admin edits; new ones start with no profiles assigned):

```
python manage.py cargar_catalogo
```

Run the tests with `python manage.py test` (needs the local MariaDB; Django creates and drops its own `test_` database).

## Local setup (dev)

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy config\.env.example config\.env      # then fill it in (secret key, dev DB)
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py crear_perfiles
.venv\Scripts\python.exe manage.py createsuperuser
.venv\Scripts\python.exe manage.py runserver 8040
```

**All credentials live in `config/.env`** (gitignored); `config/.env.example` documents every variable with blank placeholders. Never put a secret in code, SQL, docs or git.

The dev database must exist first. Fill in `config/.env` (`EJECUTIVOS_DB_PASSWORD_DEV`, and the local admin account `EJECUTIVOS_DB_ADMIN_USER_DEV` / `EJECUTIVOS_DB_ADMIN_PASSWORD_DEV`, e.g. XAMPP's root), then run once:

```
.venv\Scripts\python.exe scripts\setup_dev_db.py
```

It creates `analisis_ejecutivos_dev` (utf8mb4) and, if `EJECUTIVOS_DB_USER_DEV` differs from the admin user, the restricted user from those variables. (Dev-only exception: setting `EJECUTIVOS_DB_USER_DEV=root` makes the app use the local root account; the script then only creates the database. Never do this in production.) It refuses to run unless `ENV=dev` and the host is local, and is safe to re-run (re-applies the app user's password, so it also rotates it). After that the admin variables are no longer needed and can be removed from `config/.env`.

## Report generator (standalone scripts)

`scripts/*.py` import `core.database.*` / `core.config.*` from the sibling `Wansoft` repo via a hardcoded absolute path (`WANSOFT_REPO_ROOT`). This works only because both repos are sibling folders on this machine and is **temporary**: it will be replaced by this app's own data-access layer. To run: set `ANIO`/`MES_NUM` at the top of `build_executive_pdf_all.py` and run it (needs the Wansoft dev MySQL running); it creates `docs/Mensuales/<year>/<Month>/` if missing.

## Documentation rule

Every change that alters behavior, structure, setup or a decision must update this README and/or `docs/` in the same commit. Commit messages and docs are written in English.

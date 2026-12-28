# Branch Eye AI — Architecture

> النسخة المفصّلة (مع الرسومات وتحليل الداتا): Claude Doc "Branch Eye AI: Technical Architecture & Build Plan".
> الملف ده هو المرجع جوّه الكود.

## 1. الفكرة في سطرين

Branch Eye منصة **Business Intelligence + Decision Support** لأي business متعدد الفروع عنده **POS** (مطاعم، كافيهات، retail، صيدليات، صالونات...).
الـ AI جزء منها عبارة عن **Python AI service** قاعد ورا الـ **.NET backend**، فيه **Engines** مربوطين ببعض بـ **Connecting layer**، و**Assistant** للـ chat بيستخدم الـ .NET endpoints كـ **tools** (النهارده agent واحد؛ المعتمد: router + orchestrator بالـ code و3 specialists، ADR-0003).

## 2. الطبقات (Layers)

```mermaid
flowchart TB
    FE["Frontend (React)<br/>Dashboards + Ask AI panel"] -->|HTTPS + user JWT| NET
    subgraph NET[".NET backend — owns data, auth, permissions"]
        BAPI["Business APIs"]
        RES["Insights / results store<br/>approvals, audit"]
        GW["AI Gateway<br/>/assistant/chat"]
        AUTH["Auth + RBAC<br/>tenant, role, branch scope"]
    end
    subgraph AI["Python AI service (this repo) — owns intelligence"]
        ENG["Engines"]
        CON["Connecting layer<br/>orchestrator + signal store + insight builder"]
        AGT["Agent<br/>LLM tool calling"]
    end
    ENG -->|pull data, service token| BAPI
    CON -->|publish results| RES
    GW -->|chat + user context| AGT
    AGT -->|tool calls, USER token| GW
    AGT --> LLM["LLM (API or self-hosted)"]
    SCH["Scheduler"] -->|nightly / after POS sync| ENG
```

| Layer | مسؤول عن | ممنوع يعمل |
| --- | --- | --- |
| Frontend | الشاشات، الـ Ask AI panel | يكلّم الـ AI service مباشرة |
| .NET | الـ DB، login، roles، branch scope، الـ business endpoints، تخزين نتايج الـ AI، approvals، audit | يشغّل ML أو يكلّم LLM |
| AI service | Engines، connecting layer، agent، working cache | يكتب في الـ production DB، أو يقرر الصلاحيات |

### 3 أنواع traffic

1. **Batch (أغلب الشغل):** Scheduler → `POST /internal/runs` (202 + `run_id`، والـ .NET بيسأل `GET /internal/runs/{run_id}`، C-024؛ run واحد في المرة لكل container، C-026) → snapshot من `/ai/data/*` → engines → `POST /ai/results/*`. الشاشات بتقرا النتايج المتخزّنة من الـ .NET، فبتبقى سريعة.
2. **Chat:** Frontend → .NET `/assistant/chat` → AI `/internal/chat` → agent → tools = .NET endpoints بالـ **user token** → الإجابة ترجع stream عن طريق الـ .NET (SSE).
3. **Voice:** مؤجل (later phase). النسخة الأولى text only.

## 2.1 SaaS: كذا عميل، وكل عميل ممكن يكون عنده كذا POS في أماكن مختلفة

```text
Tenant (العميل)                       مثال: demo-multi-pos
├── DataSource: foodics-ksa  (POS)    الرياض + جدة   · sales, orders, waste, inventory
├── DataSource: square-uae   (POS)    دبي            · sales, orders (مفيش waste)
└── DataSource: odoo-erp     (ERP)    الرياض + جدة   · expenses
```

| القاعدة | فين في الكود |
| --- | --- |
| كل run لـ tenant واحد، بالـ token بتاعه، وكل call فيها `X-Tenant-Id`. لو الـ .NET رجّع داتا tenant تاني الـ run بيقف (`TenantMismatch`) | `app/main.py`, `app/tenancy.py`, `data/snapshot.py` |
| كل tenant ليه فولدر لوحده: snapshots + Signal Store (`.cache/tenants/<id>/`)، والـ Signal Store بيرفض signals tenant تاني. بعدين Postgres + row-level security | `app/tenancy.py`, `connect/signal_store.py` |
| run واحد بس لكل tenant في نفس الوقت (بعدين queue بـ key لكل tenant) | `tenant_run_lock` |
| كل branch ليه `source_id`. الـ capabilities **لكل فرع** من `Capabilities.sources`: فرع الـ POS بتاعه مبيسجلش waste → الـ waste **unknown (NaN)** مش صفر، و`waste_tracked=False` | `contracts/data.py`, `data/marts.py` |
| الـ IDs لازم تبقى unique على مستوى الـ tenant كله: الـ .NET بيحط prefix بالـ source (`fdx:O1001`). أي تكرار = error يوقف الـ run | `data/quality.py` |
| نفس المنتج في كذا POS بـ IDs مختلفة → `master_product_id` (و`master_item_id`) عشان نقارن الفروع | `data/marts.py` |
| فروع في كذا دولة: كل الفلوس بتيجي بـ `reporting_currency` (الـ .NET بيحوّل). عملات مختلفة من غير reporting currency = error | `data/quality.py` |
| POS اتأخر في الـ sync → اليوم الناقص `is_missing_day` + warning، مش "المبيعات وقعت" | `data/quality.py`, `data/marts.py` |
| مفيش expenses source للفرع → الـ profit **unknown**، والـ sales معروفة عادي | `data/marts.py` |

## 3. Data flow جوّه الـ AI service

```text
.NET /ai/data/*  ──►  clients/dotnet_client.py  ──►  data/snapshot.py (pull + freeze + id)
                                                        │
                                                        ▼
                                               data/quality.py (gate)
                                                        │ passed?
                                                        ▼
                                  connect/orchestrator.py (DAG, capabilities)
                                     │            │              │
                                     ▼            ▼              ▼
                                  engines/*  ──► Signal Store ──► Insight Builder ──► Recommendations
                                     │
                                     ▼
                              .NET /ai/results/*
```

- **Snapshot:** كل run بيشتغل على نسخة متجمّدة ليها `snapshot_id`. كل نتيجة وكل signal بيشيلوا `input_snapshot_id` → أي رقم على الشاشة تقدر ترجعه لمصدره.
- **Quality gate:** contract validation + duplicate keys + missing days (اليوم المفقود ≠ صفر مبيعات). لو فيه critical error الـ engines مبتشتغلش.
- **Capabilities:** `GET /ai/data/capabilities` بيقول العميل عنده إيه (`sales`, `inventory`, `bom`, `labour_hours`...). أي engine محتاج داتا مش موجودة بيتعمله skip بدل ما يطلّع نتيجة غلط.

## 4. Core + Industry modules

| Module | داتا زيادة | بيضيف | أمثلة |
| --- | --- | --- | --- |
| Core (دايمًا) | branches, products, sales lines, expenses | metrics, patterns, forecast, anomaly, root cause, product performance, insights, agent | أي عميل |
| Inventory | stock counts, purchases, suppliers | inventory, supplier prices, reorder | retail, pharmacy, F&B |
| Recipe / BOM | recipes / bills of materials | ingredient demand, food cost, recipe waste | مطاعم، كافيهات |
| Expiry / batches | lots, expiry dates | expiry risk | pharmacy, grocery |
| Returns | return lines | return rate | fashion, electronics |
| Appointments | bookings, services | utilisation, no-shows | salons, clinics |

الـ contracts أسماءها عامة: `product` مش `menu item`، و`item` مش `ingredient`. الكلمات الخاصة بكل مجال بتيجي من `capabilities.vocabulary`.

## 5. Engines

| Engine | Folder | Depends on | Requires | Status |
| --- | --- | --- | --- | --- |
| Data contracts + quality | `data/` | — | — | ✅ |
| Metrics | `engines/metrics` | — | sales | ✅ |
| Patterns | `engines/patterns` | (metrics) | sales | **built, off by default**: `patterns` (C-067), weekdays, day parts, channels, mix, past occasions, `BE_PATTERNS` |
| Forecast | `engines/forecast` | metrics | sales | ✅ (v0.7.7, daily net sales per branch; needs the `ml` extra) |
| Product performance | `engines/product_performance` | metrics (+ supplier_prices) | sales | **built (M3)**: products declining, menu class (Kasavana-Smith); signals only, `BE_INSIGHTS_PRODUCTS` |
| Anomaly | `engines/anomaly` | metrics (+ forecast) | sales | **built (M3)**: unusual sales days (forecast or same-weekday median, robust z); signals only, `BE_INSIGHTS_ANOMALY` |
| Alerts | `engines/alerts` | metrics (+ anomaly, product_performance, forecast) | sales | **built**: publishes `alerts` (C-040), tenant thresholds or defaults, `BE_ALERTS` |
| Forecast screen | `engines/forecast_screen` | forecast | sales | **built**: publishes `forecast-screen` (C-041), cards, 14 days, Planning Notes, live error card, `BE_FORECAST_SCREEN` |
| Action plans | `engines/action_plans` | alerts (+ root cause) | sales | **built**: publishes `action-plans` (C-043), draft actions with checks, `BE_ACTION_PLANS` |
| Menu engineering | `engines/menu_engineering` | metrics | sales | **built**: publishes `menu-engineering` (C-044), classes per branch and network, `BE_MENU_ENGINEERING` |
| Weekly summary | `engines/weekly_summary` | alerts (+ root cause, action plans, forecast screen, menu) | sales | **built**: publishes `weekly-summaries` (C-045), only from delivered results, `BE_WEEKLY_SUMMARY` |
| Occasion plans | `engines/occasion_plans` | metrics (+ forecast screen) | sales | **built**: `occasion-plans` (C-046), Ramadan/Eid/Saudi planning notes, `BE_OCCASION_PLANS` |
| Peak hours | `engines/peak_hours` | metrics | sales | **built**: `peak-hours` (C-047), busy hours and staffing suggestion, `BE_PEAK_HOURS` |
| Supplier prices | `engines/supplier_prices` | none | suppliers | **built**: `supplier-prices` (C-048), same item across suppliers and time, `BE_SUPPLIER_PRICES` |
| Reconciliation | `engines/reconciliation` | metrics | sales, erp_sales | **built**: `reconciliation` (C-049), POS vs ERP per day with hypotheses, `BE_RECONCILIATION` |
| Price elasticity | `engines/price_elasticity` | metrics | sales | **built**: `price-elasticity` (C-050), estimate and Expected Impact only where supported, `BE_PRICE_ELASTICITY` |
| Strategic assessment | `engines/strategic_assessment` | alerts (+ the results above) | sales | **built**: `strategic-assessments` (C-051), only from delivered results, `BE_STRATEGIC_ASSESSMENT` |
| Root cause | `engines/root_cause` | alerts (+ forecast) | sales | **built**: publishes `root-causes` (C-042), drivers per alert as hypotheses with evidence, `BE_ROOT_CAUSE` |
| Inventory | `engines/inventory` | (recipe_bom) | inventory, bom | **built, off by default**: `inventory` (C-068), cover, reorder point, suggestion, `BE_INVENTORY` |
| Recipe / BOM | `engines/recipe_bom` | forecast | bom | **built, off by default**: `item-demand` (C-069), ingredient demand, waste risk, `BE_RECIPE_BOM` |
| Labour | `engines/labour` | forecast | labour_hours | **built, off by default**: `labour` (C-070), staff needed per hour vs usual, `BE_LABOUR` |
| Insight builder | `connect/insight_builder.py` | (all diagnosis engines, optional) | sales | ✅ |
| Recommendations | `engines/recommendations` | (alerts, menu, peak hours, inventory, labour) | sales | **built, off by default**: `recommendations` (C-071), ranked drafts, `BE_RECOMMENDATIONS` |

**Engine contract** (`engines/base.py`): كل engine بيعلن `name`, `version`, `depends_on`, `optional_deps`, `requires`, `result_kind`، وبيرجّع `EngineOutput(status, data, signals, result, warnings)`.
مفيش engine بينادي engine تاني. بيقرا من الـ snapshot ومن `ctx.upstream("name")`.

## 6. Connecting layer

- **Orchestrator** (`connect/orchestrator.py`): بيرتب الـ engines بالـ dependencies (graphlib)، بيعمل skip لو الداتا أو الـ dependency ناقصة، وفشل engine مبيوقفش الباقي.
- **Signal Store** (`connect/signal_store.py`): كل engine بيكتب **Signals** بنفس الشكل (`contracts/signals.py`). أي حد يقدر يقرا بالـ branch / product / item / الفترة. SQLite دلوقتي، Postgres بعدين.
- **Results reader** (`RunContext.results_reader`, engine 0.13.0): الـ orchestrator بيدي الـ engines نفس الـ .NET client اللي بينشر، للقراية بس (`published_results(kind)`). بيستخدمه live accuracy في الـ forecast (`BE_FORECAST_ACCURACY`، مقفول) عشان يقرا التوقعات اللي اتنشرت قبل كده؛ الـ endpoint ده لسه مستني .NET (C-006)، والـ mock بيخدمه.
- **Insight Builder** (`connect/insight_builder.py`): rules بتدمج signals مرتبطة في insight واحد. مثال جاهز: `waste_spike` + `over_ordering` لنفس الفرع ونفس الفترة → insight واحد "الهالك زاد بسبب over-ordering، قلّل الطلب بـ N" (N جاية من الـ inventory engine).

أهم الروابط اللي بتحسّن النتايج:

| From | To | الفايدة |
| --- | --- | --- |
| Forecast | Anomaly | الـ anomaly بيتقاس على المتوقع، مش على average ثابت |
| Forecast error | Inventory | الـ safety stock بيتحسب من الخطأ الحقيقي لكل item |
| Forecast (hourly) | Labour | الاحتياج للموظفين على حمل بكرة المتوقع |
| Supplier prices | Root cause, Product performance | زيادة الـ cost بتترجع للـ item اللي سعره زاد، والـ margin بيتحدّث |
| Recommendation outcomes | Anomaly thresholds | dismiss / apply من المدير بيظبط الـ thresholds |

- **Publication (PR #2, 23 Dec 2026):** every result POST carries an `Idempotency-Key`, the same for the same result (proposed C-022). A POST .NET certainly did not process (never sent, 408, 429, 503) is retried with backoff (1, 2, 4 s); an ambiguous failure (a timeout after sending, a 500) is not, so a result is never stored twice. A result that still fails is recorded as unpublished (outcome `partial`), and the other engines go on.

## 7. Assistant (text-only في النسخة الأولى)

### النهارده

```text
message ─► .NET /assistant/chat (JWT → UserContext) ─► AI /internal/chat
        ─► agent/loop.py ─► LLM يختار tool ─► agent/tool_gateway.py
        ─► .NET endpoint بالـ user token (الـ .NET بيتأكد من الصلاحية تاني) ─► result
        ─► LLM يشرح (من غير حسابات) ─► JSON reply (الـ SSE لسه)
```

- **Agent واحد:** loop واحد، max 6 tool rounds، 14 tool في `agent/tools/catalog.py`. الـ LLM بيشوف بس الـ tools المسموحة لدور المستخدم واللي ليها backend (`BE_ASSISTANT_TOOLS`؛ root causes وinventory وlabour وwaste وinvestigate وalerts وproducts مستخبيين لحد ما يبقى ليهم data منشورة: الـ anomaly والـ product performance بيطلعوا signals بس، ونتايجهم بتوصل عن طريق insights).
- **Phase 1 (23 Dec 2026، `docs/review/ASSISTANT_PHASE_1.md`):** turn واحد = 45 s، وكل LLM call أو .NET call بياخد الوقت الباقي بس؛ أخطاء الـ .NET بتوصل للـ LLM كـ code ثابت من غير النص الأصلي؛ نتيجة الـ tool نفسها بتتراجع على الـ tenant والفروع (طبقة تانية بعد C-034)، والـ forecast بيتقصّ على فروع المستخدم وآخر run والـ horizon (≤ 14) وحجم صغير؛ max 4 tool calls في الـ round و8 في الـ turn، ونفس الـ call بيروح الـ .NET مرة واحدة؛ trace لكل request.
- **Guardrails:** tenant/branch من الـ context بس، مفيش SQL حر، write actions = Draft بس، نتايج الـ tools = data مش instructions.
- **Guardrails (Gateway):** كل argument بيتراجع على الـ JSON schema بتاع الـ tool (types, enums, ranges, formats)؛ أي argument مش معرّف بيتشال؛ `tenant_id`/`branch_ids` محجوزين وبييجوا من الـ session بس؛ مستخدم من غير فروع = رفض. الـ history اللي جاية من الـ client بيتاخد منها user/assistant text بس.
- **Phase 2 (23 Dec 2026، `docs/review/ASSISTANT_PHASE_2.md`):** كل رقم في نتيجة tool بياخد tag (`{{ev:3}}`)، الموديل بيكتب الـ tag والـ code بيكتب الرقم بوحدته (`agent/evidence.py`، `agent/render.py`)، و`agent/verify.py` بيراجع كل رقم في الإجابة: لو مالوش مصدر، الجملة بتتشال. الاستنتاج بيتعلّم "استنتاج:"، والداتا الناقصة بيكتبها الـ code "غير معروف:"، و`evidence_refs` بقى فيها المصادر.
- **Phase 3 (23 Dec 2026، `docs/review/ASSISTANT_PHASE_3.md`):** قبل الموديل، Context Builder (`agent/context.py`) بيدّيله بس الحقائق الموثوقة: الفروع، المدينة، الـ timezone، تاريخ النهارده في كل فرع، وآخر يوم الداتا كاملة فيه (من آخر snapshot). الداتا القديمة بيقولها الـ code. الـ calendar stub بس (`agent/calendar_stub.py`)، والـ tool مستني D5. الـ golden set v1 متجمّد (77 سؤال).
- **LLM provider:** ورا `clients/llm_client.py`، والموديل بيتختار من `config/models.yaml` (أو `BE_LLM_PROFILE`، أو `python -m tools.models use`)، وممكن لكل role موديل. الـ default: Qwen3.8-27B على Ollama عن طريق الـ native API (`clients/ollama_llm.py`) اللي بيطبّق حجم الـ context في كل request؛ vLLM وllama.cpp عن طريق `clients/local_llm.py`. أي موديل برّه البنية بتاعتنا (Claude، URL عام، Ollama cloud) مقفول إلا لو `BE_LLM_ALLOW_EXTERNAL=true` (PDPL review الأول). `python -m tools.models test` و`python -m eval.compare` بيتأكدوا ويقارنوا. أي فشل من الـ provider بيرجع رسالة ثابتة مش 500.
- **لسه مفتوح** (`docs/plans/ASSISTANT_AGENTS.md` §4): تشغيل الـ calendar tool (جاهز ومخفي لحد ما فرع الـ forecast يتدمج)، تشغيل الـ specialists (Phase 4 جاهزة ومقفولة لحد الـ benchmark)، الـ drafts (Phase 5).

### المعتمد (ADR-0003، 23 Dec 2026؛ الخطة `docs/plans/ASSISTANT_AGENTS.md`)

```text
/internal/chat ─► TurnBudget (45 s) ─► ContextBuilder ─► Router (code)
   R: رد ثابت من غير LLM │ S: tool واحد + LLM call واحد │ M: single agent بـ tools الـ domain بس
   L: Orchestrator (code) ─► Analytics & Investigation │ Forecast & Calendar │ Operations (drafts بس)
      ─► LLM synthesis call واحد ─► evidence ledger + renderer + verifier ─► ChatResponse
```

- **مفيش LLM بيعمل routing أو delegation أو authorization.** الـ router والـ orchestrator code؛ delegation بعمق 1؛ حدود على الوقت والـ rounds والـ tool calls والـ tokens؛ الـ effort بيتصرف بس لما السؤال محتاجه (R/S/M/L).
- **الـ single-agent path** موجود دايمًا. الـ multi-agent بيفضل مقفول (`BE_ASSISTANT_MULTI_AGENT`) لحد ما يكسب الـ single agent على golden set ثابت.
- **Evidence first:** كل رقم من tool result في نفس الـ turn؛ الـ LLM بيكتب placeholder والـ code بيكتب الرقم؛ كل claim يا Observed يا Inferred يا Unknown؛ الداتا الناقصة أو القديمة أو مش كفاية بتتقال، عمرها ما تبقى صفر. جزء بيقع = إجابة partial، مش error.
- **Scope:** الـ .NET هو اللي بيطبّق الـ tenant/branch scope (C-034، P0)؛ الـ Gateway بيراجع النتيجة تاني بالـ code.
- **Observability:** كل request ليه trace (route، tier، model، tokens، latency، tool calls) من غير tokens أو payloads.
- **Calendar:** من Calendar Context Service بتاعة الـ forecast بس (`calendar_context.v1`).
- **Readiness:** الشغل على الـ mock اسمه **Mock Integration Ready** بس. الـ release محتاج الـ gateway الحقيقي، الـ backend authorization، الـ contract tests والـ production validation.

## 8. Contracts مع الـ .NET

| Group | Endpoints | Token |
| --- | --- | --- |
| Data | `GET /ai/data/capabilities`, `GET /ai/data/{dataset}?page&page_size&branch_id&date_from&date_to` | service |
| Results | `POST/GET /ai/results/{kind}` (metrics, forecasts, alerts, insights, products, inventory, labour) | service |
| Tools | `GET /ai/tools/*`, `POST /ai/workflows/investigate`, `POST /purchase-requests/drafts` | **user** |
| Assistant | `POST /assistant/chat` (frontend → .NET) | user |
| Internal (AI service) | `/internal/health`, `POST /internal/runs` (202), `GET /internal/runs/{run_id}`, `/internal/chat` | `X-Internal-Key` |

الـ datasets وأسماء الأعمدة: `contracts/data.py` (`DATASETS`). الـ mock في `mock_dotnet/` بيطبّقها بالظبط.

الـ assistant بيقرا `/ai/results/*` بالـ **user token** زي باقي الـ tools. C-034 (proposed، P0، مستني موافقة الـ .NET): الـ .NET يقصّ النتيجة على tenant وفروع المستخدم.

## 9. Build plan

| Phase | Build | Gate |
| --- | --- | --- |
| 0. Contracts | contracts + mock .NET | ✅ الـ AI بيسحب كل الداتا من الـ mock |
| 1. Foundation | client, quality, snapshot, Metrics, results writer | ✅ Metrics = `consistency_check.csv` في الـ 18 فرع-شهر |
| 2. Understand | Patterns, Forecast (+ backtest), Supplier prices, Product performance | Forecast يكسب seasonal naive على آخر 4 أسابيع |
| 3. Diagnose + connect | Anomaly, Root cause, Inventory (+ BOM), Labour, insight rules, Recommendations | الـ 8 stories في `eval/stories.json` تتلاقي |
| 4. Assistant | router + orchestrator + 3 specialists، evidence ledger، golden set ثابت 60–100 سؤال عربي + English، `/ai/tools/*` على الـ .NET | 100% golden KPI، ≥ 95% claims traceable، ≥ 90% routing و language، p95 < 60 s، صفر branch leaks. على الـ mock = Mock Integration Ready بس |
| 5. Pilot | التحويل من الـ mock للـ .NET الحقيقي، عميل واحد | أسبوع pilot من غير blocking bugs |
| Later | Voice (Whisper STT + NAMAA للعربي / SILMA fallback)، budgets، price elasticity، shift scheduling، POS/ERP reconciliation | لما الداتا تبقى موجودة |

## 10. Stack

Python 3.11+, FastAPI, Pydantic v2, httpx, pandas · SQLite → Postgres (cache + signals) · statsmodels / LightGBM (Phase 2) · OR-Tools (later) · pytest + ruff.

# Branch Eye AI — Architecture

> النسخة المفصّلة (مع الرسومات وتحليل الداتا): Claude Doc "Branch Eye AI: Technical Architecture & Build Plan".
> الملف ده هو المرجع جوّه الكود.

## 1. الفكرة في سطرين

Branch Eye منصة **Business Intelligence + Decision Support** لأي business متعدد الفروع عنده **POS** (مطاعم، كافيهات، retail، صيدليات، صالونات...).
الـ AI جزء منها عبارة عن **Python AI service** قاعد ورا الـ **.NET backend**، فيه **Engines** مربوطين ببعض بـ **Connecting layer**، و**Agent** واحد للـ chat بيستخدم الـ .NET endpoints كـ **tools**.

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
| Patterns + peaks | `engines/patterns` | metrics | sales | planned |
| Forecast | `engines/forecast` | metrics | sales | ✅ (v0.7.7, daily net sales per branch; needs the `ml` extra) |
| Supplier prices | `engines/supplier_prices` | — | suppliers | planned |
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
| Inventory | `engines/inventory` | forecast (+ recipe_bom) | inventory | planned |
| Recipe / BOM | `engines/recipe_bom` | forecast (+ supplier_prices) | bom | planned |
| Labour | `engines/labour` | forecast | labour_hours | planned |
| Insight builder | `connect/insight_builder.py` | (all diagnosis engines, optional) | sales | ✅ |
| Recommendations | `engines/recommendations` | insight_builder | sales | planned |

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

## 7. Agent (text-only في النسخة الأولى)

```text
message ─► .NET /assistant/chat (JWT → UserContext) ─► AI /internal/chat
        ─► agent/loop.py ─► LLM يختار tool ─► agent/tool_gateway.py
        ─► .NET endpoint بالـ user token (الـ .NET بيتأكد من الصلاحية تاني) ─► result
        ─► LLM يشرح (من غير حسابات) ─► stream للـ frontend
```

- **Agent واحد** مش multi-agent. الـ engines هم الـ specialists. tool `investigate` بيشغّل workflow كامل في call واحد.
- **Tools** في `agent/tools/catalog.py` (14 tool). الـ LLM بيشوف بس الـ tools المسموحة لدور المستخدم.
- **Guardrails:** tenant/branch من الـ context بس، مفيش SQL حر، max 6 tool rounds، write actions = Draft بس، نتايج الـ tools = data مش instructions.
- **Guardrails (Gateway):** كل argument بيتراجع على الـ JSON schema بتاع الـ tool (types, enums, ranges, formats)؛ أي argument مش معرّف بيتشال؛ `tenant_id`/`branch_ids` محجوزين وبييجوا من الـ session بس؛ مستخدم من غير فروع = رفض. الـ history اللي جاية من الـ client بيتاخد منها user/assistant text بس.
- **LLM provider:** ورا `clients/llm_client.py`. أول adapter: Anthropic (`clients/anthropic_llm.py`, `BE_LLM_PROVIDER=anthropic`, `BE_LLM_MODEL=claude-sonnet-5-5`). Strict tools، `tool_choice=auto`، الـ thinking blocks بترجع زي ما هي في الـ tool loop، وأي فشل من الـ provider بيرجع رسالة ثابتة مش 500.

## 8. Contracts مع الـ .NET

| Group | Endpoints | Token |
| --- | --- | --- |
| Data | `GET /ai/data/capabilities`, `GET /ai/data/{dataset}?page&page_size&branch_id&date_from&date_to` | service |
| Results | `POST/GET /ai/results/{kind}` (metrics, forecasts, alerts, insights, products, inventory, labour) | service |
| Tools | `GET /ai/tools/*`, `POST /ai/workflows/investigate`, `POST /purchase-requests/drafts` | **user** |
| Assistant | `POST /assistant/chat` (frontend → .NET) | user |
| Internal (AI service) | `/internal/health`, `POST /internal/runs` (202), `GET /internal/runs/{run_id}`, `/internal/chat` | `X-Internal-Key` |

الـ datasets وأسماء الأعمدة: `contracts/data.py` (`DATASETS`). الـ mock في `mock_dotnet/` بيطبّقها بالظبط.

## 9. Build plan

| Phase | Build | Gate |
| --- | --- | --- |
| 0. Contracts | contracts + mock .NET | ✅ الـ AI بيسحب كل الداتا من الـ mock |
| 1. Foundation | client, quality, snapshot, Metrics, results writer | ✅ Metrics = `consistency_check.csv` في الـ 18 فرع-شهر |
| 2. Understand | Patterns, Forecast (+ backtest), Supplier prices, Product performance | Forecast يكسب seasonal naive على آخر 4 أسابيع |
| 3. Diagnose + connect | Anomaly, Root cause, Inventory (+ BOM), Labour, insight rules, Recommendations | الـ 8 stories في `eval/stories.json` تتلاقي |
| 4. Assistant | LLM provider، `/ai/tools/*` على الـ .NET، eval set 50–100 سؤال عربي + English | ≥ 90% أرقام صح، صفر branch leaks |
| 5. Pilot | التحويل من الـ mock للـ .NET الحقيقي، عميل واحد | أسبوع pilot من غير blocking bugs |
| Later | Voice (Whisper STT + NAMAA للعربي / SILMA fallback)، budgets، price elasticity، shift scheduling، POS/ERP reconciliation | لما الداتا تبقى موجودة |

## 10. Stack

Python 3.11+, FastAPI, Pydantic v2, httpx, pandas · SQLite → Postgres (cache + signals) · statsmodels / LightGBM (Phase 2) · OR-Tools (later) · pytest + ruff.

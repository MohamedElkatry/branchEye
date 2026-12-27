# Branch Eye AI — Starter Project

ده الـ **AI service** بتاع Branch Eye: خدمة Python (FastAPI) بتقعد ورا الـ **.NET backend**.
الـ .NET هو صاحب الداتا والـ Auth والصلاحيات، والـ AI service بياخد كل حاجة من الـ .NET كـ **endpoints** وبيرجّع النتايج كـ endpoints برضه.

> المعمارية كاملة في [`ARCHITECTURE.md`](ARCHITECTURE.md). اقراها الأول.

## الحالة دلوقتي

| الجزء | الحالة |
| --- | --- |
| Phase 0: Contracts + Mock .NET server | ✅ شغّال |
| Phase 1: Data client + Quality gate + Snapshot + **Metrics Engine** | ✅ شغّال ومتطابق مع `consistency_check.csv` (18 فرع-شهر) |
| Connecting layer: Orchestrator + Signal Store + Insight Builder | ✅ شغّال (فيه rule مثال للـ bakery waste story) |
| Assistant (chat) | ✅ الـ Gateway بيتحقق من كل argument والـ tenant/branch من الـ session بس، والأرقام بيكتبها الـ code من نتايج الـ tools (Mock Integration Ready على الأكتر). الموديل self-hosted على Ollama، وبيتغير بإعداد واحد (`python -m tools.models list`، `docs/LOCAL_MODELS.md`)؛ Claude اختياري ومقفول. لسه: قياس Qwen. |
| باقي الـ Engines (forecast, anomaly, root cause, ...) | 🟡 Skeletons جاهزة وجوّه كل واحد خطة التنفيذ خطوة بخطوة |
| Voice | ⏸️ مؤجل. النسخة الأولى text-only chat |

## التشغيل

```bash
# الـ dependencies من uv.lock بس (ADR-0001). الـ ml extra لازم: من غيره الـ forecast مش هيشتغل.
uv venv -p 3.12 .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
uv sync --locked --extra dev --extra ml
# اختياري محليًا: Chronos-3 و TiRex-2 (BE_FORECAST_FOUNDATION=1)، torch على الـ CPU. الـ image فيها الـ extra
# والأوزان جاهزة من وقت الـ build (HF_HUB_OFFLINE=1: مفيش اتصال بـ Hugging Face في الـ production)
# uv sync --locked --extra dev --extra ml --extra foundation
cp .env.example .env

# 1) شغّل التجربة الكاملة من غير أي servers (Mock .NET جوّه نفس الـ process)
python -m scripts.run_metrics

# 2) الـ tests (من غير ملفات Kaggle بتوع Rossmann بيتعمل لهم skip، زي الـ CI؛ ومن غير ملفات coffee_chain الـ mock بيستخدم بديل synthetic في الكود: tests/synthetic_coffee_chain.py)
pytest
ruff check . && ruff format --check . && mypy      # نفس الـ CI

# 3) لو عايز تشغّل الـ servers فعلًا
uvicorn mock_dotnet.main:app --port 8001 --reload     # Mock .NET على http://localhost:8001/docs
uvicorn app.main:app --port 8000 --reload             # AI service على http://localhost:8000/docs
```

تجربة تشغيل الـ engines عن طريق الـ AI service (والـ mock شغّال):

```bash
# كل run لـ tenant واحد بالـ token بتاعه (الـ mock فيه 2 tenants: demo-coffee-chain و demo-multi-pos)
curl -X POST localhost:8000/internal/runs -H "X-Internal-Key: dev-internal-key" \
     -H "Content-Type: application/json" \
     -d '{"tenant_id": "demo-coffee-chain", "service_token": "dev-service-token", "engines": ["metrics"], "publish": true}'
# بيرجع 202 فورًا ومعاه run_id و status_url (C-024)؛ الـ run بيتنفّذ في الخلفية، run واحد في الوقت
curl "localhost:8000/internal/runs/<run_id>?tenant_id=demo-coffee-chain" -H "X-Internal-Key: dev-internal-key"
curl localhost:8001/ai/results/metrics -H "Authorization: Bearer dev-service-token" | head -c 500
```

## Datasets (not in git)

This repo is public, so no data is committed (`ai/.gitignore`). Put each dataset at the path below on your own
machine; the code and tests read them from there. Never commit client data, Kaggle files or model weights.

| Path | What | Where to get it |
|---|---|---|
| `ai/datasets/coffee_chain/` | dev tenant `demo-coffee-chain` (3 New York coffee shops, Jan-Jun 2023, USD) used by `mock_dotnet` and most tests | Sales: "Coffee Shop Sales" by Maven Analytics (Maven Analytics data playground / Kaggle), unmodified; check its licence before showing it outside the team. The other 12 tables and `consistency_check.csv` were generated to match the sales and are not public: ask Mohamed for a copy. |
| `ai/data/calendars/*.csv` | Saudi calendar tables | `sa_month_starts.csv`: `python -m data.calendar` (Umm al-Qura via `hijridate`). `sa_overrides.csv`, `sa_school_holidays.csv`, `sa_riyadh_season.csv`: official announcements, each row cites its source (`data/calendars/README.md`); ask Mohamed for the current copies. |
| `ai/datasets/rossmann/` | Rossmann research benchmark (`rossmann-token`) | Kaggle competition "rossmann-store-sales" (accept its rules; redistribution is forbidden). Without it 20 tests skip. |
| `ai/data/external/sandwich/`, `ai/data/external/recruit/` | public forecast benchmarks | Sources, licences and sha256 in `ai/data/external/SOURCES.md` (Mendeley Data CC BY 4.0; Kaggle "recruit-restaurant-visitor-forecasting", internal evaluation only). |
| `ai/datasets/client_demo/` | the client's synthetic demo | from the client only; never commit. |

Model weights (Chronos-3, TiRex-2) are not data in the repo either: `scripts/fetch_foundation_weights.py` downloads
the pinned revisions during the Docker build.

## شكل الفولدرات

```text
brancheye-ai/
├── app/                 # FastAPI: /internal/health, /internal/runs, /internal/chat (الـ .NET بس هو اللي بيكلّمها)
├── contracts/           # Pydantic contracts: data, signals, results, tools  ← اتفق عليها مع فريق الـ .NET
├── clients/
│   ├── dotnet_client.py # الطريق الوحيد للداتا: /ai/data, /ai/results, /ai/tools
│   └── llm_client.py    # LLM interface (أي provider)
├── data/                # quality gate + snapshots (cache تقدر تمسحه وتبنيه تاني من الـ .NET)
│   └── calendar.py      # التقويم السعودي (هجري أم القرى، رمضان، العيدين، الويك إند لكل بلد، يوم الراتب): docs/CALENDAR.md
├── engines/             # كل engine في فولدر: metrics و forecast (جاهزين) + 9 skeletons
├── connect/             # Connecting layer: orchestrator, signal_store, insight_builder
├── agent/               # agent loop, tool_gateway, tools/catalog.py, prompts (ar / en)
├── mock_dotnet/         # Fake .NET بيقدّم الـ CSVs بنفس الـ contracts
├── datasets/coffee_chain/  # الداتا + consistency_check.csv
├── eval/stories.json    # الـ 8 stories اللي في الداتا = test cases للـ engines
├── scripts/run_metrics.py
└── tests/
```

## هتبدأ منين؟ (الترتيب)

1. **ابعت `contracts/data.py` لفريق الـ .NET** واتفقوا على الـ endpoints والأسماء. ده أهم قرار، لأن كل حاجة بعده مبنية عليه.
2. **Patterns + Forecast** (`engines/patterns`, `engines/forecast`): ابدأ بـ seasonal naive + backtest على آخر 4 أسابيع، وبعدها ETS/LightGBM لو بيكسب الـ baseline.
3. **Supplier prices** (أسهل engine بعد الـ metrics): لازم يلاقي الـ 5 price changes اللي في `eval/stories.json`.
4. **Anomaly + Root cause**: لازم يلاقوا bakery waste في Hell's Kitchen في يونيو، ويربطوا زيادة الـ cost بالحليب في مارس.
5. **Product performance** بعدين **Inventory** (+ `recipe_bom` للـ F&B بس) بعدين **Labour**.
6. **Recommendations**، وبعدين اربط الـ **Agent** بـ LLM provider حقيقي.

كل engine فيه في أول الملف خطة التنفيذ بالخطوات، وطريقة الاختبار بتاعته.

## قواعد المشروع (مهمة)

- **الأرقام من الـ Engines بس.** الـ LLM بيشرح، مش بيحسب.
- **الـ AI service عمره ما يكلّم الـ database مباشرة.** كل حاجة عن طريق `clients/dotnet_client.py`.
- **Industry-agnostic:** الـ Core شغّال لأي business عنده POS. حاجات المطاعم (recipes/BOM، menu engineering) modules اختيارية بتشتغل حسب `capabilities`.
- **أي model لازم يكسب الـ baseline في backtest** قبل ما يتستخدم.
- **الـ branch scope والـ tenant بييجوا من الـ .NET context**، مش من كلام المستخدم ولا من الـ LLM.
- كل engine بيكتب **Signals** بنفس الشكل في الـ Signal Store، ومفيش engine بينادي engine تاني مباشرة.

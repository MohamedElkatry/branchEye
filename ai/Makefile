.PHONY: install mock api metrics test data contracts notebooks assistant-model assistant-benchmark

install:
	uv sync --locked --extra dev --extra ml

# Phase 0: the fake .NET backend that serves the CSV dataset with the agreed contracts
mock:
	uvicorn mock_dotnet.main:app --port 8001 --reload

# The AI service itself
api:
	uvicorn app.main:app --port 8000 --reload

# Phase 1: pull data from the mock, run the Metrics engine, compare with consistency_check.csv
metrics:
	python -m scripts.run_metrics

test:
	pytest

# Clean + validate the Coffee Chain CSVs and write engine-ready parquet to datasets/coffee_chain/processed/
data:
	cd notebooks && jupyter nbconvert --to notebook --execute --inplace 01_data_engineering.ipynb

# Regenerate docs/dotnet/DATA_CONTRACTS.md + contracts.schema.json from contracts/ (send to the .NET team)
contracts:
	python -m scripts.export_contracts

# Engine notebooks 02-07, in order (each writes to notebooks/outputs/ for the next). Needs: uv sync --locked --extra ml --extra notebooks
notebooks:
	cd notebooks && for nb in 02_patterns 03_forecast 04_anomaly 05_supplier_prices_root_cause \
		06_inventory_recommendations 07_assistant_agent; do \
		jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=1200 $$nb.ipynb || exit 1; done

# The assistant on the real model (macOS, plugged in). The model download is its own step and is never started by the
# benchmark: Mohamed decides when (about 13 GB; `caffeinate` keeps the Mac awake, a stopped pull resumes when run again).
QWEN = hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q3_K_XL
assistant-model:
	caffeinate -ims ollama pull $(QWEN)

# Checks the model is installed (else says to run assistant-model first), then runs the 93 golden cases twice and prints
# whether the specialists may be turned on. Safe to stop and run again. Start Ollama with OLLAMA_CONTEXT_LENGTH=16384.
assistant-benchmark:
	@ollama list | grep -q "Qwen3.8-27B" || { echo "Qwen is not installed: run 'make assistant-model' first (about 13 GB)"; exit 1; }
	python -m tools.models test qwen-local
	caffeinate -ims python -m eval.benchmark --profile qwen-local

# Merging this branch with the forecast branch

Checked 23 Dec 2026 against `fix/pre-launch-hardening` at `a4a8be2`, in a scratch clone.

**First check that branch has not moved** in the files the patch replaces: `git diff a4a8be2 ai/main --
ai/clients/dotnet_client.py ai/app/main.py` must be empty. If it is not, redo those files by hand: the patch replaces
them whole, so it would silently drop newer work there. (It happened once already, the same evening.)

**Conflicts:** `CHANGELOG.md`, `ARCHITECTURE.md` and `docs/dotnet/CONTRACTS_CHANGELOG.md` (both sides added text: keep both),
`app/main.py` and `clients/dotnet_client.py` (resolved in the patch).

After the forecast branch is in `ai/main`, from the repository root on `feat/assistant-agents`:

    git merge ai/main                        # stops on the five conflicts
    git checkout --ours ai/app/main.py ai/clients/dotnet_client.py
    git apply ai/docs/plans/merge/forecast-merge.patch
    # the three .md files: keep both sides, delete the markers
    cd ai && python -m scripts.export_contracts && ruff check . && mypy && pytest

What the patch does, and why it is not just "take one side":

- `dotnet_client.py`: their request function, connection closing and duplicate-result protection, plus our time limits, `Idempotency-Key` and
  error `kind`. **Taking their side alone gives no conflict marker later but loses "timed out" vs "unreachable"**, which
  decides whether a purchase draft "may have been created".
- `main.py`: their constant-time key check and closed connections, plus our model registry, streaming and fallback reply.
- Turns the calendar tool on with the real service (`data/calendar_context.py`). The stub stays for the tests.

Not covered: "is the branch open?" stays unknown until .NET sends the C-016 fields and `BranchFacts` is filled from them.

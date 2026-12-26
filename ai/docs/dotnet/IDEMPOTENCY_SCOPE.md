# Idempotency scope for result and action POSTs (note for the .NET integration team, 26 Dec 2026)

Written on `feat/assistant-agents-rebased`. It adds to, and does not change, C-022 (results) and C-033 (purchase-request
drafts) in `CONTRACTS_CHANGELOG.md`.

## Rule

.NET must scope idempotency **server-side** by `(tenant_id, result_kind, idempotency_key)`:

- `tenant_id` is the tenant of the authenticated call (the token and `X-Tenant-Id` it matches), never a value read from
  the key or taken from the body.
- `result_kind` is the `{kind}` of `POST /ai/results/{kind}`. For drafts (C-033) the kind is the endpoint,
  `purchase-requests/drafts`.
- The AI service does **not** put the tenant into the `Idempotency-Key` string and .NET must not rely on it doing so.
  Today the key is `sha256(kind + canonical payload)[:32]` for results (C-022) and `sha256(tenant, user, conversation,
  message, arguments)` for drafts (C-033); several result kinds carry the tenant inside the payload and some do not.

## Behaviour

| Request | Answer |
|---|---|
| new `(tenant, kind, key)` | store the payload, 200 `stored: true` |
| same scope, same key, **same payload** | a repeat: 200 with the first answer (`stored: false`, `duplicate: true`), nothing stored again |
| same scope, same key, **different payload** | **409 Conflict**, nothing stored |
| same key, **another tenant** | a different scope: accepted and stored for that tenant |
| same key, **another result kind** | a different scope: accepted |
| no key | no deduplication (the AI service always sends one) |

"Same payload" means equal content after canonical JSON (keys sorted); keep a digest of the first payload with the key.
Keep keys for at least 24 h (C-033). A 409 is never retried by the AI service (it is not in its retry list: only a
request that never left, 408, 429 and 503 are).

## Reference implementation and tests

The assistant branch's mock .NET (`ai/mock_dotnet/main.py`, `post_result`) does exactly this, and
`ai/tests/test_result_idempotency_scope.py` fixes it: repeat stored once; same key and another payload in one scope is
409 and not stored; same key in another tenant or another kind is accepted; no key is not deduplicated.

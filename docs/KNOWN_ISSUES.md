# Known Issues Register (Phase 1)

All confirmed issues below are covered by strict regression tests (`@pytest.mark.xfail(strict=True, ...)`) so they cannot be hidden and unexpected passes will immediately flag when later phases fix them.

---

### TG-001
- **Title:** New budget ignored during quantity editing
- **Priority:** P1 (High)
- **Affected files:** `agent.py` (`plan()` `edit` branch)
- **Reproduction steps:** Profile `{diet: "veg", allergens: [], city: "Bengaluru", budget: 1000}`. Send `"Order paneer"`, then `"Make it two under ₹100"`.
- **Expected behaviour:** Enforce new ₹100 limit, reject quantity change, preserve 1-item cart, do not preview violating cart.
- **Actual behaviour:** Previews `2 × Chilli Paneer` costing `₹818`.
- **Root cause:** `edit` branch executes `add_to_cart(..., max_total=old.get("cap"))` before parsing constraints from the current message.
- **Proposed fix:** Extract and merge constraints via centralized `constraints.py` prior to every edit branch.
- **Assigned development phase:** Phase 4 & Phase 6
- **Associated regression test:** `tests/test_multiturn.py::test_01_quantity_edit_respects_new_budget`
- **Current status:** **RESOLVED (Phase 4)** — `tests/test_multiturn.py::test_01_quantity_edit_respects_new_budget` now passes strictly without `xfail`.

### TG-002
- **Title:** New allergen exclusion ignored during quantity editing
- **Priority:** P0 (Critical)
- **Affected files:** `agent.py` (`plan()` `edit` branch)
- **Reproduction steps:** Profile `{diet: "veg", allergens: [], city: "Bengaluru", budget: 1000}`. Send `"Order paneer"`, then `"Make it two without dairy"`.
- **Expected behaviour:** Detect newly declared `dairy` exclusion, block modification, invalidate incompatible preview, offer alternative or clarify.
- **Actual behaviour:** Previews `2 × Chilli Paneer` containing `["dairy", "soy"]`.
- **Root cause:** `edit` branch returns early before `ALLERGEN_PATTERNS` extraction and cart re-validation.
- **Proposed fix:** Parse new exclusions pre-branch in `constraints.py` and re-validate cart lines in `guardrails.py`.
- **Assigned development phase:** Phase 4 & Phase 6
- **Associated regression test:** `tests/test_multiturn.py::test_02_quantity_edit_respects_new_dairy_allergy`
- **Current status:** **RESOLVED (Phase 4)** — `tests/test_multiturn.py::test_02_quantity_edit_respects_new_dairy_allergy` now passes strictly without `xfail`.

### TG-003
- **Title:** New budget ignored during add-one-more operation
- **Priority:** P1 (High)
- **Affected files:** `agent.py` (`plan()` `one more` branch)
- **Reproduction steps:** Profile `{diet: "veg", allergens: [], city: "Bengaluru", budget: 1000}`. Send `"Order paneer"`, then `"Add one more under ₹100"`.
- **Expected behaviour:** Reject increment (`₹818 > ₹100`) and preserve original cart.
- **Actual behaviour:** Previews `2 × Chilli Paneer` costing `₹818`.
- **Root cause:** `one more` branch passes stale `old.get("cap")` without parsing the new message's budget.
- **Proposed fix:** Route `one more` through unified `constraints.py` pre-branch extraction.
- **Assigned development phase:** Phase 4 & Phase 6
- **Associated regression test:** `tests/test_multiturn.py::test_03_add_one_more_respects_new_budget`
- **Current status:** **RESOLVED (Phase 4)** — `tests/test_multiturn.py::test_03_add_one_more_respects_new_budget` now passes strictly without `xfail`.

### TG-004
- **Title:** Incomplete conversational context in LLM mode & natural follow-ups
- **Priority:** P1 (High)
- **Affected files:** `agent.py` (`_run_llm()`, `plan()`), `db.py` (no `conversations` table)
- **Reproduction steps:** Inspect `_run_llm()` (`messages = [system, user]` only); send `"Order paneer"` then `"yes, but make it two"` or `"something cheaper"`.
- **Expected behaviour:** Retain recent turns, active restrictions, cart, and suggestions across turns.
- **Actual behaviour:** LLM receives zero prior turns; deterministic planner misparses `"yes, but make it two"` and `"something cheaper"`.
- **Root cause:** No persistent conversation history or structured context builder.
- **Proposed fix:** Add `conversation.py` + `conversations`/`conversation_messages` tables and inject sliding context into LLM/controller.
- **Assigned development phase:** Phase 2 & Phase 6
- **Associated regression test:** `tests/test_multiturn.py::test_16_yes_but_make_it_two`, `tests/test_conversation_persistence.py`
- **Current status:** **FULLY RESOLVED (Phase 6)** — persistent `conversations`/`conversation_messages`/`agent_executions` tables (Alembic `0002_phase6_conversations`), bounded history injection into LLM context, conditional confirmation gate, reference resolution, and clarification resumption are all verified.

### TG-005
- **Title:** Duplicate cart mutation after mid-turn LLM timeout fallback
- **Priority:** P1 (High)
- **Affected files:** `agent.py` (`_run_llm()`, `stream()`)
- **Reproduction steps:** Mock LLM returning `add_to_cart(D0001, 1)` followed by `httpx.TimeoutException`. Let fallback `plan()` run.
- **Expected behaviour:** Reconcile cart state without repeating mutation (`total_qty == 1`).
- **Actual behaviour:** Fallback executes `add_to_cart(D0018, 1)` → cart has 2 items (`total_qty == 2`).
- **Root cause:** No per-turn `mutated_cart` tracking when `_run_llm()` returns `None`.
- **Proposed fix:** Track `mutated_cart` flag; reconcile via `view_cart` + `preview_order` instead of replaying `plan()`.
- **Assigned development phase:** Phase 6
- **Associated regression test:** `tests/test_multiturn.py::test_24_and_25_llm_failure_after_mutation_must_not_duplicate`
- **Current status:** **SAFETY PORTION RESOLVED (Phase 4)** — `turn_state` tracking + `reconcile_after_llm_failure()` prevent fallback mutation replay (`total_qty == 1`, `add_to_cart` called once).

### TG-006
- **Title:** Missing participant ownership check on group item deletion
- **Priority:** P2 (Medium)
- **Affected files:** `main.py` (`AuthMiddleware`, `api_remove_group_item()`), `commerce.py` (`remove_group_item()`), `db.py` (`GroupOrderItemRow`)
- **Reproduction steps:** Alice adds `D0001` to a group order. Unauthenticated Bob sends `DELETE /api/group/{gid}/items/{item_id}`.
- **Expected behaviour:** Reject with HTTP `401`/`403` unless caller is host or owns participant token.
- **Actual behaviour:** Returns HTTP `200` and deletes Alice's item.
- **Root cause:** Public group middleware exemption + no `participant_token_hash` column.
- **Proposed fix:** Issue participant secret on add, store SHA-256 hash, require matching token or host bearer on `DELETE`.
- **Assigned development phase:** Phase 2 & Phase 8
- **Associated regression test:** `tests/test_group_orders.py::test_participant_cannot_remove_another_participants_item`, `tests/test_group_collaboration.py`
- **Current status:** **RESOLVED (Phase 8)** — `group_participants` SHA-256 credentials + `_authorize_group_item_actor()` strictly return `401` (unauthenticated) and `403` (wrong participant/non-host); strict `xfail` removed and passing.

### TG-007
- **Title:** Official & extended eval scripts cover single-turn requests only
- **Priority:** P2 (Medium)
- **Affected files:** `evaluate.py`, `evals_extended.json`
- **Reproduction steps:** Run `evaluate.py` — reports `0 violations` despite confirmed TG-001/002/003 defects.
- **Expected behaviour:** Evaluate multi-turn edits, allergy/budget overrides, and LLM failure safety.
- **Actual behaviour:** Single-turn only (aside from `yes` replies); brittle text-substring checks.
- **Root cause:** Historical eval design targeted only initial 13 distinct supplied texts.
- **Proposed fix:** Add `evals_multiturn.json` & multi-turn runner support in `evaluate.py`. *(Partially mitigated in Phase 1 by `tests/test_multiturn.py`.)*
- **Assigned development phase:** Phase 9
- **Associated regression test:** `evaluate.py --suite official|extended|multiturn|mcp|bonus|all`, `evaluations/feasibility.py`
- **Current status:** **RESOLVED (Phase 9)** — `evaluate.py` now runs single-turn, multi-turn, MCP judge, and bonus suites with P95 latency and independent dataset feasibility analysis.

### TG-008
- **Title:** Simulated word-by-word burst instead of real incremental LLM streaming
- **Priority:** P3 (Low)
- **Affected files:** `agent.py` (`stream()`, `_run_llm()`)
- **Reproduction steps:** Stream `POST /api/chat` and measure `delta` timestamps.
- **Expected behaviour:** True token-by-token streaming when LLM is enabled.
- **Actual behaviour:** All deltas emitted in a ~0.8 ms burst after full reply completes.
- **Root cause:** Non-streaming LLM HTTP call + post-hoc word loop.
- **Proposed fix:** Use OpenAI-compatible `stream: true` SSE parsing in Phase 7.
- **Assigned development phase:** Phase 7
- **Associated regression test:** Observed via SSE `delta` timing on `POST /api/chat` (baseline archived outside repository)
- **Current status:** CONFIRMED (open)

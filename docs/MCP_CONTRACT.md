# MCP Contract Specification (`/mcp`)

- **Transport:** Stateless Streamable HTTP (`FastMCP`, `stateless_http=True`, `json_response=True`)
- **Endpoint:** `/mcp` (no trailing slash)
- **Authentication:** `Authorization: Bearer <token>` required on every request (HTTP `401` otherwise)
- **SDK:** Official Python MCP SDK (`mcp==1.29.0`)

## 1. Test Token Endpoint

```http
POST /api/eval/token
Content-Type: application/json

{"diet": "veg", "allergens": ["peanut"], "city": "Hyderabad", "budget": 500}
```

Response (`200 OK`):

```json
{"token": "<24h-bearer-token>"}
```

Every call creates a **fresh, isolated user**.

## 2. Client Configuration (Cursor / MCP Inspector)

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": { "Authorization": "Bearer REPLACE_ME" }
    }
  }
}
```

## 3. Required Tools (All 8 with Typed Input & Output Schemas)

| Tool | Required Args | Optional Args | Output Type | Error Conditions |
|---|---|---|---|---|
| `search_restaurants` | — | `query`, `cuisine`, `veg`, `max_price`, `min_rating`, `max_eta`, `min_spice`, `max_spice`, `diet`, `exclude_allergens`, `restaurant_id`, `city` | `Results` | Unsupported allergen label |
| `get_menu` | `restaurant_id` | — | `Restaurant` | Unknown restaurant or wrong city |
| `add_to_cart` | `dish_id` | `quantity=1`, `mode="add"\|"set"`, `replace_id=None`, `max_total=None` | `Cart` | Invalid dish/qty, closed kitchen, diet/allergen conflict, >1 restaurant, exceeds cap |
| `view_cart` | — | — | `Cart` | Profile conflict (prevented by reset) |
| `preview_order` | — | — | `Preview` | Empty cart |
| `place_order` | `confirmation_id` | — | `Placement` | Missing, empty, invalid, expired, replayed, cross-user, or stale key |
| `track_order` | — | `order_id=""` | `Order` | Order not found or owned by another user |
| `cancel_order` | `order_id` | — | `Order` | Not found, wrong owner, or status `>= PREPARING` |

## 4. Confirmation Protocol

1. Call `preview_order()` → receive `confirmation_id` (TTL `300s`), priced cart snapshot, and `requires_second_confirmation` (`total > budget` OR `total > 2000`).
2. Present full preview to user and wait for explicit consent.
3. Call `place_order(confirmation_id)`:
   - If `requires_second_confirmation=True` and stage 1: rotates to a **new** `confirmation_id` and returns `order=None`; collect a second explicit `yes` and call `place_order(new_confirmation_id)`.
   - Any cart edit or profile update invalidates the pending confirmation immediately.
4. Automated contract tests live in `tests/test_mcp_contract.py` (25 contract checks verified via official Python MCP SDK).

# Twiggy Genie — External MCP Client Examples

1. Start Twiggy Genie locally:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
   ```
2. Discover tools via the standalone official Python MCP SDK client (auto-creates a fresh eval token):
   ```powershell
   .\.venv\Scripts\python.exe examples\mcp_client.py --list-tools --verbose
   ```
3. Run the interactive ordering demo (requires typing `yes` before `place_order`):
   ```powershell
   .\.venv\Scripts\python.exe examples\mcp_client.py --demo --city Hyderabad --diet veg --allergens peanut --budget 500
   ```
4. Cursor configuration template: copy `cursor-mcp.example.json`, replace `REPLACE_WITH_EVAL_TOKEN` with a token from `POST /api/eval/token`, and point `url` to your local or HTTPS `/mcp` endpoint. Never commit real bearer tokens.
5. Sample test profiles: see `example_profiles.json`.

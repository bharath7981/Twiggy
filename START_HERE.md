# Twiggy Genie on Windows

1. Stop the old server with Ctrl+C. Extract this ZIP into a new folder. Keep the original folder for its database and settings.
2. Open the extracted folder containing main.py. Double-click start.bat. The first run creates a Python environment and installs dependencies using the internet. Use Python 3.11 or 3.12.
3. Open http://127.0.0.1:8000 in a private browser window. Create a test account with Hyderabad as the city and leave coordinates blank to use the city centre. Select your dietary restrictions in the profile.
4. No API key is needed. For optional settings, copy .env.example to .env. Keep keys private.

If port 8000 is busy, run these commands in PowerShell from this folder.

~~~powershell
$env:PORT="8001"
.\start.bat
~~~

Then open http://127.0.0.1:8001.

## Replay the conversation

- “I want vegetarian food under ₹500 delivered within 30 minutes. I am allergic to peanuts.” Browse matching catalogue items without adding one.
- “Add the cheapest matching item to my cart.” Check the price and ETA in the preview.
- “Suggest me a spicy vegetarian meal under ₹300 in Hyderabad.” Suggestions are standalone alternatives. The cart stays unchanged.
- “Show my cart and total amount before placing the order.” This only reads the cart.
- “Actually, change my budget to ₹250 and suggest something else.” The new limit applies immediately. An over-budget cart cannot be checked out.
- “Replace with the first one.” With a single cart line this switches the entire line to one serving of the chosen alternative. Review the preview before confirming.

A later request with a higher ceiling keeps the stricter spending limit until you explicitly change the budget. To reset a test session, type “clear cart”. This removes all items and conversational filters. Profile restrictions stay active.

The demo uses catalogue labels. Missing peanut labels cannot verify kitchen cross-contact or real-world allergy safety.

## Verification

The regression tests start a local API server and exercise chat through MCP with an isolated SQLite database. Run the following in a second PowerShell window.

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest tests/test_genie_chat_replay.py -q -s
~~~

The existing phase reports describe older builds. The source package excludes the previous virtual environment, database, local secrets, caches and generated source dump.

## Submission demo checks

- In the demo account, send “order dosa”. Expand and collapse the MCP trace. Review the total before confirming.
- Immediately after placement, try “Cancel my unicorn noodles order” and “Cancel my order if it is late”. Both should leave the dosa order unchanged.
- Ask “Can I cancel my order?” during PLACED or ACCEPTED. Choose “Keep order” or explicitly confirm cancellation of that order. If preparation has started, the app must explain why it can no longer cancel.
- With a Delhi vegetarian profile excluding gluten, send “₹300 budget veg spicy meal”. Check the single portion and total at or below ₹300.
- See reports/submission for current results. Start the app in a new folder with its own database. Never publish your .env file.

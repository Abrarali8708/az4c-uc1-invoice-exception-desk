# How I used AI coding tools

**Tools used:** Claude (the claude.ai app, chat with a cloud workspace), and GitHub Copilot / Claude Code in this repository where they would run.

**What happened, honestly:** I received the brief with limited time left before the deadline. On my work laptop, company security software blocked both Claude Code (its API connection was refused) and GitHub sign-in for Copilot. As a result, most of this code was not produced inside a recorded tool. I used Claude in the claude.ai app instead: it read the brief, the AP policy, the schema and the samples, proposed the design, and wrote the code in its own workspace. I then copied the code into `code/`. Any recorded activity in this repository covers only the part done after that.

**What AI did:**
- Read the policy and data, and proposed the orchestrator plus 5 specialists, the tools, and the checker-with-retry design
- Wrote the Python modules in `app/`, the scoring function, README and diagram
- Found test invoices for every reason code by running over the data

**What I checked or decided myself:**
- Picked UC1 and agreed the design: deterministic tools, LLM agents whose answers are verified against the policy, and a fallback so a run always ends with a correct, saved decision
- Checked the 10 test cases by hand against the raw tables (for example INV-24058 price +3.0% vs PO, INV-20468 invoiced 150 vs received 149, INV-28774 bank changed 6 days before a ₹39.9 lakh invoice, INV-28126 `aja1042` vs paid `AJA-1042`)
- Ran `python -m app eval` on the samples and my tests
- Went through each module so I can explain and change it

No API keys are in the repository: they are read from `code/.env`, which is git-ignored.

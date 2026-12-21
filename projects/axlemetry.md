# Axlemetry

- **Repository:** https://github.com/Parthdhage/axlemetry
- **Demo:** https://axlemetry-baja-vehicle-calculation-made-easy.streamlit.app/ (sleeps when idle; wake it before showing it)
- **Attribution:** Software by Parth Dhage using collaboratively developed formulas. The app credits "Thorfin" as its creator.

**Problem.** Student and motorsport teams size batteries, motors and wiring with ad hoc spreadsheets that hide units and assumptions.

**Solution.** A Streamlit toolkit with unit-aware, linked calculators.

**Verified features.** 18 calculators; unit handling; linked results and charts; JSON export; input validation (tests covered 295 invalid scalar field cases).

**Architecture.** `app.py` (UI) → `calculations.py` (models) and `guardrails.py` (validation).

**Stack.** Python, Streamlit, Pint, Altair, Docker, GitHub Actions.

**Demonstrate.** Open the demo, choose "Try battery example", link a power result to energy required, download the JSON.

**Limitations.** The battery discharge model is exploratory (15 of 22 documented comparisons passed, per the author). Not independently validated; not for safety-critical design.

**Screenshots required.** Calculator card with a worked example; a linked chart.

**Improvements.** Add a licence; publish validation data with the results; keep the demo awake before meetings.

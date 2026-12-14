# Test fixtures

- `fli_one_way_ATH_BKK.json`: **real** fli 0.11.1 response (ATH->BKK, 2027-07-15, EUR),
  `FlightResult.model_dump(mode="json")`, captured 2026-12-14.
- `tp_prices_for_dates_ATH_BKK_2027-07.json`, `tp_month_matrix_ATH_BKK_2027-07.json`:
  **hand-written** from the documented Travelpayouts response format (no token was available).
  Replace with real responses: `python scripts/save_tp_fixtures.py` (needs TRAVELPAYOUTS_TOKEN).

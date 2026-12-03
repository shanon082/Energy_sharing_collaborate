# Admin-controlled VAT — 3 December 2026

Implemented locally. No hosted tariff or real transaction was changed.

## Admin workflow

Open **Admin → Tariffs → Edit → VAT (%)**, enter the percentage, and choose **Update Tariff**. New tariffs also expose the field; the list displays each saved percentage. Enter `20` for 20%, `7.50` for 7.5%, or `0` for no VAT. The API accepts 0–100 with at most two decimal places. Only the existing ADMIN role can save tariffs.

VAT belongs to the tariff schedule alongside the bands and service charge. New calculations use the active effective domestic schedule. A future schedule can carry a different VAT percentage and effective dates. Changing an inactive schedule does not replace the active schedule until activation.

`ElectricityTariff.vat_percent` is stored in the database and constrained to the valid range. Migration `0028_tariff_vat_percent` assigns existing schedules 18.00%, preserving their previous calculation. Subsequent changes require no source-code edit. The compatibility constant in `utils.billing` applies only to legacy calculations without a tariff; configured tariffs read the database value.

## Calculation

The shared backend engine calculates:

`VAT = round_half_even((energy cost + applicable service charge) × vat_percent / 100, 2)`

It finds the largest affordable energy allocation in 0.01 kWh steps and retains the exact unspent residual. Loan interest/fees remain separate from electricity VAT.

Synthetic example: UGX 1,000/kWh, service charge zero, amount UGX 10,000, identical eligibility/history:

| Saved VAT | Purchase and loan kWh | Energy UGX | VAT UGX | Billed UGX | Residual UGX |
| --- | --- | --- | --- | --- | --- |
| 0% | 10.00 | 10,000.00 | 0.00 | 10,000.00 | 0.00 |
| 7.50% | 9.30 | 9,300.00 | 697.50 | 9,997.50 | 2.50 |
| 18% | 8.47 | 8,470.00 | 1,524.60 | 9,994.60 | 5.40 |
| 20% | 8.33 | 8,330.00 | 1,666.00 | 9,996.00 | 4.00 |

Both customer clients display server quote values. A VAT edit changes the pricing fingerprint, so unused sandbox purchase/loan quotes require a fresh review. An already accepted pending sandbox payment retains its frozen VAT and settles using that snapshot. Core provider purchases record the configured VAT rate and amounts in their settlement receipt; their pricing occurs at settlement. This change does not retroactively rewrite settled receipts or historical allocations.

## Verification

- **76 sandbox tests passed**, including six new VAT tests covering exact purchase/loan/core-engine arithmetic at 0, 7.50, 18 and 20%, admin-only API updates, invalid inputs/database constraints, unused-quote invalidation and accepted-payment snapshot preservation. See `backend-tests.log`.
- **41 core regression tests completed**, with the same one pre-existing expected failure for completed-loan overdue handling. See `core-tests.log`.
- **Additional core VAT settlement test passed**: 20% admin VAT produces 8.33 kWh, UGX 1,666 VAT, UGX 9,996 billed and UGX 4 residual for a UGX 10,000 purchase at the synthetic flat rate. The persisted receipt and energy allocation match. See `core-vat-test.log`.
- **Actual Next admin browser checks passed at 390px and 1440px**, saving 20% and 0%, reloading each value, blocking blank/negative/over-100 values, with no horizontal overflow or browser runtime errors. See [results](web/results.json), [phone](web/390-editor.png) and [desktop](web/1440-editor.png).
- Migration/model consistency check passed: no missing migrations. See `migration-check.log`.
- Web TypeScript check passed. See `web-types.log`.

The admin browser check uses the actual Next route with a synthetic account and tariff API. Its optional local font fixture avoids Google Fonts network dependency and must never be set for deployment. Evidence is stored in `web/` and `core-vat-test.log`.

## Rollout

1. Deploy the changed backend source (listed in `backend/deploy/tariff-authority.files`) and apply `python manage.py migrate` using the target's normal private environment before restarting the backend or deploying the updated admin UI.
2. Deploy the admin web changes. Existing Android clients obtain VAT-inclusive prices from the same backend quote API; this change requires no client-side VAT constant or APK rebuild.
3. On the testing host, tariff writes remain disabled unless `HOSTED_TARIFF_ADMIN_ENABLED=true` is configured privately. The narrow flag does not bypass ADMIN authorization or enable other blocked writes.
4. Review the actual admin schedule and saved VAT, then verify a fresh quote. The percentages and rates above are synthetic test data, not a statement of the deployed or statutory tariff.

This migration requirement supersedes the earlier tariff-parity report's statement that its original change introduced no schema migration. Deployment and live acceptance have not been performed.

Verification notes: the first browser attempt was interrupted by the local execution environment restarting. Temporary test dependencies and the isolated database were recreated; the final checks above completed successfully. The added core VAT test initially collided with an existing migration-seeded tariff ID; it now uses an explicit synthetic fixture ID and activates its own schedule, matching the existing receipt-test setup. No production sequence or data was changed.

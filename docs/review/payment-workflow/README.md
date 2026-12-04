# Payment workflow release — 4 December 2026

Backend deployed to the existing Alwaysdata site on 3 December. The operator restarted the site and configured the minute reconciliation task; live web-worker and scheduled-process observations confirmed the current credentials. The production web release and updated APK are prepared separately.

## Confirmed hosted cause

The latest repayment `4eb765ae-1b53-4833-ba9b-56e13dda26d5` and purchase `b175dcc6-1f9d-4ed3-b745-7dcacbe60677` inherited an unsupported payer value from their earlier operations. The hosted validator rejects both stored values. Logs showed authentication HTTP 200, followed by local validation failure before a submission response. The earlier generic `PROVIDER_OR_EVIDENCE_UNAVAILABLE` message concealed this failure. Payer values, credentials, tokens and full provider bodies are excluded from this report.

All six supplied references returned **STATUS_LOOKUP HTTP 404 / RESOURCE_NOT_FOUND** under the current credentials. Earlier logs also contained authentication HTTP 500 errors. The prior API-user backup now returns authentication HTTP 401, so it cannot establish the status of requests under that API user. Original submission credential provenance was not recorded: old records remain explicitly unknown. A 404 is neither a successful payment nor evidence of provider cancellation.

The December purchase is a linked retry of November operation `b41e749d-c8d0-4bd6-8302-204def8a28e3`, so its November quote is legitimately frozen. Its earlier attempt is `7611d9ef-cdd3-40a4-bf66-8b1c9a323482`. The repayment operation is `4af409e1-ce1b-49b4-9416-317239ad7811`, with earlier attempt `0d79189e-5d62-49fe-b142-f3493eb92d83`. The adapter queries each attempt's own MTN reference; an operation link is not a status-lookup reference.

## Live verification

- Actual authenticated web worker PID **1790799** performed status lookups for both latest references. Its opaque credential fingerprint matched the current configuration, and its API returned checkout `EXPIRED`, provider cancellation `false`, and “Checkout expired. Confirmation was not received.”
- The scheduled process recorded `source=scheduled`, including PID **2461343**, with the same credential fingerprint. This establishes actual job execution, not only configuration in a fresh shell.
- An isolated, manually invoked **EUR 1 provider diagnostic** used MTN's documented success scenario. Reference `0c84f1b0-c51e-4fc7-b7f9-56d97ca98fe9` received initiation **202**, followed by status **200 / SUCCESSFUL in 1.208 seconds**. Reference, external ID, EUR amount, payer and financial transaction identity matched. It was separate from customer instructions and created no customer debt reduction, allocation or token.
- Preview-first targeted repair selected the two latest references and all related attempts, then performed **status-only** reconciliation and local expiry. All six remained unconfirmed externally; no successful business settlement was invented.
- Existing frozen instructions validated before and after deployment. The fresh December UGX 10,000 quote was identical before and after: **21.24 kWh, UGX 9,993.05 billed, UGX 6.95 residual**. These figures use this account's actual tariff/history context, not the synthetic unit-test rates.

Raw sanitized preview/result JSON files are alongside this report. The private backup is `/home/shanonsimon/.config/energy-sharing/payment-fix-20261203T145716Z`: private database dump, source archives, configuration copy and live verification records. Secrets remain on the host. Original references and historical receipts were retained.

## Implementation

- Both clients default to the documented successful sandbox scenario and offer named success/failure/rejected/ongoing/delayed scenarios. Free-text real-number entry is removed from this sandbox flow. No PIN or callback is required. The scenario mapping follows [MTN's sandbox documentation](https://momodeveloper.mtn.com/content/html_widgets/z0smm.html).
- An explicit retry can supply a valid scenario for its new authorization while preserving the original operation and immutable quote. It does not rewrite the earlier payer or copy earlier diagnostic/provenance metadata.
- A newly confirmed form submission creates a genuinely new operation with current pricing and a new request ID. A warning explains that an earlier expired request may still complete. Only the explicit retry endpoint joins an old operation and preserves its quote. No automatic new charge is started.
- Auth plus one provider call uses bounded connect/read timeouts below the client deadline. Accepted submissions are due for status lookup after one second; ordinary pending responses receive short backoff. HTTP handlers never run a long polling loop. Status/auth/transport/schema/evidence failures remain distinguishable from an explicit provider failure.
- Provider diagnostics persist sanitized stage, HTTP status, allowlisted provider error, opaque credential identities and process source. New submissions preserve their API-user identity. Optional private recovery credential profiles support later API-user rotation; historical missing provenance is never guessed.
- Only verified matching `SUCCESSFUL` evidence settles. Sparse explicit `FAILED` responses can fail promptly; contradictory supplied fields are rejected. Existing owner/root/loan locks, provider transaction identity constraints and ledger authority still enforce exactly one business effect. Additional successful authorizations retain their EUR evidence without duplicating the UGX effect.
- Checkout expiry is anchored to the original server `initiated_at + 300s`. Client display follows server time; Django validates expiry on writes. Refresh, navigation, polling and reopening do not reset the deadline. Unsubmitted local initiation may close where proven safe. Submitted/uncertain MTN references remain available for reconciliation.
- The active checkout is compact; older attempts remain in Activity/details. Expired attempts do not keep forms disabled. Loan applications remain independent of unrelated payments. Poll selection prioritizes current checkouts and rotates older evidence fairly. Settlement refreshes receipts, balances and summaries.
- Repayments create no electricity or tokens. Purchases use accepted quotes and the existing meter-bound token/device acknowledgement mechanism. UGX accounting stays separate from EUR 1 test authorization; no conversion was introduced.

## Tests and artifacts

- Payment/status/checkout/UGX suite: **57 passed**, including the exact UGX 2,250 repayment against UGX 5,250 leaving UGX 3,000 once across related successful attempts.
- Core accounting suite: **42 tests**, with one existing expected failure for completed-loan overdue handling.
- Token/device, historical sandbox and local-demo regression: **65 passed**. Historical provider support does not change the active provider or introduce a fallback.
- Mobile unit tests: **92 passed**; web unit tests: **45 passed**. Mobile/web TypeScript checks and migration/model consistency checks passed.
- Production Next build passed using normal production fonts. Vite/Capacitor sync and offline Gradle build passed.
- APK **1.2.2-payments**, version code **5**, application ID `org.gpawa.consumer.prototype`; existing signing certificate retained. Exact bundled JavaScript matches the tested mobile build and contains the existing HTTPS backend URL, with no synthetic credentials or fixture hosts. See [APK verification](apk-verification.json).
- [Client browser results](ui/results.json) exercise actual production Next routes at 390px/1440px and the exact Android web bundle at 390px with synthetic APIs. They cover expired checkout/form restoration, successful and failed purchases, and partial repayment/account refresh. These are browser checks, not an installed-phone test. Final completeness is recorded in the JSON.

APK: `mobile/android/app/build/outputs/apk/debug/app-debug.apk`. Install as an update with `adb install -r`; keep app data. No firmware or physical-output settings were changed.

Intermediate checks exposed outdated text/timeout assertions and browser test selectors racing hydration or matching duplicate navigation controls. Those checks were corrected and rerun. No production outcome was inferred from fixture responses. The hosted deployment check retains one pre-existing HSTS warning; no unrelated security policy was changed.

## Deployment and remaining web activation

The curated backend overlay is [payment-workflow.files](../../../backend/deploy/payment-workflow.files). It includes the previously implemented tariff/VAT prerequisite: migration `loan.0028_tariff_vat_percent` was reviewed and applied, assigning existing schedules the prior 18.00% VAT. No rates were seeded or replaced. All frozen instructions and the actual current quote reproduced after migration.

The operator confirmed these Alwaysdata actions and live execution was observed:

1. **Web → Sites → shanonsimon.alwaysdata.net → Restart**.
2. **Advanced → Scheduled tasks**, every **1 minute**, existing account-email task unchanged:

```text
/usr/bin/env ALWAYSDATA_ENV_FILE=/home/shanonsimon/.config/energy-sharing/backend.env DJANGO_SETTINGS_MODULE=backend.alwaysdata_sandbox_settings /home/shanonsimon/energy-venv/bin/python /home/shanonsimon/energy-sharing/manage.py reconcile_sandbox_payments --run --limit 6 --max-seconds 50 --follow-seconds 20
```

The job follows active checkouts for a bounded interval, expires overdue local checkouts with the app closed, and continues status reconciliation without callbacks. [Alwaysdata documents minute scheduling and job logs](https://help.alwaysdata.com/en/docs/web-hosting/tasks/).

GitHub authentication is unavailable in this WSL session (`git push --dry-run` could not obtain a username). Publish the prepared main-branch release from the existing signed-in Git workflow:

```bash
git push origin main
```

Then use the existing **energy-sharing-collaborate** Vercel project to deploy that new main commit. Preserve root `frontend`, build `npm run build -- --webpack`, and server-only `API_URL=https://shanonsimon.alwaysdata.net/api/v1`. Its production URL is `https://energy-sharing-collaborate.vercel.app`. Do not set the local QA font-fixture environment variable. The APK does not publish this web release. Deployed-web acceptance remains pending until the new commit is published and activated, then its routes must be verified.

Targeted operator commands remain preview-first:

```bash
python manage.py repair_sandbox_payments --reference 4eb765ae-1b53-4833-ba9b-56e13dda26d5 --reference b175dcc6-1f9d-4ed3-b745-7dcacbe60677
# Optional read-only provider lookup:
python manage.py repair_sandbox_payments --reference <existing-reference> --lookup
# Explicit status-only reconciliation plus local expiry; never submits:
python manage.py repair_sandbox_payments --reference <existing-reference> --apply
```

These are deployment/operator actions. The customer payment flow requires no manual reconciliation, developer intervention, phone PIN or dashboard operation.

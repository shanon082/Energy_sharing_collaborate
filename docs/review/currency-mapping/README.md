# Full-amount MTN sandbox mapping

The web and Android payment form now takes a typed payer phone number instead of a scenario dropdown. New canonical payment records use the full UGX amount. Only the provider boundary maps that same number to EUR in `sandbox`; `mtnuganda` sends UGX. MTN HTTP responses determine the result. The previous fixed EUR 1 initiation and automatic local payment simulation branches were removed.

The `256771234560/1/2` examples are explicitly documented application stand-ins, mapped to actual MTN ordinary-success, failure and ongoing test numbers. The ongoing alias exercises five-minute local checkout expiry; it does not invent a provider timeout. See [the integration guide](../../mtn-momo.md) and [MTN's official sandbox contract](https://momodeveloper.mtn.com/content/html_widgets/6kfu8.html).

New requests retain tariff/VAT quote binding, persisted UUID references, credential fingerprints, backoff and status-only recovery. Anonymous callback bodies cannot settle payments: authenticated provider evidence is required. Historical EUR 1 instructions remain immutable and recoverable. A v2 replacement of a v1 attempt shares the original operation root, so a late old success and a new success cannot create two allocations/tokens or two debt reductions. Expired unknown references move to bounded operator review without being deleted or labelled paid/failed from 404.

Updated clients keep historical receipts readable but disable new collections until the backend advertises `UGX-MTN-NUMERIC-MAP-v2`. Deploy the backend before publishing the web release and installing the new APK. No customer dashboard approval or manual reconciliation step was introduced.

## Validation

- **71 sandbox database tests passed**, including full-amount initiation/lookup, amount/currency/payer mismatches, minimum/integer validation, callback verification, five-minute expiry, historical unknown holds, legacy/v2 duplicate protection, concurrency, one token and partial/full loan repayment.
- **30 production accounting tests passed** under the separate core profile. Two production initiation/idempotency checks also passed after populating the normalized payer field.
- One additional adapter test passed for the actual HTTP service payload builder: exactly `1000 EUR` in sandbox and `1000 UGX` in `mtnuganda`.
- **48 web unit tests** and **94 Android/shared unit tests passed**. Both builds include TypeScript checking. Migration/model consistency and `git diff --check` passed.
- Production Next build, Vite/Capacitor sync and offline Gradle APK packaging passed. Existing Next middleware-convention, browser-data freshness and Gradle flat-directory warnings are unrelated to this change.
- [Responsive browser results](ui/results.json) cover production Next at **320, 390, 768 and 1440 px**, plus the exact Android web bundle at **390 px**. Fifteen checks exercise form release after expiry, successful/failed purchases and partial repayment. Each completed purchase/repayment is checked against its newly initiated reference. No horizontal overflow or browser JavaScript error is accepted.
- Visual review corrected the MTN receipt label and Android debt balance spacing. Snapshots contain synthetic account data only. These checks do not establish installed-phone or physical-meter behavior.

Provider HTTP was mocked for database tests. Browser tests used a synthetic API. No new live payment was submitted or settled during this refactor. The JSON and local logs distinguish these checks from live MTN verification.

## Artifacts

The updated APK is `mobile/android/app/build/outputs/apk/debug/app-debug.apk`, version **1.2.3-momo**, version code **6**, package `org.gpawa.consumer.prototype`. [APK verification](apk-verification.json) records its SHA-256, preserved signing certificate and byte-for-byte match between all `mobile/dist` assets and packaged assets. It uses the existing HTTPS backend and contains no fixture credentials/hosts. It was not installed on a physical Android device.

[Backend release manifest](backend-release.json) lists the curated 45-file overlay and hashes. The prepared archive is `/tmp/gpawa-momo-ugx-backend.tar.gz`; credentials and environment files are excluded. Migration `transactions.0015_momotransaction_and_more` adds the normalized payer field, MoMo proxy model and v2-compatible constraints without rewriting historical records.

## Hosted work still pending

This release has **not** been uploaded, migrated, restarted or published. The authorized SSH socket `$HOME/.ssh/gpawa-payments.sock` is missing; a final batch-login attempt was rejected by SSH authentication. No new credentials were generated and no old payment was resubmitted.

Consequently, this run cannot establish the original submission/credential scope for `b175dcc6-1f9d-4ed3-b745-7dcacbe60677` or `4eb765ae-1b53-4833-ba9b-56e13dda26d5`, nor claim a successful controlled hosted purchase/repayment. The user's reported current-scope 404 results do not establish original payment failure or success. The new inspection code reports recorded acceptance, proven pre-dispatch non-submission, or unknown evidence separately.

After the authorized connection is restored, the pending sequence is: inspect original evidence and related attempts, back up the host, upload the reviewed overlay, apply/check the migration, restart the site, confirm the existing every-minute reconciler, then perform the authorized controlled purchase/repayment with current credentials and verify exactly-once effects. Site restart remains **Alwaysdata → Web → Sites → shanonsimon.alwaysdata.net → Restart** after upload. The exact scheduled command is in the integration guide. Existing account-email scheduling stays unchanged.

The web release uses the existing Git/Vercel workflow: frontend root `frontend`, build `npm run build -- --webpack`, and server-only `API_URL=https://shanonsimon.alwaysdata.net/api/v1`. No Git push or Vercel deployment was performed in this run. Hosted acceptance remains pending; local fixture results are not reported as hosted success.

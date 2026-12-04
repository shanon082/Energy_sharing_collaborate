# MTN MoMo: UGX accounting with a sandbox currency adapter

The payment form asks for a whole UGX amount (minimum 100) and a payer phone number. There is no scenario selector, fixed EUR 1 challenge, local payment completion timer, or credential-missing simulation fallback. Both web and Android use the shared React payment controller and Django receipt contract.

## Currency and phone boundary

New `PaymentIntent` / `MoMoTransaction` records, accepted tariffs, purchases, debt and business settlements use UGX. `MoMoTransaction` is a proxy over the existing ledger: `momo_reference` exposes its unique `provider_reference`, alongside `amount`, `currency`, `payer_msisdn` and `status`. This preserves the existing allocation, token and repayment duplicate protections rather than creating a second ledger.

| MTN target environment | Business amount | HTTP request amount | HTTP currency |
| --- | --- | --- | --- |
| `sandbox` | UGX 1,000 | `"1000"` | `EUR` |
| `mtnuganda` | UGX 1,000 | `"1000"` | `UGX` |

The sandbox mapping preserves the number; it is not an exchange rate or a real UGX collection. The policy identifier is `UGX-MTN-NUMERIC-MAP-v2`. Provider amount/currency and the credential fingerprint are retained as audit metadata. Existing EUR 1 transactions and frozen `UGX-MTN-TEST-AUTH-v1` instructions keep their original values and remain recoverable; this migration does not relabel historical financial evidence.

The production service targets `mtnuganda`. The consumer sandbox hosting profile continues to forbid production credentials/endpoints. Production activation uses the existing verified production payment routes and production credentials, not a change to the sandbox host.

`0771234560` normalizes to `256771234560`. Sandbox aliases below then map to actual MTN test payers. In production the alias mapping is disabled and the normalized Uganda number is sent unchanged.

## Test phone numbers

[MTN's sandbox documentation](https://momodeveloper.mtn.com/content/html_widgets/6kfu8.html) specifies EUR and RequestToPay test numbers. The Uganda-shaped examples below are **application stand-ins**, not MTN-designated Uganda sandbox numbers or verified future production test accounts.

| Enter in the sandbox form | Actual payer sent to MTN | Intended provider scenario |
| --- | --- | --- |
| `256771234560` or `0771234560` | `46733123499` | Ordinary success |
| `256771234561` or `0771234561` | `46733123450` | Failed |
| `256771234562` or `0771234562` | `46733123453` | Ongoing; exercises local confirmation timeout |
| `46733123452` | `46733123452` | Provider expired |
| `46733123454` | `46733123454` | Delayed |

Official test numbers may also be typed directly. Other valid Uganda-shaped numbers are sent unchanged in the sandbox; their outcome comes from MTN. No number causes Django to fabricate success or failure. The ongoing alias does not fabricate a provider `TIMEOUT` response. After five minutes the checkout displays **Cancelled — confirmation timeout**, releases its form, and retains unresolved provider evidence separately. A later verified success can still settle once.

Use sandbox credentials only for these examples. No PIN, handset approval or portal approval is required by the app's sandbox flow.

## API and settlement

The APIs are available under both `/api/momo/` and `/api/v1/momo/`. Account JWT authentication is required for initiation and receipt reads. Send a stable UUID `Idempotency-Key` header for retry-safe compact initiation:

```http
POST /api/momo/payments/
Content-Type: application/json
Idempotency-Key: <one UUID for this operation>
Authorization: Bearer <account access token>

{"amount":1000,"payer_msisdn":"0771234560"}
```

The compact request selects the account's sole active test meter and obtains its server tariff quote. With multiple meters, the existing Buy Units form supplies the accepted `quote_id`, `terms_hash`, purpose, consent and request ID in addition to the two customer-entered payment fields. Repayments supply their owned `loan_id`. The amount must match the accepted purchase quote; repayment cannot exceed current debt. Configured tariff/service charges may require an amount above UGX 100 to buy a positive energy quantum.

Django saves a pending transaction and UUID reference before network I/O, records a credential fingerprint, obtains an OAuth token, then calls:

```http
POST https://sandbox.momodeveloper.mtn.com/collection/v1_0/requesttopay
X-Reference-Id: <the saved provider_reference UUID>
X-Target-Environment: sandbox

{"amount":"1000","currency":"EUR","externalId":"<saved external ID>",
 "payer":{"partyIdType":"MSISDN","partyId":"46733123499"},
 "payerMessage":"SANDBOX NO REAL MONEY","payeeNote":"EnergyFlex test PURCHASE"}
```

HTTP 202 means accepted/pending, never paid. Poll `GET /api/momo/status/<reference_id>/`. It performs an authenticated MTN lookup when due, respects the persisted backoff/lease, and validates reference, external ID, exact provider amount/currency, payer and provider financial transaction ID before settlement. The response uses canonical `PENDING`, `SETTLED` or `FAILED` with a separate checkout state. A 404, transport timeout or authentication error leaves the provider outcome unconfirmed.

`POST /api/momo/callback/` accepts provider hints identified by `externalId` or a reference UUID. Callback status/amount claims cannot authorize money or energy: the handler verifies through an authenticated MTN GET. It is rate limited and exposes no customer receipt to anonymous callers. Optional `MTN_SANDBOX_CALLBACK_URL` adds `X-Callback-Url`; register its host with the existing MTN API user first. Polling and the scheduled reconciler remain the fallback when sandbox callbacks are absent.

A successful purchase creates one business settlement, allocation and token for its operation. A successful repayment reduces only its bound debt. Root checkout locking also prevents a late historical attempt and its new full-amount replacement from applying the operation twice. Admin tariff and VAT settings continue to determine units from the frozen UGX quote; provider EUR is never passed into the billing formula.

## Deployment and reconciliation

Deploy the backend before publishing the web release or APK. Updated clients keep old receipts readable and disable new collections until the backend advertises the full numeric mapping contract. Back up the existing database and code, upload the files in `backend/deploy/payment-workflow.files`, then run the migration with the existing hosted settings:

```bash
python manage.py migrate --noinput
python manage.py check
```

Required consumer sandbox options remain explicit:

```dotenv
SANDBOX_UGX_AUTHORIZATION_ENABLED=true
SANDBOX_UGX_AUTHORIZATION_POLICY=UGX-MTN-NUMERIC-MAP-v2
SANDBOX_NEW_PAYMENTS_ENABLED=true
MTN_SANDBOX_CURRENCY=EUR
```

Keep existing credentials. Restart the site and retain the existing every-minute scheduled command:

```text
/usr/bin/env ALWAYSDATA_ENV_FILE=/home/shanonsimon/.config/energy-sharing/backend.env DJANGO_SETTINGS_MODULE=backend.alwaysdata_sandbox_settings /home/shanonsimon/energy-venv/bin/python /home/shanonsimon/energy-sharing/manage.py reconcile_sandbox_payments --run --limit 6 --max-seconds 50 --follow-seconds 20
```

Historical expired unknown references with at least 12 attempts and a recorded 404 move to `REVIEW_REQUIRED`. They leave the automatic batch without being deleted, failed, settled or charged again. Transport errors back off; active new checkouts retain priority. Preview and explicit operator recovery remain available:

```bash
python manage.py inspect_mtn_sandbox_payment --reference <existing UUID>
python manage.py repair_sandbox_payments --reference <existing UUID> --lookup
python manage.py reconcile_sandbox_payments --run --reference <existing UUID> --status-only --limit 1 --max-seconds 50
```

These commands never resubmit that reference. `UNAPPROVED_TEST_SCENARIO` is a diagnostic label for a number outside the documented table, not proof of an original rejected request. Submission assessment distinguishes recorded HTTP 202, proven unused/pre-dispatch references, and unknown original submission/credential scope; 404 alone determines none of those outcomes.

## Local validation

Provider HTTP is mocked in database tests; these tests do not establish live MTN acceptance. The browser preview uses synthetic APIs and never modifies hosted accounts. See `docs/review/currency-mapping/README.md` for results and remaining live verification.

```bash
HOSTING_TEST_EXTRA_PATH=/tmp/gpawa-tariff-deps backend/venv/bin/python backend/deploy/test-hosting.py --sandbox-profile --slow-test-cleanup transactions.tests_currency_mapping transactions.tests_reconciliation_policy transactions.tests_payment_workflow transactions.tests_mtn_status transactions.tests_checkouts transactions.tests_ugx_authorization
node --test --test-isolation=none frontend/tests/*.test.mjs
node --test --test-isolation=none mobile/tests/*.test.mjs
```

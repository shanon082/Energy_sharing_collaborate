# Customer interface refinement — 3 December 2026

Local source changes; neither Vercel nor a phone has been updated. No live payments, loans, migrations, device commands or firmware changes were performed. The pre-existing Firmware.cpp change is preserved.

## Changes and route audit

- Home: remaining device credit from the existing measured-consumption API, exact reported precision, timestamp, loan balance with scope, primary actions and compact recent activity. Web debt is the owner summary; Android explicitly labels the displayed active loan and its meter.
- Buy Units: visible selected meter and UGX form, amount/review/confirm progression, concise pending recovery, explicit consent and unchanged retry/duplicate guards. Tokens and delivery status remain prominent after settlement.
- Apply for Loan: eligibility and authoritative limit, one restriction, principal, interest, fee, total, due date, overdue charge and consent. Internal policy identifiers removed from presentation.
- My Loans: outstanding/repaid/due date, partial amount or full-balance shortcut, expandable token and repayment details.
- My Meter / Usage: device credit, power, measured intervals and freshness first; allocation and electrical details expandable. Missing intervals remain unavailable. A relay command does not establish physical contact.
- Activity: shared web/Android filtering and pagination, readable status labels, historical EUR receipts retain EUR, copyable references and separate EUR authorization details. Android earlier receipts and account updates remain expandable.
- Account: existing profile/password/logout preserved; web help added. Optional disabled features and empty wallet sections remain absent from the customer navigation.
- Legacy routes: wallet already maps to Home; myloans redirects to Loans; power-usage now goes to My Meter; sandbox goes to Buy Units. Historical token and own-meter allocation routes retain their existing records and protections. Disabled transfer/USSD guards were not changed.
- Shared styles improve type sizes, focus, touch targets, wrapping and small-height forms. Android's existing adjustResize setting remains intact.

A visible “Test mode · No real money” label appears on the active workspace. No tariff, lending policy, payment validation, accounting, device binding, secure storage, cookie or token-format changes were made. No deferred feature was enabled.

## Evidence

[Before/after gallery](screenshots.html). `before/` contains the original web production build and a preserved copy of the original Android source. `after/` includes phone/tablet Android-source browser captures and web captures where present. Synthetic tokens in these images are fixtures, not live credentials.

Mobile browser checks passed six scenarios: responsive navigation/logout, eligible loan with partial/full repayment, ineligible loan, pending recovery/duplicate click, stale readings with long identifiers/credit, unavailable measurements. Widths: 320, 390, 768; a 390×380 viewport approximates keyboard-reduced space. This is not an Android keyboard/device test.

Unit suites: 91 mobile tests and 44 web tests passed. Logs in this directory record resumed build results. The first mobile production attempt lacked the required HTTPS API configuration; the configured build uses the same existing alwaysdata API.

## Deployment and installation

Deploy the `frontend` directory through the existing Vercel project, retaining its configured API_URL, authentication and environment settings. Build command: `npm run build -- --webpack`. Verify the deployed URL, sandbox indicator, authenticated routes and logout after deployment; local builds do not establish hosted success. This interface change needs no backend migration.

Install the verified APK with `adb install -r <apk-path>` using the same package and certificate. Preserve app data and pending request handles. Verify version, login, Android Back, keyboard scrolling, offline/reconnection and logout on the target phone before distributing it. Do not uninstall to clear pending requests.

## Remaining acceptance work

Actual Android WebView/keyboard/accessibility-service checks and installation are not verified. Live provider and physical-device behavior were deliberately not exercised. Existing historical token/own-meter loading pages retain their earlier layout; they are outside primary navigation. Test signing is retained; this is not a new production signing setup. These limits prevent calling this a fully deployed customer release.

## Verified artifact

- APK: `mobile/android/app/build/outputs/apk/debug/app-debug.apk` (4,380,765 bytes).
- Package: `org.gpawa.consumer.prototype`; version `1.2.1-customer`, code `4`; SDK 24–36.
- SHA-256: `de93575c7518e603616ee993fe00ee8e2d7e658b44bcd405445bcf053ef6a629`.
- Certificate SHA-256: `e9fb53040e78b6a525b67462cc5cc72a656de66ebe6c55061714e785eae86b4c`, matching the previous APK.
- APK web assets match the synced Android source assets byte for byte; existing HTTPS alwaysdata API verified; fixture credentials absent.
- Next production build, Vite production build, Android debug sync and Gradle assembly passed.

Reproduce the fixture checks with `frontend/scripts/consumer-preview.mjs` (set `CONSUMER_FIXTURE_UGX_AUTHORIZATION=1`) and `frontend/scripts/customer-refinement-browser.mjs`. Mobile checks use `mobile/tests-ui/customer-refinement.mjs` against Vite in `android-debug` mode. Set `PLAYWRIGHT_MODULE` to the installed Playwright module and `PLAYWRIGHT_BROWSERS_PATH` to its browser directory. Both runners prohibit nonlocal navigation or intercept their APIs. Do not point them at hosted services.

Final web browser suite passed: seven routes at 320, 390, 834 and 1440 pixels with no horizontal overflow, purchase/consent/EUR disclosure, explicit retry and duplicate protection, one token after two synthetic authorizations, copy actions, eligible/ineligible loan, partial/full repayment, stale/unavailable readings, slow response timeout, historical EUR, filtering and cookie-clearing logout. No browser runtime errors. See `after/web-results.json`.

Final APK reassembled from current source including the newer LoanQuote refinement; signature and bundled asset equality verified again. Current mobile/web type checks and 91/44 unit tests pass.

Final responsive stress checks passed: 52-digit historical meter number, large exact financial amounts at 320px, 23 receipts with Next and reset pagination, and 390×380 keyboard-sized viewport with visible focused amount input. No horizontal overflow or runtime errors. Results: `after/web-stress-results.json`; reproducible runner: `frontend/scripts/customer-responsive-stress.mjs`.

Two interrupted browser attempts were discarded (browser extraction in progress and local preview termination during concurrent builds). The complete sequential web run passed. Early pagination stress attempts contained invalid synthetic authorization timestamps; preserving the original server receipt times fixed the fixture, and the final stress run passed.

## Green palette correction — 3 December 2026

Removed the older Android blue brand colors and unified buttons, icons, backgrounds, selected meters, focus, step indicators, totals and navigation around the shared green palette (`#087568`). Preserved amber pending/test states and red errors. [Latest green screenshots](green-theme.html). Main mobile screens pass fixture navigation/logout and no-overflow checks at 320, 390 and 768 pixels; type check and bundle sync pass.

Green-theme APK version 1.2.1 (code 4) assembled successfully; package/certificate continuity and bundled asset equality verified.

Latest palette-only web rebuild: blocked by `next/font` failing to fetch Sora from Google Fonts, including a retry outside the sandbox. Earlier full web production build and responsive/transaction suites passed before this palette correction. The latest mobile green-theme browser checks, type check, Vite/Capacitor build and signed APK assembly pass. Web deployment and phone installation remain unverified.

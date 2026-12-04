"""Free testing host cannot run financial/device mutations or live GET probes."""

from django.http import JsonResponse
from django.conf import settings
from django.utils.cache import add_never_cache_headers


ACCOUNT_PAGE_PATHS = {"/account/verify-email/", "/account/reset-password/"}


class AccountPageSecurityMiddleware:
    """Protect responses including CSRF failures, errors and HTTPS redirects."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path in ACCOUNT_PAGE_PATHS or request.path in {"/admin-panel/meter-link-requests/", "/admin-panel/sandbox-decisions/"}:
            add_never_cache_headers(response)
            # HTTPS form navigation needs a usable Origin/Referer for Django
            # CSRF checks. Keep the origin only: never refer account-link paths
            # or uid/token query strings, including on same-origin requests.
            response["Referrer-Policy"] = "strict-origin"
            response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
            response["Content-Security-Policy"] = (
                "default-src 'none'; style-src 'self'; form-action 'self'; "
                "frame-ancestors 'none'; base-uri 'none'"
            )
        return response


class FreeTestingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        # A few legacy GET handlers poll providers or retry meter commands.
        unavailable_reads = (
            "/api/v1/meter/ami-status/", "/api/v1/meter/thingsboard-health/",
            "/api/v1/meter/check-units/", "/api/v1/meter/check-payment-status/",
            "/api/v1/meter/power-usage/",
            "/api/v1/loans/payment-status/", "/api/v1/transactions/statement/email/",
        )
        # Exact lab transport allowlist only. Views independently enforce the same
        # capability, unique device authentication, schema and meter binding.
        from meter.prototype_device import enabled as ac_lab_enabled
        import re
        ac_lab_write = ac_lab_enabled() and request.method == "POST" and (
            path in {
            "/api/v1/prototype-device/v1/session/", "/api/v1/prototype-device/v1/redeem/",
            "/api/v1/prototype-device/v1/ack/", "/api/v1/prototype-device/v1/telemetry/",
            "/api/v1/prototype-device/v1/measurement/prepare/",
            "/api/v1/prototype-device/v1/measurement/commit/",
            }
            or re.fullmatch(
                r"/api/v1/admin/prototype-devices/[0-9a-fA-F-]{36}/output-authorization(?:/revoke|/persistent)?/",
                path,
            )
        )
        # Existing admin metadata only; RBAC remains in the tariff views. No settlement,
        # seeding, general admin writes or device actions are enabled by this opt-in.
        tariff_metadata = getattr(settings, "HOSTED_TARIFF_ADMIN_ENABLED", False) is True and (
            (request.method == "POST" and (path == "/api/v1/admin/tariffs/" or
                re.fullmatch(r"/api/v1/admin/tariffs/[0-9]+/activate/", path))) or
            (request.method in {"PUT", "DELETE"} and re.fullmatch(r"/api/v1/admin/tariffs/[0-9]+/", path))
        )
        auth = path.startswith("/api/v1/auth/")
        account_page = (getattr(settings, "DJANGO_HOSTED_ACCOUNT_PAGES", False)
                        and path in ACCOUNT_PAGE_PATHS and request.method == "POST")
        sandbox_write = bool(getattr(settings, "CONSUMER_SANDBOX_ENABLED", False) is True
            and request.method == "POST" and (path in {
                "/api/v1/sandbox/quotes/", "/api/v1/sandbox/loans/", "/api/v1/sandbox/payments/",
                "/api/v1/sandbox/assessment/",
                "/api/momo/payments/", "/api/v1/momo/payments/", "/api/momo/callback/", "/api/v1/momo/callback/",
                "/api/v1/meter/sandbox-meter-enrollment/"
            } or re.fullmatch(r"/api/v1/sandbox/payments/[0-9a-fA-F-]{36}/(?:retry/)?", path)))
        local_metadata = path in {
            "/api/v1/meter/register/", "/api/v1/meter/mobile-meter-requests/",
            # These previews perform no reconciliation, settlement or dispatch.
            "/api/v1/meter/mobile-purchase-quote/", "/api/v1/loans/mobile-quote/",
            "/api/v1/meter/mobile-notifications/",
            "/api/v1/meter/notifications/", "/admin-panel/login/", "/admin-panel/logout/",
            # Narrow view enforces active operator/admin session, verified
            # evidence, CSRF and atomic audit. General admin writes stay blocked.
            "/admin-panel/meter-link-requests/",
        }
        if request.method != "OPTIONS" and (
                path.startswith(unavailable_reads)
                or (request.method not in {"GET", "HEAD"} and not (auth or account_page or local_metadata or sandbox_write or ac_lab_write or tariff_metadata))):
            response = JsonResponse({"code": "TESTING_OPERATION_UNAVAILABLE",
                                 "message": "Financial, delivery and worker-dependent operations are unavailable on this testing host."}, status=503)
            if path.startswith("/api/v1/prototype-device/v1/"):
                from meter.diagnostics import hosting_rejection
                response = hosting_rejection(request)
            return response
        response = self.get_response(request)
        if path.startswith("/api/v1/prototype-device/v1/"):
            from meter.diagnostics import unhandled_response
            response = unhandled_response(request, response)
        return response

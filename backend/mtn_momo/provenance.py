"""Opaque credential identities; credential values never enter a payment or log."""
from hashlib import sha256
import json
import os
from pathlib import Path
import stat

from django.core.exceptions import ImproperlyConfigured


def credential_identity(config):
    user = str(config.get('API_USER_ID', ''))
    material = json.dumps([config.get(key, '') for key in
                           ('API_USER_ID', 'API_KEY', 'SUBSCRIPTION_KEY')], separators=(',', ':'))
    return {'user_fingerprint': sha256(('mtn-sandbox-user:' + user).encode()).hexdigest()[:24],
            'credentials_fingerprint': sha256(('mtn-sandbox-credentials:' + material).encode()).hexdigest()[:24]}


def recovery_configurations(environ):
    """Optional previous API-user credentials, in the operator's private directory."""
    value = environ.get('MTN_SANDBOX_RECOVERY_CREDENTIALS_FILE')
    if not value:
        return []
    path = Path(value)
    try:
        if not path.is_absolute() or path.resolve().is_relative_to(Path(__file__).resolve().parent.parent):
            raise ValueError
        with path.open(encoding='utf-8') as stream:
            info = os.fstat(stream.fileno())
            parent = path.parent.stat()
            if (path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or parent.st_uid != os.getuid()
                    or stat.S_IMODE(parent.st_mode) != 0o700 or info.st_size > 32768):
                raise ValueError
            rows = json.load(stream)
        if not isinstance(rows, list) or len(rows) > 10:
            raise ValueError
        from backend.sandbox_config import sandbox_configuration
        configs = []
        for row in rows:
            if not isinstance(row, dict) or set(row) != {'API_USER_ID', 'API_KEY', 'SUBSCRIPTION_KEY'}:
                raise ValueError
            if not all(isinstance(value, str) and value for value in row.values()):
                raise ValueError
            _, cfg = sandbox_configuration({'MTN_SANDBOX_' + key: value for key, value in row.items()})
            configs.append(cfg)
        return configs
    except (OSError, ValueError, TypeError, UnicodeError):
        raise ImproperlyConfigured('MTN sandbox recovery credentials require a valid owned 0600 JSON file in a private 0700 directory.') from None


def select_status_config(intent, current, previous):
    recorded = (intent.sandbox_context or {}).get('mtn_submission_credentials', {})
    user = recorded.get('user_fingerprint')
    if not user:
        return current, 'LEGACY_PROVENANCE_UNKNOWN'
    if user == credential_identity(current)['user_fingerprint']:
        return current, 'MATCHED_API_USER'
    for config in previous:
        if user == credential_identity(config)['user_fingerprint']:
            return config, 'RECOVERY_API_USER'
    # A lookup under a new user is not proof that the original request failed.
    return current, 'API_USER_CHANGED_RECOVERY_UNAVAILABLE'


def submission_assessment(intent):
    """Classify recorded dispatch evidence; a later 404 is never submission proof."""
    context = intent.sandbox_context or {}
    diagnostics = context.get('mtn_diagnostics', {})
    response = diagnostics.get('submission', {})
    validation = diagnostics.get('submission_validation', {})
    reference = str(intent.provider_reference)
    if response.get('http_status') == 202:
        recorded_reference = response.get('request_reference')
        return {'finding': 'ACCEPTED', 'http_status': 202,
                'recorded_request_reference': recorded_reference,
                'reference_match': recorded_reference == reference if recorded_reference else None,
                'reference_evidence': 'RECORDED_HEADER' if recorded_reference else 'LEGACY_LOG_REFERENCE_ONLY'}
    if (validation.get('code') == 'MTN_TEST_SCENARIO_UNSUPPORTED'
            and context.get('checkout_submission_proof') == 'PRE_IO_CHECKOUT-v1'
            and intent.reconcile_attempts == 1) and not response:
        return {'finding': 'NEVER_SUBMITTED', 'basis': 'LOCAL_SCENARIO_VALIDATION_BEFORE_AUTH_AND_DISPATCH',
                'recorded_request_reference': None}
    if (intent.submission_state == 'NEW' and intent.reconcile_attempts == 0
            and not intent.reconcile_lease_id and not intent.reconcile_lease_until
            and context.get('checkout_submission_proof') == 'PRE_IO_CHECKOUT-v1'):
        return {'finding': 'NEVER_SUBMITTED', 'basis': 'UNUSED_PRE_IO_REFERENCE',
                'recorded_request_reference': None}
    return {'finding': 'UNKNOWN', 'basis': 'NO_RECORDED_ACCEPTANCE_OR_PROVEN_PRE_DISPATCH_REJECTION',
            'original_credential_scope': 'RECORDED' if context.get('mtn_submission_credentials') else 'UNKNOWN',
            'recorded_request_reference': response.get('request_reference')}

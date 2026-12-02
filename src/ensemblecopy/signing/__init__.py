"""Budgeted sign-off verification entry point.

Canonical implementation lives in
:mod:`ensemblecopy.copy_advice.signoff`; this package exposes the same API
under the ``signing`` business-module name.
"""

from ..copy_advice.signoff import (
    BUDGET_KEYS,
    DEFAULT_BUDGET_FLOOR,
    BUDGET_MAX,
    LABEL_NO_CANDIDATES,
    LABEL_NO_SIGNABLE,
    LABEL_PENDING,
    LABEL_SIGNED,
    OUTCOME_NO_CANDIDATES,
    OUTCOME_NO_SIGNABLE,
    OUTCOME_PENDING,
    OUTCOME_SIGNED,
    READY_REASON,
    STATUS_NO_CANDIDATES,
    STATUS_NO_SIGNABLE,
    STATUS_PENDING,
    STATUS_SIGNED,
    STOP_BUDGET,
    STOP_QUEUE,
    STOP_SLOTS,
    SignoffReceipt,
    SignoffVerdict,
    build_signoff,
    classify_permission,
    default_budget,
    resolve_check_budget,
    select_signable,
    verify_candidates,
    walk_verification_queue,
)

__all__ = [
    'BUDGET_KEYS', 'DEFAULT_BUDGET_FLOOR', 'BUDGET_MAX',
    'LABEL_NO_CANDIDATES', 'LABEL_NO_SIGNABLE', 'LABEL_PENDING', 'LABEL_SIGNED',
    'OUTCOME_NO_CANDIDATES', 'OUTCOME_NO_SIGNABLE', 'OUTCOME_PENDING', 'OUTCOME_SIGNED',
    'READY_REASON', 'STATUS_NO_CANDIDATES', 'STATUS_NO_SIGNABLE',
    'STATUS_PENDING', 'STATUS_SIGNED', 'STOP_BUDGET', 'STOP_QUEUE', 'STOP_SLOTS',
    'SignoffReceipt', 'SignoffVerdict', 'build_signoff', 'classify_permission',
    'default_budget', 'resolve_check_budget', 'select_signable',
    'verify_candidates', 'walk_verification_queue',
]

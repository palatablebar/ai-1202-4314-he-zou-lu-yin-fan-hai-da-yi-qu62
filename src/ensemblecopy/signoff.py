"""Top-level alias for the budgeted sign-off verification stage.

The canonical module is :mod:`ensemblecopy.copy_advice.signoff`; this module
re-exports its public API so callers may import the stage as
``ensemblecopy.signoff``.
"""

from .copy_advice.signoff import *  # noqa: F401,F403
from .copy_advice.signoff import (  # noqa: F401
    SignoffReceipt,
    SignoffVerdict,
    build_signoff,
    resolve_check_budget,
    walk_verification_queue,
    select_signable,
    verify_candidates,
    classify_permission,
    default_budget,
    STATUS_PENDING,
    LABEL_PENDING,
    OUTCOME_PENDING,
)

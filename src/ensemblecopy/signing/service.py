"""Service entry point for the sign-off verification stage.

Re-exports the canonical implementation from
:mod:`ensemblecopy.copy_advice.signoff` so the stage can also be imported as
``ensemblecopy.signing.service``.
"""

from ..copy_advice.signoff import (  # noqa: F401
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

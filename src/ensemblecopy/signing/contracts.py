"""Contract objects for the sign-off verification stage.

Re-exports the frozen ledger dataclasses from
:mod:`ensemblecopy.copy_advice.signoff` so the contracts can also be imported
as ``ensemblecopy.signing.contracts``.
"""

from ..copy_advice.signoff import SignoffReceipt, SignoffVerdict  # noqa: F401

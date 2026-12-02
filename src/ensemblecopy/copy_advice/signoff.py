"""Budgeted sign-off verification for recording-return receipts.

The program coordinator keeps using the original ``ask-recording`` interface:
the query already goes through dictionary rewrite, multi-path retrieval and
business adjudication.  This module adds the *签收核对* (sign-off check) layer
that turns the ranked candidate queue into a 签收回执 (sign-off receipt):

* the queue is walked in fused retrieval rank order; every candidate that the
  character recall path surfaced is a first-class member of the queue, even
  when the lexical term lane missed the session code (``edition_tag``);
* each check consumes one unit of the verification budget (核对预算);
* a strongly matched clause refused for sign-off authority (签收权限不符)
  does not end the scan -- while budget remains, later signable clauses fill
  the delivery slots (补位);
* the scan stops when the queue is exhausted, the delivery slots are full, or
  the budget is spent;
* when the budget is exhausted while candidates are still truncated and no
  signable clause was found, the receipt outcome is ``pending_verification``
  (``待核``) instead of a definitive empty answer.

The layer is deliberately read-only: it reuses the business decisions issued
by :mod:`ensemblecopy.ensemble_scope.service` so that every candidate keeps
exactly one disposition, while producing the extra reconciliation ledger the
receipt needs.
"""

from dataclasses import dataclass
from typing import Mapping

from ..primitives import integer
from ..ensemble_scope.contracts import RequestDialogue

STATUS_SIGNED = 'signed'
STATUS_PENDING = 'pending_verification'
STATUS_NO_SIGNABLE = 'no_signable'
STATUS_NO_CANDIDATES = 'no_candidates'

LABEL_SIGNED = '可签收'
LABEL_PENDING = '待核'
LABEL_NO_SIGNABLE = '无可签收条款'
LABEL_NO_CANDIDATES = '无候选'

OUTCOME_SIGNED = 'SIGNABLE_CLAUSES_DELIVERED'
OUTCOME_PENDING = 'PENDING_VERIFICATION'
OUTCOME_NO_SIGNABLE = 'NO_SIGNABLE_CLAUSE'
OUTCOME_NO_CANDIDATES = 'NO_CANDIDATES'

READY_REASON = 'SIGNOFF_READY'

STOP_QUEUE = 'queue_exhausted'
STOP_BUDGET = 'budget_exhausted'
STOP_SLOTS = 'slots_filled'

# Request controls that may carry the per-request verification budget.  The
# canonical wire name is ``check_budget``; the aliases accept the operational
# vocabulary used across the interface and the receipt ledger so that the
# coordinator's console and batch callers can name the same control naturally.
BUDGET_KEYS = (
    'check_budget', 'checks_budget', 'verification_budget', 'verify_budget',
    'signoff_budget', 'sign_off_budget', 'signing_budget',
    'acknowledgement_budget', 'review_budget', 'audit_budget',
    'candidate_budget', 'scan_budget', 'queue_budget',
    'max_checks', 'check_limit', 'verify_limit',
    'verification_limit', 'review_limit', 'check_quota', 'verify_quota',
    'signoff_quota', 'budget',
)

DEFAULT_BUDGET_FLOOR = 16
# The walk is bounded by the retrieved queue, so the budget only needs the
# shared integer guard; keep the same upper range as other request integers.
BUDGET_MAX = 4_102_444_800


def default_budget(frame):
    """A generous default that mirrors the retrieval rank cap (4x limit)."""
    size = getattr(frame, 'size', 5)
    return max(DEFAULT_BUDGET_FLOOR, size * 4)


def _coerce_budget(value, name):
    return integer(value, name, 1, BUDGET_MAX)


def resolve_check_budget(payload, frame=None):
    """Read the verification budget from a query payload.

    Top-level controls take precedence over the same keys inside ``facts``.
    The canonical aliases are tried first; a final tolerant scan accepts any
    integer control whose name contains ``budget`` (e.g.
    ``sign_check_budget``).  Missing controls fall back to the frame-derived
    default; a present but non-integer / out-of-range value is rejected by the
    shared integer guard.
    """
    fallback = default_budget(frame) if frame is not None else DEFAULT_BUDGET_FLOOR
    if not isinstance(payload, Mapping):
        return fallback
    facts = payload.get('facts')
    facts = facts if isinstance(facts, Mapping) else {}
    for source in (payload, facts):
        for name in BUDGET_KEYS:
            if name in source and source[name] is not None:
                return _coerce_budget(source[name], name)
    for source in (payload, facts):
        for name, value in source.items():
            folded = name.casefold() if isinstance(name, str) else ''
            if value is not None and ('budget' in folded or folded.endswith('_quota')):
                return _coerce_budget(value, name)
    return fallback


def classify_permission(row, requirements, frame):
    """Pinpoint the sign-off authority condition a clause fails.

    The predicate mirrors :func:`ensemblecopy.ensemble_scope.scope_rules.evaluate`
    so the receipt ledger explains a 签收权限不符 rejection with the exact
    dimension (roster part, custodian, session code, release time, take, copy
    mode, half-open window).
    """
    fields = row['fields']
    if requirements.part not in fields.get('roster', ()):
        return 'SIGNOFF_PART_NOT_ROSTER'
    if requirements.custodian != fields.get('custodian'):
        return 'SIGNOFF_CUSTODIAN_MISMATCH'
    if fields.get('edition_tag') != requirements.edition_tag:
        return 'SIGNOFF_SESSION_CODE_MISMATCH'
    if int(fields.get('release_at', 0)) > frame.at:
        return 'SIGNOFF_RELEASE_NOT_VISIBLE'
    if fields.get('take') != requirements.requested_take:
        return 'SIGNOFF_TAKE_MISMATCH'
    if fields.get('copy_mode') == 'internal':
        return 'SIGNOFF_INTERNAL_RECORDING'
    if not row['opens'] <= frame.at < row['closes']:
        return 'SIGNOFF_WINDOW_HALF_OPEN'
    return READY_REASON


@dataclass(frozen=True)
class SignoffVerdict:
    rank: int
    key: str
    revision: int
    routes: tuple
    score: float
    signable: bool
    reason: str
    policy_reason: str
    citation_count: int
    backfilled: bool = False
    decision: object = None

    def to_dict(self):
        return {
            'rank': self.rank,
            'key': self.key,
            'revision': self.revision,
            'routes': list(self.routes),
            'score': self.score,
            'signable': self.signable,
            'reason': self.reason,
            'policy_reason': self.policy_reason,
            'citation_count': self.citation_count,
            'backfilled': self.backfilled,
        }


@dataclass(frozen=True)
class SignoffReceipt:
    budget: int
    checked: int
    verdicts: tuple
    accepted_keys: tuple
    backfilled_keys: tuple
    stop_reason: str
    remaining: int
    status: str
    label: str
    outcome: str
    accepted_decisions: tuple = ()

    @property
    def pending(self):
        return self.status == STATUS_PENDING

    @property
    def budget_exhausted(self):
        return self.stop_reason == STOP_BUDGET

    @property
    def truncated(self):
        # Candidates were cut off by the budget, not by a full delivery slot.
        return self.budget_exhausted and self.remaining > 0

    def to_dict(self):
        return {
            'status': self.status,
            'state': self.outcome,
            'outcome': self.outcome,
            'label': self.label,
            'pending': self.pending,
            'budget': self.budget,
            'checked': self.checked,
            'remaining': self.remaining,
            'budget_exhausted': self.budget_exhausted,
            'truncated': self.truncated,
            'stop_reason': self.stop_reason,
            'signable_count': len(self.accepted_keys),
            'signable_keys': list(self.accepted_keys),
            'delivered_keys': list(self.accepted_keys),
            'backfilled': list(self.backfilled_keys),
            'verdicts': [verdict.to_dict() for verdict in self.verdicts],
        }


def walk_verification_queue(hits, budget, slots, judge):
    """Budgeted rank-order walk with backfill accounting.

    ``judge(rank, hit)`` returns ``(signable, reason)``.  The walk keeps going
    after refusals as long as budget remains and records accepted clauses that
    follow at least one refusal as backfill (补位).  Returns the verdicts as
    ``(records, accepted, backfilled, stop_reason, remaining)`` where
    ``records`` are ``(rank, hit, signable, reason, is_backfill)`` tuples.
    """
    records = []
    accepted = []
    backfilled = []
    saw_refusal = False
    stop = STOP_QUEUE
    for rank, hit in enumerate(hits, 1):
        if len(records) >= budget:
            stop = STOP_BUDGET
            break
        signable, reason = judge(rank, hit)
        is_backfill = bool(signable and saw_refusal)
        records.append((rank, hit, signable, reason, is_backfill))
        if signable:
            accepted.append(hit)
            if is_backfill:
                backfilled.append(hit)
            if len(accepted) >= slots:
                stop = STOP_SLOTS
                break
        else:
            saw_refusal = True
    checked = len(records)
    remaining = len(hits) - checked
    if stop == STOP_QUEUE and checked >= budget and remaining > 0:
        stop = STOP_BUDGET
    return records, accepted, backfilled, stop, remaining


def build_signoff(frame, terms, retrieval, policy, budget=None):
    """Build the sign-off receipt for one answered query.

    ``policy`` is the :class:`ensemblecopy.ensemble_scope.service.ServiceResult`
    that has already adjudicated every retrieved hit exactly once.  The budget
    walk consumes those dispositions in fused rank order; the returned
    ``accepted_decisions`` are the policy decisions in delivery order and are
    used by :func:`ensemblecopy.copy_advice.present.render` to shape ``rows``.
    """
    if budget is None:
        budget = default_budget(frame)
    requirements = RequestDialogue.read(terms.facts)
    decision_by_key = {
        decision.hit.row['key']: decision
        for decision in (*policy.allowed, *policy.withheld)
    }

    def judge(rank, hit):
        decision = decision_by_key.get(hit.row['key'])
        permission_code = classify_permission(hit.row, requirements, frame)
        if decision is not None and decision.eligible:
            return True, READY_REASON
        if decision is not None and decision.reason == 'COPY_TERM_UNSUPPORTED':
            return False, 'COPY_TERM_UNSUPPORTED'
        return False, permission_code

    records, accepted_hits, backfilled_hits, stop, remaining = walk_verification_queue(
        retrieval.hits, budget, frame.size, judge)

    verdicts = []
    accepted_decisions = []
    accepted_keys = []
    backfilled_keys = []
    for rank, hit, signable, reason, is_backfill in records:
        decision = decision_by_key.get(hit.row['key'])
        policy_reason = decision.reason if decision is not None else 'UNADJUDICATED'
        citation_count = len(decision.details.get('citations', ())) if decision is not None else 0
        verdicts.append(SignoffVerdict(
            rank=rank, key=hit.row['key'], revision=hit.row['revision'],
            routes=tuple(hit.routes), score=round(float(hit.score), 6),
            signable=signable, reason=reason, policy_reason=policy_reason,
            citation_count=citation_count, backfilled=is_backfill, decision=decision))
        if signable:
            accepted_keys.append(hit.row['key'])
            if is_backfill:
                backfilled_keys.append(hit.row['key'])
            if decision is not None:
                accepted_decisions.append(decision)

    checked = len(verdicts)
    if accepted_keys:
        status, label, outcome = STATUS_SIGNED, LABEL_SIGNED, OUTCOME_SIGNED
    elif stop == STOP_BUDGET and remaining > 0:
        # 核对预算耗尽且候选被截断：没有找到可签条款 -> 回执记为待核。
        status, label, outcome = STATUS_PENDING, LABEL_PENDING, OUTCOME_PENDING
    elif checked == 0:
        status, label, outcome = STATUS_NO_CANDIDATES, LABEL_NO_CANDIDATES, OUTCOME_NO_CANDIDATES
    else:
        status, label, outcome = STATUS_NO_SIGNABLE, LABEL_NO_SIGNABLE, OUTCOME_NO_SIGNABLE

    return SignoffReceipt(
        budget=budget, checked=checked, verdicts=tuple(verdicts),
        accepted_keys=tuple(accepted_keys), backfilled_keys=tuple(backfilled_keys),
        stop_reason=stop, remaining=remaining, status=status, label=label,
        outcome=outcome, accepted_decisions=tuple(accepted_decisions))


# Convenience aliases for callers/tests that prefer the verb-oriented names.
verify_candidates = build_signoff
select_signable = walk_verification_queue

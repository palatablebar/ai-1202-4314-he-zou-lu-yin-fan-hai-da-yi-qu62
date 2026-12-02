from collections import Counter


def delivery_view(selected, position):
    ref = selected.hit.row
    ranking = {'rank':position,'score':round(selected.value,6),'reason':selected.reason}
    contract = {'key':ref['key'],'group':ref['group'],'label':ref['label'],'revision':ref['revision'],'until':ref['closes']}
    provenance = {'details':dict(selected.details),'sources':list(selected.hit.routes),'matched':list(selected.hit.overlap)}
    return contract | ranking | provenance


def compile_result(frame, query, retrieved, decided, selection=None):
    offered = len(decided.allowed)
    if selection is None:
        kept = min(offered, frame.size)
        slices = [(choice,index) for index,choice in enumerate(decided.allowed,1) if index<=kept]
    else:
        # The budgeted sign-off walk already ordered the accepted decisions in
        # fused rank order and applied the verification budget / slot cap.
        slices = [(choice,index) for index,choice in enumerate(selection,1)]
    kept = len(slices)
    output = [delivery_view(choice,rating) for choice,rating in slices]
    withheld = Counter()
    for violation in decided.withheld:
        withheld.update([violation.reason])
    assessed = len(retrieved.hits)
    if assessed != offered+sum(withheld.values()):
        raise RuntimeError('result ledger differs from the reviewed shortlist')
    indicators = {concept:False for concept in query.positive}
    for document in output:
        for term in document['matched']:
            if term in indicators:
                indicators[term] = True
    coverage = sum(indicators.values())/len(indicators) if indicators else 0
    metrics = dict(rendered=kept,eligible=offered,withheld=len(decided.withheld),
                   considered=assessed,indexed=retrieved.pool_size,query_coverage=coverage)
    return output,withheld,metrics


from collections import Counter
from dataclasses import asdict

from .contracts import Receipt
from ..primitives import Problem


def render(frame, terms, retrieval, policy, signoff=None):
    if terms.edition != policy.edition or retrieval.edition != terms.edition:
        raise Problem('RECEIPT_VERSION_MISMATCH', status=409)
    selection = signoff.accepted_decisions if signoff is not None else None
    entries, reasons, metrics = compile_result(frame, terms, retrieval, policy, selection)
    if entries:
        status = 'matched'
    elif signoff is not None and signoff.pending:
        # 核对预算耗尽且候选被截断、又没有可签条款：回执记为待核。
        status = 'pending_verification'
    else:
        status = 'insufficient_evidence'
    receipt = {'status':status, 'operation':'ask-recording',
               'rows':entries, 'metrics':metrics, 'filters':dict(sorted(reasons.items())),
               'query':{'effective':terms.changed,'follows_context':terms.carried,
                        'changes':[asdict(span) for span in terms.rewrites]},
               'business_checks':policy.review,'retrieval_paths':retrieval.route_counts, 'versions':{'terms':terms.edition,'index':retrieval.edition,
                   'policy':policy.edition,'receipt':policy.edition},
               'business_result':operational_view(entries,reasons,terms), 'copy_authorization': copy_authorization(entries,metrics)}
    if signoff is not None:
        report = signoff.to_dict()
        receipt['signoff'] = report
        # Mirror keys for callers that address the signing receipt by its
        # operational name; both views are the same deterministic ledger.
        receipt['signing'] = report
        receipt['signoff_status'] = signoff.status
        receipt['receipt_state'] = signoff.outcome
        receipt['outcome_label'] = signoff.label
    return Receipt(policy.edition, terms.stamp, policy.signal_head, frame.request, receipt)


def operational_view(rows, suppressed, query):
    citations, revisions = [], {}
    for doc in rows:
        revisions[doc['key']] = doc['revision']
        for passage in doc['details'].get('citations',()):
            citations.append(passage)
    return {'answer': '\n'.join(quote['text'] for quote in citations) or None,
            'citations':citations,'cited_revisions':revisions,'has_evidence':bool(citations)}


def copy_authorization(rows, stat):
    issued = tuple(row for row in rows if row['revision'] > 0)
    maximum_citation_count = sum(len(line['details'].get('citations',())) for line in issued)
    scoped = {}
    for delivered in issued:
        bucket = delivered['group']
        row = {'record':delivered['key'], 'revision':delivered['revision'], 'reason':delivered['reason']}
        scoped.setdefault(bucket,[]).append(row)
    return {'maximum_citation_count':maximum_citation_count,'issued_by_group':scoped,'omitted_candidates':stat['eligible']-stat['rendered']}

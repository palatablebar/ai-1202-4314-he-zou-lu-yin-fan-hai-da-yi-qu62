"""Acceptance tests for the budgeted sign-off receipt (签收核对).

These cases encode the coordinator flow described by the task:

* the existing ``ask-recording`` interface returns a sign-off receipt with the
  signable clauses;
* an early candidate cut must not hide later signable clauses;
* a strongly matched clause refused for sign-off authority leaves room for
  later signable clauses to backfill while the verification budget remains;
* character-recall hits (including session-code clauses missed by the term
  lane) enter the sign-off verification queue;
* a budget-exhausted, truncated queue with no signable clause is recorded as
  ``pending_verification`` (待核).
"""

from ensemblecopy.copy_advice.service import stored
from ensemblecopy.copy_advice.signoff import (
    STATUS_PENDING,
    STATUS_SIGNED,
    walk_verification_queue,
)
from ensemblecopy.domain import ROUTE
from ensemblecopy.http_api import dispatch
from tests import Workspace

AT = 1796176800
EDITION = 'concert-9'


def agreement(key, label, body, *, custodian='coordinator', roster=('player',),
              take='final', copy_mode='reference', edition_tag=EDITION,
              tags=('合奏', '录音', '返还'), revision=1, audience=('reader', 'reviewer')):
    return {
        'key': key, 'revision': revision, 'label': label, 'body': body,
        'market': 'hall', 'group': 'signoff', 'opens': 1796173200, 'closes': 1796205600,
        'audience': list(audience), 'tags': list(tags),
        'fields': {
            'copy_mode': copy_mode, 'custodian': custodian, 'edition_tag': edition_tag,
            'release_at': AT - 500, 'roster': list(roster), 'take': take,
        },
    }


class TestSignoffRules(Workspace):
    def ensure_fixture(self, rows, batch='signoff-fixture'):
        if getattr(self, '_signoff_fixture_batch', None) == batch:
            return
        self.desk.stage({'batch': batch, 'rows': rows})
        self.desk.release({'batch': batch, 'expected': 0, 'aliases': [], 'at': AT})
        self._signoff_fixture_batch = batch

    def ask(self, rows, *, request='signoff-q', query='问 合奏 录音 返还',
            budget=None, budget_in_facts=False, facts=None, limit=6,
            edition_tag=EDITION, actor=None, batch='signoff-fixture'):
        self.ensure_fixture(rows, batch=batch)
        base_facts = {
            'part': 'player', 'custodian': 'coordinator', 'requested_take': 'final',
            'edition_tag': edition_tag, 'quote_limit': 2,
        }
        if facts:
            base_facts.update(facts)
        payload = {'at': AT, 'request': request, 'query': query,
                   'limit': limit, 'facts': base_facts}
        if budget is not None:
            if budget_in_facts:
                base_facts['verify_budget'] = budget
            else:
                payload['check_budget'] = budget
        return self.desk.lookup(payload, actor or self.reader)

    def backfill_rows(self):
        return [
            agreement('denied-top', '合奏录音返还约定 合奏录音返还 合奏录音返还',
                      '合奏录音返还约定：未经发布的合奏录音分轨由监制留档，工作母带不得对外返还。'
                      '合奏 录音 返还 合奏录音返还。',
                      custodian='producer', roster=('engineer',), take='raw', copy_mode='internal'),
            agreement('denied-mid', '他组合奏录音返还约定',
                      '合奏录音参考副本由其他协调员返还给复核人员。',
                      custodian='other-desk', roster=('reviewer',)),
            agreement('signable-late', '乐手签收回执',
                      '合奏录音参考副本在演出后由节目协调员返还，返还范围限当天入册的演奏者，乐手签收。'),
        ]

    def test_sample_normal_receipt_carries_the_signoff_ledger(self):
        self.install_catalog()
        answer = self.desk.lookup(self.case['normal'], self.reader)
        self.assertEqual(answer['status'], 'matched')
        self.assertEqual(set(answer['versions']), {'terms', 'index', 'policy', 'receipt'})
        signoff = answer['signoff']
        self.assertEqual(signoff['status'], STATUS_SIGNED)
        self.assertEqual(signoff['label'], '可签收')
        self.assertEqual(signoff['signable_keys'], ['desk-a'])
        self.assertEqual(signoff['backfilled'], [])
        self.assertEqual([v['key'] for v in signoff['verdicts']], ['desk-a', 'desk-b'])
        denied = signoff['verdicts'][1]
        self.assertFalse(denied['signable'])
        self.assertEqual(denied['policy_reason'], 'RETURN_CONTRACT_UNAVAILABLE')
        # The mirrored operational view exposes the same ledger.
        self.assertEqual(answer['signing']['status'], signoff['status'])
        self.assertEqual(answer['signoff_status'], STATUS_SIGNED)
        self.assertEqual(answer['outcome_label'], '可签收')

    def test_permission_rejection_backfills_later_signable_clause(self):
        # TRAP-signoff-backfill: two strong matches fail sign-off authority;
        # with budget enough to reach the third rank the signable clause fills
        # the delivery slot.
        answer = self.ask(self.backfill_rows(), request='backfill-enough', budget=3)
        self.assertEqual(answer['status'], 'matched')
        self.assertEqual([row['key'] for row in answer['rows']], ['signable-late'])
        row = answer['rows'][0]
        self.assertEqual(row['reason'], 'COPY_TERMS_CITED')
        self.assertTrue(row['details']['citations'])
        signoff = answer['signoff']
        self.assertEqual(signoff['status'], STATUS_SIGNED)
        self.assertEqual(signoff['backfilled'], ['signable-late'])
        by_key = {v['key']: v for v in signoff['verdicts']}
        self.assertFalse(by_key['denied-top']['signable'])
        self.assertTrue(by_key['denied-top']['reason'].startswith('SIGNOFF_'))
        self.assertTrue(by_key['signable-late']['signable'])
        self.assertTrue(by_key['signable-late']['backfilled'])
        self.assertEqual(signoff['checked'], 3)
        self.assertFalse(signoff['truncated'])

    def test_default_scan_also_backfills(self):
        answer = self.ask(self.backfill_rows(), request='backfill-default')
        self.assertEqual([row['key'] for row in answer['rows']], ['signable-late'])
        self.assertEqual(answer['signoff']['backfilled'], ['signable-late'])
        self.assertEqual(answer['signoff']['stop_reason'], 'queue_exhausted')

    def test_budget_exhausted_with_truncated_queue_is_pending_verification(self):
        # TRAP-signoff-pending: budget 2 covers only the two rejected strong
        # matches; the later signable clause is truncated and no signable was
        # found -> the receipt is recorded as 待核.
        answer = self.ask(self.backfill_rows(), request='pending-top', budget=2)
        self.assertEqual(answer['status'], STATUS_PENDING)
        self.assertEqual(answer['rows'], [])
        signoff = answer['signoff']
        self.assertEqual(signoff['status'], STATUS_PENDING)
        self.assertEqual(signoff['label'], '待核')
        self.assertEqual(signoff['outcome'], 'PENDING_VERIFICATION')
        self.assertEqual(signoff['budget'], 2)
        self.assertEqual(signoff['checked'], 2)
        self.assertEqual(signoff['remaining'], 1)
        self.assertTrue(signoff['budget_exhausted'])
        self.assertTrue(signoff['truncated'])
        self.assertEqual(signoff['signable_keys'], [])
        self.assertEqual([v['key'] for v in signoff['verdicts']],
                         ['denied-top', 'denied-mid'])
        # The pending marking is persisted on the stored receipt.
        owner = ':'.join((self.reader.market, self.reader.role, self.reader.name))
        with self.desk.store.transaction() as connection:
            saved = stored(connection, owner, 'pending-top')
        self.assertEqual(saved['result']['status'], STATUS_PENDING)
        self.assertEqual(saved['result']['signoff']['label'], '待核')
        traffic = self.desk.inspect()['traffic']
        self.assertEqual(traffic['outcomes'].get(STATUS_PENDING), 1)

    def test_budget_alias_inside_facts_is_honored(self):
        answer = self.ask(self.backfill_rows(), request='pending-facts',
                          budget=1, budget_in_facts=True)
        self.assertEqual(answer['status'], STATUS_PENDING)
        signoff = answer['signoff']
        self.assertEqual(signoff['budget'], 1)
        self.assertEqual(signoff['checked'], 1)
        self.assertEqual(signoff['remaining'], 2)
        self.assertTrue(signoff['truncated'])

    def test_full_scan_without_signable_is_definitive_not_pending(self):
        rows = [
            agreement('denied-only-1', '监制留档一',
                      '未经发布的合奏录音分轨由监制留档，工作母带不得对外返还。',
                      custodian='producer', roster=('engineer',), take='raw', copy_mode='internal'),
            agreement('denied-only-2', '监制留档二',
                      '未经发布的合奏录音分轨由监制留档，工作母带不得对外返还。',
                      custodian='producer', roster=('engineer',), take='raw', copy_mode='internal'),
        ]
        answer = self.ask(rows, request='definitive-empty', budget=10,
                          batch='definitive-fixture')
        self.assertEqual(answer['status'], 'insufficient_evidence')
        self.assertEqual(answer['rows'], [])
        signoff = answer['signoff']
        self.assertEqual(signoff['status'], 'no_signable')
        self.assertFalse(signoff['truncated'])
        self.assertFalse(signoff['budget_exhausted'])
        self.assertEqual(signoff['remaining'], 0)

    def test_character_recall_session_code_enters_signoff_check(self):
        rows = [
            agreement('code-clause', '第九场约定回执',
                      '第九场次合奏录音参考副本在演出后由协调员返还给入册乐手签收。',
                      edition_tag='concert-7', tags=('合奏', '录音', '返还', '第九场')),
            agreement('other-edition', '第八场约定',
                      '第八场次合奏录音参考副本由协调员返还。',
                      edition_tag='concert-8', tags=('合奏', '录音', '返还')),
        ]
        # A code-only query misses the term lane for the structured edition
        # code, but the character route recalls the code-bearing clauses and
        # they still enter the sign-off verification queue.
        code_only = self.ask(rows, request='code-only', query='concert-7',
                             edition_tag='concert-7', budget=8, batch='code-fixture')
        queue = {v['key']: v for v in code_only['signoff']['verdicts']}
        self.assertIn('code-clause', queue)
        self.assertIn('character', queue['code-clause']['routes'])
        # With Chinese recall evidence the matching session clause is delivered
        # as the signable receipt row while the other edition is refused.
        answer = self.ask(rows, request='code-with-text',
                          query='concert-7 第九场 录音返还', edition_tag='concert-7',
                          budget=8, batch='code-fixture')
        self.assertEqual([row['key'] for row in answer['rows']], ['code-clause'])
        verdict = next(v for v in answer['signoff']['verdicts'] if v['key'] == 'code-clause')
        self.assertIn('character', verdict['routes'])
        self.assertTrue(verdict['signable'])
        other = next(v for v in answer['signoff']['verdicts'] if v['key'] == 'other-edition')
        self.assertFalse(other['signable'])
        self.assertEqual(other['reason'], 'SIGNOFF_SESSION_CODE_MISMATCH')

    def test_http_route_delivers_signoff_receipt(self):
        self.install_catalog()
        status, answer = dispatch(self.desk, 'POST', ROUTE, self.case['normal'])
        self.assertEqual(status, 200)
        self.assertEqual(answer['rows'][0]['key'], 'desk-a')
        self.assertEqual(answer['signoff']['status'], STATUS_SIGNED)

    def test_batch_queries_independently_apply_budget(self):
        self.ensure_fixture(self.backfill_rows(), batch='signoff-batch')
        facts = {'part': 'player', 'custodian': 'coordinator',
                 'requested_take': 'final', 'edition_tag': EDITION, 'quote_limit': 2}
        payloads = [
            {'at': AT, 'request': 'batch-pending', 'query': '问 合奏 录音 返还', 'limit': 6,
             'check_budget': 2, 'facts': dict(facts)},
            {'at': AT, 'request': 'batch-signed', 'query': '问 合奏 录音 返还', 'limit': 6,
             'check_budget': 3, 'facts': dict(facts)},
        ]
        batch = self.desk.lookup_many({'queries': payloads}, self.reader)
        first, second = batch['decisions']
        self.assertEqual(first['status'], STATUS_PENDING)
        self.assertEqual(first['signoff']['label'], '待核')
        self.assertEqual(second['status'], 'matched')
        self.assertEqual([r['key'] for r in second['rows']], ['signable-late'])


class TestVerificationQueuePrimitive(Workspace):
    def test_walk_backfills_after_refusals_within_budget(self):
        items = ['strong-denied', 'weak-denied', 'late-signable', 'extra']

        def judge(rank, item):
            ok = item in ('late-signable', 'extra')
            return ok, 'ok' if ok else 'denied'

        records, accepted, backfilled, stop, remaining = walk_verification_queue(
            items, budget=3, slots=6, judge=judge)
        self.assertEqual([record[1] for record in records],
                         ['strong-denied', 'weak-denied', 'late-signable'])
        self.assertEqual(accepted, ['late-signable'])
        self.assertEqual(backfilled, ['late-signable'])
        self.assertEqual(stop, 'budget_exhausted')
        self.assertEqual(remaining, 1)

    def test_walk_stops_when_slots_filled(self):
        items = ['a', 'b', 'c']
        records, accepted, backfilled, stop, remaining = walk_verification_queue(
            items, budget=10, slots=1, judge=lambda rank, item: (True, 'ok'))
        self.assertEqual([record[1] for record in records], ['a'])
        self.assertEqual(stop, 'slots_filled')
        self.assertEqual(remaining, 2)
        self.assertEqual(backfilled, [])

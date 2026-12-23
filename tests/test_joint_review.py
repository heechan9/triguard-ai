"""Synthetic checks for delayed observations, sampling, receipts and time limits."""
import copy
from fractions import Fraction
from itertools import combinations, permutations
import unittest
from unittest.mock import patch

import numpy as np

from scripts import joint_review as jr, joint_summary as js, review_controls as rc


class Sampling(unittest.TestCase):
    def test_draw_respects_top_eight_without_replacement(self):
        ids = np.arange(80)[::-1]
        values = np.full(80, .5)
        picks = jr.pick(ids, values, ids < 20, np.random.default_rng(42))
        self.assertEqual(ids[picks["sample"][:8]].tolist(), list(range(8)))
        self.assertEqual(len(set(picks["sample"])), 10)
        self.assertEqual(ids[picks["two"]].tolist(), [0, 1, *range(20,28)])
        self.assertEqual(ids[picks["four"]].tolist(), [0, 1, 2, 3, *range(20,26)])

    def test_bad_permutations(self):
        for bad in (np.arange(9), np.arange(10)+1, [0]*10, np.arange(10.) ):
            with self.assertRaises(ValueError):
                jr.split_sample(bad, np.random.default_rng(1))

    def test_exact_sample_space(self):
        # 2 certain, 2 out of 8, three positives overall.
        totals = []
        for rest in combinations(range(2,10), 2):
            keys = [0,1,*rest]
            totals.append(js.estimate(10, keys[:2], keys[2:], {i:i in {1,3,6} for i in keys}))
        self.assertEqual([totals.count(i) for i in (1,5,9)], [15,12,1])
        self.assertEqual(sum(totals)/len(totals), 3)
        self.assertEqual(js.no_hit_probability(8,2,2), Fraction(15,28))

    def test_unconfirmed_is_not_negative(self):
        self.assertIsNone(js.estimate(10,[1],[2,3],{1:True,2:False}))
        self.assertIsNone(js.estimate(10,[1],[2,3],{1:True,2:False,3:None}))
        self.assertIsNone(js.estimate(10,[1],[],{1:True}))
        with self.assertRaises(ValueError):
            js.estimate(10,[1],[1,3],{1:True,3:True})
        with self.assertRaises(ValueError):
            js.no_hit_probability(8,9,2)

    def test_three_views_keep_head_and_rotate_unseen(self):
        ids = np.arange(20)
        views = jr.repeated(ids, [np.ones(20)]*3, [ids<12]*3)
        self.assertEqual([v['rotate'][-2:] for v in views], [[8,9],[10,11],[12,13]])
        for v in views:
            self.assertEqual(v['median'][:8], v['rotate'][:8])
        self.assertEqual(jr.rotate(ids, ids, set(ids)).tolist(), list(range(10)))
        self.assertEqual(jr.rotate(ids, ids, set(ids[:-1])).tolist(), [*range(8),19,8])

    def test_occurrence_and_unique_denominators(self):
        windows = []
        for seed in (300,301):
            views = [{k:[*range(9),9+i] for k in ('median','two','rotate')} for i in range(3)]
            windows.append((str(seed)+'/0',dict(positives=[9,15],rounds=views)))
        r = js.round_stats(windows)['median']
        self.assertEqual((r['unique'],r['missed_occurrences'],r['missed_three'],r['caught']),(24,10,2,2))
        self.assertEqual(r['ids'],['300/0/15','301/0/15'])


class JointReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        trained = []
        def fit(x,y,seed):
            trained.append((len(y), int(x[-1,0])))
            return None
        def simulation(size, rng):
            x = np.zeros((size,7))
            x[:,0] = np.arange(size)
            return x, np.arange(size)%3
        def visible(model, x, mask, med):
            if not np.array_equal(np.isnan(x[:,5]),mask):
                raise ValueError('unredacted measurement')
            return np.zeros(len(x))
        with patch.object(jr,'_simulation',simulation), patch.object(jr,'fit',fit), \
                patch.object(jr,'_quota',return_value=(np.zeros((300,7)),np.zeros(300))), \
                patch.object(jr,'score',return_value=(np.ones(2000),None)), \
                patch.object(jr,'model_hash',return_value='f'*64), patch.object(jr,'visible_scores',visible):
            cls.fixture=jr.one_seed(300)
        cls.trained=trained

    def cohorts(self):
        return [dict(copy.deepcopy(self.fixture),seed=i) for i in range(300,310)]

    def test_late_labels_excluded_and_fits_shared(self):
        self.assertEqual(self.trained,[(300,0),(2300,1999),(4300,3999),(6300,5999),(8300,7999)])
        self.assertEqual([w['panels']['14']['available'] for w in self.fixture['windows']], [0,0,0,0,2000])
        self.assertEqual(jr.admitted([0,1,2],3,2).tolist(), [True,False,False])

    def test_common_rows_and_denominators(self):
        summary=js.summarize(self.cohorts())
        self.assertEqual((summary['rows'],summary['reviews'],summary['windows']), (100000,500,50))
        for cases in summary['grid'].values():
            for case in cases.values():
                rows=case['policies']
                for r in rows.values():
                    self.assertEqual(r['hits']-rows['median']['hits'],r['gained']-r['lost'])
                    self.assertEqual(r['hits'], r['observed']+r['masked_hits'])
                self.assertEqual(rows['four']['limits']['12']['joint'],0)
                self.assertIsNone(rows['four']['limits']['12']['delta'])

    def test_reject_duplicate_seeds_and_future_data(self):
        runs=self.cohorts()
        runs[-1]['seed']=300
        with self.assertRaises(ValueError):
            js.summarize(runs)
        runs[-1]['seed']=309
        runs[0]['windows'][0]['panels']['2']['available']=2000
        with self.assertRaises(ValueError):
            js.summarize(runs)

    def test_unknown_or_noninteger_ids(self):
        for picks in ([False], [1.0], [0,0], [-1], [2000]):
            with self.assertRaises(ValueError):
                js.checked_ids(picks,0)
        with self.assertRaises(ValueError):
            js.strict_object([('seed',1),('seed',2)])

    def test_wrong_window_or_sample_rejected(self):
        runs=self.cohorts()
        w=runs[0]['windows'][0]
        w['panels']['2']['cases']['5']['selected']['sample'].reverse()
        with self.assertRaises(ValueError):
            js.summarize(runs)
        with self.assertRaises(ValueError):
            js.checked_ids([1],2000)

    def test_rotation_slots_never_repeat_an_earlier_selection(self):
        for round_index in (1, 2):
            runs = self.cohorts()
            rounds = runs[0]['windows'][0]['rounds']
            rotated = rounds[round_index]['rotate']
            old = next(i for i in rounds[0]['rotate'] if i not in rotated)
            rotated[-1] = old
            self.assertEqual(len(set(rotated)), 10)
            with self.assertRaisesRegex(ValueError, "Rotation repeated"):
                js.summarize(runs)

    def test_zero_is_not_a_boolean_or_fractional_count(self):
        for key in ('start', 'available', 'pending'):
            runs = self.cohorts()
            w = runs[0]['windows'][0]
            (w if key == 'start' else w['panels']['2'])[key] = False
            with self.assertRaises(ValueError):
                js.summarize(runs)

    def test_early_overrun_cannot_be_offset_by_later_savings(self):
        rows=[dict(key='a',cost=14,base_cost=10,tp=8,base=1),
              dict(key='b',cost=10,base_cost=10,tp=2,base=3)]
        self.assertEqual(js.budget(rows,12),dict(over=1,first='a',joint=1,delta=-1))
        rows[1]['base_cost']=13
        self.assertIsNone(js.budget(rows,12)['delta'])
        self.assertEqual(js.budget(rows,14)['delta'],6)


class ReviewControls(unittest.TestCase):
    def test_retransmission_and_conflict(self):
        a=rc.examples()['receipts'][0]
        for rows in permutations([a,dict(a),dict(a,count=9)]):
            reasons,records=rc.ledger(rows,'demo',1)
            self.assertEqual(reasons,['conflict']*3)
            self.assertEqual(records[(0,'ranking')],'conflict')
        self.assertEqual(rc.ledger([a,a],'demo',1)[0],['usable','duplicate'])

    def test_bound_to_revision_and_types(self):
        a=rc.examples()['receipts'][0]
        rows=[dict(a,session='other'),dict(a,revision=0),dict(a,count=True),dict(a,complete='false'),
              dict(a,unknown=0),dict(a,age=-1),dict(a,revision=1.0),dict(a,age=3)]
        reasons,_=rc.ledger(rows,'demo',1)
        self.assertEqual(reasons,['historical']*2+['malformed']*5+['stale'])

    def test_stage_budget_and_timing(self):
        example=rc.examples()
        self.assertEqual(len(example['reasons']),len(example['receipts']))
        self.assertEqual(example['issues'][:4], [['audit/absent'],['shared_origin'],
                                                ['audit/conflict'],['capture/overrun']])
        self.assertEqual(example['reasons'][3], 'malformed')
        self.assertEqual(example['reasons'][11:13], ['incomplete','stale'])
        self.assertEqual(example['issues'][4], ['ranking/incomplete','audit/stale'])
        self.assertEqual(example['recovery'], ['hold']*5+['recheck','clear'])
        self.assertEqual(example['timing'],'wrong_time')
        self.assertEqual(rc.alert([('other',4)],'delay',3,5),'missing')
        self.assertEqual(rc.alert([('delay',5)],'delay',3,5),'on_time')
        self.assertIn('capture/unmeasured',rc.checkpoint({},3,{'check':2}))

    def test_recovery_is_consecutive_and_escalates_immediately(self):
        self.assertEqual(rc.recover([(0,True),(2,True),(3,True),(4,False),(5,True)]),
                         ['recheck','recheck','clear','hold','recheck'])
        for bad in ([(1,1)], [(1,True),(1,True)]):
            with self.assertRaises(ValueError):
                rc.recover(bad)


if __name__=='__main__':
    unittest.main()

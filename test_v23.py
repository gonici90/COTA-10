import unittest
import adaptive_1x2 as model
from test_model_v20 import season,game
import football_independent_live as live
import market_engine as engine
import backtest_pro_multimarket as replay


class AdaptiveTests(unittest.TestCase):
    def test_learns_and_reproduces(self):
        games = tuple((i,'A','B',3,0) for i in range(12))
        p = model.probabilities(*model.train(games),'A','B')[0]
        self.assertAlmostEqual(sum(p),1)
        self.assertGreater(p[0],.44)
        model.train.cache_clear()
        self.assertEqual(p,model.probabilities(*model.train(games),'A','B')[0])
        self.assertLess(model.probabilities(*model.train(games),'B','A')[0][0],.44)

    def test_no_same_day_or_future(self):
        data = season()
        f = game(999,40,'A','B',3,0)
        def pred(history):
            return live._independent_model(engine,f,history)[1]['adaptive_1x2']
        self.assertEqual(pred(data),pred(data[:160]))
        self.assertNotEqual(pred(data),pred(data[:152]))

    def test_paired(self):
        data = season()
        day = replay.replay_day('2024-02-29',data[-4:],{'1':data},10.)
        r = model.report([day])
        self.assertEqual(r['n'],4)
        self.assertTrue(0 <= r['adaptive'] <= 2)
        self.assertTrue(0 <= r['adaptive_hits'] <= 4)

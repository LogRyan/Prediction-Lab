import unittest,json
from engine import managed_exit,sized_budget,fixed_config
class Policy(unittest.TestCase):
 def test_manual(self):
  p={'detail':json.dumps({'entry_type':'manual'}),'at':0,'minutes':5}
  for net in (0,7,12,15.99): self.assertIsNone(managed_exit(p,{'complete':True,'net':net},10,.99,-1,5,-1,-1,100))
  self.assertIn('60%',managed_exit(p,{'complete':True,'net':16},10,.5,0,6,0,0,1))
 def test_sizing(self):
  self.assertLess(sized_budget(1000,1000,0,.55,.5),sized_budget(1000,1000,0,.9,.5))
  self.assertLess(sized_budget(500,1000,0,.9,.5),sized_budget(1000,1000,0,.9,.5))
 def test_hold(self):
  p={'detail':'{}','at':0,'minutes':5}
  self.assertIsNone(managed_exit(p,{'complete':True,'net':12},10,.7,-1,2,-1,-1,10))
  self.assertIsNotNone(managed_exit(p,{'complete':True,'net':7},10,.7,0,0,0,0,1))
 def test_defaults(self): self.assertEqual(fixed_config({'risk':99})['risk'],8.0)

 def test_eight_percent_cap(self):
  self.assertAlmostEqual(sized_budget(1000,1000,0,1,.5),80)
  self.assertAlmostEqual(sized_budget(500,1000,0,1,.5),40)
  self.assertAlmostEqual(sized_budget(1000,1000,170,1,.5),10)

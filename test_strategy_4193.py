import unittest
from engine import risk_budget, managed_exit
class StrategyTests(unittest.TestCase):
 def test_risk(self):
  args=(1000,1000,0,.8,.5,.01,150,5)
  self.assertLess(risk_budget(*args,scale=True),risk_budget(*args))
  self.assertLessEqual(risk_budget(*args),80)
  self.assertLess(risk_budget(1000,1000,0,.8,.5,.08,150,5),risk_budget(*args))
 def test_adaptive_exit(self):
  p={'detail':'{}','at':0,'end':300,'minutes':5,'qty':20}
  self.assertIn('Adaptive exit',managed_exit(p,{'complete':True,'net':7},10,.2,0,0,-.3,-.03,100))
  self.assertIsNone(managed_exit(p,{'complete':True,'net':7},10,.8,0,0,0,0,100))

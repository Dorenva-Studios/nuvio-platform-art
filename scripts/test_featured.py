import unittest
from featured import combine
class FeaturedTests(unittest.TestCase):
 def test_order_and_type(self):
  rows=[dict(id='tt1234567',type='series'),dict(id='tt7654321',type='movie')]
  self.assertEqual(combine({'movie':rows[1:],'series':rows[:1]},[{'id':r['id']} for r in rows]),rows)
 def test_missing_rejected(self):
  with self.assertRaises(ValueError):combine({'movie':[]},[{'id':'tt1234567'}])

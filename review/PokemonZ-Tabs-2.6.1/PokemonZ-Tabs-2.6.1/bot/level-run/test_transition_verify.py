import unittest
from transition_verify import TransitionVerifier, TransitionVerificationError


class FakeClock:
    def __init__(self): self.now = 0.0
    def __call__(self): return self.now
    def sleep(self, seconds): self.now += seconds


class TransitionVerifierTests(unittest.TestCase):
    def build(self, observations, matches, expected=None, timeout=1):
        clock=FakeClock(); committed=[]; events=[]
        def observe(): return observations.pop(0) if observations else (None,None)
        def locate(frame, area): return matches.pop(0) if matches else None
        verifier=TransitionVerifier(observe=observe,locate=locate,
            commit=lambda frame,tile: committed.append((frame,tile)),
            emit=lambda event,**kw: events.append((event,kw)),clock=clock,sleep=clock.sleep)
        return verifier,committed,events

    def test_requires_area_stability_and_two_nearby_matches(self):
        v,committed,events=self.build(
            [('old','Old'),('new1','New'),('new2','New'),('new3','New')],
            [(0.82,(10,20)),(0.79,(10,21))])
        result=v.verify('Old',timeout=1)
        self.assertEqual(result['area'],'New')
        self.assertEqual(result['tile'],(10,21))
        self.assertEqual(committed,[('new3',(10,21))])
        self.assertEqual(len(events),1)

    def test_expected_area_rejects_other_area(self):
        v,committed,_=self.build(
            [('wrong','Wrong'),('right1','Right'),('right2','Right'),('right3','Right')],
            [(0.8,(4,4)),(0.8,(4,4))])
        result=v.verify('Old',expected_area='Right',timeout=1)
        self.assertEqual(result['area'],'Right')
        self.assertEqual(len(committed),1)

    def test_far_apart_matches_do_not_commit(self):
        v,committed,_=self.build(
            [('n1','New'),('n2','New'),('n3','New'),('n4','New')],
            [(0.9,(1,1)),(0.9,(20,20)),(0.9,(2,2)),(0.9,(21,21))],timeout=.5)
        with self.assertRaises(TransitionVerificationError):
            v.verify('Old',timeout=.5)
        self.assertEqual(committed,[])

    def test_same_area_never_counts_as_transition(self):
        v,committed,_=self.build([('a','Old')]*10,[(.9,(1,1))]*10,timeout=.5)
        with self.assertRaises(TransitionVerificationError):
            v.verify('Old',timeout=.5)
        self.assertEqual(committed,[])

if __name__=='__main__': unittest.main()

import unittest
from issues import evaluate, transitions


class IssuePolicy(unittest.TestCase):
    def history(self, quiet, verify=True):
        first = {"version":"0","reported":["tree"],"fixed":["tree"]}
        if verify:
            first["verified"] = {"tree":"Walked around obstruction"}
        return {"issues":{"tree":"Pathing"},"pending_reports":[],
                "updates":[first]+[{"version":str(n+1),"reported":[]} for n in range(quiet)]}

    def states(self, h):
        return evaluate(h, [u["version"] for u in h["updates"]])

    def test_count_only_later_logs(self):
        self.assertEqual(self.states(self.history(0))["tree"].quiet,0)
        before=self.states(self.history(9))
        after=self.states(self.history(10))
        self.assertEqual(before["tree"].status,"Watching")
        self.assertEqual(after["tree"].status,"Resolved")
        self.assertTrue(transitions(before,after))
        self.assertFalse(transitions(after,self.states(self.history(11))))

    def test_needs_verification(self):
        self.assertEqual(self.states(self.history(12,False))["tree"].status,"Needs verification")

    def test_repeat_at_ten_resets_and_requires_another_fix(self):
        h=self.history(20)
        h["updates"][10]["reported"]=["tree"]
        self.assertEqual(self.states(h)["tree"].status,"Open")
        h["updates"][11]["fixed"]=["tree"]
        issue=self.states(h)["tree"]
        self.assertEqual((issue.quiet,issue.evidence),(9,""))

    def test_pending_reopens_resolved(self):
        h=self.history(12)
        closed=self.states(h)
        h["pending_reports"]=["tree"]
        current=self.states(h)
        self.assertTrue(transitions(closed,current))
        self.assertEqual(current["tree"].status,"Open")

    def test_reject_duplicate_missing_or_unreviewed_logs(self):
        h=self.history(2)
        with self.assertRaises(ValueError):
            evaluate(h,["0","1","2","3"])
        h["updates"][2]["version"]="1"
        with self.assertRaises(ValueError):
            self.states(h)
        h=self.history(2)
        del h["updates"][1]["reported"]
        with self.assertRaises(ValueError):
            self.states(h)

    def test_unrelated_reports_do_not_reset_another_issue(self):
        h=self.history(10)
        h["issues"]["heal"]="Heal"
        h["updates"][8]["reported"]=["heal"]
        self.assertEqual(self.states(h)["tree"].status,"Resolved")
        self.assertEqual(self.states(h)["heal"].status,"Open")

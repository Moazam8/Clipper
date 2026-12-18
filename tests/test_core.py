import unittest
from app import BadRequest, clock, srt_rows, suggest, validate

class Core(unittest.TestCase):
    def test_time_fallback(self):
        self.assertEqual(suggest(20,[])[0]["end"],20)
        self.assertEqual(suggest(100,[])[-1]["end"],100)
    def test_local_ranker(self):
        transcript=[(i,i+2.5,f"Here is tip number {i}.") for i in range(0,92,3)]
        cuts=suggest(95,transcript)
        self.assertGreater(len(cuts),1)
        self.assertTrue(all(0<=c["start"]<c["end"]<=95 and c["end"]-c["start"]<=35.001 for c in cuts))
    def test_srt_offset(self):
        self.assertEqual(clock(60.125),"00:01:00,125")
        self.assertIn("00:00:00,000 --> 00:00:00,500",srt_rows([(2,3,"Hello")],2.5,4))
        self.assertEqual(srt_rows([(2,3,"Hello")],4,5),"")
    def test_validation(self):
        args=dict(start=1,end=3,shape="vertical",focus=.75,captions=True)
        self.assertEqual(validate(args,10),(1,3,"vertical",.75,True))
        for invalid in [dict(focus=float("nan")),dict(shape=[]),dict(end=11),dict(start=True)]:
            with self.assertRaises(BadRequest):
                validate(args|invalid,10)

if __name__=="__main__":
    unittest.main()

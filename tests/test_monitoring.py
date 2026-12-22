import unittest
import pandas as pd
from reporting.monitoring import detect_exceptions,audit_summary
class MonitoringTests(unittest.TestCase):
    def test_exceptions(self):
        d=pd.DataFrame({"month":["2025-01","2025-02","2025-04"],"department":["Ops"]*3,"region":["India"]*3,"amount":[100,150,10]})
        result=detect_exceptions(d)
        self.assertEqual(result.exception.tolist(),[False,True,False])
        self.assertAlmostEqual(result.change_pct.iloc[1],50)
    def test_zero_baseline(self):
        d=pd.DataFrame({"month":["2025-01","2025-02"],"department":["Ops"]*2,"region":["India"]*2,"amount":[0,100]})
        self.assertFalse(detect_exceptions(d).exception.any())
    def test_audit(self):
        d=pd.DataFrame({"status":["success","failed","report_failed"],"rows_loaded":[4,0,2]})
        self.assertEqual(audit_summary(d)["failed"],2)

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import trace


class TraceTests(unittest.TestCase):
    def test_trace_persists_text_routes_and_results_with_secrets_redacted(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(trace,'PATH',Path(directory)/'agent.jsonl'), \
                patch.dict('os.environ',{'SARVAM_API_KEY':'unit-secret'}):
            trace.logger.cache_clear()
            try:
                trace.record('conversation','turn',{'type':'request','text':'शर्मा जी का बकाया देखो'})
                trace.record('conversation','turn',{'type':'route','specialists':['reports'],'probabilities':{'reports':.53}})
                trace.record('conversation','turn',{'type':'error','message':'unit-secret'})
                rows=[json.loads(line) for line in trace.PATH.read_text().splitlines()]
                self.assertEqual(rows[0]['text'],'शर्मा जी का बकाया देखो')
                self.assertEqual(rows[1]['probabilities']['reports'],.53)
                self.assertEqual(rows[2]['message'],'[redacted]')
            finally:
                logger=trace.logger()
                for handler in logger.handlers[:]:
                    handler.close();logger.removeHandler(handler)
                trace.logger.cache_clear()

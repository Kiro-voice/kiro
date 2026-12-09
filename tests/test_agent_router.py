import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from agent import router


class RouterTests(unittest.IsolatedAsyncioTestCase):
    async def decide(self, probabilities, history=None, primary=None, addressed=True):
        response = SimpleNamespace(answers={k: SimpleNamespace(noul=v) for k, v in probabilities.items()},
                                   usage=SimpleNamespace(input_tokens=100))
        candidates = {key: value for key, value in probabilities.items() if key in router.DOMAINS}
        winner = max(candidates, key=candidates.get)
        chosen = primary or (winner if candidates[winner] >= .6 else 'general')
        response.answers['primary'] = SimpleNamespace(choice=chosen)
        client = Mock()
        client.decisions.create = AsyncMock(return_value=response)
        with patch.object(router, 'client', return_value=client):
            result = await router.route('A mixed request', history or [], addressed)
        self.choices = set(client.decisions.create.call_args.kwargs['questions']['primary']['criteria'])
        self.assertEqual(client.decisions.create.await_count, 1)
        self.assertEqual(set(client.decisions.create.call_args.kwargs['questions']),
                         set(router.DOMAINS) | {'primary'} | ({'followup'} if history else set()))
        return result

    async def test_multiple_specialists_can_be_selected_in_one_request(self):
        result = await self.decide({'sales': .98, 'inventory': .01, 'reports': .02, 'memory': .95})
        self.assertEqual(result['specialists'], ['sales', 'memory'])

    async def test_uncertainty_and_greetings_have_no_write_tools(self):
        result = await self.decide({'sales': .55, 'inventory': .01, 'reports': .01, 'memory': .01})
        self.assertEqual(result['specialists'], ['general'])
        self.assertTrue(result['uncertain'])
        result = await self.decide(dict.fromkeys(router.DOMAINS, .01))
        self.assertEqual(result['specialists'], ['general'])
        self.assertFalse(result['uncertain'])

    async def test_followup_question_uses_the_same_prism_request(self):
        result = await self.decide({'sales':.01,'inventory':.95,'reports':.01,'memory':.01,'followup':.99},
                                  [{'user':'100 Maggi aaye','assistant':'Confirm?','receipts':[]}])
        self.assertTrue(result['followup'])

    async def test_primary_business_route_handles_a_score_below_threshold(self):
        result = await self.decide({'sales':.2,'inventory':.09,'reports':.53,'memory':.02}, primary='reports')
        self.assertEqual(result['specialists'],['reports'])

    async def test_the_best_scoring_specialist_also_runs_when_prisms_choice_disagrees(self):
        result = await self.decide({'sales': .48, 'inventory': .04, 'reports': .19, 'memory': .05}, primary='inventory')
        self.assertEqual(result['specialists'], ['sales', 'inventory'])
        result = await self.decide({'sales': .07, 'inventory': .18, 'reports': .06, 'memory': .04}, primary='inventory')
        self.assertEqual(result['specialists'], ['inventory'])

    async def test_primary_does_not_add_an_unneeded_agent_when_a_category_is_selected(self):
        result = await self.decide({'sales':.42,'inventory':.16,'reports':.67,'memory':.17}, primary='sales')
        self.assertEqual(result['specialists'],['reports'])

    async def test_not_for_kiro_only_without_the_wake_word_and_when_no_specialist_is_needed(self):
        result = await self.decide(dict.fromkeys(router.DOMAINS, .01), primary='not_for_kiro', addressed=False)
        self.assertIn('not_for_kiro', self.choices)
        self.assertTrue(result['not_for_kiro'])
        result = await self.decide({'sales': .9, 'inventory': .01, 'reports': .01, 'memory': .01}, primary='not_for_kiro', addressed=False)
        self.assertFalse(result['not_for_kiro'])
        await self.decide(dict.fromkeys(router.DOMAINS, .01))
        self.assertNotIn('not_for_kiro', self.choices)  # "Kiro" was said: it's always meant for kiro

    async def test_off_topic_only_when_no_shop_specialist_is_needed(self):
        result = await self.decide(dict.fromkeys(router.DOMAINS, .01), primary='off_topic')
        self.assertTrue(result['off_topic'])
        result = await self.decide({'sales': .95, 'inventory': .01, 'reports': .01, 'memory': .01}, primary='off_topic')
        self.assertFalse(result['off_topic'])
        self.assertEqual(result['specialists'], ['sales'])

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from agent import router


class RouterTests(unittest.IsolatedAsyncioTestCase):
    async def decide(self, probabilities, history=None, primary=None, addressed=True, turn='request', waiting=False, confidence=.9):
        response = SimpleNamespace(answers={k: SimpleNamespace(noul=v) for k, v in probabilities.items()},
                                   usage=SimpleNamespace(input_tokens=100))
        candidates = {key: value for key, value in probabilities.items() if key in router.DOMAINS}
        winner = max(candidates, key=candidates.get)
        chosen = primary or (winner if candidates[winner] >= .6 else 'general')
        response.answers['primary'] = SimpleNamespace(choice=chosen)
        response.answers['turn'] = SimpleNamespace(choice=turn, probabilities={turn: confidence})
        client = Mock()
        client.decisions.create = AsyncMock(return_value=response)
        with patch.object(router, 'client', return_value=client):
            result = await router.route('A mixed request', history or [], addressed, waiting)
        self.choices = set(client.decisions.create.call_args.kwargs['questions']['primary']['criteria'])
        self.kinds = set(client.decisions.create.call_args.kwargs['questions']['turn']['criteria'])
        self.assertEqual(client.decisions.create.await_count, 1)
        self.assertEqual(set(client.decisions.create.call_args.kwargs['questions']),
                         set(router.DOMAINS) | {'primary', 'turn'})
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

    async def test_the_turn_kinds_offered_follow_what_kiro_said_last(self):
        quiet = dict.fromkeys(router.DOMAINS, .01)
        result = await self.decide(quiet, [{'user': '<request>', 'assistant': '<item> कितने आए हैं?'}], turn='answer')
        self.assertTrue(result['followup'])
        self.assertEqual(self.kinds, {'request', 'not_for_kiro', 'undo', 'answer'})
        await self.decide(quiet, [{'user': '<request>', 'assistant': 'ठीक है, बिक्री सेव कर दी।'}])
        self.assertEqual(self.kinds, {'request', 'not_for_kiro', 'undo', 'acknowledge'})
        result = await self.decide(quiet, [{'user': '<request>', 'assistant': '<read-back>। सही है तो हाँ बोलिए?'}],
                                   turn='yes', waiting=True)
        self.assertEqual(self.kinds, {'request', 'not_for_kiro', 'undo', *router.CONFIRMATION})
        self.assertEqual(result['answer'], 'yes')
        self.assertFalse(result['followup'])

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

    async def test_talk_not_for_kiro_is_ignored_whatever_the_specialist_scores_or_the_wake_word(self):
        result = await self.decide({'sales': .9, 'inventory': .01, 'reports': .01, 'memory': .01}, turn='not_for_kiro')
        self.assertTrue(result['not_for_kiro'])
        self.assertNotIn('not_for_kiro', self.choices)  # a turn kind now, not a specialist choice

    async def test_off_topic_only_when_no_shop_specialist_is_needed(self):
        result = await self.decide(dict.fromkeys(router.DOMAINS, .01), primary='off_topic')
        self.assertTrue(result['off_topic'])
        result = await self.decide({'sales': .95, 'inventory': .01, 'reports': .01, 'memory': .01}, primary='off_topic')
        self.assertFalse(result['off_topic'])
        self.assertEqual(result['specialists'], ['sales'])

    async def test_an_unsure_yes_or_undo_never_changes_the_books(self):
        quiet = dict.fromkeys(router.DOMAINS, .01)
        read = [{'user': '<request>', 'assistant': '<read-back>?'}]
        self.assertEqual((await self.decide(quiet, read, turn='yes', waiting=True, confidence=.5))['turn'], 'unclear')
        self.assertEqual((await self.decide(quiet, read, turn='yes', waiting=True, confidence=.8))['turn'], 'yes')
        self.assertEqual((await self.decide(quiet, read, turn='undo', confidence=.5))['turn'], 'request')

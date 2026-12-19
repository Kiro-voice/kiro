import importlib
import json
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from langchain_core.messages import AIMessage
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from store.models import Base, Customer, Sale
from store.seed import add_demo_data
from voice.config import settings


def call(name, args, id='call-1'):
    if name == 'record_sale':
        line = {key: args[key] for key in ('item', 'quantity', 'price_each') if key in args}
        args = {'items': [line], 'payments': [], 'customer':None, **{key: args[key] for key in ('customer', 'more_to_save') if key in args}}
        name = 'record_bill'
    elif name == 'stock_in':
        args = {'items': [{key: args[key] for key in ('item', 'quantity')}], 'more_to_save': args['more_to_save']}
        name = 'record_delivery'
    return AIMessage('', tool_calls=[{'name': name, 'args': args, 'id': id, 'type': 'tool_call'}])


class AgentGraphTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {'DATABASE_URL': 'sqlite:///:memory:'}):
            cls.module = importlib.import_module('agent.graph')
        cls.records = importlib.import_module('store.records')
        cls.queries = importlib.import_module('store.queries')

    def setUp(self):
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.session = sessionmaker(engine, expire_on_commit=False)
        with self.session() as session:
            add_demo_data(session)
            session.commit()
        self.enterContext(patch.object(self.records, 'Session', self.session))
        self.enterContext(patch.object(self.queries, 'Session', self.session))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(settings, {'memory_directory': directory}))
        self.module.context.conversations.clear()
        self.initial_sales = self.sale_count()

    async def run_agent(self, routes, models, text='2 Maggi cash beche', turn='one', followup=False, off_topic=False,
                        not_for_kiro=False, addressed=True, answer=None):
        kind = answer or ('not_for_kiro' if not_for_kiro else 'answer' if followup else 'request')
        decision = {'specialists': routes, 'probabilities': {}, 'uncertain': False, 'input_tokens': 50, 'followup': followup,
                    'off_topic': off_topic, 'not_for_kiro': not_for_kiro, 'answer': answer, 'turn': kind}
        with patch.object(self.module.router, 'route', AsyncMock(return_value=decision)), \
                patch.object(self.module.specialists, 'model', side_effect=lambda name: models[name]):
            return [event async for event in self.module.graph.astream({'text': text, 'addressed': addressed},
                {'configurable': {'thread_id': 'test', 'turn': turn}, 'recursion_limit': 64}, stream_mode='custom')]

    def model(self, *responses):
        replies = iter(responses)

        async def astream(*args, **kwargs):
            yield next(replies)
        return Mock(ainvoke=AsyncMock(side_effect=lambda *args, **kwargs: next(replies)), astream=astream)

    def sale_count(self):
        with self.session() as session:
            return session.scalar(select(func.count(Sale.id)))

    async def test_sale_is_saved_then_read_back_without_another_llm_call(self):
        model = self.model(call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False}))
        events = await self.run_agent(['sales'], {'sales': model})
        self.assertEqual(self.sale_count(), self.initial_sales + 1)
        self.assertEqual(model.ainvoke.await_count, 1)
        self.assertTrue(any(event['type'] == 'answer' and 'ठीक है' in event['text'] for event in events))
        history = self.module.context.recent('test')
        self.assertTrue(history[0]['receipts'][0]['entry_id'].startswith('sale-'))
        self.assertNotIn('stock_now', history[0]['receipts'][0])

    async def test_specialist_cannot_execute_another_specialists_tool(self):
        model = self.model(call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False}), AIMessage('क्या याद रखना है?'))
        events = await self.run_agent(['memory'], {'memory': model})
        self.assertEqual(self.sale_count(), self.initial_sales)
        result = next(json.loads(event['result']) for event in events if event['type'] == 'tool')
        self.assertEqual(result['status'], 'not_saved')

    async def test_correction_cannot_invent_an_old_database_entry_id(self):
        model = self.model(call('correct_entry', {'entry_id':'sale-1','new_value':0,'more_to_save':False}),
                           AIMessage('कौन सी हाल की बिक्री बदलनी है?'))
        events = await self.run_agent(['sales'], {'sales': model}, text='Pichli sale hatao')
        self.assertEqual(self.sale_count(), self.initial_sales)
        self.assertTrue(any(e['type']=='tool' and 'not a recent' in e['result'] for e in events))

    async def test_mixed_sale_and_memory_both_run_with_separate_tools(self):
        sales = self.model(call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False}))
        memory = self.model(call('remember_shop_fact', {'subject': 'Shop', 'fact': 'Closed on Sunday'}), AIMessage('रविवार की छुट्टी याद रख ली।'))
        events = await self.run_agent(['sales', 'memory'], {'sales': sales, 'memory': memory})
        self.assertEqual(self.sale_count(), self.initial_sales + 1)
        self.assertIn('Closed on Sunday', self.module.specialists.MEMORY_TOOLS[0].invoke({}))
        names = [event['name'] for event in events if event['type'] == 'specialist']
        self.assertEqual(names, ['sales', 'memory'])
        self.assertEqual(len([event for event in events if event['type'] == 'answer']), 1)
        memory_messages = memory.ainvoke.call_args_list[0].args[0]
        handoff = next(message.content for message in memory_messages if 'Completed specialists:' in message.content)
        self.assertIn('sales', handoff)
        self.assertNotIn('मैगी', handoff)
        self.assertNotIn('30 रुपये', handoff)

    def test_memory_history_excludes_ledger_receipts_and_sales_only_turns(self):
        history = [
            {'user':'2 Maggi sold','assistant':'Saved sale','specialists':['sales'],
             'receipts':[{'entry_id':'sale-1'}],'pending':[]},
            {'user':'Remember Sunday is closed','assistant':'Remembered','specialists':['memory'],
             'receipts':[{'entry_id':'sale-2'}],'pending':[]},
        ]
        messages = self.module.prior_messages(history,'memory')
        text = ' '.join(message.content for message in messages)
        self.assertIn('Sunday',text)
        self.assertNotIn('Maggi',text)
        self.assertNotIn('sale-2',text)

    async def test_same_turn_saved_action_is_not_written_again(self):
        model = self.model(
            call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': True}),
            call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False}, 'retry'))
        await self.run_agent(['sales'], {'sales': model})
        self.assertEqual(self.sale_count(), self.initial_sales + 1)

    async def test_failed_tool_asks_question_and_does_not_save(self):
        model = self.model(call('record_sale', {'item': 'Maggi', 'quantity': -2, 'more_to_save': False}), AIMessage('कितने पैकेट बेचे?'))
        events = await self.run_agent(['sales'], {'sales': model})
        self.assertEqual(self.sale_count(), self.initial_sales)
        self.assertIn('सेव नहीं हुई', events[-1]['text'])

    async def test_string_null_optional_arguments_are_normalized(self):
        model = self.model(call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False,
                                              'customer': 'null'}))
        await self.run_agent(['sales'], {'sales': model})
        self.assertEqual(self.sale_count(), self.initial_sales + 1)
        with self.session() as session:
            sale = session.scalar(select(Sale).order_by(Sale.id.desc()))
            self.assertIsNone(sale.customer_id)

    async def test_string_null_customer_on_balance_list_means_all_customers(self):
        model = self.model(call('udhaar_list', {'customer':'null'}), AIMessage('बकाया सूची देख ली।'))
        events = await self.run_agent(['reports'], {'reports':model}, text='Sabka udhaar batao')
        result = next(json.loads(e['result']) for e in events if e['type']=='tool')
        self.assertEqual(result['status'], 'ok')

    async def test_invented_customer_is_rejected_before_saving(self):
        model = self.model(call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False, 'customer':'Sharma'}),
                           AIMessage('यह बिक्री किसके लिए है?'))
        events = await self.run_agent(['sales'], {'sales': model})
        self.assertEqual(self.sale_count(), self.initial_sales)
        self.assertTrue(any(e['type'] == 'tool' and 'not named' in e['result'] for e in events))

    async def test_confirmation_resumes_its_proposal_not_an_extra_routed_sale(self):
        first = self.model(call('stock_in', {'item': 'Maggi', 'quantity': 100, 'more_to_save': False}),
                           AIMessage('100 पैकेट जोड़ दूँ?'))
        await self.run_agent(['inventory'], {'inventory': first}, text='100 Maggi stock aaye')
        self.module.transactions.mark_delivered('test', 'one')
        second = self.model(call('stock_in', {'item': 'Maggi', 'quantity': 100, 'more_to_save': False}))
        events = await self.run_agent(['sales', 'inventory'], {'inventory': second}, text='haan', turn='two', answer='yes')
        self.assertFalse(any(e['type']=='specialist' for e in events))
        self.assertTrue(any(e['type']=='transaction' and e['result']['status']=='saved' for e in events))
        second.ainvoke.assert_not_called()
        self.assertEqual(self.sale_count(), self.initial_sales)
        self.assertEqual(self.records.check_stock('Maggi')['stock'], 130)

    async def test_report_uses_fresh_tools_and_carries_no_lookup_result_forward(self):
        model = self.model(call('check_stock', {'item': 'Maggi'}), AIMessage('मैगी 30 पैकेट हैं।'))
        await self.run_agent(['reports'], {'reports': model}, text='Maggi kitni hai')
        self.assertEqual(self.module.context.recent('test')[0]['receipts'], [])

    async def test_router_failure_never_reaches_model_or_tools(self):
        with patch.object(self.module.router, 'route', AsyncMock(side_effect=RuntimeError('offline'))), \
                patch.object(self.module.specialists, 'model') as model:
            with self.assertRaisesRegex(RuntimeError, 'offline'):
                await self.module.graph.ainvoke({'text': 'sale'}, {'configurable': {'thread_id': 'test', 'turn': 'one'}})
        model.assert_not_called()
        self.assertEqual(self.sale_count(), self.initial_sales)

    async def test_general_cannot_generate_balances_or_claim_memory_writes(self):
        model = self.model(AIMessage('अभी उनका उधार 300 रुपये है, मैंने नोट कर लिया।'))
        events = await self.run_agent(['general'],{'general':model},text='उनका उधार 300 था, देखो एक बार')
        self.assertNotIn('300',events[-1]['text'])
        self.assertEqual(self.sale_count(),self.initial_sales)

    async def test_balance_response_uses_lookup_result_not_model_invention(self):
        model = self.model(call('udhaar_list',{'customer':'Sharma'}),AIMessage('अब बकाया 0 रुपये है।'))
        events = await self.run_agent(['reports'],{'reports':model},text='उनका बकाया एक बार देखो')
        self.assertIn('300 रुपये',events[-1]['text'])
        self.assertEqual(model.ainvoke.await_count,1)

    async def test_new_credit_saves_at_once_below_the_big_amount_and_waits_above_it(self):
        model = self.model(call('add_udhaar',{'customer':'Sharma','amount':100,'more_to_save':False}))
        events = await self.run_agent(['sales'],{'sales':model},text='Sharma ji 100 udhaar ke deke gaye')
        self.assertEqual(self.records.udhaar_list('Sharma')['owes'],400)
        self.assertEqual(events[-1]['text'], 'ठीक है, शर्मा जी का उधार सेव कर दिया।')
        model = self.model(call('add_udhaar',{'customer':'Sharma','amount':2500,'more_to_save':False}))
        events = await self.run_agent(['sales'],{'sales':model},text='Sharma ji 2500 udhaar ke deke gaye', turn='two')
        self.assertEqual(self.records.udhaar_list('Sharma')['owes'],400)
        self.assertIn('नया उधार',events[-1]['text'])

    async def test_an_acknowledgement_or_talk_not_for_kiro_gets_no_reply_and_no_agent(self):
        self.module.context.remember('test', '<request>', 'ठीक है, बिक्री सेव कर दी।', ['sales'], [])
        for turn, kind in (('two', 'acknowledge'), ('three', 'not_for_kiro')):
            with patch.object(self.module.specialists, 'model') as model:
                events = await self.run_agent(['sales'], {}, text='<words>', turn=turn, answer=kind)
            model.assert_not_called()
            self.assertEqual([e['text'] for e in events if e['type'] in ('say', 'answer')], [''], kind)
        # kept for the router's next decision, never as dialogue for the specialists
        self.assertEqual(len(self.module.context.recent('test')), 1)
        self.assertEqual(len(self.module.context.recent('test', overheard=True)), 3)

    async def test_undo_from_prism_removes_the_last_entry_without_the_agent(self):
        await self.run_agent(['sales'], {'sales': self.model(call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False}))})
        self.assertEqual(self.sale_count(), self.initial_sales + 1)
        events = await self.run_agent(['sales'], {}, text='<words asking to undo>', turn='two', answer='undo')
        self.assertEqual(self.sale_count(), self.initial_sales)
        self.assertIn('पिछली एंट्री हटा दी', events[-1]['text'])

    async def test_a_count_of_items_is_never_filed_as_rupees_of_udhaar(self):
        model = self.model(call('add_udhaar', {'customer': 'Sharma', 'amount': 2, 'more_to_save': False}),
                           call('record_bill', {'items': [{'item': 'Bisleri', 'quantity': 2}], 'customer': 'Sharma',
                                                'payments': [{'method': 'udhaar', 'amount': None, 'quote': 'उधार'}], 'more_to_save': False}))
        events = await self.run_agent(['sales'], {'sales': model}, text='शर्मा जी के नाम पे 2 Bisleri उधार note कर लेना')
        rejected = next(e for e in events if e['type'] == 'tool' and e['name'] == 'add_udhaar')
        self.assertIn('amount_is_a_quantity', rejected['result'])
        self.assertEqual(self.records.udhaar_list('Sharma')['owes'], 340)  # 300 + two Bisleri at 20, not 302

    async def test_repayment_saves_at_once_with_a_short_reply(self):
        model = self.model(call('udhaar_paid',{'customer':'Sharma','amount':100,'more_to_save':False}))
        events = await self.run_agent(['sales'],{'sales':model},text='Sharma ji ne 100 purane udhaar wapas diye')
        self.assertEqual(self.records.udhaar_list('Sharma')['owes'],200)
        self.assertEqual(events[-1]['text'], 'ठीक है, शर्मा जी की वापसी सेव कर दी।')

    async def test_unclear_money_direction_asks_instead_of_changing_the_ledger(self):
        model = self.model(call('ask_clarification',{'reason':'payment_direction'}))
        events = await self.run_agent(['sales'],{'sales':model},text='Sharma ji ne 100 diye')
        self.assertEqual(self.records.udhaar_list('Sharma')['owes'],300)
        self.assertIn('उधार', events[-1]['text'])

    async def test_ledger_model_cannot_claim_a_note_was_saved_without_a_memory_tool(self):
        model = self.model(call('record_sale',{'item':'Maggi','quantity':1,'more_to_save':True}),
                           AIMessage('MCD जाँच की बात मेमोरी में लिख दी है।'))
        events = await self.run_agent(['sales'],{'sales':model},text='Maggi becha aur MCD note karo')
        self.assertNotIn('MCD',events[-1]['text'])
        self.assertEqual(self.module.specialists.MEMORY_TOOLS[0].invoke({}),'{"status": "ok", "shop_profile": [], "open_loops": []}')

    async def test_model_cannot_default_a_stated_upi_payment_to_cash(self):
        model = self.model(call('record_bill', {'items':[{'item':'Maggi','quantity':2}], 'payments':[], 'customer':None}),
                           call('ask_clarification', {'reason':'amount'}))
        events = await self.run_agent(['sales'], {'sales':model}, text='2 Maggi beche, 20 UPI mila')
        self.assertEqual(self.sale_count(), self.initial_sales)
        self.assertTrue(any(e['type']=='tool' and 'payment_method_omitted' in e['result'] for e in events))

    async def test_multiple_partial_bill_calls_do_not_bypass_atomic_bill_or_long_list_checks(self):
        model = self.model(AIMessage('',tool_calls=[
            {'name':'record_bill','args':{'items':[{'item':'Maggi','quantity':2}],'payments':[], 'customer':None},'id':'one'},
            {'name':'record_bill','args':{'items':[{'item':'Amul Butter','quantity':1}],'payments':[], 'customer':None},'id':'two'}]),
            call('record_bill', {'items':[{'item':'Maggi','quantity':2}, {'item':'Amul Butter','quantity':1}], 'payments':[], 'customer':None}))
        events = await self.run_agent(['sales'], {'sales':model})
        self.assertTrue(any(e['type']=='tool' and 'multiple_partial_bills' in e['result'] for e in events))
        self.assertEqual(self.sale_count(), self.initial_sales + 2)  # one bill, two lines, after the model merged them

    async def test_existing_customer_tool_mistake_is_corrected_without_creating_a_customer(self):
        model = self.model(call('add_customer', {'name':'Sharma'}),
            call('record_bill', {'items':[{'item':'Maggi','quantity':2}], 'customer':'Sharma',
                 'payments':[{'method':'udhaar','amount':30,'quote':'30 udhaar'}]}))
        events = await self.run_agent(['sales'], {'sales':model}, text='Sharma ko 2 Maggi 30 udhaar diye')
        self.assertEqual(self.records.udhaar_list('Sharma')['owes'],330)
        self.assertTrue(any(e['type']=='tool' and 'customer_already_exists' in e['result'] for e in events))
        self.assertIn('शर्मा जी का उधार सेव कर दिया', events[-1]['text'])

    async def test_existing_item_tool_mistake_recovers_to_bulk_delivery_confirmation(self):
        model = self.model(call('add_item', {'name':'मैगी','name_en':'Maggi','unit':'पैकेट','price':0}),
                           call('record_delivery', {'items':[{'item':'मैगी','quantity':12}]}))
        events = await self.run_agent(['inventory'], {'inventory':model}, text='Maggi ke 12 packet stock aaye')
        self.assertEqual(self.records.check_stock('Maggi')['stock'],30)
        self.assertTrue(any(e['type']=='tool' and 'item_already_exists' in e['result'] for e in events))
        self.module.transactions.mark_delivered('test','one')
        events = await self.run_agent([], {}, text='हाँ, कर दो', turn='two', answer='yes')
        self.assertTrue(any(e['type']=='transaction' and e['result']['status']=='saved' for e in events))
        self.assertEqual(self.records.check_stock('Maggi')['stock'],42)

    async def test_repeated_rejected_call_stops_with_one_question(self):
        rejected = call('record_bill', {'items': [{'item': 'Maggi', 'quantity': 2}], 'payments': [], 'customer': None})
        model = self.model(rejected, rejected, rejected, rejected)
        events = await self.run_agent(['sales'], {'sales': model}, text='2 Maggi beche, 20 UPI mila')
        self.assertEqual(model.ainvoke.await_count, 2)
        self.assertIn('2 Maggi का भुगतान कैसे हुआ', events[-1]['text'])

    async def test_wrongly_routed_specialist_can_skip_without_asking_anything(self):
        sales = self.model(call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False}))
        inventory = self.model(call('not_my_task', {}))
        events = await self.run_agent(['sales', 'inventory'], {'sales': sales, 'inventory': inventory})
        self.assertEqual(self.sale_count(), self.initial_sales + 1)
        self.assertNotIn('ग्राहक', events[-1]['text'])

    async def test_first_specialist_is_spoken_before_the_next_one_starts(self):
        sales = self.model(call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False}))
        memory = self.model(call('not_my_task', {}))
        events = await self.run_agent(['sales', 'memory'], {'sales': sales, 'memory': memory})
        kinds = [event['type'] for event in events]
        second_specialist = [index for index, kind in enumerate(kinds) if kind == 'specialist'][1]
        self.assertLess(kinds.index('say'), second_specialist)


    async def test_general_replies_to_what_was_said(self):
        model = self.model(AIMessage('नमस्ते! बताइए, क्या लिखना है?'))
        events = await self.run_agent(['general'], {'general': model}, text='नमस्ते कीरो')
        self.assertEqual(events[-1]['text'], 'नमस्ते! बताइए, क्या लिखना है?')

    async def test_off_topic_request_gets_the_fixed_reply_without_a_model(self):
        with patch.object(self.module.specialists, 'model') as model:
            events = await self.run_agent(['general'], {}, text='कीरो Python में loop कैसे लिखते हैं', off_topic=True)
        model.assert_not_called()
        self.assertEqual(events[-1]['text'], self.module.OUT_OF_SCOPE)

    async def test_talk_meant_for_someone_else_gets_no_reply_and_is_not_kept(self):
        with patch.object(self.module.specialists, 'model') as model:
            events = await self.run_agent(['general'], {}, text='भैया 20 रुपये और दो', not_for_kiro=True, addressed=False)
            chat = await self.run_agent(['general'], {}, text='आपके बेटे की शादी कब है', turn='two', off_topic=True, addressed=False)
        model.assert_not_called()
        self.assertEqual([e['text'] for e in events + chat if e['type'] in ('say', 'answer')], ['', ''])
        self.assertEqual(self.module.context.recent('test'), [])
        self.assertEqual(self.sale_count(), self.initial_sales)

    async def test_a_sentence_without_kiro_that_no_specialist_takes_gets_no_reply(self):
        model = self.model(AIMessage('', tool_calls=[{'name': 'not_my_task', 'args': {}, 'id': 'skip'}]))
        events = await self.run_agent(['inventory'], {'inventory': model}, text='हाँ वही तो बात है', addressed=False)
        self.assertEqual([e['text'] for e in events if e['type'] in ('say', 'answer')], [''])
        model = self.model(AIMessage('', tool_calls=[{'name': 'not_my_task', 'args': {}, 'id': 'skip'}]))
        events = await self.run_agent(['inventory'], {'inventory': model}, text='कीरो हाँ वही तो बात है', turn='two')
        self.assertEqual(events[-1]['text'], self.module.QUESTIONS['other'])  # said to kiro: it asks

    async def test_items_paid_differently_go_in_separate_bills(self):
        model = self.model(AIMessage('', tool_calls=[
            {'name': 'record_bill', 'args': {'items': [{'item': 'Maggi', 'quantity': 2}], 'customer': None, 'more_to_save': True,
                                             'payments': [{'method': 'cash', 'amount': None, 'quote': 'Maggi cash'}]}, 'id': 'one'},
            {'name': 'record_bill', 'args': {'items': [{'item': 'Amul Butter', 'quantity': 1}], 'customer': None,
                                             'payments': [{'method': 'udhaar', 'amount': None, 'quote': 'Butter udhaar'}]}, 'id': 'two'}]))
        events = await self.run_agent(['sales'], {'sales': model}, text='2 Maggi cash, 1 Amul Butter udhaar')
        self.assertEqual(self.sale_count(), self.initial_sales + 1)  # the cash bill; the udhaar one needs a buyer
        self.assertIn('किसके नाम', events[-1]['text'])

    async def test_stuck_entry_waits_while_the_clear_ones_are_saved_and_read_first(self):
        stuck = AIMessage('', tool_calls=[{'name': 'record_bill', 'id': 'one', 'type': 'tool_call', 'args': {
            'items': [{'item': 'Amul Butter', 'quantity': 1}], 'customer': None, 'more_to_save': True,
            'payments': [{'method': 'udhaar', 'amount': None, 'quote': 'udhaar pe'}]}}])
        model = self.model(stuck, call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False}, id='two'))
        events = await self.run_agent(['sales'], {'sales': model}, text='1 Amul Butter udhaar pe gaya, 2 Maggi cash beche')
        self.assertEqual(self.sale_count(), self.initial_sales + 1)
        answer = events[-1]['text']
        self.assertLess(answer.index('बिक्री सेव कर दी'), answer.index('किसके नाम'))

    async def test_prisms_yes_adds_a_new_item_with_its_stock_and_no_specialist_runs(self):
        add = call('add_item', {'name': 'पनीर', 'name_en': 'Paneer', 'unit': 'पैकेट', 'price': 90, 'quantity': 6})
        events = await self.run_agent(['inventory'], {'inventory': self.model(add)}, text='<new item> 6 पैकेट आया, 90 का एक')
        self.assertIn('पनीर नया सामान है, 90 रुपये प्रति पैकेट। जोड़कर 6 पैकेट स्टॉक में लिख दूँ?', events[-1]['text'])
        self.module.transactions.mark_delivered('test', 'one')
        events = await self.run_agent(['inventory'], {}, text='<any words agreeing>', turn='two', answer='yes')
        self.assertEqual(events[-1]['text'], 'ठीक है, पनीर जोड़ दिया, 90 रुपये प्रति पैकेट, और 6 पैकेट स्टॉक में लिख दिए।')
        self.assertEqual(self.records.check_stock('Paneer')['stock'], 6)

    async def test_a_yes_word_is_not_a_yes_when_prism_hears_something_else(self):
        add = call('add_customer', {'name': 'सुनील'})
        await self.run_agent(['sales'], {'sales': self.model(add)}, text='सुनील का नया खाता बनाओ')
        self.module.transactions.mark_delivered('test', 'one')
        events = await self.run_agent(['general'], {'general': self.model(AIMessage('जी, बताइए।'))}, text='हाँ', turn='two', answer='other')
        self.assertFalse(any(event['type'] == 'transaction' and event['result']['status'] == 'saved' for event in events))
        with self.session() as session:
            self.assertIsNone(session.scalar(select(Customer).where(Customer.name == 'सुनील')))

    async def test_a_yes_with_a_new_request_saves_first_then_the_specialist_does_only_the_rest(self):
        udhaar = call('add_udhaar', {'customer': 'सुनील', 'amount': 50, 'more_to_save': False})
        events = await self.run_agent(['sales'], {'sales': self.model(udhaar)}, text='सुनील को 50 उधार दिए')
        self.assertIn('सुनील नए ग्राहक हैं। उन्हें जोड़कर 50 रुपये उधार लिख दूँ?', events[-1]['text'])
        self.module.transactions.mark_delivered('test', 'one')
        sale = self.model(call('record_sale', {'item': 'Maggi', 'quantity': 2, 'more_to_save': False}), AIMessage(''))
        events = await self.run_agent(['sales'], {'sales': sale}, text='<yes> और 2 Maggi भी बिकी', turn='two', answer='yes_and_more')
        self.assertEqual(self.records.udhaar_list('सुनील')['owes'], 50)
        self.assertEqual(self.sale_count(), self.initial_sales + 1)
        prompt = sale.ainvoke.await_args_list[0].args[0]
        self.assertTrue(any('already saved' in message.content for message in prompt))
        self.assertIn('सुनील का उधार सेव कर दिया', events[-1]['text'])
        self.assertIn('बिक्री सेव कर दी', events[-1]['text'])

    async def test_a_sale_waiting_for_a_new_item_is_read_back_after_the_item_is_added(self):
        bill = call('record_bill', {'items': [{'item': 'पनीर', 'quantity': 1}], 'payments': [], 'customer': None})
        events = await self.run_agent(['sales'], {'sales': self.model(bill)}, text='1 पनीर बिका')
        self.assertIn('पनीर सामान की सूची में नहीं है', events[-1]['text'])
        self.assertNotIn('ग्राहक', events[-1]['text'])
        add = call('add_item', {'name': 'पनीर', 'name_en': 'Paneer', 'unit': 'पैकेट', 'price': 90})
        events = await self.run_agent(['sales'], {'inventory': self.model(add), 'sales': self.model(bill)},
                                      text='नया है, 90 का पैकेट', turn='two', followup=True)
        self.assertEqual(events[-1]['text'], 'पनीर नया सामान है, 90 रुपये प्रति पैकेट। इसे जोड़ दूँ?')  # asked once
        self.module.transactions.mark_delivered('test', 'two')
        events = await self.run_agent([], {}, text='<yes>', turn='three', answer='yes')
        # the new item has no stock yet, so kiro asks how many there were before the sale
        self.assertIn('पनीर जोड़ दिया', events[-1]['text'])
        self.assertIn('बिक्री से पहले स्टॉक में कितने पैकेट पनीर थे?', events[-1]['text'])
        self.assertEqual(self.sale_count(), self.initial_sales)
        counted = self.model(call('record_bill', {'items': [{'item': 'पनीर', 'quantity': 1, 'stock_before': 4}],
                                                  'payments': [], 'customer': None}))
        events = await self.run_agent(['general'], {'sales': counted}, text='4 थे', turn='four', followup=True)
        self.assertIn('स्टॉक में पनीर 4 पैकेट थे', events[-1]['text'])  # the bill went back to sales with this answer
        self.module.transactions.mark_delivered('test', 'four')
        events = await self.run_agent([], {}, text='<yes>', turn='five', answer='yes')
        self.assertEqual(events[-1]['text'], 'ठीक है, पनीर का स्टॉक 4 पैकेट लिख दिया। बिक्री सेव कर दी।')
        self.assertEqual(self.sale_count(), self.initial_sales + 1)
        self.assertEqual(self.records.check_stock('Paneer')['stock'], 3)

    async def test_an_udhaar_entry_for_a_new_customer_asks_once_even_with_add_customer(self):
        both = AIMessage('', tool_calls=[
            {'name': 'add_customer', 'args': {'name': 'सुनील'}, 'id': 'one', 'type': 'tool_call'},
            {'name': 'add_udhaar', 'args': {'customer': 'सुनील', 'amount': 50, 'more_to_save': False}, 'id': 'two', 'type': 'tool_call'}])
        events = await self.run_agent(['sales'], {'sales': self.model(both)}, text='सुनील नया है, उसको 50 उधार दो')
        self.assertEqual(events[-1]['text'], 'सुनील नए ग्राहक हैं। उन्हें जोड़कर 50 रुपये उधार लिख दूँ?')

    async def test_a_question_reaching_inventory_is_answered_from_its_lookup(self):
        model = self.model(call('check_stock', {'item': 'Maggi'}), AIMessage('मैगी 15 रुपये प्रति पैकेट है।'))
        events = await self.run_agent(['inventory'], {'inventory': model}, text='Maggi का दाम बताओ')
        self.assertEqual(events[-1]['text'], 'मैगी 15 रुपये प्रति पैकेट है।')

    async def test_an_entry_the_yes_just_saved_is_not_written_again(self):
        udhaar = call('add_udhaar', {'customer': 'सुनील', 'amount': 50, 'more_to_save': False})
        await self.run_agent(['sales'], {'sales': self.model(udhaar)}, text='सुनील को 50 उधार दिए')
        self.module.transactions.mark_delivered('test', 'one')
        again = self.model(udhaar, call('record_sale', {'item': 'Maggi', 'quantity': 1, 'more_to_save': False}), AIMessage(''))
        events = await self.run_agent(['sales'], {'sales': again}, text='<yes> और 1 Maggi', turn='two', answer='yes_and_more')
        self.assertTrue(any(e['type'] == 'tool' and 'already_saved' in e['result'] for e in events))
        self.assertEqual(self.records.udhaar_list('सुनील')['owes'], 50)
        self.assertEqual(self.sale_count(), self.initial_sales + 1)

    async def test_a_rupee_value_sent_as_a_quantity_is_sent_back(self):
        wrong = call('record_bill', {'items': [{'item': 'चावल', 'quantity': 1}], 'payments': [], 'customer': None})
        right = call('record_bill', {'items': [{'item': 'चावल', 'quantity': None, 'rupees': 30}], 'payments': [], 'customer': None})
        events = await self.run_agent(['sales'], {'sales': self.model(wrong, right)}, text='कीरो, ₹30 के चावल बिके')
        self.assertTrue(any(e['type'] == 'tool' and 'rupee_value_as_quantity' in e['result'] for e in events))
        self.assertEqual(self.records.check_stock('Rice')['stock'], 24.5)

    def test_different_delivery_quantity_is_not_a_duplicate(self):
        proposed = {'name': 'record_delivery', 'args': {'items': [{'item': 'मैगी', 'quantity': 3}]}}
        receipts = [{'type': 'stock_in', 'item': 'मैगी', 'quantity': 2}]
        self.assertFalse(self.module.already_saved(proposed, receipts))

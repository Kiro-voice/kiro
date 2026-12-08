import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import context, memory
from voice.config import settings


class MemoryTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(settings, {'memory_directory': directory}))
        self.directory = Path(directory)

    def test_fact_update_and_forget_preserve_other_facts(self):
        first = memory.add('shop_profile', 'Supplier', 'Milk comes at 7 am')['entry']
        second = memory.add('shop_profile', 'Shop', 'Closed on Sundays')['entry']
        memory.update('shop_profile', first['id'], 'Milk comes at 8 am')
        self.assertEqual(memory.search('Milk')['shop_profile'][0]['text'], 'Milk comes at 8 am')
        memory.forget(first['id'])
        self.assertEqual(memory.read('shop_profile'), [second])

    def test_open_loop_resolution_is_local_to_one_loop(self):
        first = memory.add('open_loops', 'Sharma', 'Confirm Friday payment')['entry']
        second = memory.add('open_loops', 'Delivery', 'Confirm milk quantity')['entry']
        memory.update('open_loops', first['id'], 'Owner confirmed this is resolved')
        self.assertEqual(memory.search()['open_loops'], [second])
        self.assertEqual(len(memory.search(include_resolved=True)['open_loops']), 2)
        self.assertEqual(set(p.name for p in self.directory.iterdir()), {'open_loops.md'})

    def test_duplicate_note_and_unknown_update_do_not_change_file(self):
        memory.add('shop_profile', 'Shop', 'Closed on Sundays')
        before = (self.directory / 'shop_profile.md').read_bytes()
        self.assertEqual(memory.add('shop_profile', 'shop', 'closed on sundays')['status'], 'already_exists')
        self.assertEqual(memory.update('shop_profile', 'missing-id', 'new text')['status'], 'not_saved')
        self.assertEqual((self.directory / 'shop_profile.md').read_bytes(), before)

    def test_resolved_task_can_be_added_again_without_losing_history(self):
        first = memory.add('open_loops', 'Milk', 'Confirm delivery')['entry']
        memory.update('open_loops', first['id'], 'Confirmed')
        second = memory.add('open_loops', 'Milk', 'Confirm delivery')['entry']
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(memory.search()['open_loops'], [second])

    def test_open_loop_stores_only_an_exact_deferred_quote(self):
        from agent.memory_tools import add_open_loop
        text = 'Maggi becha. यह बात लिख लेना कि परसों MCD जाँच होगी।'
        quote = 'परसों MCD जाँच होगी।'
        config = {'configurable':{'owner_text':text}}
        add_open_loop.invoke({'subject':'MCD','source_quote':quote},config)
        self.assertEqual(memory.read('open_loops')[0]['text'],quote)
        result = add_open_loop.invoke({'subject':'invented','source_quote':'MCD कल आएगी'},config)
        self.assertIn('not_saved',result)
        self.assertEqual(len(memory.read('open_loops')),1)

    def test_bad_file_or_failed_write_is_not_silently_replaced(self):
        path = self.directory / 'shop_profile.md'
        path.write_text('manual content that cannot be parsed')
        with self.assertRaises(ValueError):
            memory.add('shop_profile', 'Shop', 'New fact')
        self.assertEqual(path.read_text(), 'manual content that cannot be parsed')
        path.unlink()
        memory.add('shop_profile', 'Shop', 'Original')
        before = path.read_bytes()
        with patch('pathlib.Path.replace', side_effect=OSError('disk error')):
            with self.assertRaises(OSError):
                memory.add('shop_profile', 'Shop', 'Replacement')
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.directory.iterdir()), [path])


class ContextTests(unittest.TestCase):
    def setUp(self):
        context.conversations.clear()

    def test_time_window_expires_dialogue_and_receipts(self):
        with patch('agent.context.time.time', return_value=100):
            context.remember('owner', 'Sale', 'Saved', ['sales'], [{'entry_id': 'sale-1'}])
        with patch('agent.context.time.time', return_value=150):
            self.assertEqual(len(context.recent('owner')), 1)
            self.assertEqual(context.recent('other'), [])
        with patch('agent.context.time.time', return_value=221):
            self.assertEqual(context.recent('owner'), [])
            self.assertNotIn('owner', context.conversations)

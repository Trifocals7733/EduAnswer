import threading
import time
import unittest
from unittest.mock import patch

import EduAnswer as app


SAMPLE = dict(app.DEFAULT_SETTINGS, educake_username='sample', educake_password='sample', model='demo')


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = app.build_window(SAMPLE.copy())
        cls.addClassCleanup(cls.win.destroy)
        cls.errors = []
        cls.win.report_callback_exception = lambda _, exc, tb: cls.errors.append(exc)
        cls.win.update()

    def tearDown(self):
        if self.errors:
            raise self.errors.pop()

    def wait_for(self, condition):
        deadline = time.monotonic() + 4
        while not condition():
            self.win.update()
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.01)

    def test_navigation(self):
        w = self.win
        w.show_results([(2, 'a'), (5, ''), (8, 'b'), (10, '')])
        self.assertEqual(w.selected, 2)
        w.jump(8)
        with patch.object(w, 'clipboard_clear'), patch.object(w, 'clipboard_append') as copy:
            w.copy_button.invoke()
            copy.assert_called_once_with('b')
            w.move(-1)
            self.assertEqual(w.selected, 5)
            self.assertEqual(w.copy_button.cget('state'), 'disabled')
            w.missing_button.invoke()
            self.assertEqual(w.selected, 10)
            w.missing_button.invoke()
            self.assertEqual(w.selected, 5)
            w.jump(8)
            w.number.set('bad')
            self.assertIsNone(w.selected)
            w.copy_button.invoke()
            copy.assert_called_once()
        w.show_results([(3, 'all')])
        self.assertEqual(w.missing_button.cget('state'), 'disabled')
        w.show_results([])
        self.assertEqual(w.copy_button.cget('state'), 'disabled')

    def test_keyboard_and_empty_state(self):
        w = self.win
        w.show_results([])
        w.update()
        self.assertFalse(w.listing.winfo_ismapped())
        w.show_results([(1, 'a'), (3, 'b')])
        w.update()
        w.listing.focus_force()
        w.update()
        w.listing.event_generate('<Down>')
        self.assertEqual(w.selected, 3)
        w.new_button.invoke()
        w.update()
        self.assertIn(str(w.url_entry), str(w.focus_get()))
        w.focus_get().event_generate('<Up>')
        self.assertEqual(w.selected, 3)

    def test_resize(self):
        w = self.win
        w.show_results([(i, 'Long answer ' * 10) for i in range(1, 21)])
        for size in ('400x600', '430x720'):
            w.geometry(size)
            w.update()
            w.number.set('19')
            w.update()
            row = w.rows[19][0]
            self.assertGreater(row.winfo_height(), 50)
            self.assertGreaterEqual(row.winfo_rooty(), w.listing.master.winfo_rooty())
            self.assertLess(row.winfo_rooty() + row.winfo_height(), w.copy_button.winfo_rooty())

    @patch('EduAnswer.answer_quiz')
    def test_retry(self, answer):
        w = self.win
        gate = threading.Event()
        def fail(*args):
            gate.wait(2)
            raise app.EducakeError('Offline')
        answer.side_effect = fail
        w.show_results([(1, 'old')])
        w.new_button.invoke()
        w.new_button.invoke()
        self.assertEqual(w.selected, 1)
        w.new_button.invoke()
        w.url_entry.insert(0, 'https://example.test/quiz/123')
        w.start_quiz()
        w.start_quiz()
        self.assertFalse(w.rows)
        self.assertIsNone(w.selected)
        gate.set()
        self.wait_for(lambda: not w.running)
        answer.assert_called_once()
        self.assertEqual(w.status.cget('text'), 'Offline')
        self.assertEqual(w.url_entry.cget('state'), 'normal')
        answer.side_effect = None
        answer.return_value = ([(7, 'new')], ['Check image'])
        w.start_quiz()
        self.wait_for(lambda: not w.running)
        self.assertEqual(w.selected, 7)
        self.assertIn('Check image', w.status.cget('text'))

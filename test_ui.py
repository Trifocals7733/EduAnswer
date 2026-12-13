import tempfile
import threading
from pathlib import Path
import time
import unittest
from unittest.mock import patch

import EduAnswer as app


SAMPLE = dict(app.DEFAULT_SETTINGS, educake_username='sample', educake_password='sample', model='demo')


class QuizPromptTests(unittest.TestCase):
    def test_quiz_prompt_keeps_json_example(self):
        payload = '[{"id": "sample"}]'
        prompt = app.PROMPT.format(questions=payload)
        self.assertIn('[{"id": "<the id you were given>", "answer":', prompt)
        self.assertIn(payload, prompt)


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

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(app, 'SETTINGS_PATH', Path(folder.name) / 'settings.json'))

    def test_setup(self):
        with patch.object(app, 'QuizWindow') as factory:
            window = factory.return_value
            app.build_window(SAMPLE)
            window.after_idle.assert_not_called()
            for key in ('educake_username', 'educake_password', 'model'):
                app.build_window({**SAMPLE, key: ''})
                window.after_idle.assert_called_once_with(window.edit_settings)
                window.reset_mock()

    def dialog(self, settings, interact):
        def visit(window):
            for child in window.winfo_children():
                yield child
                yield from visit(child)

        def inspect(window):
            try:
                window.geometry('460x420')
                window.update()
                widgets = list(visit(window))
                controls = {c.cget('text'): c for c in widgets if isinstance(c, app.tk.CTkButton)}
                entries = [c for c in widgets if isinstance(c, app.tk.CTkEntry)]
                switch = next(c for c in widgets if isinstance(c, app.tk.CTkSwitch))
                self.assertTrue(controls['Save'].winfo_ismapped())
                interact(controls, entries, switch)
            finally:
                if window.winfo_exists():
                    window.destroy()

        with patch.object(self.win, 'wait_window', inspect):
            return app.open_settings(self.win, settings)

    def test_image_settings(self):
        initial = dict(SAMPLE, image_model='vision', image_api_key='sample-key')
        def disable(buttons, entries, switch):
            self.assertTrue(switch.get())
            switch.toggle()
            self.assertFalse(entries[-1].master.winfo_manager())
            buttons['Save'].invoke()
        self.dialog(initial, disable)
        saved = app.load_settings()
        self.assertEqual(saved['image_api_key'], 'sample-key')
        self.assertEqual(app.connection_settings(saved, True)[2], 'demo')

        def cancel(buttons, entries, switch):
            self.assertFalse(switch.get())
            switch.toggle()
            self.assertEqual(entries[-1].get(), 'vision')
            entries[0].insert(0, 'changed')
            buttons['Cancel'].invoke()
        self.assertIsNone(self.dialog(saved, cancel))
        self.assertEqual(app.load_settings(), saved)

    @patch('EduAnswer.make_client')
    @patch('EduAnswer.chat', return_value='ok')
    def test_connection_controls(self, chat, client):
        client.return_value.models.list.return_value.data = []
        def check(buttons, entries, switch):
            def feedback(prefix):
                return any(isinstance(c, app.tk.CTkLabel) and c.cget('text').startswith(prefix)
                           for c in buttons['Save'].master.winfo_children())
            buttons['Fetch models'].invoke()
            self.wait_for(lambda: feedback('0 model'))
            buttons['Test connection'].invoke()
            self.wait_for(lambda: feedback('Connection works'))
            chat.assert_called_once()
            entries[4].insert(0, 'invalid')
            buttons['Save'].invoke()
            self.wait_for(lambda: feedback('Temperature must'))
            self.assertFalse(app.SETTINGS_PATH.exists())
            client.side_effect = ValueError('offline')
            buttons['Test connection'].invoke()
            self.wait_for(lambda: feedback('Test failed'))
            buttons['Fetch models'].invoke()
            self.wait_for(lambda: feedback('Could not fetch'))
            buttons['Save'].invoke()
        self.dialog(SAMPLE, check)
        self.wait_for(self.win.queue.empty)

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
        w.focus_force()
        w.update()
        w.rows[1][2]._label.event_generate('<Button-1>', x=5, y=5)
        w.update()
        w.focus_get().event_generate('<Down>')
        self.assertEqual(w.selected, 3)
        w.new_button.invoke()
        w.update()
        self.assertIn(str(w.url_entry), str(w.focus_get()))
        w.focus_get().event_generate('<Up>')
        self.assertEqual(w.selected, 3)

    def test_resize(self):
        w = self.win
        w.geometry('780x720')
        w.show_results([(i, 'Long answer ' * 10) for i in range(1, 41)])
        w.update()
        w.number.set('19')
        w.update()
        for size in ('400x600', '430x720'):
            w.geometry(size)
            w.update()
            row = w.rows[19][0]
            self.assertGreater(row.winfo_height(), 50)
            self.assertGreaterEqual(row.winfo_rooty(), w.listing.master.winfo_rooty())
            self.assertLess(row.winfo_rooty() + row.winfo_height(), w.copy_button.winfo_rooty())

    def test_cancel_restores_warning(self):
        w = self.win
        w.finish_quiz([(1, 'a')], 'Check image')
        w.new_button.invoke()
        w.url_entry.delete(0, 'end')
        w.url_entry.insert(0, 'invalid')
        w.start_quiz()
        self.assertNotEqual(w.status.cget('text'), 'Check image')
        w.new_button.invoke()
        self.assertEqual(w.status.cget('text'), 'Check image')
        w.url_entry.delete(0, 'end')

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
        w.url_entry.delete(0, 'end')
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

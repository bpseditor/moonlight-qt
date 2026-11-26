"""Check that the Vega 8 launcher's desktop changes are always restored."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location('stream_vega8', Path(__file__).resolve().parents[1] / 'stream-vega8.py')
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)


class ProfileTests(unittest.TestCase):
    def run_profile(self, extra=(), failure=None, initial='true'):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(sys, 'argv', ['stream-vega8.py', '--host', 'gaming-pc', *extra]), \
                patch.dict(os.environ, {'XDG_SESSION_TYPE': 'x11', 'XDG_CACHE_HOME': tmp}), \
                patch.object(profile.os, 'access', return_value=True), \
                patch.object(profile, 'compositor_value', return_value=initial) as query, \
                patch.object(profile, 'set_compositor') as set_value, \
                patch.object(profile.subprocess, 'Popen', side_effect=failure) as start:
            child = MagicMock()
            child.wait.return_value = 0
            child.poll.return_value = 0
            start.return_value = child
            if failure:
                with self.assertRaises(OSError):
                    profile.main()
            else:
                self.assertEqual(profile.main(), 0)
            return query, set_value, start

    def test_restore_after_exit(self):
        _, settings, start = self.run_profile()
        self.assertEqual([call.args for call in settings.call_args_list], [('false',), ('true',)])
        command = start.call_args.args[0]
        self.assertIn('H.264', command)
        self.assertEqual(start.call_args.kwargs['env']['MOONLIGHT_MOUSE_SMOOTHING_MS'], '4')
        self.assertTrue(start.call_args.kwargs['start_new_session'])
        self.assertIn('--performance-overlay', command)

    def test_host_forwarded(self):
        _, _, start = self.run_profile()
        self.assertEqual(start.call_args.args[0][2], 'gaming-pc')

    def test_host_is_required(self):
        with patch.object(sys, 'argv', ['stream-vega8.py', '--check']):
            with self.assertRaises(SystemExit) as result:
                profile.main()
            self.assertEqual(result.exception.code, 2)

    def test_smoothing_can_be_disabled(self):
        _, _, start = self.run_profile(extra=['--mouse-smoothing', '0'])
        self.assertEqual(start.call_args.kwargs['env']['MOONLIGHT_MOUSE_SMOOTHING_MS'], '0')

    def test_restore_after_launch_failure(self):
        _, settings, _ = self.run_profile(failure=OSError('synthetic launch failure'))
        self.assertEqual([call.args for call in settings.call_args_list], [('false',), ('true',)])

    def test_already_disabled_is_preserved(self):
        _, settings, _ = self.run_profile(initial='false')
        settings.assert_not_called()

    def test_keep_compositor(self):
        query, settings, _ = self.run_profile(extra=['--keep-compositor'])
        query.assert_not_called()
        settings.assert_not_called()

    def test_check_has_no_side_effects(self):
        query, settings, start = self.run_profile(extra=['--check'])
        query.assert_not_called()
        settings.assert_not_called()
        start.assert_not_called()


if __name__ == '__main__':
    unittest.main()

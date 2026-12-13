from ctypes import wintypes
from pathlib import Path
import unittest
from unittest.mock import Mock, patch, call
import engine


class QuietInstallTests(unittest.TestCase):
    def test_windows_install_flags_and_cleanup(self):
        path = Path('selected.inf')
        for success in (True, False):
            with self.subTest(success=success):
                setup, newdev = Mock(), Mock()
                setup.SetupSetNonInteractiveMode.return_value = False
                def install(parent, filename, flags, reboot):
                    self.assertEqual((parent, filename, flags), (None, str(path.resolve()), 0))
                    engine.ctypes.cast(reboot, engine.ctypes.POINTER(wintypes.BOOL))[0] = True
                    return success
                newdev.DiInstallDriverW.side_effect = install
                with patch.object(engine.ctypes, 'WinDLL', create=True, side_effect=[setup, newdev]), \
                     patch.object(engine.ctypes, 'get_last_error', create=True, return_value=5), \
                     patch.object(engine.ctypes, 'WinError', create=True, return_value=OSError('Access denied')):
                    if success:
                        self.assertTrue(engine.install_inf_quiet(path))
                    else:
                        with self.assertRaises(OSError):
                            engine.install_inf_quiet(path)
                self.assertEqual(setup.SetupSetNonInteractiveMode.call_args_list, [call(True), call(False)])

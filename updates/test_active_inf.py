import tempfile
import unittest
from pathlib import Path

from engine import active_inf_matches, version_tuple


class ActiveDriverTests(unittest.TestCase):
    def test_only_confirm_selected_package(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'INF').mkdir()
            selected = root / 'network.inf'
            selected.write_bytes(b'vendor driver')
            active = root / 'INF' / 'oem7.inf'
            device = {'Code': 0, 'Version': '1.2', 'Inf': active.name}
            target = version_tuple('1.2')
            self.assertFalse(active_inf_matches(device, selected, target, root))
            active.write_bytes(b'generic INF!!')
            self.assertFalse(active_inf_matches(device, selected, target, root))
            active.write_bytes(selected.read_bytes())
            self.assertTrue(active_inf_matches(device, selected, target, root))
            for changes in ({'Code': 28}, {'Version': '1.3'}, {'Inf': '../network.inf'}):
                self.assertFalse(active_inf_matches(dict(device, **changes), selected, target, root))

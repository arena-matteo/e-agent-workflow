import sys
import unittest

sys.path.insert(0, 'src')
import exporter


class ExportTest(unittest.TestCase):
    def test_csv(self):
        self.assertEqual(exporter.to_csv([1, 2, 3]), '1,2,3')


if __name__ == '__main__':
    unittest.main()

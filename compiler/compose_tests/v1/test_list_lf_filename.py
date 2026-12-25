"""Directory result lines must each represent one filename."""
from compose_tests.v1 import test_d, test_r17_wave


class TestListLfFilename(test_d.StageDTestBase):
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src

    def test_lf_name_rejected_before_listing(self):
        folder = self.base / 'items'
        folder.mkdir()
        (folder / 'ordinary.txt').write_bytes(b'')
        (folder / 'safe\nphantom').write_bytes(b'')
        for step in ('list a directory', 'find files by name'):
            with self.subTest(step=step):
                source = f'{step}\n  "items"\n'
                if step == 'find files by name':
                    source += '  "*"\n'
                result = self.run_src(source)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertEqual(result.stdout, b'')
                self.assertIn(f'{step} could not read items'.encode(), result.stderr)

    def test_normal_and_cr_names_remain_valid(self):
        folder = self.base / 'items'
        folder.mkdir()
        (folder / 'ordinary.txt').write_bytes(b'')
        (folder / 'with\rreturn').write_bytes(b'')
        for step, expected in (
            ('list a directory', b'ordinary.txt\nwith\rreturn\n'),
            ('find files by name', b'items/ordinary.txt\nitems/with\rreturn\n'),
        ):
            with self.subTest(step=step):
                source = f'{step}\n  "items"\n'
                if step == 'find files by name':
                    source += '  "*"\n'
                result = self.run_src(source)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)

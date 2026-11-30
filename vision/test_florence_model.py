import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import florence_model as fm


class LocalEntryNotFoundError(Exception):
    pass


class FlorenceSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name)
        self.download = Mock()
        hub = types.ModuleType('huggingface_hub')
        hub.snapshot_download = self.download
        errors = types.ModuleType('huggingface_hub.errors')
        errors.LocalEntryNotFoundError = LocalEntryNotFoundError
        self.modules = patch.dict(sys.modules, {'huggingface_hub': hub, 'huggingface_hub.errors': errors})
        self.modules.start()
        self.addCleanup(self.modules.stop)

    def snapshot(self):
        p = self.cache / 'models--florence-community--Florence-2-base' / 'snapshots' / (fm.REVISION + 'a' * 33)
        p.mkdir(parents=True)
        (p / 'config.json').write_text('{}')
        (p / 'model.safetensors').touch()
        return p

    def test_offline_resolves_local_path(self):
        path = self.snapshot()
        self.download.return_value = str(path)
        self.assertEqual(fm.resolve_florence_snapshot(True, self.cache), path.resolve())
        self.assertTrue(self.download.call_args.kwargs['local_files_only'])

    def test_existing_pinned_snapshot_without_ref(self):
        path = self.snapshot()
        self.download.side_effect = LocalEntryNotFoundError()
        self.assertEqual(fm.resolve_florence_snapshot(True, self.cache), path.resolve())

    def test_missing_model_has_actionable_error(self):
        self.download.side_effect = LocalEntryNotFoundError()
        with self.assertRaisesRegex(RuntimeError, '--prepare-florence'):
            fm.resolve_florence_snapshot(True, self.cache)

    def test_incomplete_model_has_actionable_error(self):
        path = self.snapshot()
        (path / 'model.safetensors').unlink()
        self.download.return_value = str(path)
        with self.assertRaisesRegex(RuntimeError, 'incomplete'):
            fm.resolve_florence_snapshot(True, self.cache)

    def test_online_setup_preserves_pin(self):
        self.download.return_value = str(self.snapshot())
        fm.resolve_florence_snapshot(False, self.cache)
        self.assertFalse(self.download.call_args.kwargs['local_files_only'])
        self.assertEqual(self.download.call_args.kwargs['revision'], fm.REVISION)

    def test_offline_environment(self):
        self.download.return_value = str(self.snapshot())
        with patch.dict(os.environ, {'HF_HUB_OFFLINE': '1'}):
            fm.resolve_florence_snapshot(cache=self.cache)
        self.assertTrue(self.download.call_args.kwargs['local_files_only'])

# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline transaction tests with synthetic GitHub records and a Cosign command double."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import refresh_codex as pin


class Refresh(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((Path(__file__).parent / 'fixtures/releases.json').read_text())
        self.release = self.data['good']
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.vendor = self.root / 'vendor'
        self.vendor.mkdir()
        self.catalogue = self.root / 'main-entries.json'
        previous = self.vendor / 'codex-0.0.1.json'
        previous.write_text('{}')
        row = dict(id='codex', version='0.0.1', manifest=previous.name, manifest_sha256=pin.digest(previous))
        self.catalogue.write_text(json.dumps([{'id': 'other'}, row]))
        self.verifications = 0
        self.enterContext(patch.object(pin.subprocess, 'run', self.command))

    def command(self, args):
        if args[0] == 'curl':
            path = Path(args[args.index('-o') + 1])
            self.assertEqual(list(path.parent.iterdir()), [])
            record = self.release['record']
            if args[-1] in (pin.API + 'latest', pin.API + 'tags/rust-v0.0.2'):
                path.write_text(json.dumps(record))
            else:
                self.assertIn(args[-1], [a['browser_download_url'] for a in record['assets']])
                if path.name == pin.ARCHIVE:
                    path.write_bytes(base64.b64decode(self.data['archive']))
                else:
                    path.write_text(json.dumps(self.release['bundle']))
            return subprocess.CompletedProcess(args, 0)

        self.assertEqual(args[:4], ['cosign', 'verify-blob', '--new-bundle-format=false', '--offline'])
        self.verifications += 1
        signed = json.loads(Path(args[args.index('--bundle') + 1]).read_text())
        valid = (signed['identity'] == args[args.index('--certificate-identity') + 1]
                 and signed['issuer'] == args[args.index('--certificate-oidc-issuer') + 1]
                 and signed['sha256'] == pin.digest(Path(args[-1])))
        return subprocess.CompletedProcess(args, 0 if valid else 1)

    def snapshot(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def refused(self, why, calls=0):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, why):
            pin.refresh('latest', self.root)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.verifications, calls)

    def test_tag_then_latest_is_idempotent(self):
        self.assertEqual(pin.refresh('rust-v0.0.2', self.root), '0.0.2')
        other, row = json.loads(self.catalogue.read_text())
        self.assertEqual(other, {'id': 'other'})
        path = self.vendor / 'codex-0.0.2.json'
        self.assertEqual(list(self.vendor.iterdir()), [path])
        self.assertEqual(row['manifest'], path.name)
        self.assertEqual(row['manifest_sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
        manifest = json.loads(path.read_text())
        self.assertEqual(row['version'], manifest['version'])
        self.assertEqual(row['source_page'], 'https://github.com/openai/codex/releases/tag/rust-v0.0.2')
        asset = self.release['record']['assets'][0]
        self.assertEqual(row['url'], asset['browser_download_url'])
        self.assertEqual(row['size'], asset['size'])
        self.assertEqual(manifest['archive']['sha256'], asset['digest'][7:])
        self.assertEqual(manifest['files'][0]['sha256'], self.release['bundle']['sha256'])
        before = self.snapshot()
        pin.refresh('latest', self.root)
        self.assertEqual(self.verifications, 2)
        self.assertEqual(self.snapshot(), before)

    def test_wrong_digest(self):
        self.release['record']['assets'][0]['digest'] = self.data['wrong_digest']
        self.refused('SHA-256 mismatch.*tar.gz')

    def test_wrong_bundle_digest(self):
        self.release['record']['assets'][1]['digest'] = self.data['wrong_digest']
        self.refused('SHA-256 mismatch.*sigstore')

    def test_wrong_size(self):
        self.release['record']['assets'][0]['size'] += 1
        self.refused('Wrong size')

    def test_other_workflow_tag(self):
        self.release = self.data['other']
        self.refused('Sigstore verification failed.*rust-release.yml@refs/tags/rust-v0.0.2', 1)

    def test_only_stable_published_releases_for_latest(self):
        for field in ('prerelease', 'draft'):
            with self.subTest(field=field):
                with patch.dict(self.release['record'], {field: True}):
                    self.refused('Unexpected release')

    def test_wrong_origin(self):
        self.release['record']['assets'][0]['browser_download_url'] = 'https://example.org/archive'
        self.refused('Expected exactly one.*tar.gz')

    def test_missing_bundle(self):
        self.release['record']['assets'].pop()
        self.refused('Expected exactly one.*sigstore')

    def test_conflicting_pin(self):
        (self.vendor / 'codex-0.0.2.json').write_text('other')
        self.refused('Conflicting manifest', 1)

    def test_failed_catalogue_write_leaves_previous_pin(self):
        before = self.snapshot()
        replace = Path.replace

        def fail(path, destination):
            if destination == self.catalogue:
                raise OSError('catalogue write refused')
            return replace(path, destination)

        with patch.object(Path, 'replace', fail), self.assertRaisesRegex(OSError, 'write refused'):
            pin.refresh('latest', self.root)
        self.assertEqual(self.snapshot(), before)

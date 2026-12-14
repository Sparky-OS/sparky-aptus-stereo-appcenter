#!/usr/bin/python3
"""The npm way of the entry kind "maker" (makers.Npm): DeepSeek Harness, Gemini CLI, Kimi Code CLI and Qwen Code, installed
for the person who asked where their own `npm install --global` puts a package, verified before anything is placed.

No network and no maker's program: the registry is a dict, npm a function that lays out what npm lays out, cosign its
answer. The registry's signature is a real ECDSA P-256 signature made here with openssl and checked by the code's own
openssl call, so a changed byte of the signed record fails as it fails at the registry. The red controls are the green
case with one thing changed: Node.js too old, a command place that holds someone else's program, a tarball whose SHA-512
differs, a signature by another key, a provenance cosign refuses, npm's own check refusing a dependency."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from unittest.mock import patch

SOURCE = Path(sys.argv.pop(1)).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
sys.path.append(str(Path(__file__).resolve().parent))
import layout
layout.reader(SOURCE)
import common
SOURCE = layout.assembled(SOURCE)
sys.path.insert(0, str(SOURCE))
common.BASE = SOURCE
common.LANGDIR = SOURCE / 'lang'
import catalogue
import makers
makers.BASE = SOURCE

REQUIRED = ('en', 'pl', 'pt_BR', 'fr', 'de', 'es', 'ja', 'ko', 'zh_CN', 'zh_TW')
IDS = ('deepseek-harness', 'gemini-cli', 'kimi-code', 'qwen-code')
SHARED = ('maker_how_npm', 'maker_size_npm', 'maker_npm_uncounted', 'maker_node_old', 'maker_npm_prefix', 'maker_npm_count',
          'maker_command_shadow')
REGISTRY = makers.Npm.REGISTRY
real_run = subprocess.run


def text(key, **fields):
    return json.loads((SOURCE / 'lang/en.json').read_text())[key].format(**fields)


def tarball(version):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as archive:
        data = json.dumps(dict(name='@deepseek-ai/dsh', version=version, bin={'dsh': 'lib/bin.js'})).encode()
        info = tarfile.TarInfo('package/package.json')
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class Registry:
    """npm's registry for one package as fixtures, with a real signing key: its key list, the version's manifest signed over
    NAME@VERSION:INTEGRITY, the tarball, and the attestations address."""

    def __init__(self, folder, version='0.3.0-rc.2', engines='^24.22.3 || >=26.13.1', sign_with=None):
        self.folder, self.version = folder, version
        self.data = tarball(version)
        self.integrity = 'sha512-' + base64.b64encode(hashlib.sha512(self.data).digest()).decode()
        self.key = self.make_key('signing')
        signer = self.make_key('other') if sign_with == 'other' else self.key
        self.signed = f'@deepseek-ai/dsh@{version}:{self.integrity}'
        (folder / 'signed').write_text(self.signed)
        signature = real_run(['openssl', 'dgst', '-sha256', '-sign', str(signer), str(folder / 'signed')], capture_output=True, check=True).stdout
        der = real_run(['openssl', 'pkey', '-in', str(self.key), '-pubout', '-outform', 'DER'], capture_output=True, check=True).stdout
        self.url = f'{REGISTRY}/@deepseek-ai/dsh/-/dsh-{version}.tgz'
        self.manifest = dict(name='@deepseek-ai/dsh', version=version, engines={'node': engines}, bin={'dsh': 'lib/bin.js'},
                             dist=dict(tarball=self.url, integrity=self.integrity, unpackedSize=1000,
                                       signatures=[dict(keyid='SHA256:fixture', sig=base64.b64encode(signature).decode())]))
        self.keys = dict(keys=[dict(keyid='SHA256:fixture', keytype='ecdsa-sha2-nistp256', key=base64.b64encode(der).decode())])

    def make_key(self, name):
        path = self.folder / f'{name}.pem'
        real_run(['openssl', 'ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(path)], check=True, capture_output=True)
        return path

    def read(self, url, limit, name):
        answers = {f'{REGISTRY}/-/package/@deepseek-ai%2fdsh/dist-tags': {'latest': self.version},
                   f'{REGISTRY}/@deepseek-ai%2fdsh/{self.version}': self.manifest, f'{REGISTRY}/-/npm/v1/keys': self.keys}
        if url not in answers:
            raise makers.Refused(makers.say('maker_missing', name=name, host='registry.npmjs.org', what=url))
        return json.dumps(answers[url]).encode()

    def fetch_many(self, items, name, limit=0):
        record = {'name': '@deepseek-ai/dsh', 'dist-tags': {'latest': self.version}, 'versions': {self.version: self.manifest}}
        found = {}
        for url, mode in items:
            if mode == 'length':
                found[url] = len(self.data)
            else:
                found[url] = json.dumps(record).encode()
        return found

    def curl(self, url, output, limit, name, head=False):
        assert url == self.url and limit == len(self.data)
        Path(output).write_bytes(self.data)
        return {}


def row():
    return catalogue.entry('deepseek-harness')


class Rows(unittest.TestCase):
    def test_rows_pin_nothing_and_name_the_page_and_the_route(self):
        guard = (SOURCE / 'package_main.py').read_text()
        page = (SOURCE / 'main' / 'accessories-chatbot.html').read_text()
        for identifier in IDS:
            found = catalogue.entry(identifier)
            self.assertEqual((found['kind'], found['maker'], found['page'], found['key'], found['section']),
                             ('maker', 'npm', 'accessories-chatbot.html', 'accbot', 'main'))
            self.assertFalse({'version', 'size', 'url', 'sha256', 'integrity'} & set(found))
            self.assertEqual(found['tools'][:3], ['nodejs', 'npm', 'openssl'])
            self.assertEqual('cosign' in found['tools'], bool(found.get('provenance')))
            self.assertIn(f'aptus://accbot_{identifier}"', page)
            self.assertIn(f'|{identifier}', guard)
            self.assertIn(found['command'], found['place'])
        self.assertEqual(catalogue.entry('kimi-code')['provenance'], 'https://github.com/MoonshotAI/kimi-code')
        self.assertEqual(catalogue.entry('qwen-code')['provenance'], 'https://github.com/QwenLM/qwen-code')
        self.assertNotIn('provenance', catalogue.entry('deepseek-harness'))
        self.assertNotIn('provenance', catalogue.entry('gemini-cli'))

    def test_every_sentence_in_the_ten_languages_with_the_same_fields(self):
        english = json.loads((SOURCE / 'lang/en.json').read_text())
        keys = list(SHARED)
        for identifier in IDS:
            found = catalogue.entry(identifier)
            keys += [found['note'], found['update_note'], found['verify_note'], found['removal_note'], *found['notes']]
        for code in REQUIRED:
            words = json.loads((SOURCE / 'lang' / (code + '.json')).read_text())
            for key in keys:
                self.assertTrue(words.get(key), (code, key))
                self.assertEqual(sorted(re.findall(r'{(\w+)}', words[key])), sorted(re.findall(r'{(\w+)}', english[key])), (code, key))
            # the facts a person must read in every language: the preview, the loopback address and port, the commands
            self.assertIn('http://127.0.0.1:3080', words['deepseek_harness_web'])
            self.assertIn('http://127.0.0.1:4170', words['qwen_code_web'])
            self.assertIn('npm install -g @deepseek-ai/dsh@latest', words['deepseek_harness_update'])
            self.assertIn('qwen update', words['qwen_code_update'])
            self.assertIn('npm install -g @qwen-code/qwen-code@latest', words['qwen_code_update'])
            self.assertIn('kimi update', words['kimi_code_update'])
            self.assertIn('npm install -g @moonshot-ai/kimi-code@latest', words['kimi_code_update'])
            self.assertIn('prefix=~/.local', words['maker_how_npm'])
            self.assertNotIn('Ollama', ' '.join(words[key] for key in keys))
        self.assertIn('developer preview', english['deepseek_harness_preview'])


class Home(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / 'home'
        self.home.mkdir()
        self.fixtures = Path(self.tmp.name) / 'fixtures'
        self.fixtures.mkdir()
        for target, value in ((makers, 'machine'),):
            patcher = patch.object(target, value, return_value='x86_64')
            patcher.start()
            self.addCleanup(patcher.stop)

    def maker(self):
        return makers.Npm(self.home, row())


class Prefix(Home):
    def test_the_persons_own_prefix_or_local(self):
        self.assertEqual(self.maker().prefix(), (self.home / '.local', False))
        (self.home / '.npmrc').write_text('registry=https://registry.npmjs.org/\nprefix = ${HOME}/.npm-global\n')
        self.assertEqual(self.maker().prefix(), (self.home / '.npm-global', True))
        (self.home / '.npmrc').write_text('prefix=~/tools\n')
        self.assertEqual(self.maker().prefix(), (self.home / 'tools', True))
        self.assertEqual(self.maker().command, self.home / 'tools/bin/dsh')
        self.assertEqual(self.maker().folder, self.home / 'tools/lib/node_modules/@deepseek-ai/dsh')

    def test_the_card_names_the_persons_place(self):
        user = types.SimpleNamespace(pw_dir=str(self.home))
        self.assertEqual(makers.place(row(), user), '~/.local/lib/node_modules/@deepseek-ai/dsh, ~/.local/bin/dsh')
        self.assertEqual(makers.place(catalogue.entry('codex'), user), catalogue.entry('codex')['place'])


class Resolve(Home):
    def test_the_size_and_count_said_before_the_download(self):
        registry = Registry(self.fixtures)
        with patch.object(makers, 'read', side_effect=registry.read), patch.object(makers, 'fetch_many', side_effect=registry.fetch_many), \
                patch.object(makers, 'node_version', return_value='24.24.0'):
            release = self.maker().resolve()
        self.assertEqual((release['version'], release['count'], release['size'], release['unpacked']),
                         ('0.3.0-rc.2', 1, len(registry.data), 1000))
        self.assertEqual(release['files'][0]['url'], registry.url)
        sentence = makers.size_text(release)
        self.assertIn('1 packages from npm', sentence)
        self.assertIn('registry.npmjs.org', sentence)

    def test_node_too_old_is_said_with_the_makers_own_need(self):
        registry = Registry(self.fixtures)
        with patch.object(makers, 'read', side_effect=registry.read), patch.object(makers, 'fetch_many', side_effect=registry.fetch_many), \
                patch.object(makers, 'node_version', return_value='24.22.2'), self.assertRaises(makers.Refused) as caught:
            self.maker().resolve()
        self.assertEqual(str(caught.exception), text('maker_node_old', name='DeepSeek Harness', version='0.3.0-rc.2',
                                                     need='^24.22.3 || >=26.13.1', found='24.22.2'))

    def test_a_record_not_of_this_package_is_refused(self):
        release = dict(package='@other/x', version='1.0.0', files=[dict(url=f'{REGISTRY}/@other/x/-/x-1.0.0.tgz', size=1, integrity='sha512-x')])
        with self.assertRaises(makers.Refused):
            self.maker().checked(release)


class Install(Home):
    def run_install(self, registry, npm=None, cosign_ok=True, audit=None, need_node='24.24.0'):
        maker = self.maker()
        calls = []

        def run(argv, **kwargs):
            calls.append(argv[0])
            if argv[0] == '/usr/bin/npm' and argv[1] == 'install':
                stage = Path(argv[argv.index('--prefix') + 1])
                folder = stage / 'lib/node_modules/@deepseek-ai/dsh'
                (folder / 'lib').mkdir(parents=True)
                (folder / 'package.json').write_text(json.dumps(dict(name='@deepseek-ai/dsh', version=registry.version, bin={'dsh': 'lib/bin.js'})))
                (folder / 'lib/bin.js').write_text(f'#!/bin/sh\necho {registry.version}\n')
                (folder / 'lib/bin.js').chmod(0o755)
                (folder / 'node_modules/dep').mkdir(parents=True)
                (folder / 'node_modules/dep/package.json').write_text('{"name": "dep", "version": "1.0.0"}')
                return subprocess.CompletedProcess(argv, 0, stdout='added 2 packages', stderr='')
            if argv[0] == '/usr/bin/npm' and argv[1:3] == ['audit', 'signatures']:
                answer = audit or {'invalid': [], 'missing': []}
                return subprocess.CompletedProcess(argv, 1 if answer['invalid'] else 0, stdout=json.dumps(answer), stderr='')
            if argv[0] == '/usr/bin/cosign':
                return subprocess.CompletedProcess(argv, 0 if cosign_ok else 1, stdout='', stderr='Verified OK' if cosign_ok else 'Error: no matching CertificateIdentity')
            if argv[0] == '/usr/bin/openssl':
                return real_run(['openssl', *argv[1:]], **kwargs)
            raise AssertionError(argv)

        release = dict(version=registry.version, package='@deepseek-ai/dsh', size=len(registry.data), unpacked=1000, count=2,
                       need='^24.22.3 || >=26.13.1', files=[dict(name=registry.url.rsplit('/', 1)[-1], url=registry.url,
                                                                 size=len(registry.data), integrity=registry.integrity)])
        with patch.object(makers, 'read', side_effect=registry.read), patch.object(makers, 'curl', side_effect=registry.curl), \
                patch.object(makers.subprocess, 'run', side_effect=run), patch.object(makers, 'node_version', return_value=need_node), \
                patch.object(makers.Path, 'exists', lambda self: True if str(self) == '/usr/bin/node' else os.path.exists(self)):
            result = maker.install(maker.checked(release))
        return maker, result, calls

    def test_verified_then_placed_where_npm_puts_it_and_the_prefix_said(self):
        registry = Registry(self.fixtures)
        maker, result, calls = self.run_install(registry)
        link = self.home / '.local/bin/dsh'
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), '../lib/node_modules/@deepseek-ai/dsh/lib/bin.js')
        self.assertTrue(maker.present())
        self.assertEqual((self.home / '.npmrc').read_text(), f'prefix={self.home / ".local"}\n')
        self.assertEqual(list((self.home / '.cache').iterdir()), [])          # the private folder is gone
        self.assertLess(calls.index('/usr/bin/openssl'), calls.index('/usr/bin/npm'))   # verified before npm runs
        removed = maker.remove()
        self.assertFalse(link.exists() or link.is_symlink())
        self.assertFalse(maker.folder.exists())
        self.assertFalse(maker.folder.parent.exists())          # the empty scope folder goes too
        self.assertEqual(len(removed), 2)
        self.assertTrue((self.home / '.npmrc').exists())                     # the prefix line stays, as the card says

    def test_a_persons_npmrc_keeps_its_lines(self):
        (self.home / '.npmrc').write_text('save-exact=true')
        self.run_install(Registry(self.fixtures))
        self.assertEqual((self.home / '.npmrc').read_text(), f'save-exact=true\nprefix={self.home / ".local"}\n')

    def test_a_signature_by_another_key_is_refused_before_npm(self):
        registry = Registry(self.fixtures, sign_with='other')
        with self.assertRaises(makers.Refused) as caught:
            self.run_install(registry)
        self.assertEqual(str(caught.exception), text('maker_unverified', name='DeepSeek Harness', what='npm registry signature'))
        self.assertFalse((self.home / '.local/bin/dsh').exists())
        self.assertFalse((self.home / '.npmrc').exists())

    def test_a_changed_tarball_is_refused(self):
        registry = Registry(self.fixtures)
        registry.data = registry.data[:-1] + bytes([registry.data[-1] ^ 1])
        with self.assertRaises(makers.Refused) as caught:
            self.run_install(registry)
        self.assertIn('SHA-512', str(caught.exception))
        self.assertFalse((self.home / '.local').exists())

    def test_a_dependency_npm_refuses_is_named_and_nothing_placed(self):
        registry = Registry(self.fixtures)
        with self.assertRaises(makers.Refused) as caught:
            self.run_install(registry, audit={'invalid': [{'name': 'dep', 'version': '1.0.0'}], 'missing': []})
        self.assertIn('npm audit signatures: dep@1.0.0', str(caught.exception))
        self.assertFalse((self.home / '.local/bin/dsh').exists())

    def test_node_too_old_is_refused_before_any_download(self):
        with self.assertRaises(makers.Refused) as caught:
            self.run_install(Registry(self.fixtures), need_node='24.22.2')
        self.assertIn('24.22.2', str(caught.exception))
        self.assertFalse((self.home / '.cache').exists())

    def test_a_command_place_holding_another_program_is_left_alone(self):
        (self.home / '.local/bin').mkdir(parents=True)
        (self.home / '.local/bin/dsh').write_text('#!/bin/sh\n')
        with self.assertRaises(makers.Refused) as caught:
            self.run_install(Registry(self.fixtures))
        self.assertEqual(str(caught.exception), text('maker_not_ours', path=str(self.home / '.local/bin/dsh')))
        self.assertEqual((self.home / '.local/bin/dsh').read_text(), '#!/bin/sh\n')


class Provenance(Home):
    def test_the_workflow_identity_is_the_makers_repository(self):
        maker = makers.Npm(self.home, catalogue.entry('qwen-code'))
        folder = self.fixtures
        attestations = {'attestations': [{'predicateType': makers.Npm.SLSA, 'bundle': {'mediaType': 'fixture'}}]}
        seen = {}

        def curl(url, output, limit, name, head=False):
            Path(output).write_text(json.dumps(attestations))

        def run(argv, **kwargs):
            seen['argv'] = argv
            return subprocess.CompletedProcess(argv, 0, stdout='', stderr='Verified OK')
        with patch.object(makers, 'curl', side_effect=curl), patch.object(makers.subprocess, 'run', side_effect=run):
            how = maker.verify_provenance(folder, folder / 'x.tgz', '0.30.0')
        argv = seen['argv']
        self.assertEqual(argv[argv.index('--certificate-identity-regexp') + 1], r'^https://github\.com/QwenLM/qwen\-code/\.github/workflows/')
        self.assertEqual(argv[argv.index('--certificate-oidc-issuer') + 1], 'https://token.actions.githubusercontent.com')
        self.assertIn('QwenLM/qwen-code', how)

    def test_no_provenance_where_the_row_asks_for_it(self):
        maker = makers.Npm(self.home, catalogue.entry('kimi-code'))
        with patch.object(makers, 'curl', side_effect=lambda url, output, *a, **k: Path(output).write_text('{"attestations": []}')), \
                self.assertRaises(makers.Refused) as caught:
            maker.verify_provenance(self.fixtures, self.fixtures / 'x.tgz', '2.10.0')
        self.assertIn('SLSA provenance: none', str(caught.exception))


class Card(unittest.TestCase):
    def render(self, identifier, reported, release=None, other=None):
        import mainpages
        import tools
        mainpages.BASE = SOURCE
        user = pwd.getpwuid(os.getuid())
        with patch.object(makers, 'person', return_value=user), patch.object(makers, 'installed', return_value=reported), \
                patch.object(makers, 'resolve', return_value=release), patch.object(makers, 'shadowed', return_value=other), \
                patch.object(mainpages, 'problem_text', return_value=''), patch.object(tools, 'plan', return_value=None), \
                patch.object(common.install_downloads(), 'metered', return_value=('yes', 'yes')):
            return mainpages.render(catalogue.entry(identifier))

    def test_the_card_says_the_preview_the_port_the_partner_and_the_size(self):
        release = dict(version='0.3.0-rc.2', package='@deepseek-ai/dsh', size=212345678, unpacked=759539002, count=662,
                       host='registry.npmjs.org', source=f'{REGISTRY}/@deepseek-ai/dsh/-/dsh-0.3.0-rc.2.tgz', uncounted=[])
        page = self.render('deepseek-harness', None, release, other='/usr/bin/dsh')
        for key in ('deepseek_harness_note', 'deepseek_harness_preview', 'deepseek_harness_web', 'deepseek_harness_partner',
                    'deepseek_harness_verify', 'deepseek_harness_keep'):
            self.assertIn(text(key).replace("'", '&#x27;'), page, key)
        self.assertIn('662 packages from npm', page)
        self.assertIn('212,345,678 B', page)
        self.assertIn(text('maker_command_shadow', command='dsh', path='/usr/bin/dsh', name='DeepSeek Harness'), page)
        self.assertIn('aptus://debinst_deepseek-harness', page)
        self.assertIn('MIT', page)

    def test_installed_shows_the_tool_answer_and_uninstall(self):
        page = self.render('gemini-cli', '0.73.0')
        self.assertIn(text('maker_installed_status', version='0.73.0'), page)
        self.assertIn('aptus://debremo_gemini-cli', page)
        self.assertNotIn('aptus://debinst_gemini-cli', page)


if __name__ == '__main__':
    unittest.main()

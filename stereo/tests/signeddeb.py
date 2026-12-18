#!/usr/bin/python3
"""The entry kind "signed-deb" (signeddeb.py, makers.OpenLogi): a program whose maker publishes a signed Debian package, installed
from the maker's current release, verified the way the maker's installer verifies it. Nothing of the release is pinned here.

The maker's host is replaced by a fixture release made in the test: a tiny package named openlogi, signed with a key generated
here (real minisign, real dpkg-deb), and the release's SHA256SUMS. The red controls are the green case with one thing changed:
the package's bytes, the key, the digest list, the package's name, a newer copy already installed. The real host is read by the
rig rows, not by this file."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(sys.argv.pop(1)).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
sys.path.append(str(Path(__file__).resolve().parent))
import layout
layout.reader(SOURCE)
import common
ORIGINAL = SOURCE
SOURCE = layout.assembled(SOURCE)
sys.path.insert(0, str(SOURCE))
common.BASE = SOURCE
common.LANGDIR = SOURCE / 'lang'
os.environ['LANG'] = 'en_US.UTF-8'
os.environ.pop('LC_ALL', None)
os.environ.pop('LANGUAGE', None)
import catalogue
import makers
import signeddeb
makers.BASE = SOURCE

ROW = catalogue.entry('openlogi')
REQUIRED = ('en', 'pl', 'pt_BR', 'fr', 'de', 'es', 'ja', 'ko', 'zh_CN', 'zh_TW')
KEYS = ('openlogi_note', 'openlogi_how', 'openlogi_verify', 'openlogi_keep', 'openlogi_newer', 'openlogi_done',
        'signature_failed', 'vendor_architecture')
VERSION = '7.6.5'
ARCH = makers.OpenLogi(Path('/nonexistent'), ROW).architecture() or 'amd64'
REAL_RUN = subprocess.run


def text(key, **fields):
    return json.loads((SOURCE / 'lang/en.json').read_text())[key].format(**fields)


def make_deb(folder, version=VERSION, package='openlogi', architecture=ARCH):
    root = Path(folder) / ('root-' + version + package)
    (root / 'DEBIAN').mkdir(parents=True)
    (root / 'usr/bin').mkdir(parents=True)
    (root / 'usr/bin/openlogi-desktop').write_text('#!/bin/sh\necho fixture\n')
    (root / 'DEBIAN/control').write_text(f'Package: {package}\nVersion: {version}\nArchitecture: {architecture}\n'
                                         'Maintainer: Fixture <fixture@example.invalid>\nDescription: fixture\n')
    out = Path(folder) / f'openlogi-v{version}-linux-{architecture}.deb'
    REAL_RUN(['/usr/bin/dpkg-deb', '--build', '--root-owner-group', str(root), str(out)], check=True, capture_output=True)
    return out


class within:
    """A test that must not wait: after SECONDS the wait is a failure with its own text (a hung open is a red, not a stuck run)."""

    def __init__(self, seconds):
        self.seconds = seconds

    def __enter__(self):
        def expired(signal_number, frame):
            raise AssertionError(f'still waiting after {self.seconds} s')
        self.before = signal.signal(signal.SIGALRM, expired)
        signal.alarm(self.seconds)

    def __exit__(self, *error):
        signal.alarm(0)
        signal.signal(signal.SIGALRM, self.before)


class Release:
    """A fixture release: the three files of the maker's page for one version, signed with a key made here."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.secret, self.public = self.folder / 'k.sec', self.folder / 'k.pub'
        REAL_RUN(['/usr/bin/minisign', '-G', '-W', '-f', '-s', str(self.secret), '-p', str(self.public)], check=True,
                 capture_output=True)
        self.key = self.public.read_text().splitlines()[1]
        self.build()

    def build(self, version=VERSION):
        self.version = version
        self.deb = make_deb(self.folder, version)
        REAL_RUN(['/usr/bin/minisign', '-S', '-W', '-s', str(self.secret), '-m', str(self.deb)], check=True, capture_output=True)
        self.sums = self.folder / 'SHA256SUMS'
        self.sums.write_text(hashlib.sha256(self.deb.read_bytes()).hexdigest() + '  ' + self.deb.name + '\n')

    @property
    def files(self):
        return [self.deb, Path(str(self.deb) + '.minisig'), self.sums]

    def record(self):
        row = makers.OpenLogi(Path('/nonexistent'), ROW)
        names = row.names(self.version, ARCH)
        return dict(version=self.version, architecture=ARCH, host='github.com', source=row.url(self.version, names[0]),
                    files=[dict(name=name, url=row.url(self.version, name), size=path.stat().st_size)
                           for name, path in zip(names, self.files)],
                    size=sum(path.stat().st_size for path in self.files))


def fixture_fetch(release, spoil=None):
    """makers.run_as replaced: the account's fetch puts the release's files in the folder it was given. SPOIL(path) may then
    replace the package there by something that is not a regular file (the account owns that folder and can)."""
    def run_as(user, command, row, stdin=None, echo=False, extra=()):
        if command == 'fetch':
            for path in release.files:
                shutil.copyfile(path, Path(extra[0]) / path.name)
            if spoil:
                spoil(Path(extra[0]) / release.deb.name)
            return '{}'
        raise AssertionError(command)
    return run_as


class Change(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.release = Release(self.tmp.name)
        self.row = dict(ROW, signer=self.release.key)
        self.log = []
        user = type('User', (), dict(pw_uid=os.getuid(), pw_gid=os.getgid(), pw_name='x', pw_dir='/nonexistent'))
        self.user = user
        self.verifier = patch.object(signeddeb.tools, 'staged_command', self.staged)
        self.verifier.start()
        self.addCleanup(self.verifier.stop)

    def staged(self, row, command):
        import contextlib

        @contextlib.contextmanager
        def manager():
            yield '/usr/bin/' + command, os.environ
        return manager()

    def go(self, release=None, row=None, installed=None, spoil=None):
        release = release or self.release
        with patch.object(signeddeb.makers, 'run_as', fixture_fetch(release, spoil)), \
                patch.object(signeddeb, 'installed_version', return_value=installed):
            signeddeb.change(row or self.row, 'install', lambda command: self.log.append(command), release.record(), self.user)

    def test_authentic_release_is_verified_and_apt_installs_the_package_and_nothing_else(self):
        """The signature checker is staged, never installed: apt is run once, for the verified package."""
        self.go()
        self.assertEqual(len(self.log), 1)
        command = self.log[0]
        self.assertEqual(command[:2], ['/usr/bin/apt-get', '-y'])
        for option in ('--no-remove', '--no-install-recommends', '--no-allow-unauthenticated'):
            self.assertIn(option, command)
        self.assertTrue(command[-1].endswith(f'openlogi-v{VERSION}-linux-{ARCH}.deb'))

    def test_tampered_package_is_refused_with_its_own_sentence_and_nothing_runs(self):
        with self.deb_bytes(b'x'):
            with self.assertRaisesRegex(makers.Refused, 'does not match the signature'):
                self.go()
        self.assertEqual(self.log, [])

    def test_wrong_key_is_refused(self):
        other = Path(self.tmp.name) / 'other'
        other.mkdir()
        wrong = Release(other)
        with self.assertRaisesRegex(makers.Refused, 'does not match the signature'):
            self.go(row=dict(ROW, signer=wrong.key))
        self.assertEqual(self.log, [])

    def test_a_correct_signature_with_a_wrong_checksum_entry_is_refused(self):
        self.release.sums.write_text('0' * 64 + '  ' + self.release.deb.name + '\n')
        with self.assertRaisesRegex(makers.Refused, 'SHA-256'):
            self.go()
        self.assertEqual(self.log, [])

    def test_a_checksum_list_without_the_file_or_with_it_twice_is_refused(self):
        digest = hashlib.sha256(self.release.deb.read_bytes()).hexdigest()
        for body in ('', f'{digest}  other.deb\n', f'{digest}  {self.release.deb.name}\n{digest}  {self.release.deb.name}\n',
                     f'{digest[:-1]}  {self.release.deb.name}\n'):
            self.release.sums.write_text(body)
            with self.assertRaisesRegex(makers.Refused, 'SHA256SUMS'):
                self.go()
        self.assertEqual(self.log, [])

    def test_a_package_of_another_name_is_refused(self):
        other = Path(self.tmp.name) / 'name'
        other.mkdir()
        release = Release(other)
        release.deb = make_deb(other, VERSION, package='something-else')
        REAL_RUN(['/usr/bin/minisign', '-S', '-W', '-s', str(release.secret), '-m', str(release.deb)], check=True, capture_output=True)
        release.sums.write_text(hashlib.sha256(release.deb.read_bytes()).hexdigest() + '  ' + release.deb.name + '\n')
        with self.assertRaisesRegex(makers.Refused, 'package'):
            self.go(release=release, row=dict(ROW, signer=release.key))
        self.assertEqual(self.log, [])

    def test_a_newer_copy_already_installed_is_left_and_said(self):
        with patch('builtins.print') as printed:
            self.go(installed='9.9.9')
        self.assertEqual(self.log, [])
        self.assertIn(text('openlogi_newer', name='OpenLogi', installed='9.9.9', version=VERSION),
                      [call.args[0] for call in printed.call_args_list if call.args])

    def test_the_same_or_an_older_copy_installed_is_installed_again(self):
        for installed in (VERSION, '1.0.0'):
            self.log.clear()
            self.go(installed=installed)
            self.assertEqual(len(self.log), 1)

    def test_a_fifo_where_the_package_should_be_is_refused_and_root_never_waits_on_it(self):
        """The account that read the network owns its folder: a named pipe there made root's open wait for ever (finding 5)."""
        def fifo(path):
            path.unlink()
            os.mkfifo(path)
        with within(10):
            with self.assertRaisesRegex(makers.Refused, 'size'):
                self.go(spoil=fifo)
        self.assertEqual(self.log, [])

    def test_a_link_where_the_package_should_be_is_refused_and_not_followed(self):
        """A link to a file root can read (here a secret of the test) is not read: the sentence is the size one."""
        secret = Path(self.tmp.name) / 'secret'
        secret.write_bytes(self.release.deb.read_bytes())

        def link(path):
            path.unlink()
            path.symlink_to(secret)
        with within(10):
            with self.assertRaisesRegex(makers.Refused, 'size'):
                self.go(spoil=link)
        self.assertEqual(self.log, [])

    def test_the_account_that_read_the_network_never_gives_a_file_after_the_check(self):
        """What apt installs is the copy that was verified (in a folder of the administrator's), not the account's file."""
        self.go()
        self.assertIn('/verified/', self.log[0][-1])
        self.assertNotIn('/net-', self.log[0][-1])

    def test_remove_is_apts_own_and_touches_nothing_else(self):
        signeddeb.change(self.row, 'remove', lambda command: self.log.append(command))
        self.assertEqual(self.log, [['/usr/bin/apt-get', '-y', 'remove', 'openlogi']])

    def deb_bytes(self, extra):
        import contextlib

        @contextlib.contextmanager
        def manager():
            original = self.release.deb.read_bytes()
            self.release.deb.write_bytes(original + extra)
            try:
                yield
            finally:
                self.release.deb.write_bytes(original)
        return manager()


class Staged(unittest.TestCase):
    """minisign is not left on the computer: what the person reads before the install says so (tools.lines)."""
    FOUND = dict(tools=['minisign'], packages=[('minisign', '0.12-1')], download=17300, disk=52000, sources=['Debian'])

    def test_the_notice_says_the_checker_is_used_from_where_it_is_fetched_and_not_installed(self):
        with patch.object(signeddeb.tools, 'declared', return_value=['minisign']):
            said = signeddeb.tools.lines(ROW, self.FOUND)
        self.assertEqual(len(said), 1)
        self.assertIn('not installed', said[0])
        self.assertNotIn('Packages apt installs', said[0])
        self.assertNotIn('installed with it', said[0])

    def test_another_kind_keeps_its_sentences(self):
        row = dict(ROW, kind='appimage')
        with patch.object(signeddeb.tools, 'declared', return_value=['minisign']):
            said = signeddeb.tools.lines(row, self.FOUND)
        self.assertIn('installed with it', ' '.join(said))


class Nothing(unittest.TestCase):
    """Nothing of OpenLogi's release is written in the package (aptus-entries-main-and-ours: no version, size or hash of the
    program in an entry). A rule, not a list of the values of one release: no version number, no byte count and no 64-digit
    digest in the entry's row, the maker's class, the entry's code, or any of the entry's sentences in any language."""
    VERSION_LIKE = re.compile(r'\d+\.\d+\.\d+')
    DIGEST_LIKE = re.compile(r'[0-9A-Fa-f]{64}')
    COUNT_LIKE = re.compile(r'\b\d{5,}\b')

    def bodies(self):
        source = (SOURCE / 'makers.py').read_text()
        start = source.index('class OpenLogi')
        found = {'the entry row': json.dumps(ROW, ensure_ascii=False), 'makers.OpenLogi': source[start:source.index('\nclass ', start + 5)
                                                                                       if '\nclass ' in source[start + 5:] else len(source)],
                 'signeddeb.py': (SOURCE / 'signeddeb.py').read_text()}
        for code in sorted(path.stem for path in (SOURCE / 'lang').glob('*.json')):
            data = json.loads((SOURCE / 'lang' / (code + '.json')).read_text())
            for key in data:
                if key.startswith('openlogi') or key in ('signature_failed', 'vendor_architecture'):
                    found[f'lang/{code}.json {key}'] = data[key]
        return found

    def test_no_version_size_or_checksum_of_the_release_is_written_in_the_package(self):
        for key in ('version', 'size', 'sha256', 'url', 'assets', 'public_key'):
            self.assertNotIn(key, ROW)
        found = self.bodies()
        self.assertGreater(len(found), 30, 'the rule must read the row, the class, the code and the sentences of every language')
        for where, body in found.items():
            self.assertNotRegex(body, self.VERSION_LIKE, where)
            self.assertNotRegex(body, self.DIGEST_LIKE, where)
            self.assertNotRegex(body, self.COUNT_LIKE, where)
        for name in ('actions/entry', 'mainpages.py', 'main-entries.json'):
            body = (SOURCE / name).read_text()
            for value in ('0.9.0', '21742764', '21744574', 'a53d485ba25db1dc71c3d49f82eee0ce9ba8b449f05a50f110895b310ef2cefb'):
                self.assertNotIn(value, body, name)
        self.assertEqual(ROW['signer'], 'RWRRkFtw+rqkvTlCTGKUszSE5dX9CK1teaQD45jO4P9rYlWLO4/nHVUF')

    def test_the_rule_can_fail(self):
        """The control of the rule above: a version, a digest and a byte count put into a body are each found."""
        for body in ('openlogi 0.9.0', 'a' * 64, 'size 21744574'):
            self.assertTrue(any(rule.search(body) for rule in (self.VERSION_LIKE, self.DIGEST_LIKE, self.COUNT_LIKE)), body)

    def test_the_portuguese_sentence_says_the_agent_is_not_started_for_the_person(self):
        """Finding 6: "não é iniciado por você" said the person does not start it; it is not started for them."""
        data = json.loads((SOURCE / 'lang/pt_BR.json').read_text())
        self.assertNotIn('por você', data['openlogi_done'])
        self.assertIn('não é iniciado para você', data['openlogi_done'])

    def test_the_page_and_action_ask_for_the_signature_tool_and_for_no_other_tool_of_the_app_center_package(self):
        """minisign is obtained at install time (tools.staged_command: apt-authenticated, extracted privately, never installed),
        so the row lists only it and the package gains no dependency."""
        self.assertEqual(ROW['tools'], ['minisign'])
        self.assertEqual(ROW['signer'], 'RWRRkFtw+rqkvTlCTGKUszSE5dX9CK1teaQD45jO4P9rYlWLO4/nHVUF')
        build = Path(os.environ['APTUS_BUILD_SH']) if os.environ.get('APTUS_BUILD_SH') else None
        if build:
            control = re.search(r'Depends:[^\n]*', build.read_text())
            self.assertIsNotNone(control)
            self.assertNotIn('minisign', control.group(0))

    def test_ten_languages_hold_every_sentence(self):
        for code in REQUIRED:
            data = json.loads((SOURCE / 'lang' / (code + '.json')).read_text())
            for key in KEYS:
                self.assertTrue(data.get(key), (code, key))
            self.assertIn('{name}', data['signature_failed'], code)
            self.assertIn('{installed}', data['openlogi_newer'], code)
            self.assertIn('RWRRkFtw+rqkvTlCTGKUszSE5dX9CK1teaQD45jO4P9rYlWLO4/nHVUF', data['openlogi_verify'], code)


FAKE_CURL = r'''#!/usr/bin/python3
import os, sys
args = sys.argv[1:]
dump = args[args.index('--dump-header') + 1] if '--dump-header' in args else None
code = os.environ['FAKE_STATUS']
if dump:
    with open(dump, 'w') as stream:
        stream.write(f"HTTP/2 {code}\r\n" + os.environ.get('FAKE_HEADERS', '').replace('|', '\r\n') + "\r\n\r\n")
print(code, end='')
sys.exit(int(os.environ.get('FAKE_EXIT', '0')))
'''


class Latest(unittest.TestCase):
    """The maker's own way to name the latest release: where /releases/latest redirects, read as a page, not as an API."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        fake = Path(self.tmp.name) / 'curl'
        fake.write_text(FAKE_CURL)
        fake.chmod(0o755)
        self.patch = patch.object(makers, 'CURL', [str(fake)] + makers.CURL[1:])
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.maker = makers.OpenLogi(Path('/nonexistent'), ROW)

    def ask(self, status, headers='', code=0):
        env = dict(FAKE_STATUS=str(status), FAKE_HEADERS=headers, FAKE_EXIT=str(code))
        with patch.dict(os.environ, env):
            return self.maker.latest()

    def test_the_redirect_names_the_version(self):
        base = 'https://github.com/AprilNEA/OpenLogi/releases/tag/'
        self.assertEqual(self.ask(302, 'location: ' + base + 'v1.22.3'), '1.22.3')
        self.assertEqual(self.ask(302, 'location: ' + base + 'v2.0.0-rc.1'), '2.0.0-rc.1')

    def test_the_request_is_the_releases_page_and_is_not_followed(self):
        seen = []
        original = subprocess.run

        def spy(argv, **kwargs):
            seen.append(argv)
            return original(argv, **kwargs)
        with patch.object(makers.subprocess, 'run', spy):
            self.ask(302, 'location: https://github.com/AprilNEA/OpenLogi/releases/tag/v1.0.0')
        argv = seen[0]
        self.assertEqual(argv[-1], 'https://github.com/AprilNEA/OpenLogi/releases/latest')
        self.assertNotIn('--location', argv)
        self.assertIn('--proto', argv)
        self.assertFalse(any('api.github.com' in part for part in argv))

    def test_a_redirect_to_another_place_is_said_with_where_the_host_sent_us(self):
        """Finding 7: the host answered, and what it answered is said (the aptus-entries rule), never "offers no release"."""
        for where in ('https://example.invalid/releases/tag/v1.0.0', 'https://github.com/AprilNEA/OpenLogi/releases', ''):
            with self.assertRaises(makers.Refused) as caught:
                self.ask(302, 'location: ' + where)
            message = str(caught.exception)
            self.assertNotIn('offers no release', message)
            self.assertIn('redirect', message)
            self.assertIn(where or 'no address', message)
            self.assertIn('Nothing was installed', message)

    def test_a_tag_outside_the_version_grammar_is_said_with_the_tag(self):
        for tag in ('latest', 'v1.0', 'v1.0.0;rm', 'v1.0.0/../../x'):
            with self.assertRaises(makers.Refused) as caught:
                self.ask(302, 'location: https://github.com/AprilNEA/OpenLogi/releases/tag/' + tag)
            message = str(caught.exception)
            self.assertNotIn('offers no release', message)
            self.assertIn(tag, message)
            self.assertIn('not a version', message)

    def test_a_page_that_does_not_redirect_is_said_by_its_number(self):
        with self.assertRaisesRegex(makers.Refused, 'HTTP 200'):
            self.ask(200)

    def test_every_answer_is_said_for_what_it_is(self):
        with self.assertRaisesRegex(makers.Refused, 'refused this computer.s address \\(HTTP 429\\) and asks to try again after'):
            self.ask(429, 'retry-after: 120')
        with self.assertRaisesRegex(makers.Refused, 'refused this computer.s address \\(HTTP 403\\)'):
            self.ask(403)
        with self.assertRaisesRegex(makers.Refused, 'offers no release'):
            self.ask(404)
        with self.assertRaisesRegex(makers.Refused, 'error of its own \\(HTTP 503\\)'):
            self.ask(503)
        with self.assertRaisesRegex(makers.Refused, 'could not be reached \\(curl exit 6\\)'):
            self.ask(0, code=6)
        with self.assertRaisesRegex(makers.Refused, 'certificate'):
            self.ask(0, code=60)

    def test_an_unsupported_architecture_has_its_sentence_before_any_request(self):
        with patch.object(makers.platform, 'machine', return_value='riscv64'), \
                patch.object(makers.subprocess, 'run') as run:
            with self.assertRaisesRegex(makers.Refused, 'riscv64'):
                self.maker.resolve()
            run.assert_not_called()

    def test_resolve_reads_three_sizes_for_the_maker_s_own_file_names(self):
        sizes = {}

        def length(url, name):
            sizes[url] = 100 + len(sizes)
            return sizes[url]
        with patch.object(makers.OpenLogi, 'latest', return_value='3.2.1'), patch.object(makers, 'length', length), \
                patch.object(makers.platform, 'machine', return_value='x86_64'):
            release = self.maker.resolve()
        base = 'https://github.com/AprilNEA/OpenLogi/releases/download/v3.2.1/'
        self.assertEqual([item['url'] for item in release['files']],
                         [base + 'openlogi-v3.2.1-linux-amd64.deb', base + 'openlogi-v3.2.1-linux-amd64.deb.minisig', base + 'SHA256SUMS'])
        self.assertEqual(release['size'], 100 + 101 + 102)
        self.assertEqual(self.maker.checked(release), release)

    def test_a_record_with_another_address_is_refused_before_a_fetch(self):
        release = dict(version='3.2.1', architecture='amd64', host='github.com', source='x',
                       files=[dict(name=name, url='https://example.invalid/' + name, size=5)
                              for name in self.maker.names('3.2.1', 'amd64')])
        with patch.object(makers.platform, 'machine', return_value='x86_64'):
            with self.assertRaisesRegex(makers.Refused, 'record'):
                self.maker.checked(release)


class Page(unittest.TestCase):
    def setUp(self):
        import mainpages
        self.page = mainpages
        self.page.BASE = SOURCE
        self.release = dict(version='3.2.1', architecture='amd64', host='github.com', source='https://github.com/x', size=21743090,
                            files=[])

    def render(self, version=None, release='ok', mode=('always', '')):
        reader = unittest.mock.Mock()
        reader.OPTION = 'Sparky::Install-Downloads::Announce'
        reader.announce_mode.return_value = mode
        reader.assess.return_value = {'announce': True, 'text': ['Metered connection: OpenLogi download', 'Continue?']}
        error = makers.Refused('OpenLogi: github.com refused (HTTP 429)')
        with patch.object(signeddeb, 'installed_version', return_value=version), \
                patch.object(signeddeb, 'reader_account', return_value=object()), \
                patch.object(signeddeb, 'resolve', side_effect=None if release == 'ok' else error,
                             return_value=self.release), \
                patch.object(self.page, 'problem_text', return_value=''), patch.object(self.page.tools, 'plan', return_value=None), \
                patch.object(self.page, 'install_downloads', return_value=reader):
            return self.page.render(ROW), reader

    def test_the_size_and_the_metered_notice_come_before_the_install_button(self):
        page, reader = self.render()
        self.assertLess(page.index('20.7 MiB'), page.index('debinst_openlogi'))
        self.assertLess(page.index('Metered connection'), page.index('debinst_openlogi'))
        self.assertEqual(reader.assess.call_args.args[0][0]['size'], 21743090)
        self.assertIn('Solaar', page)
        self.assertIn(ROW['signer'], page)
        self.assertNotIn('debremo_openlogi', page)

    def test_an_installed_entry_says_its_version_and_can_remove_or_install_again(self):
        page, _ = self.render(version='3.0.0')
        self.assertIn('Installed for you · 3.0.0', page.replace('Installed for you', 'Installed for you'))
        self.assertIn('debremo_openlogi', page)
        self.assertIn('debinst_openlogi', page)

    def test_a_host_that_refuses_is_said_and_there_is_no_install_button(self):
        page, _ = self.render(release='refused')
        self.assertIn('HTTP 429', page)
        self.assertNotIn('debinst_openlogi', page)

    def test_the_card_is_on_accessories_devices_in_both_page_trees(self):
        self.assertEqual((ROW['page'], ROW['key']), ('accessories-devices.html', 'accdev'))
        self.assertIsNotNone(self.page.request('aptus://accdev_openlogi'))
        self.assertEqual(self.page.request('aptus://debinst_openlogi')[1], 'install')
        for tree in ('8', '9'):
            html = ORIGINAL.parent / tree / 'lib/sparky-aptus-appcenter/accessories-devices.html'
            self.assertTrue(html.is_file(), f'the tracked page of tree {tree} is not where the test looks: {html}')
            self.assertIn('aptus://accdev_openlogi', html.read_text())
        packaged = SOURCE / 'main' / ROW['page']
        self.assertTrue(packaged.is_file(), f'the packaged copy of the page is not where the test looks: {packaged}')
        self.assertIn('aptus://accdev_openlogi', packaged.read_text())

    def test_the_card_sits_in_a_row_of_the_table_as_the_other_cells_do_in_both_page_trees(self):
        """Finding 9: the cell stood in a row of its own after the table body closed. It is a cell of a row, inside the body, in
        the same row as its neighbours (where the SparkyLinux branch puts it), and the rows are balanced."""
        for tree in ('8', '9'):
            html = (ORIGINAL.parent / tree / 'lib/sparky-aptus-appcenter/accessories-devices.html').read_text()
            where = html.index('aptus://accdev_openlogi')
            body_end = html.rindex('</tbody>')
            self.assertLess(where, body_end, tree + ': the card is after the end of the table body')
            row_start, row_end = html.rindex('<tr>', 0, where), html.index('</tr>', where)
            self.assertNotIn('<tr>', html[row_start + 4:row_end], tree)
            self.assertIn('aptus://accdev_xvkbd', html[row_start:row_end], tree + ': not in the row of its neighbours')
            self.assertEqual(html.count('<tr>'), html.count('</tr>'), tree)
            self.assertEqual(html.count('<td>'), html.count('</td>'), tree)

    def test_a_category_page_asks_the_maker_nothing_and_the_entry_page_asks_it(self):
        """Finding 10: github.com is asked when the person opens OpenLogi's own entry (the page's request is the entry's address),
        never when a category page is drawn: every address of the category page is resolved to its entry with no request at all.
        The log of requests (curl's arguments) is kept in the test output."""
        asked = []
        original = subprocess.run

        def spy(argv, **kwargs):
            if 'curl' in str(argv[0]) or 'curl' in str(argv):
                asked.append(argv[-1])
            return original(argv, **kwargs)
        page = (SOURCE / 'main' / ROW['page']).read_text()
        addresses = sorted(set(re.findall(r'aptus://accdev_[a-z0-9-]+', page)))
        self.assertIn('aptus://accdev_openlogi', addresses)
        with patch.object(makers.subprocess, 'run', spy), patch.object(subprocess, 'run', spy):
            for address in addresses:
                self.page.request(address)
        print('requests while the category page is drawn and its', len(addresses), 'addresses are resolved:', asked)
        self.assertEqual(asked, [])
        fake = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, fake, True)
        stub = fake / 'curl'
        stub.write_text(FAKE_CURL)
        stub.chmod(0o755)
        with patch.object(makers, 'CURL', [str(stub)] + makers.CURL[1:]), patch.object(makers.subprocess, 'run', spy), \
                patch.dict(os.environ, dict(FAKE_STATUS='302', FAKE_HEADERS='location: https://github.com/AprilNEA/OpenLogi/releases/tag/v1.2.3')):
            maker = makers.OpenLogi(Path('/nonexistent'), ROW)
            maker.latest()
        print('requests when the entry is opened (its first request):', asked)
        self.assertEqual(asked, ['https://github.com/AprilNEA/OpenLogi/releases/latest'])


def load_action():
    import importlib.machinery
    import importlib.util
    spec = importlib.util.spec_from_loader('entry_action', importlib.machinery.SourceFileLoader('entry_action', str(SOURCE / 'actions/entry')))
    action = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(action)
    return action


class Size(unittest.TestCase):
    """`entry size ID`: what Hardware Setup's plan window shows before anything is installed (size, and the metered notice)."""

    def run_size(self, identifier, **patches):
        import io
        action = load_action()
        release = dict(version='3.2.1', architecture='amd64', host='github.com', source='https://github.com/x', size=21743090, files=[])
        reader = unittest.mock.Mock()
        reader.OPTION = 'Sparky::Install-Downloads::Announce'
        reader.announce_mode.return_value = ('metered', '')
        reader.assess.return_value = {'announce': True, 'text': ['This connection is metered.', 'OpenLogi: 20.7 MiB', 'Continue?']}
        out, err = io.StringIO(), io.StringIO()
        with patch.object(action.signeddeb if hasattr(action, 'signeddeb') else signeddeb, 'resolve', **(patches or dict(return_value=release))), \
                patch.object(action, 'install_downloads', return_value=reader), patch('sys.stdout', out), patch('sys.stderr', err):
            code = action.size(identifier)
        return code, out.getvalue(), err.getvalue(), reader

    def test_the_size_and_the_metered_notice_are_printed_and_nothing_is_installed(self):
        code, out, err, reader = self.run_size('openlogi')
        self.assertEqual(code, 0)
        self.assertIn('20.7 MiB', out.splitlines()[0])
        self.assertIn('This connection is metered.', out)
        self.assertNotIn('Continue?', out)
        self.assertEqual(reader.assess.call_args.args[0][0]['size'], 21743090)

    def test_a_host_that_refuses_is_said_on_stderr_with_exit_1(self):
        code, out, err, _ = self.run_size('openlogi', side_effect=makers.Refused('OpenLogi: github.com refused this computer (HTTP 429)'))
        self.assertEqual((code, out), (1, ''))
        self.assertIn('HTTP 429', err)

    def test_an_entry_of_another_kind_is_not_ours(self):
        self.assertEqual(self.run_size('codex')[0], 2)


class Lock(unittest.TestCase):
    def test_a_real_frontend_lock_is_found_in_a_fresh_process(self):
        import fcntl
        if os.geteuid() != 0 or not Path('/var/lib/dpkg').is_dir():
            self.skipTest('needs the administrator in a container with dpkg')
        script = """import importlib.util,importlib.machinery,sys
from pathlib import Path
source=Path(sys.argv[1]);sys.path.insert(0,str(source))
import common
common.LANGDIR=source/'lang'
spec=importlib.util.spec_from_loader('entry_action',importlib.machinery.SourceFileLoader('entry_action',str(source/'actions/entry')))
action=importlib.util.module_from_spec(spec);spec.loader.exec_module(action)
try:action.held({'name':'OpenLogi'})
except RuntimeError as e:print(e)
else:raise SystemExit('native frontend lock was missed')
"""
        with open('/var/lib/dpkg/lock-frontend', 'a+') as lock:
            fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = REAL_RUN([sys.executable, '-c', script, str(SOURCE)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('apt', result.stdout.lower())


if __name__ == '__main__':
    unittest.main()

#!/usr/bin/python3
"""The entry kind "maker" (makers.py): a tool whose maker releases often and updates itself, installed for the person who asked,
where the maker's own installer puts it, verified against what the maker signs at that moment. Nothing of the tool is pinned.

No network and no maker's program: curl is replaced by a function that copies the bytes a fixture holds for the address it was
given, the signature checks (cosign, gpgv) by their answers, and the program by a small script. The red controls are the green
cases with one thing changed: a digest, a signer, a missing file, a full disk, a program that does not answer."""
import email.utils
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
import time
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
KEYS = ('maker_how', 'maker_size', 'maker_installed_status', 'maker_no_person', 'maker_offline', 'maker_missing',
        'maker_unverified', 'maker_space', 'maker_space_write', 'maker_unpack', 'maker_not_ours', 'maker_place_failed',
        'maker_silent', 'maker_failed', 'maker_verified', 'maker_installed', 'maker_reported_nothing', 'maker_refused',
        'maker_refused_until', 'maker_host_failed', 'maker_host_answer', 'maker_untrusted', 'maker_no_size')
TARGET = 'x86_64-unknown-linux-musl'
VERSION = '9.8.7'
SIGNER = catalogue.entry('claude-code')['signer']


def text(key, **fields):
    return json.loads((SOURCE / 'lang/en.json').read_text())[key].format(**fields)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def codex_package():
    """A package archive laid out as OpenAI's: the files the installer requires, the program a script that answers --version."""
    buffer = io.BytesIO()
    members = {'codex-package.json': b'{"execServer": false}\n',
               'bin/codex': f'#!/bin/sh\necho "codex-cli {VERSION}"\n'.encode(),
               'bin/codex-code-mode-host': b'#!/bin/sh\n', 'codex-path/rg': b'#!/bin/sh\n',
               'codex-resources/bwrap': b'#!/bin/sh\n'}
    with tarfile.open(fileobj=buffer, mode='w:gz') as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o555 if name.startswith(('bin/', 'codex-')) and name != 'codex-package.json' else 0o444
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class Host:
    """The maker's host as fixtures, answering as a host does: an address it has gives 200 with its bytes (or, to a HEAD, its
    Content-Length); one it lacks 404; an address in ANSWERS gives that status and headers; an offline host is curl's exit 6.
    Every address asked is kept in ASKED, so a test can say which hosts a card or an install reached."""

    def __init__(self, files, offline=False, answers=None, code=0):
        self.files, self.offline, self.answers, self.code, self.asked = files, offline, answers or {}, code, []

    def run(self, argv, check=False, **kwargs):
        if argv[0] != '/usr/bin/curl':
            return real_run(argv, check=check, **kwargs)
        url = argv[-1]
        head = '--head' in argv
        self.asked.append(('HEAD ' if head else 'GET ') + url)
        assert '--fail' not in argv
        dump = argv[argv.index('--dump-header') + 1]
        if self.offline or self.code:
            return subprocess.CompletedProcess(argv, self.code or 6, stdout='000', stderr='curl: (6) Could not resolve host')
        if url in self.answers:
            status, headers = self.answers[url]
        elif url in self.files:
            status, headers = 200, {'content-length': str(len(self.files[url]))}
        else:
            status, headers = 404, {}
        Path(dump).write_text(f'HTTP/2 {status}\r\n' + ''.join(f'{k}: {v}\r\n' for k, v in headers.items()) + '\r\n')
        if not head:
            Path(argv[argv.index('--output') + 1]).write_bytes(self.files.get(url, b'') if status == 200 else b'error page')
        return subprocess.CompletedProcess(argv, 0, stdout=str(status), stderr='')


real_run = subprocess.run


def codex_record(package, prerelease=False, names=None):
    base = f'https://releases.openai.com/codex/releases/{VERSION}/'
    sums = f'{sha(package)}  codex-package-{TARGET}.tar.gz\n'.encode()
    bundle = b'{"bundle": "fixture"}'
    files = {f'codex-package-{TARGET}.tar.gz': package, f'codex-package-{TARGET}.tar.gz.sigstore': bundle,
             'codex-package_SHA256SUMS': sums}
    # OpenAI's channel record names each asset, its digest and its address on releases.openai.com, and no size
    assets = [dict(name=name, digest='sha256:' + sha(data), browser_download_url=base + name)
              for name, data in files.items() if names is None or name in names]
    assets.append(dict(name='codex-x86_64-unknown-linux-musl.tar.gz', digest='sha256:' + '0' * 64,
                       browser_download_url=base + 'codex-x86_64-unknown-linux-musl.tar.gz'))
    record = dict(tag_name=f'rust-v{VERSION}', assets=assets)
    if prerelease:
        record['prerelease'] = True
    host = {makers.Codex.CHANNEL: json.dumps(record).encode()}
    host.update({base + name: data for name, data in files.items()})
    return host


def cosign(ok=True):
    def run(argv, **kwargs):
        if argv[0] == '/usr/bin/cosign':
            assert argv[argv.index('--certificate-identity') + 1] == makers.Codex.IDENTITY.format(version=VERSION)
            assert argv[argv.index('--certificate-oidc-issuer') + 1] == makers.Codex.ISSUER
            assert 'TUF_ROOT' in kwargs['env']
            return subprocess.CompletedProcess(argv, 0 if ok else 1, stdout='', stderr='Verified OK' if ok else
                                               'Error: none of the expected identities matched what was in the certificate')
        return HOST.run(argv, **kwargs)
    return run


HOST = Host({})


class Home(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        patcher = patch.object(makers, 'machine', return_value='x86_64')
        patcher.start()
        self.addCleanup(patcher.stop)

    def use(self, files, offline=False):
        global HOST
        HOST = Host(files, offline)


class Rows(unittest.TestCase):
    def test_rows_pin_nothing_and_name_the_page(self):
        for identifier, maker, tool in (('codex', 'codex', 'cosign'), ('claude-code', 'claude', 'gpgv')):
            row = catalogue.entry(identifier)
            self.assertEqual((row['kind'], row['maker'], row['page'], row['key'], row['section']),
                             ('maker', maker, 'accessories-chatbot.html', 'accbot', 'main'))
            # nothing of the tool is pinned: no version, size, address of a file or digest in the row
            self.assertFalse({'version', 'size', 'url', 'sha256', 'manifest', 'manifest_sha256', 'prefix'} & set(row))
            self.assertEqual(row['tools'], [tool])
            self.assertIn(f'aptus://accbot_{identifier}', (SOURCE / 'main' / row['page']).read_text())
            for name in ('aptus-app', 'aptus-package-install', 'aptus-package-reinstall', 'aptus-package-remove'):
                routed = (SOURCE / 'main/bin' / name).read_text().split('case "$1" in ', 1)[1].split(')', 1)[0].split('|')
                self.assertLessEqual({'codex', 'claude-code'}, set(routed))
        self.assertEqual(list((SOURCE / 'vendor').glob('codex*')), [])

    def test_every_sentence_in_the_ten_languages_with_the_same_fields(self):
        english = json.loads((SOURCE / 'lang/en.json').read_text())
        keys = list(KEYS)
        for row in (catalogue.entry('codex'), catalogue.entry('claude-code')):
            keys += [row['note'], row['update_note'], row['verify_note'], row['removal_note']]
        for code in REQUIRED:
            words = json.loads((SOURCE / 'lang' / (code + '.json')).read_text())
            for key in keys:
                self.assertTrue(words.get(key), (code, key))
                self.assertEqual(sorted(re.findall(r'{(\w+)}', words[key])), sorted(re.findall(r'{(\w+)}', english[key])), (code, key))
            self.assertNotIn('AppCenter', words['codex_note'])   # the pinned copy's sentence is gone
            self.assertIn('codex update', words['codex_update'])
            self.assertIn('claude update', words['claude_code_update'])
            self.assertIn('31DD DE24 DDFA B679 F42D 7BD2 BAA9 29FF 1A7E CACE', words['claude_code_verify'])
            self.assertEqual(SIGNER, '31DD DE24 DDFA B679 F42D 7BD2 BAA9 29FF 1A7E CACE'.replace(' ', ''))


class Person(unittest.TestCase):
    def test_the_person_pkexec_names_and_nobody_else(self):
        me = pwd.getpwuid(os.getuid())
        self.assertEqual(makers.person({}, euid=1000).pw_uid, os.getuid())
        self.assertEqual(makers.person({'PKEXEC_UID': '65534'}, euid=0).pw_uid, 65534)
        self.assertIsNone(makers.person({}, euid=0))
        self.assertIsNone(makers.person({'PKEXEC_UID': '0'}, euid=0))
        self.assertIsNone(makers.person({'PKEXEC_UID': 'x'}, euid=0))
        with patch.object(makers.os, 'geteuid', return_value=0):
            argv, env = makers.as_person(types.SimpleNamespace(pw_uid=1000, pw_gid=1000, pw_dir='/home/v', pw_name='v', pw_shell='/bin/bash'),
                                         ['/home/v/.local/bin/codex', '--version'], {'LANG': 'pt_BR.UTF-8', 'PKEXEC_UID': '1000', 'DISPLAY': ':0'})
        self.assertEqual(argv[:7], ['/usr/bin/setpriv', '--reuid', '1000', '--regid', '1000', '--init-groups', '--'])
        self.assertEqual(env, dict(LANG='pt_BR.UTF-8', HOME='/home/v', USER='v', LOGNAME='v', PATH='/usr/bin:/bin', SHELL='/bin/bash'))


class CodexWay(Home):
    def maker(self):
        return makers.Codex(self.home, catalogue.entry('codex'))

    def test_resolve_reads_the_current_release(self):
        package = codex_package()
        self.use(codex_record(package))
        with patch.object(makers.subprocess, 'run', HOST.run):
            release = self.maker().resolve()
        self.assertEqual(release['version'], VERSION)
        self.assertEqual(release['host'], 'releases.openai.com')
        # one GET of OpenAI's channel record and one HEAD for each of the three files, all on OpenAI's own host
        self.assertEqual([asked.split()[0] for asked in HOST.asked], ['GET', 'HEAD', 'HEAD', 'HEAD'])
        self.assertTrue(all(asked.split()[1].startswith('https://releases.openai.com/codex/') for asked in HOST.asked), HOST.asked)
        self.assertEqual(release['files'][0]['size'], len(package))
        self.assertEqual(release['files'][0]['name'], f'codex-package-{TARGET}.tar.gz')
        self.assertEqual(release['size'], sum(item['size'] for item in release['files']))
        self.assertEqual(self.maker().checked(release), release)
        release['files'][0]['url'] = 'https://example.org/codex.tgz'
        with self.assertRaises(makers.Refused):
            self.maker().checked(release)

    def test_resolve_refuses_a_prerelease_a_missing_package_and_no_network(self):
        package = codex_package()
        cases = [(codex_record(package, prerelease=True), False, 'maker_missing'),
                 (codex_record(package, names={'codex-package_SHA256SUMS'}), False, 'maker_missing'),
                 ({}, False, 'maker_missing'), (codex_record(package), True, 'maker_offline')]
        for files, offline, key in cases:
            self.use(files, offline)
            with patch.object(makers.subprocess, 'run', HOST.run), self.assertRaises(makers.Refused) as caught:
                self.maker().resolve()
            first = text(key, name='Codex CLI', host='releases.openai.com', what='X', code=6).split(':')[0]
            self.assertTrue(str(caught.exception).startswith(first), (key, str(caught.exception)))

    def install(self, files, signature=True, free=1 << 40):
        self.use(files)
        with patch.object(makers.subprocess, 'run', cosign(signature)), \
                patch.object(makers.shutil, 'disk_usage', return_value=types.SimpleNamespace(free=free)):
            release = self.maker().resolve()
            return self.maker().install(release)

    def test_green_places_it_where_the_installer_does(self):
        result = self.install(codex_record(codex_package()))
        # a card's reading of the release and an install: seven requests, all to OpenAI's own release host
        self.assertEqual([asked.split()[0] for asked in HOST.asked], ['GET', 'HEAD', 'HEAD', 'HEAD', 'GET', 'GET', 'GET'])
        self.assertTrue(all(asked.split()[1].startswith('https://releases.openai.com/codex/') for asked in HOST.asked), HOST.asked)
        root = self.home / '.codex/packages/standalone'
        release = root / 'releases' / f'{VERSION}-{TARGET}'
        self.assertEqual(result['place'], str(release))
        self.assertEqual(os.readlink(root / 'current'), str(release))
        self.assertEqual(os.readlink(self.home / '.local/bin/codex'), str(root / 'current/bin/codex'))
        self.assertEqual((root / 'auto-update-version').read_text(), f'{VERSION}-{TARGET}')
        self.assertEqual(os.readlink(release / 'codex'), 'bin/codex')
        self.assertTrue(os.access(release / 'codex-resources/bwrap', os.X_OK))
        self.assertTrue(self.maker().present())
        self.assertEqual(self.maker().answer(VERSION), (True, f'codex-cli {VERSION}'))
        self.assertEqual(sorted(p.name for p in (root / 'releases').iterdir()), [f'{VERSION}-{TARGET}'])

    def test_red_digest_signature_sums_room_and_a_foreign_command(self):
        package = codex_package()
        changed = codex_record(package)
        url = f'https://releases.openai.com/codex/releases/{VERSION}/codex-package-{TARGET}.tar.gz'
        changed[url] = package[:-1] + bytes([package[-1] ^ 1])
        sums = codex_record(package)
        sums[f'https://releases.openai.com/codex/releases/{VERSION}/codex-package_SHA256SUMS'] = b'0' * 64 + b'  other\n'
        record = json.loads(sums[makers.Codex.CHANNEL])
        for asset in record['assets']:
            if asset['name'] == 'codex-package_SHA256SUMS':
                asset['digest'] = 'sha256:' + sha(b'0' * 64 + b'  other\n')
        sums[makers.Codex.CHANNEL] = json.dumps(record).encode()
        unverified = text('maker_unverified', name='Codex CLI', what='X').split('(')[0]
        for files, signature, free, start in ((changed, True, 1 << 40, unverified + f'(codex-package-{TARGET}.tar.gz: SHA-256)'),
                                              (codex_record(package), False, 1 << 40, unverified + '(Sigstore: Error: none of'),
                                              (sums, True, 1 << 40, unverified + '(codex-package_SHA256SUMS)'),
                                              (codex_record(package), True, 10, 'Codex CLI needs ')):
            with self.assertRaises(makers.Refused) as caught:
                self.install(files, signature, free)
            self.assertTrue(str(caught.exception).startswith(start), (start, str(caught.exception)))
            self.assertFalse((self.home / '.local/bin/codex').exists())
            self.assertFalse((self.home / '.codex/packages/standalone/current').exists())
            self.assertEqual([p.name for p in (self.home / '.codex/packages/standalone/releases').iterdir()], [])
        (self.home / '.local/bin').mkdir(parents=True)
        (self.home / '.local/bin/codex').write_text('#!/bin/sh\n')
        with self.assertRaises(makers.Refused) as caught:
            self.install(codex_record(package))
        self.assertEqual(str(caught.exception), text('maker_not_ours', path=str(self.home / '.local/bin/codex')))
        self.assertEqual((self.home / '.local/bin/codex').read_text(), '#!/bin/sh\n')

    def test_remove_takes_the_maker_place_and_leaves_settings_and_sign_in(self):
        self.install(codex_record(codex_package()))
        for name, data in (('config.toml', 'model = "x"\n'), ('auth.json', '{}\n')):
            (self.home / '.codex' / name).write_text(data)
        removed = self.maker().remove()
        self.assertEqual(removed, [str(self.home / '.local/bin/codex'), str(self.home / '.codex/packages/standalone')])
        self.assertFalse(self.maker().present())
        self.assertEqual(sorted(p.name for p in (self.home / '.codex').iterdir()), ['auth.json', 'config.toml', 'packages'])


class ClaudeWay(Home):
    def maker(self):
        return makers.Claude(self.home, catalogue.entry('claude-code'))

    def host(self, program, version=VERSION, manifest_version=None):
        base = makers.Claude.BASE
        manifest = json.dumps(dict(version=manifest_version or version, platforms={
            'linux-x64': dict(binary='claude', checksum=sha(program), size=len(program))})).encode()
        return {f'{base}/latest': (version + '\n').encode(), f'{base}/{version}/manifest.json': manifest,
                f'{base}/{version}/manifest.json.sig': b'sig', makers.Claude.KEY: KEY,
                f'{base}/{version}/linux-x64/claude': program}

    def program(self, answer=None):
        """The maker's program as a script: "install V" places itself as Anthropic's does, --version answers."""
        return ('#!/bin/sh\nset -e\nif [ "$1" = install ]; then\n'
                ' mkdir -p "$HOME/.local/share/claude/versions" "$HOME/.local/bin"\n'
                ' cp "$0" "$HOME/.local/share/claude/versions/$2"\n'
                ' ln -sfn "$HOME/.local/share/claude/versions/$2" "$HOME/.local/bin/claude"\n'
                ' echo "Claude Code successfully installed!"\n exit 0\nfi\n'
                f'echo "{answer or VERSION + " (Claude Code)"}"\n').encode()

    def gpgv(self, signer=SIGNER):
        def run(argv, **kwargs):
            if argv[0] == '/usr/bin/gpgv':
                return subprocess.CompletedProcess(argv, 0, stdout=f'[GNUPG:] VALIDSIG {signer} 2026-12-10 0 0 4 0 1 10 00 {signer}\n',
                                                   stderr='')
            if argv[0] == '/usr/bin/curl':
                return HOST.run(argv, **kwargs)
            return real_run(argv, **{key: value for key, value in kwargs.items()}, env=dict(os.environ, HOME=str(self.home)))
        return run

    def install(self, files, signer=SIGNER, free=1 << 40):
        self.use(files)
        with patch.object(makers.subprocess, 'run', self.gpgv(signer)), \
                patch.object(makers.shutil, 'disk_usage', return_value=types.SimpleNamespace(free=free)):
            release = self.maker().checked(self.maker().resolve())
            return self.maker().install(release)

    def test_green_verifies_the_signed_manifest_then_lets_the_program_place_itself(self):
        program = self.program()
        result = self.install(self.host(program))
        # the release read (latest, manifest) and an install (manifest, signature, key, program): six requests to Anthropic's host
        self.assertEqual(len(HOST.asked), 6)
        self.assertTrue(all(asked.split()[1].startswith('https://downloads.claude.ai/') for asked in HOST.asked), HOST.asked)
        self.assertEqual(result['place'], str(self.home / '.local/share/claude/versions' / VERSION))
        self.assertEqual(os.readlink(self.home / '.local/bin/claude'), str(self.home / '.local/share/claude/versions' / VERSION))
        self.assertTrue(self.maker().present())
        self.assertEqual(self.maker().answer(VERSION), (True, f'{VERSION} (Claude Code)'))
        self.assertEqual([p.name for p in (self.home / '.cache').iterdir()], [])   # the private download folder is gone

    def test_red_signer_manifest_version_digest_room(self):
        program = self.program()
        wrong = self.host(program)
        wrong[f'{makers.Claude.BASE}/{VERSION}/linux-x64/claude'] = program + b'#'
        for files, signer, free in ((self.host(program), 'A' * 40, 1 << 40), (self.host(program, manifest_version='1.0.0'), SIGNER, 1 << 40),
                                    (wrong, SIGNER, 1 << 40), (self.host(program), SIGNER, 100)):
            with self.assertRaises(makers.Refused) as caught:
                self.install(files, signer, free)
            self.assertRegex(str(caught.exception), r'^Claude Code(:| needs)')
            if signer != SIGNER:
                self.assertIn(f'OpenPGP: signed by {signer}, not {SIGNER}', str(caught.exception))
            self.assertFalse((self.home / '.local/bin/claude').exists())
            self.assertFalse((self.home / '.local/share/claude').exists())

    def test_remove_follows_the_maker_uninstall_and_leaves_settings(self):
        self.install(self.host(self.program()))
        (self.home / '.claude').mkdir()
        (self.home / '.claude.json').write_text('{}\n')
        removed = self.maker().remove()
        self.assertEqual(removed, [str(self.home / '.local/bin/claude'), str(self.home / '.local/share/claude')])
        self.assertTrue((self.home / '.claude').is_dir() and (self.home / '.claude.json').is_file())

    def test_dearmor_reads_an_armoured_key(self):
        self.assertEqual(makers.dearmor(KEY.decode()), b'\x99\x01\x02')
        with self.assertRaises(makers.Refused):
            makers.dearmor('no key here')


KEY = b'-----BEGIN PGP PUBLIC KEY BLOCK-----\nComment: fixture\n\nmQEC\n=AAAA\n-----END PGP PUBLIC KEY BLOCK-----\n'


class Program(Home):
    """The person's side as a program: a tool that does not answer after its placement is removed again and said."""

    def test_silent_tool_is_removed_and_said(self):
        maker = types.SimpleNamespace(checked=lambda release: release, install=lambda release: dict(version=VERSION),
                                      answer=lambda version: (False, 'exit 127'), removed=[])
        maker.remove = lambda: maker.removed.append(True)
        with patch.dict(makers.MAKERS, codex=lambda home, row: maker), patch.dict(os.environ, HOME=str(self.home)), \
                patch.object(makers.os, 'geteuid', return_value=1000), patch.object(sys, 'stdin', io.StringIO('{"version": "9.8.7"}')), \
                patch.object(sys, 'stderr', io.StringIO()) as err:
            self.assertEqual(makers.main(['makers.py', 'install', 'codex']), 1)
        self.assertEqual(maker.removed, [True])
        self.assertEqual(err.getvalue().strip(), text('maker_silent', name='Codex CLI', command='codex', why='exit 127'))

    def test_root_never_runs_the_person_side(self):
        with patch.object(makers.os, 'geteuid', return_value=0):
            self.assertEqual(makers.main(['makers.py', 'install', 'codex']), 2)

    def test_curl_failures_each_have_their_sentence(self):
        url = 'https://releases.openai.com/codex/x.tgz'
        for code, key in ((6, 'maker_offline'), (28, 'maker_offline'), (60, 'maker_untrusted'), (35, 'maker_untrusted'),
                          (23, 'maker_space_write'), (63, 'maker_unverified')):
            with patch.object(makers.subprocess, 'run', Host({}, code=code).run), self.assertRaises(makers.Refused) as caught:
                makers.curl(url, self.home / 'x.tgz', 10, 'Codex CLI')
            expected = text(key, name='Codex CLI', host='releases.openai.com', code=code, what='x.tgz: size', path=str(self.home))
            self.assertEqual(str(caught.exception), expected, key)

    def test_each_host_answer_is_said_for_what_it_is(self):
        url = 'https://releases.openai.com/codex/x.tgz'
        fields = dict(name='Codex CLI', host='releases.openai.com', what='x.tgz')
        # times from the clock, so that the reset and the date stay ahead of the moment the tests run
        reset = str(int(time.time()) + 3600)
        later = time.time() + 600
        cases = [(404, {}, text('maker_missing', **fields)),
                 (410, {}, text('maker_missing', **fields)),
                 (403, {}, text('maker_refused', status=403, **fields)),
                 (403, {'x-ratelimit-remaining': '0', 'x-ratelimit-reset': reset},
                  text('maker_refused_until', status=403, when=makers.time_text(int(reset)), **fields)),
                 (429, {'retry-after': email.utils.formatdate(later, usegmt=True)},
                  text('maker_refused_until', status=429, when=makers.time_text(later), **fields)),
                 (500, {}, text('maker_host_failed', status=500, **fields)),
                 (503, {'retry-after': '120'}, text('maker_host_failed', status=503, **fields)),
                 (400, {}, text('maker_host_answer', status=400, **fields))]
        for status, headers, expected in cases:
            host = Host({url: b'x'}, answers={url: (status, headers)})
            with patch.object(makers.subprocess, 'run', host.run), self.assertRaises(makers.Refused) as caught:
                makers.curl(url, self.home / 'x.tgz', 10, 'Codex CLI')
            self.assertEqual(str(caught.exception), expected, (status, headers))
            with patch.object(makers.subprocess, 'run', host.run), self.assertRaises(makers.Refused):
                makers.length(url, 'Codex CLI')

    def test_wait_until_reads_the_hosts_own_words(self):
        now = 1797198000
        self.assertEqual(makers.wait_until({'retry-after': '120'}, now), makers.time_text(now + 120))
        self.assertEqual(makers.wait_until({'retry-after': 'Sun, 13 Dec 2026 22:30:00 GMT'}, now), '22:30 UTC')
        self.assertEqual(makers.wait_until({'x-ratelimit-reset': str(now + 600)}, now), makers.time_text(now + 600))
        self.assertEqual(makers.wait_until({'ratelimit-reset': '30'}, now), makers.time_text(now + 30))
        self.assertIsNone(makers.wait_until({}, now))
        self.assertIsNone(makers.wait_until({'retry-after': 'soon'}, now))


class Card(unittest.TestCase):
    def render(self, reported, release=None, removed=False, refused=None, kept=''):
        import mainpages
        import tools
        mainpages.BASE = SOURCE
        row = catalogue.entry('codex')
        resolve = (lambda row, user: (_ for _ in ()).throw(refused)) if refused else (lambda row, user: release)
        with patch.object(makers, 'person', return_value=pwd.getpwuid(os.getuid())), \
                patch.object(makers, 'installed', return_value=reported), patch.object(makers, 'resolve', side_effect=resolve), \
                patch.object(mainpages, 'problem_text', return_value=kept), patch.object(tools, 'plan', return_value=None), \
                patch.object(common.install_downloads(), 'metered', return_value=('yes', 'yes')):
            return mainpages.render(row, removed)

    def test_not_installed_says_the_current_size_and_offers_install(self):
        release = dict(version='9.8.7', size=191915980, source='https://releases.openai.com/x', host='releases.openai.com')
        page = self.render(None, release)
        for item in ('aptus://debinst_codex', '9.8.7', '191,915,980 B', '183.0 MiB', 'releases.openai.com', text('codex_verify'),
                     text('codex_update'), text('maker_how', maker='OpenAI', place=catalogue.entry('codex')['place']), 'Apache-2.0'):
            self.assertIn(item.replace("'", '&#x27;'), page)
        self.assertNotIn('debrein_codex', page)

    def test_installed_shows_the_tool_answer_and_uninstall_only(self):
        page = self.render('codex-cli 0.177.4')
        self.assertIn(text('maker_installed_status', version='codex-cli 0.177.4'), page)
        self.assertIn('aptus://debremo_codex', page)
        self.assertNotIn('aptus://debrein_codex', page)
        self.assertNotIn('aptus://debinst_codex', page)

    def test_removed_says_removed_then_sign_in(self):
        release = dict(version='9.8.7', size=1, source='https://releases.openai.com/x', host='releases.openai.com')
        page = self.render(None, release, removed=True)
        self.assertIn(text('tree_removed', name='Codex CLI') + ' ' + text('codex_keep'), page)

    def test_a_failure_the_engine_keeps_is_said_once(self):
        sentence = text('maker_offline', name='Codex CLI', host='releases.openai.com', code=6)
        page = self.render(None, refused=makers.Refused(sentence), kept='Changing Stereo APTus failed.\n' + sentence)
        self.assertEqual(page.count(sentence), 1)

    def test_a_tool_refusal_the_engine_keeps_is_said_once(self):
        import mainpages
        import tools
        said = 'The tools Codex CLI needs cannot be installed: x.'
        with patch.object(makers, 'person', return_value=pwd.getpwuid(os.getuid())), \
                patch.object(makers, 'installed', return_value=None), patch.object(makers, 'resolve', return_value=None), \
                patch.object(mainpages, 'problem_text', return_value=said), patch.object(tools, 'plan', side_effect=tools.Refused(said)):
            mainpages.BASE = SOURCE
            page = mainpages.render(catalogue.entry('codex'))
        self.assertEqual(page.count(said), 1)

    def test_curl_lines_stay_out_of_the_sentence(self):
        host = Host({}, offline=True)
        with patch.object(makers.subprocess, 'run', wraps=host.run) as run, self.assertRaises(makers.Refused) as caught:
            makers.curl('https://releases.openai.com/x', '/tmp/none', 10, 'Codex CLI')
        self.assertTrue(run.call_args.kwargs.get('capture_output'))
        self.assertNotIn('curl:', str(caught.exception))

    def test_no_network_on_the_card_is_said_and_install_stays(self):
        page = self.render(None, refused=makers.Refused(text('maker_offline', name='Codex CLI', host='releases.openai.com', code=6)))
        self.assertIn(text('maker_offline', name='Codex CLI', host='releases.openai.com', code=6), page)
        self.assertIn('aptus://debinst_codex', page)


if __name__ == '__main__':
    unittest.main()

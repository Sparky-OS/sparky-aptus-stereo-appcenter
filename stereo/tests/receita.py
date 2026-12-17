#!/usr/bin/python3
"""The Receita Federal's income tax program (IRPF) as an entry of the kind "maker" (makers.Receita) and the signature check of its
launcher archive (receitajar.py).

No network and no Receita file: curl is replaced by a function that answers from fixtures, the Receita's installer by a small shell
script that places what the real one places (a launcher, irpf.jar, a bundled Java that answers -version, a .install4j folder),
and SERPRO's signature by one made here with openssl against a certificate authority made here (the check takes the authority's
file as a parameter). Red controls are the green cases with one thing changed: a byte of a signed file, the signer's name, a file
the signature does not list, a different authority, an installer that fails, no room, a folder that is not ours."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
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
import receitajar
makers.BASE = SOURCE

REQUIRED = ('en', 'pl', 'pt_BR', 'fr', 'de', 'es', 'ja', 'ko', 'zh_CN', 'zh_TW')
SIGNER = makers.Receita.SIGNER
HOST = 'downloadirpf.receita.fazenda.gov.br'
real_run = subprocess.run


def sha(data):
    return base64.b64encode(hashlib.sha256(data).digest()).decode()


class Authority:
    """A certificate authority and a code-signing certificate made with openssl, to sign test archives the way jarsigner does."""

    def __init__(self, folder, subject=SIGNER, name='ca'):
        self.folder = Path(folder)
        f = self.folder
        def openssl(*args, **kw):
            subprocess.run(['/usr/bin/openssl', *args], check=True, capture_output=True, **kw)
        openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', f / f'{name}.key', '-out', f / f'{name}.pem', '-days', '30',
                '-subj', f'/CN=Test Root {name}', '-addext', 'basicConstraints=critical,CA:TRUE', '-addext', 'keyUsage=critical,keyCertSign')
        openssl('req', '-newkey', 'rsa:2048', '-nodes', '-keyout', f / f'{name}-leaf.key', '-out', f / f'{name}-leaf.csr', '-subj', f'/CN={subject}/O={subject}')
        (f / 'ext').write_text('basicConstraints=CA:FALSE\nkeyUsage=digitalSignature\nextendedKeyUsage=codeSigning\n')
        openssl('x509', '-req', '-in', f / f'{name}-leaf.csr', '-CA', f / f'{name}.pem', '-CAkey', f / f'{name}.key', '-CAcreateserial',
                '-out', f / f'{name}-leaf.pem', '-days', '30', '-extfile', f / 'ext')
        self.ca, self.leaf, self.key = f / f'{name}.pem', f / f'{name}-leaf.pem', f / f'{name}-leaf.key'

    def jar(self, files, loose=None, damage=None):
        """A signed archive: MANIFEST.MF (a SHA-256 digest of each file), a .SF over it and the detached PKCS#7 .RSA (DER). LOOSE are
        files added after signing; DAMAGE names a file whose bytes change after signing."""
        nl = '\r\n'
        manifest = f'Manifest-Version: 1.0{nl}Created-By: test{nl}{nl}'
        sections = {name: f'Name: {name}{nl}SHA-256-Digest: {sha(data)}{nl}{nl}' for name, data in files.items()}
        manifest_bytes = (manifest + ''.join(sections.values())).encode()
        sf = f'Signature-Version: 1.0{nl}SHA-256-Digest-Manifest: {sha(manifest_bytes)}{nl}{nl}' + ''.join(
            f'Name: {name}{nl}SHA-256-Digest: {sha(section.encode())}{nl}{nl}' for name, section in sections.items())
        (self.folder / 'x.sf').write_bytes(sf.encode())
        subprocess.run(['/usr/bin/openssl', 'cms', '-sign', '-binary', '-noattr', '-outform', 'DER', '-in', self.folder / 'x.sf',
                        '-signer', self.leaf, '-inkey', self.key, '-out', self.folder / 'x.rsa'], check=True, capture_output=True)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as z:
            z.writestr('META-INF/MANIFEST.MF', manifest_bytes)
            z.writestr('META-INF/1.SF', sf.encode())
            z.writestr('META-INF/1.RSA', (self.folder / 'x.rsa').read_bytes())
            for name, data in files.items():
                z.writestr(name, data + b'!' if name == damage else data)
            for name, data in (loose or {}).items():
                z.writestr(name, data)
        return buffer.getvalue()


FILES = {'serpro/ppgd/app/IRPFPGD.class': b'class-bytes', 'Mensagens.properties': b'a=b\n', 'lib.xml': b'<x/>'}


class Jar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.authority = Authority(self.folder)

    def check(self, data, signer=SIGNER, ca=None):
        path = self.folder / 'irpf.jar'
        path.write_bytes(data)
        return receitajar.verify(path, signer, ca_file=str(ca or self.authority.ca))

    def test_signed_archive_passes(self):
        subject, count = self.check(self.authority.jar(FILES))
        self.assertEqual(count, 3)
        self.assertIn(f'CN={SIGNER}', subject)

    def test_a_changed_byte_of_a_signed_file_is_refused(self):
        with self.assertRaisesRegex(receitajar.Unsigned, 'differs from the signed manifest'):
            self.check(self.authority.jar(FILES, damage='lib.xml'))

    def test_another_signer_is_refused(self):
        other = Authority(self.folder, subject='SOMEONE ELSE', name='o')
        with self.assertRaisesRegex(receitajar.Unsigned, 'not by SERVICO'):
            self.check(other.jar(FILES), ca=other.ca)

    def test_a_certificate_that_chains_to_no_trusted_authority_is_refused(self):
        other = Authority(self.folder, name='o')
        with self.assertRaisesRegex(receitajar.Unsigned, 'chain'):
            self.check(self.authority.jar(FILES), ca=other.ca)

    def test_a_file_the_signature_does_not_list_is_told(self):
        with self.assertRaisesRegex(receitajar.Unsigned, '1 files are not covered'):
            self.check(self.authority.jar(FILES, loose={'evil.class': b'x'}))

    def test_an_archive_with_no_signature_is_refused(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as z:
            z.writestr('META-INF/MANIFEST.MF', b'Manifest-Version: 1.0\r\n\r\n')
        with self.assertRaisesRegex(receitajar.Unsigned, 'no single signature'):
            self.check(buffer.getvalue())

    def test_a_manifest_changed_after_signing_is_refused(self):
        data = self.authority.jar(FILES)
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(out, 'w') as z:
            for item in source.infolist():
                body = source.read(item.filename)
                z.writestr(item.filename, body.replace(b'Created-By: test', b'Created-By: evil') if item.filename.endswith('MANIFEST.MF') else body)
        with self.assertRaisesRegex(receitajar.Unsigned, 'does not match the manifest'):
            self.check(out.getvalue())


PAGE = '''<html><a href="https://downloadirpf.receita.fazenda.gov.br/irpf/2026/irpf/arquivos/IRPF2026Linux-x86_64v1.5.sh.bin">Linux</a>
<a href="https://downloadirpf.receita.fazenda.gov.br/irpf/2026/irpf/arquivos/IRPF2026Win64v1.5.exe">Windows</a>
<a href="https://downloadirpf.receita.fazenda.gov.br/irpf/2025/irpf/arquivos/IRPF2025Linux-x86_64v1.8.sh.bin">2025</a>
<a href="https://downloadirpf.receita.fazenda.gov.br/irpf/2022/irpf/arquivos/IRPF2022Linux-x86_64v2.3.bin">2022</a></html>'''


def installer(jar, exit_code=0, java_ok=True, child=None):
    """The Receita's installer as a shell script: -q -dir DIR places the launcher, irpf.jar, a bundled Java and the .install4j folder."""
    jar_file = Path(tempfile.mkdtemp(prefix='irpf-fixture-')) / 'irpf.jar'
    jar_file.write_bytes(jar)
    return f'''#!/bin/sh
[ "$1" = -q ] && [ "$2" = -dir ] || exit 3
[ -n "$DISPLAY" ] && exit 4
dir=$3
mkdir -p "$dir/.install4j" "$dir/jre/bin" "$dir/jre/lib"
cp {jar_file} "$dir/irpf.jar"
year=$(basename "$dir" | sed 's/IRPF//')
printf '#!/bin/sh\\n./jre/bin/java -jar irpf.jar\\n' > "$dir/IRPF$year"; chmod +x "$dir/IRPF$year"
printf '#!/bin/sh\\n{'echo "java 17" >&2' if java_ok else 'exit 7'}\\n' > "$dir/jre/bin/java"; chmod +x "$dir/jre/bin/java"
printf '[Desktop Entry]\\nStartupWMClass=install4j-test\\n' > "$dir/.install4j/install4j_x-IRPF$year.desktop"
echo icon > "$dir/.install4j/IRPF$year.png"
{f'sleep 25 > /dev/null 2>&1 < /dev/null & echo $! > {child}' if child else ''}
exit {exit_code}
'''.encode()


class Host:
    def __init__(self, files, answers=None, offline=False):
        self.files, self.answers, self.offline, self.asked = files, answers or {}, offline, []

    def run(self, argv, **kwargs):
        if argv[0] != '/usr/bin/curl':
            return real_run(argv, **kwargs)
        url, head = argv[-1], '--head' in argv
        self.asked.append(('HEAD ' if head else 'GET ') + url)
        dump = argv[argv.index('--dump-header') + 1]
        if self.offline:
            return subprocess.CompletedProcess(argv, 6, stdout='000', stderr='curl: (6)')
        status, headers = self.answers.get(url, (200, {'content-length': str(len(self.files.get(url, b'')))}) if url in self.files else (404, {}))
        Path(dump).write_text(f'HTTP/2 {status}\r\n' + ''.join(f'{k}: {v}\r\n' for k, v in headers.items()) + '\r\n')
        if not head:
            Path(argv[argv.index('--output') + 1]).write_bytes(self.files.get(url, b'') if status == 200 else b'x')
        return subprocess.CompletedProcess(argv, 0, stdout=str(status), stderr='')


URL26 = f'https://{HOST}/irpf/2026/irpf/arquivos/IRPF2026Linux-x86_64v1.5.sh.bin'
URL27 = f'https://{HOST}/irpf/2027/irpf/arquivos/IRPF2027Linux-x86_64v1.0.sh.bin'
INDEX = makers.Receita.INDEX


class Way(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / 'home'
        self.home.mkdir()
        self.authority = Authority(Path(self.tmp.name))
        self.row = catalogue.entry('irpf')
        for patcher in (patch.object(makers, 'machine', return_value='x86_64'),
                        patch.object(receitajar, 'CA_FILE', str(self.authority.ca))):
            patcher.start()
            self.addCleanup(patcher.stop)
        # the person's own data: a declaration and the program's records, which no step of this entry may touch
        self.declaration = self.home / 'ProgramasRFB' / 'IRPF2026' / 'declaracoes' / 'teste-ficticio.dec'
        self.declaration.parent.mkdir(parents=True)
        self.declaration.write_text('arquivo de teste, sem dados de pessoa alguma\n')
        (self.home / '.rfb').mkdir(exist_ok=True)
        (self.home / '.rfb' / 'registro').write_text('x')

    def maker(self):
        return makers.Receita(self.home, self.row)

    def use(self, files, **kwargs):
        self.host = Host({INDEX: PAGE.encode(), **files}, **kwargs)
        patcher = patch.object(makers.subprocess, 'run', self.host.run)
        patcher.start()
        self.addCleanup(patcher.stop)

    def good(self, url=URL26, **kwargs):
        return {url: installer(self.authority.jar(FILES), **kwargs)}

    def untouched(self):
        self.assertEqual(self.declaration.read_text(), 'arquivo de teste, sem dados de pessoa alguma\n')
        self.assertEqual((self.home / '.rfb' / 'registro').read_text(), 'x')

    def nothing_left(self):
        base = self.home / '.local/share/receita-federal'
        self.assertEqual([p.name for p in base.glob('*')] if base.exists() else [], [])
        self.assertFalse((self.home / '.local/share/applications/receita-irpf2026.desktop').exists())

    def test_row_pins_nothing_names_the_page_and_has_ten_languages(self):
        row = self.row
        self.assertEqual((row['kind'], row['maker'], row['page'], row['key'], row['section']), ('maker', 'receita', 'office-finance.html', 'offfin', 'main'))
        self.assertFalse({'version', 'size', 'url', 'sha256', 'year', 'prefix'} & set(row))
        self.assertIn('aptus://offfin_irpf', (SOURCE / 'main' / row['page']).read_text())
        english = json.loads((SOURCE / 'lang/en.json').read_text())
        keys = [row[k] for k in ('how', 'note', 'update_note', 'verify_note', 'removal_note')] + [row['licence']['note'], 'receita_installed',
                'receita_silent', 'receita_page', 'receita_newer', 'receita_busy', 'receita_unchecked', 'receita_tested']
        for code in REQUIRED:
            words = json.loads((SOURCE / 'lang' / (code + '.json')).read_text())
            for key in keys:
                self.assertTrue(words.get(key), (code, key))
                self.assertEqual(sorted(re.findall(r'{(\w+)}', words[key])), sorted(re.findall(r'{(\w+)}', english[key])), (code, key))
        pt = json.loads((SOURCE / 'lang/pt_BR.json').read_text())
        self.assertIn('Os programas desenvolvidos pelo Serpro para a Receita Federal', pt['receita_licence'])
        for code in REQUIRED:
            self.assertIn('ProgramasRFB', json.loads((SOURCE / 'lang' / (code + '.json')).read_text())['receita_keep'])

    def test_resolve_takes_the_newest_year_and_its_own_file(self):
        self.use({URL26: b'x' * 1234})
        release = self.maker().resolve()
        self.assertEqual((release['year'], release['number'], release['size'], release['host']), ('2026', '1.5', 1234, HOST))
        self.assertEqual(release['files'][0]['url'], URL26)
        self.assertEqual(self.host.asked, ['GET ' + INDEX, 'HEAD ' + URL26])
        # next March the page lists a newer year: nothing in this package changes
        self.use({URL26: b'x' * 10, URL27: b'y' * 77, INDEX: PAGE.replace('2026/irpf', '2027/irpf').replace('IRPF2026', 'IRPF2027').replace('v1.5', 'v1.0').encode()})
        release = self.maker().resolve()
        self.assertEqual((release['year'], release['number'], release['size']), ('2027', '1.0', 77))

    def test_a_page_with_no_linux_file_is_said(self):
        self.use({}, answers={})
        self.host.files[INDEX] = b'<html>nothing here</html>'
        with self.assertRaises(makers.Refused) as caught:
            self.maker().resolve()
        self.assertIn('lists no Linux installer', str(caught.exception))

    def test_the_hosts_answers_are_each_said(self):
        for answer, text in (((403, {}), 'refused this computer'), ((429, {'retry-after': '120'}), 'try again after'), ((503, {}), 'error of its own'),
                             ((404, {}), 'offers no release')):
            self.use({URL26: b'x'}, answers={URL26: answer})
            with self.assertRaises(makers.Refused) as caught:
                self.maker().resolve()
            self.assertIn(text, str(caught.exception), answer)
        self.use({}, offline=True)
        with self.assertRaises(makers.Refused) as caught:
            self.maker().resolve()
        self.assertIn('could not be reached', str(caught.exception))
        self.use({URL26: b''}, answers={URL26: (200, {})})
        with self.assertRaises(makers.Refused) as caught:
            self.maker().resolve()
        self.assertIn('does not say the size', str(caught.exception))

    def test_install_places_a_year_checks_the_signature_and_leaves_the_declarations(self):
        self.use(self.good())
        maker = self.maker()
        release = maker.checked(maker.resolve())
        result = maker.install(release)
        self.assertEqual(maker.answer('1.5')[0], True)
        folder = self.home / '.local/share/receita-federal/IRPF2026'
        self.assertEqual(result['place'], str(folder))
        self.assertTrue((folder / 'IRPF2026').is_file() and (folder / 'irpf.jar').is_file() and (folder / '.aptus-receita').is_file())
        # the record is the one SparkyLinux's app center writes: key=value lines, read as text and never run
        self.assertEqual((folder / '.aptus-receita').read_text().splitlines()[:2], ['year=2026', 'version=1.5'])
        self.assertEqual(maker.read_mark(folder)['version'], '1.5')
        menu = (self.home / '.local/share/applications/receita-irpf2026.desktop').read_text()
        self.assertIn(f'Exec="{folder}/IRPF2026"', menu)
        self.assertIn('StartupWMClass=install4j-test', menu)
        self.assertEqual(self.maker().report(), 'IRPF 2026 1.5')
        self.assertEqual(maker.answer('1.5'), (True, 'IRPF 2026 1.5'))
        self.assertEqual(makers.installed(self.row, type('U', (), {'pw_dir': str(self.home)})()), 'IRPF 2026 1.5')
        # nothing is left beside it
        self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])
        self.untouched()

    def test_a_new_year_goes_beside_the_old_one_and_remove_takes_both_and_never_the_declarations(self):
        self.use(self.good())
        old = self.maker()
        old.install(old.checked(old.resolve()))
        self.assertFalse(old.newer(old.resolve()))
        self.use({**self.good(URL27), INDEX: PAGE.replace('2026/irpf', '2027/irpf').replace('IRPF2026', 'IRPF2027').replace('v1.5', 'v1.0').encode()})
        maker = self.maker()
        release = maker.resolve()
        self.assertTrue(maker.newer(release))
        maker.install(maker.checked(release))
        self.assertEqual(maker.years(), ['2027', '2026'])
        self.assertEqual(maker.report(), 'IRPF 2027 1.0')
        removed = maker.remove()
        self.assertEqual(len(removed), 4)
        self.assertFalse(maker.present())
        self.nothing_left()
        self.untouched()

    def test_remove_leaves_a_folder_it_did_not_place_and_a_menu_entry_that_is_not_its_own(self):
        other = self.home / '.local/share/receita-federal/IRPF2025'
        other.mkdir(parents=True)
        (other / 'IRPF2025').write_text('mine')
        self.use(self.good())
        maker = self.maker()
        maker.install(maker.checked(maker.resolve()))
        entry = self.home / '.local/share/applications/receita-irpf2026.desktop'
        entry.write_text('[Desktop Entry]\nName=made by hand\n')
        maker.remove()
        self.assertTrue((other / 'IRPF2025').is_file())
        self.assertTrue(entry.is_file())

    def test_a_folder_of_the_same_year_that_is_not_ours_stops_the_install(self):
        mine = self.home / '.local/share/receita-federal/IRPF2026'
        mine.mkdir(parents=True)
        (mine / 'IRPF2026').write_text('placed by hand')
        self.use(self.good())
        maker = self.maker()
        with self.assertRaisesRegex(makers.Refused, 'was not placed by its maker'):
            maker.install(maker.checked(maker.resolve()))
        self.assertEqual((mine / 'IRPF2026').read_text(), 'placed by hand')

    def test_each_failure_says_what_failed_and_leaves_nothing(self):
        maker = self.maker()
        cases = []
        # the installer itself fails
        self.use(self.good(exit_code=9))
        cases.append(('could not place itself', None))
        with self.assertRaisesRegex(makers.Refused, 'could not place itself'):
            maker.install(maker.checked(maker.resolve()))
        self.nothing_left()
        # the signature is not SERPRO's
        other = Authority(Path(self.tmp.name), subject='SOMEONE ELSE', name='o')
        self.use({URL26: installer(other.jar(FILES))})
        with self.assertRaisesRegex(makers.Refused, 'does not match what its maker signed .irpf.jar: signed by|chain'):
            maker.install(maker.checked(maker.resolve()))
        self.nothing_left()
        # a byte of the launcher archive changed after signing
        self.use({URL26: installer(self.authority.jar(FILES, damage='lib.xml'))})
        with self.assertRaisesRegex(makers.Refused, 'differs from the signed manifest'):
            maker.install(maker.checked(maker.resolve()))
        self.nothing_left()
        # the file's size is not the one the host announced
        self.use(self.good())
        release = maker.resolve()
        release['files'][0]['size'] += 1
        with self.assertRaises(makers.Refused):
            maker.install(maker.checked(release))
        self.nothing_left()
        # no room
        self.use(self.good())
        release = maker.resolve()
        with patch.object(makers.shutil, 'disk_usage', return_value=type('D', (), {'free': 10})()):
            with self.assertRaisesRegex(makers.Refused, 'needs .* free in your home folder'):
                maker.install(maker.checked(release))
        self.nothing_left()
        # the host stops answering during the download
        self.use(self.good())
        release = maker.resolve()
        self.host.offline = True
        with self.assertRaisesRegex(makers.Refused, 'could not be reached'):
            maker.install(maker.checked(release))
        self.nothing_left()
        self.untouched()

    def test_an_address_that_is_not_the_receitas_is_refused(self):
        self.use(self.good())
        release = self.maker().resolve()
        release['files'][0]['url'] = 'https://example.org/irpf/2026/irpf/arquivos/IRPF2026Linux-x86_64v1.5.sh.bin'
        with self.assertRaises(makers.Refused):
            self.maker().checked(release)

    def test_the_program_that_does_not_start_is_never_placed(self):
        self.use(self.good(java_ok=False))
        maker = self.maker()
        with self.assertRaisesRegex(makers.Refused, 'Nothing was changed: what you had is as it was'):
            maker.install(maker.checked(maker.resolve()))
        self.nothing_left()
        self.untouched()

    def working_edition(self):
        """An edition of 2026 that works, marked so that no fresh install has the marker; its inode and its menu entry."""
        self.use(self.good())
        first = self.maker()
        first.install(first.checked(first.resolve()))
        folder = self.home / '.local/share/receita-federal/IRPF2026'
        (folder / 'irpf.jar').write_bytes(b'the working one')
        (folder / '.working-marker').write_text('the edition that worked')
        first.write_placed(folder)   # the marker stands for a file the entry placed (its list says so)
        entry = self.home / '.local/share/applications/receita-irpf2026.desktop'
        return folder, folder.stat().st_ino, entry, entry.read_bytes()

    def test_a_new_edition_whose_java_does_not_start_never_touches_the_one_that_worked(self):
        folder, inode, entry, before = self.working_edition()
        self.use(self.good(java_ok=False))
        maker = self.maker()
        with self.assertRaisesRegex(makers.Refused, 'Nothing was changed: what you had is as it was'):
            maker.install(maker.checked(maker.resolve()))
        self.assertEqual(folder.stat().st_ino, inode, 'the working edition was never moved')
        self.assertEqual((folder / 'irpf.jar').read_bytes(), b'the working one')
        self.assertTrue((folder / '.working-marker').is_file() and (folder / '.aptus-receita').is_file())
        self.assertEqual(entry.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])
        self.untouched()

    def test_a_good_reinstall_replaces_the_edition_in_one_exchange_and_leaves_nothing_beside_it(self):
        folder, inode, entry, before = self.working_edition()
        self.use(self.good())
        maker = self.maker()
        with patch.object(makers.Receita, 'exchange', wraps=makers.Receita.exchange) as exchange:
            maker.install(maker.checked(maker.resolve()))
        self.assertEqual(exchange.call_count, 1)
        self.assertNotEqual((folder / 'irpf.jar').read_bytes(), b'the working one')
        self.assertFalse((folder / '.working-marker').exists())
        self.assertEqual(maker.answer('1.5'), (True, 'IRPF 2026 1.5'))
        self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])
        self.untouched()

    def test_where_the_exchange_is_refused_two_renames_do_it_and_the_old_one_goes_back_if_the_second_fails(self):
        folder, inode, entry, before = self.working_edition()
        self.use(self.good())
        maker = self.maker()
        real = Path.rename

        def refuse(path, target):
            if Path(target) == folder and Path(path).name.startswith('IRPF'):
                raise OSError(5, 'the second rename failed')
            return real(path, target)
        with patch.object(makers.Receita, 'exchange', side_effect=OSError(22, 'not supported')):
            with patch.object(Path, 'rename', refuse), self.assertRaises(makers.Refused):
                maker.install(maker.checked(maker.resolve()))
            self.assertEqual(folder.stat().st_ino, inode, 'the old edition went back')
            self.assertEqual((folder / 'irpf.jar').read_bytes(), b'the working one')
            self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])
            maker.install(maker.checked(maker.resolve()))
        self.assertNotEqual((folder / 'irpf.jar').read_bytes(), b'the working one')
        self.assertFalse((folder / '.working-marker').exists())
        self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])

    def test_a_cut_while_the_old_edition_is_deleted_leaves_the_new_one_in_place(self):
        folder, inode, entry, before = self.working_edition()
        self.use(self.good())
        maker = self.maker()
        real = shutil.rmtree

        def cut(path, *args, **kwargs):
            # the work folder holds the old edition: half of it is deleted, then the process is cut
            if Path(path).name.startswith('.aptus.'):
                real(Path(path) / 'IRPF2026' / 'jre', ignore_errors=True)
                raise KeyboardInterrupt
            return real(path, *args, **kwargs)
        release = maker.checked(maker.resolve())
        with patch.object(makers.shutil, 'rmtree', cut), self.assertRaises(KeyboardInterrupt):
            maker.install(release)
        self.assertNotEqual((folder / 'irpf.jar').read_bytes(), b'the working one', 'the new edition is the one in place')
        self.assertTrue((folder / 'jre' / 'bin' / 'java').is_file())
        self.assertEqual(self.maker().answer('1.5'), (True, 'IRPF 2026 1.5'))
        # the half-deleted old edition is only a leftover work folder, deleted by the next install under the lock
        left = [p.name for p in (self.home / '.local/share/receita-federal').glob('.aptus.*')]
        self.assertEqual(len(left), 1)
        maker.install(maker.checked(maker.resolve()))
        self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])

    def test_two_installs_at_once_one_runs_and_the_other_says_why_it_did_not_start(self):
        folder, inode, entry, before = self.working_edition()
        self.use(self.good())
        first, second = self.maker(), self.maker()
        with first.locked():
            with self.assertRaisesRegex(makers.Refused, 'Another installation or removal of .* is running for you, so nothing was changed'):
                second.install(second.checked(second.resolve()))
            with self.assertRaisesRegex(makers.Refused, 'Another installation or removal'):
                second.remove()
            self.assertEqual(folder.stat().st_ino, inode)
            self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['.aptus-lock', 'IRPF2026'])
        second.install(second.checked(second.resolve()))
        self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])

    def test_a_leftover_work_folder_of_a_killed_run_is_deleted_by_the_next_install(self):
        self.use(self.good())
        base = self.home / '.local/share/receita-federal'
        (base / '.aptus.dead').mkdir(parents=True)
        (base / '.aptus.dead' / 'IRPF2026Linux-x86_64v1.5.sh.bin').write_bytes(b'x' * 1000)
        maker = self.maker()
        maker.install(maker.checked(maker.resolve()))
        self.assertEqual(sorted(p.name for p in base.iterdir()), ['IRPF2026'])

    def test_a_check_that_could_not_run_is_told_apart_from_one_that_failed(self):
        self.use(self.good())
        maker = self.maker()
        with patch.object(receitajar, 'OPENSSL', '/nonexistent/openssl'):
            with self.assertRaisesRegex(makers.Refused, 'could not be checked on this computer.*says nothing about the file'):
                maker.install(maker.checked(maker.resolve()))
        self.nothing_left()
        with patch.object(receitajar, 'CA_FILE', '/nonexistent/ca-certificates.crt'):
            with self.assertRaisesRegex(makers.Refused, 'could not be checked on this computer'):
                maker.install(maker.checked(maker.resolve()))
        self.nothing_left()
        other = Authority(Path(self.tmp.name), subject='SOMEONE ELSE', name='o2')
        self.use({URL26: installer(other.jar(FILES))})
        with self.assertRaisesRegex(makers.Refused, 'does not match what its maker signed'):
            maker.install(maker.checked(maker.resolve()))

    def two_renames_where(self, fail_first=False, fail_second=False, fail_back=False):
        """A reinstall on a file system without the exchange, with the chosen rename failing."""
        folder, inode, entry, before = self.working_edition()
        self.use(self.good())
        maker = self.maker()
        real = Path.rename

        def rename(path, target):
            path, target = Path(path), Path(target)
            if fail_first and target.name == 'previous':
                raise OSError(5, 'first rename failed')
            if fail_second and target == folder and path.name == 'IRPF2026':
                raise OSError(5, 'second rename failed')
            if fail_back and target == folder and path.name == 'previous':
                raise OSError(5, 'give-back failed')
            return real(path, target)
        release = maker.checked(maker.resolve())
        return folder, inode, entry, before, maker, release, rename

    def test_where_the_first_rename_fails_the_install_says_so_and_the_earlier_edition_is_as_it_was(self):
        folder, inode, entry, before, maker, release, rename = self.two_renames_where(fail_first=True)
        with patch.object(makers.Receita, 'exchange', side_effect=OSError(22, 'not supported')), patch.object(Path, 'rename', rename):
            with self.assertRaisesRegex(makers.Refused, 'could not be moved into place. The earlier edition is as it was'):
                maker.install(release)
        self.assertEqual(folder.stat().st_ino, inode)
        self.assertEqual((folder / 'irpf.jar').read_bytes(), b'the working one')
        self.assertEqual(entry.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])

    def test_where_the_give_back_fails_too_the_work_folder_stays_with_the_earlier_edition_and_the_next_install_returns_it(self):
        folder, inode, entry, before, maker, release, rename = self.two_renames_where(fail_second=True, fail_back=True)
        with patch.object(makers.Receita, 'exchange', side_effect=OSError(22, 'not supported')), patch.object(Path, 'rename', rename):
            with self.assertRaisesRegex(makers.Kept, 'kept in .*previous.*next installation puts it back'):
                maker.install(release)
        base = self.home / '.local/share/receita-federal'
        work = [p for p in base.glob('.aptus.*')]
        self.assertEqual(len(work), 1)
        self.assertFalse(folder.exists())
        self.assertEqual((work[0] / 'previous' / 'irpf.jar').read_bytes(), b'the working one')
        # the next install returns it to its place before it deletes any work folder, then installs over it
        with maker.locked():
            maker.return_previous()
        self.assertEqual(folder.stat().st_ino, inode)
        self.assertEqual((folder / 'irpf.jar').read_bytes(), b'the working one')
        self.assertTrue(entry.is_file())
        maker.install(maker.checked(maker.resolve()))
        self.assertNotEqual((folder / 'irpf.jar').read_bytes(), b'the working one')
        self.assertEqual(sorted(p.name for p in base.iterdir()), ['IRPF2026'])

    def test_a_kill_between_the_two_renames_leaves_the_working_edition_that_the_next_install_and_removal_return(self):
        folder, inode, entry, before = self.working_edition()
        base = self.home / '.local/share/receita-federal'
        # what a SIGKILL between the renames leaves: the old edition in the work folder, the year with no folder
        (base / '.aptus.killed').mkdir()
        folder.rename(base / '.aptus.killed' / 'previous')
        entry.unlink()
        self.use(self.good())
        maker = self.maker()
        maker.install(maker.checked(maker.resolve()))
        self.assertTrue(folder.is_dir())
        self.assertEqual(sorted(p.name for p in base.iterdir()), ['IRPF2026'])
        self.assertTrue(entry.is_file())

    def test_a_previous_that_cannot_be_put_back_stops_the_install_and_is_never_deleted_but_a_removal_goes_on(self):
        folder, inode, entry, before = self.working_edition()
        files = self.person_files(folder)
        base = self.home / '.local/share/receita-federal'
        (base / '.aptus.killed').mkdir()
        folder.rename(base / '.aptus.killed' / 'previous')
        entry.unlink()
        self.use(self.good())
        maker = self.maker()
        real = Path.rename

        def rename(path, target):
            if Path(path).name == 'previous':
                raise PermissionError(13, 'refused')
            return real(path, target)

        with patch.object(Path, 'rename', rename):
            with self.assertRaisesRegex(makers.Kept, r'\.aptus\.killed/previous.*Nothing was installed and nothing was deleted'):
                maker.install(maker.checked(maker.resolve()))
        self.assertTrue((base / '.aptus.killed' / 'previous' / makers.Receita.MARK).is_file())
        self.assertFalse(folder.exists())
        # a removal goes on: the person asked for everything to go, but what is the person's stays where it is
        with patch.object(Path, 'rename', rename):
            maker.remove()
        self.assertFalse((base / '.aptus.killed' / 'previous' / 'irpf.jar').exists())
        self.assert_theirs(base / '.aptus.killed' / 'previous', files)
        # the next installation gives them to the year's folder, and the work folder goes
        maker.install(maker.checked(maker.resolve()))
        self.assert_theirs(folder, files)
        self.assertFalse((base / '.aptus.killed').exists())

    def test_a_previous_whose_year_folder_is_one_of_ours_goes_but_one_that_is_not_ours_stays(self):
        base = self.home / '.local/share/receita-federal'
        for year_folder_is_ours, expect_kept in ((True, False), (False, True)):
            work = base / '.aptus.old'
            (work / 'previous').mkdir(parents=True)
            (work / 'previous' / makers.Receita.MARK).write_text('year=2026\nversion=1.4\n')
            (base / 'IRPF2026').mkdir(exist_ok=True)
            mark = base / 'IRPF2026' / makers.Receita.MARK
            if year_folder_is_ours:
                mark.write_text('year=2026\nversion=1.5\n')
            elif mark.exists():
                mark.unlink()
            maker = self.maker()
            if expect_kept:
                with self.assertRaises(makers.Kept):
                    maker.return_previous()
                self.assertTrue((work / 'previous').is_dir())
            else:
                maker.return_previous()
            shutil.rmtree(work)

    def person_files(self, folder):
        """Two files of the person's in the program's folder, one in a sub-folder, with their bytes."""
        (folder / 'recibos').mkdir(exist_ok=True)
        (folder / 'recibos' / 'recibo-teste.pdf').write_bytes(b'arquivo de teste, sem dados de pessoa alguma\n')
        (folder / 'copia-teste.txt').write_bytes(b'arquivo de teste, sem dados de pessoa alguma 2\n')
        return {'recibos/recibo-teste.pdf': b'arquivo de teste, sem dados de pessoa alguma\n',
                'copia-teste.txt': b'arquivo de teste, sem dados de pessoa alguma 2\n'}

    def assert_theirs(self, folder, files):
        for name, data in files.items():
            self.assertEqual((folder / name).read_bytes(), data, name)

    def test_what_the_entry_did_not_place_is_the_persons_through_reinstall_removal_and_install_again(self):
        folder, inode, entry, before = self.working_edition()
        files = self.person_files(folder)
        base = folder.parent
        maker = self.maker()
        # a reinstall: the files are in the new edition's folder, at the same place, with the same bytes
        maker.install(maker.checked(maker.resolve()))
        self.assert_theirs(folder, files)
        self.assertEqual(sorted(p.name for p in base.iterdir()), ['IRPF2026'])
        # a removal: only what was placed goes; the folder holds the person's files and says so
        maker.remove()
        self.assert_theirs(folder, files)
        self.assertFalse((folder / 'irpf.jar').exists())
        self.assertFalse((folder / maker.MARK).exists())
        self.assertFalse(entry.exists())
        self.assertFalse(maker.present())
        # an installation of that year afterwards works and keeps them
        maker.install(maker.checked(maker.resolve()))
        self.assert_theirs(folder, files)
        self.assertTrue((folder / 'irpf.jar').is_file())
        self.assertFalse((folder / maker.KEPT).exists())

    def test_a_file_of_the_new_editions_name_keeps_both_and_says_the_persons_name(self):
        folder, inode, entry, before = self.working_edition()
        maker = self.maker()
        # a file the earlier edition's list does not name, with the name of a file the new edition brings (irpf.jar)
        listed = maker.placed(folder) - {'irpf.jar'}
        (folder / maker.PLACED).write_bytes(b''.join(item.encode() + b'\0' for item in sorted(listed)))
        maker.install(maker.checked(maker.resolve()))
        kept = folder / 'irpf.jar.yours'
        self.assertEqual(kept.read_bytes(), b'the working one')
        self.assertNotEqual((folder / 'irpf.jar').read_bytes(), b'the working one')

    def test_with_no_list_of_placed_files_nothing_is_deleted_and_it_is_said(self):
        folder, inode, entry, before = self.working_edition()
        files = self.person_files(folder)
        (folder / makers.Receita.PLACED).unlink()
        maker = self.maker()
        with self.assertRaisesRegex(makers.Refused, 'was not removed'):
            maker.remove()
        self.assert_theirs(folder, files)
        self.assertTrue((folder / 'irpf.jar').is_file())
        # a reinstall: the earlier folder stays in its work folder, the new edition is in place
        maker.install(maker.checked(maker.resolve()))
        kept = [p for p in folder.parent.glob('.aptus.*') if (p / 'previous' / 'irpf.jar').is_file() or (p / 'IRPF2026' / 'irpf.jar').is_file()]
        self.assertEqual(len(kept), 1)
        self.assert_theirs(kept[0] / ('previous' if (kept[0] / 'previous').is_dir() else 'IRPF2026'), files)

    def test_the_saved_options_go_with_a_reinstall_and_a_removal_but_the_declarations_and_other_data_stay(self):
        folder, inode, entry, before = self.working_edition()
        prefs = self.home / '.java/.userPrefs/serpro/ppgd/irpf/negocio'
        prefs.mkdir(parents=True)
        (prefs / 'prefs.xml').write_text('<map><entry key="CacheNILigado" value="false"/></map>')
        other = self.home / '.java/.userPrefs/br/gov/serpro/receitanet'
        other.mkdir(parents=True)
        (other / 'prefs.xml').write_text('<map><entry key="diretorio" value="/x"/></map>')
        data = self.home / 'ProgramasRFB/IRPF2026'
        (data / 'transmitidas').mkdir(parents=True)
        (data / 'declaracao-teste.dec').write_bytes(b'arquivo de teste, sem dados de pessoa alguma\n')
        (self.home / '.rfb').mkdir(exist_ok=True)
        (self.home / '.rfb/.cacheni.properties').write_text('a=b\n')
        maker = self.maker()
        for operation in ('install', 'remove'):
            prefs.mkdir(parents=True, exist_ok=True)
            (prefs / 'prefs.xml').write_text('<map><entry key="CacheNILigado" value="false"/></map>')
            if operation == 'install':
                maker.install(maker.checked(maker.resolve()))
            else:
                maker.remove()
            self.assertFalse((self.home / '.java/.userPrefs/serpro/ppgd/irpf').exists(), operation)
            self.assertTrue((other / 'prefs.xml').is_file(), 'shared Receitanet options are not the IRPF\'s')
            self.assertEqual((data / 'declaracao-teste.dec').read_bytes(), b'arquivo de teste, sem dados de pessoa alguma\n')
            self.assertEqual((self.home / '.rfb/.cacheni.properties').read_text(), 'a=b\n')

    def test_a_first_installation_and_a_failed_try_leave_the_saved_options_as_they_were(self):
        prefs = self.home / '.java/.userPrefs/serpro/ppgd/irpf'
        prefs.mkdir(parents=True)
        (prefs / 'prefs.xml').write_text('<map/>')
        self.use(self.good())
        maker = self.maker()
        maker.install(maker.checked(maker.resolve()))     # a first installation: not a reinstall
        self.assertTrue((prefs / 'prefs.xml').is_file())
        self.use(self.good(java_ok=False))
        with self.assertRaises(makers.Refused):
            maker.install(maker.checked(maker.resolve()))   # a failed try
        self.assertTrue((prefs / 'prefs.xml').is_file())

    def test_an_open_program_stops_a_reinstall_and_a_removal_with_nothing_changed(self):
        folder, inode, entry, before = self.working_edition()
        maker = self.maker()
        with patch.object(makers.Receita, 'running', return_value=True):
            with self.assertRaisesRegex(makers.Refused, 'is open'):
                maker.install(maker.checked(maker.resolve()))
            with self.assertRaisesRegex(makers.Refused, 'is open'):
                maker.remove()
        self.assertEqual((folder / 'irpf.jar').read_bytes(), b'the working one')
        self.assertEqual(folder.stat().st_ino, inode)

    def test_a_cut_between_the_renames_with_the_persons_files_in_the_earlier_edition_is_returned_whole(self):
        folder, inode, entry, before = self.working_edition()
        files = self.person_files(folder)
        base = folder.parent
        (base / '.aptus.killed').mkdir()
        folder.rename(base / '.aptus.killed' / 'previous')
        entry.unlink()
        maker = self.maker()
        maker.install(maker.checked(maker.resolve()))
        self.assert_theirs(folder, files)

    def test_a_stale_previous_gives_the_persons_files_to_the_year_before_it_goes(self):
        folder, inode, entry, before = self.working_edition()
        files = self.person_files(folder)
        stale = folder.parent / '.aptus.old' / 'previous'
        shutil.copytree(folder, stale, symlinks=True)
        shutil.rmtree(folder / 'recibos')
        (folder / 'copia-teste.txt').unlink()
        maker = self.maker()
        maker.return_previous()
        maker.clean_work()
        self.assert_theirs(folder, files)
        self.assertFalse((folder.parent / '.aptus.old').exists())

    def kept_without_list(self, maker, folder):
        """A reinstall of an edition whose list is missing keeps the earlier one in its work folder; the year's folder is gone after
        a removal of the new one: the state the second review reproduced."""
        base = folder.parent
        work = base / '.aptus.kept1'
        work.mkdir()
        shutil.copytree(folder, work / 'IRPF2026', symlinks=True)
        (work / 'IRPF2026' / maker.PLACED).unlink()
        (work / 'IRPF2026' / 'recibo.pdf').write_bytes(b'arquivo de teste, sem dados de pessoa alguma\n')
        return work / 'IRPF2026'

    def test_an_edition_kept_because_its_list_is_missing_is_never_deleted_by_a_later_run(self):
        folder, inode, entry, before = self.working_edition()
        maker = self.maker()
        kept = self.kept_without_list(maker, folder)
        # first removal: the year's folder is ours and complete, the kept edition has no list: it stays
        maker.remove()
        self.assertTrue((kept / 'recibo.pdf').is_file())
        # the next removal (the year has no folder now) and the next installation must not take it for a stage cut before a swap
        maker.remove()
        self.assertTrue((kept / 'recibo.pdf').is_file())
        self.assertTrue((kept / 'irpf.jar').is_file())
        maker.install(maker.checked(maker.resolve()))
        self.assertTrue((kept / 'recibo.pdf').is_file())
        self.assertTrue((folder / 'irpf.jar').is_file())

    def test_a_stage_cut_before_its_swap_goes_by_its_list_and_keeps_what_is_not_listed(self):
        folder, inode, entry, before = self.working_edition()
        maker = self.maker()
        base = folder.parent
        stage = base / '.aptus.cut' / 'IRPF2027'
        stage.mkdir(parents=True)
        (stage / maker.MARK).write_text('year=2027\nversion=1.0\n')
        (stage / 'irpf.jar').write_text('a stage')
        maker.write_placed(stage)
        (stage / 'note.txt').write_text('arquivo de teste, sem dados de pessoa alguma')
        maker.return_previous()
        self.assertFalse((stage / 'irpf.jar').exists())
        self.assertTrue((stage / 'note.txt').is_file())

    def test_a_removal_that_deleted_nothing_does_not_say_it_removed_the_program(self):
        folder, inode, entry, before = self.working_edition()
        (folder / makers.Receita.PLACED).unlink()
        options = self.home.joinpath(*makers.Receita.OPTIONS)
        options.mkdir(parents=True)
        (options / 'prefs.xml').write_text('<map/>')
        maker = self.maker()
        with self.assertRaises(makers.Refused) as said:
            maker.remove()
        self.assertIn(str(folder), str(said.exception))
        self.assertTrue((folder / 'irpf.jar').is_file())
        self.assertTrue(entry.is_file())
        self.assertTrue((options / 'prefs.xml').is_file())
        self.assertEqual(maker.report(), maker.report())
        self.assertTrue(maker.present())

    def test_with_two_years_one_removed_and_one_not_both_are_said_and_the_options_stay(self):
        folder, inode, entry, before = self.working_edition()
        maker = self.maker()
        other = folder.parent / 'IRPF2025'
        other.mkdir()
        (other / maker.MARK).write_text('year=2025\nversion=1.9\n')
        (other / 'irpf.jar').write_text('last year')      # no list of placed files
        options = self.home.joinpath(*maker.OPTIONS)
        options.mkdir(parents=True)
        (options / 'prefs.xml').write_text('<map/>')
        with self.assertRaises(makers.Refused) as said:
            maker.remove()
        self.assertIn(str(other), str(said.exception))
        self.assertNotIn(str(folder), str(said.exception))
        self.assertFalse((folder / 'irpf.jar').exists())
        self.assertTrue((other / 'irpf.jar').is_file())
        self.assertTrue((options / 'prefs.xml').is_file())

    def test_the_options_are_said_cleared_only_when_they_are_gone(self):
        folder, inode, entry, before = self.working_edition()
        maker = self.maker()
        options = self.home.joinpath(*maker.OPTIONS)
        options.mkdir(parents=True)
        (options / 'prefs.xml').write_text('<map/>')
        out = io.StringIO()
        options.chmod(0o500)
        try:
            with patch('sys.stdout', out):
                maker.remove()
        finally:
            options.chmod(0o700)
        if os.geteuid() != 0:
            self.assertTrue((options / 'prefs.xml').is_file())
            self.assertIn(str(options), out.getvalue())
            self.assertNotIn('were cleared', out.getvalue())

    def test_an_open_program_is_told_before_the_download(self):
        folder, inode, entry, before = self.working_edition()
        maker = self.maker()
        release = maker.checked(maker.resolve())
        before_asked = len(self.host.asked)
        with patch.object(makers.Receita, 'running', return_value=True):
            with self.assertRaisesRegex(makers.Refused, 'is open'):
                maker.install(release)
        self.assertEqual([a for a in self.host.asked[before_asked:] if a.startswith('GET')], [])
        self.assertEqual(list(folder.parent.glob('.aptus.*')), [])

    def test_a_damaged_options_file_that_stops_the_program_goes_with_a_reinstall(self):
        folder, inode, entry, before = self.working_edition()
        maker = self.maker()
        options = self.home.joinpath(*maker.OPTIONS)
        options.mkdir(parents=True)
        (options / 'prefs.xml').write_bytes(b'<map><entry key="x" value=\x00\xff broken')
        maker.install(maker.checked(maker.resolve()))
        self.assertFalse(options.exists())
        self.assertTrue(maker.check(folder)[0])

    def test_a_cut_stage_that_holds_copies_of_the_persons_files_never_costs_a_file_and_the_next_install_ends_whole(self):
        folder, inode, entry, before = self.working_edition()
        files = self.person_files(folder)
        base = folder.parent
        maker = self.maker()
        work = base / '.aptus.killed'
        work.mkdir()
        # a cut between the two renames: the earlier edition is `previous`, the new one (with copies of the person's files) is the stage
        shutil.copytree(folder, work / 'IRPF2026', symlinks=True)
        (work / 'IRPF2026' / 'irpf.jar').write_bytes(b'the new one')
        maker.write_placed(work / 'IRPF2026')
        folder.rename(work / 'previous')
        entry.unlink()
        real = Path.rename

        def rename(path, target):
            if Path(path).name == 'previous':
                raise PermissionError(13, 'refused')
            return real(path, target)

        with patch.object(Path, 'rename', rename):
            with self.assertRaises(makers.Kept):
                maker.install(maker.checked(maker.resolve()))
            maker.remove()
        for place in (work / 'previous', work / 'IRPF2026', folder):
            if place.is_dir() and (place / 'copia-teste.txt').exists():
                self.assert_theirs(place, files)
        maker.install(maker.checked(maker.resolve()))
        self.assert_theirs(folder, files)
        self.assertTrue((folder / 'irpf.jar').is_file())

    def test_the_two_app_centers_share_one_record_one_lock_and_one_work_folder_name(self):
        base = self.home / '.local/share/receita-federal'
        # an edition as SparkyLinux's app center writes it: key=value lines
        edition = base / 'IRPF2026'
        (edition / 'jre/bin').mkdir(parents=True)
        (edition / 'IRPF2026').write_text('#!/bin/sh\n')
        (edition / '.aptus-receita').write_text('year=2026\nversion=1.5\nsource=https://example.invalid/x\nsize=7\n')
        maker = self.maker()
        self.assertEqual(maker.report(), 'IRPF 2026 1.5')
        self.assertEqual(maker.read_mark(edition)['source'], 'https://example.invalid/x')
        self.assertEqual((maker.LOCK, maker.WORK), ('.aptus-lock', '.aptus.'))
        # the shell's own lock file is the lock: held by flock, the maker refuses
        import fcntl
        held = os.open(base / '.aptus-lock', os.O_CREAT | os.O_WRONLY)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with self.assertRaisesRegex(makers.Refused, 'Another installation or removal'):
                maker.remove()
        finally:
            os.close(held)

    def test_a_process_the_installer_leaves_behind_does_not_keep_the_lock(self):
        pidfile = Path(self.tmp.name) / 'child.pid'
        self.use({URL26: installer(self.authority.jar(FILES), child=pidfile)})
        maker = self.maker()
        maker.install(maker.checked(maker.resolve()))
        pid = int(pidfile.read_text())
        os.kill(pid, 0)
        try:
            # the child is still alive; a second install or removal must find the lock free (the descriptor is not inherited)
            with maker.locked():
                pass
        finally:
            os.kill(pid, 15)

    def test_the_new_sentences_exist_in_ten_languages(self):
        for path in sorted((Path(makers.__file__).parent / 'lang').glob('*.json')):
            data = json.loads(path.read_text(encoding='utf8'))
            if 'receita_note' not in data:
                continue
            self.assertNotIn('receita_silent_kept', data, path.name)
            for key, holes in (('receita_silent', ('{why}',)), ('receita_busy', ('{name}',)), ('receita_unchecked', ('{why}',)), ('receita_tested', ('{java}',)), ('receita_move', ('{name}',)), ('receita_kept_work', ('{path}',)), ('receita_returned', ('{year}',)), ('receita_not_returned', ('{path}', '{place}')), ('receita_no_list', ('{path}',)), ('receita_data_stays', ('{path}',)), ('receita_yours', ('{mine}', '{kept}')), ('receita_options_cleared', ('{data}',)), ('receita_running', ('{name}',)), ('receita_not_removed', ('{name}', '{path}')), ('receita_options_stay', ('{path}', '{data}'))):
                for hole in holes:
                    self.assertIn(hole, data[key], (path.name, key))
            self.assertNotIn('nobody', data['receita_note'].lower())

if __name__ == '__main__':
    unittest.main()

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


def installer(jar, exit_code=0, java_ok=True):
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
        (self.home / '.rfb').mkdir()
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
                'receita_silent', 'receita_page', 'receita_newer']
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
        maker.keep(result)
        folder = self.home / '.local/share/receita-federal/IRPF2026'
        self.assertEqual(result['place'], str(folder))
        self.assertTrue((folder / 'IRPF2026').is_file() and (folder / 'irpf.jar').is_file() and (folder / '.aptus-receita').is_file())
        mark = json.loads((folder / '.aptus-receita').read_text())
        self.assertEqual((mark['year'], mark['version']), ('2026', '1.5'))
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
        old.keep(old.install(old.checked(old.resolve())))
        self.assertFalse(old.newer(old.resolve()))
        self.use({**self.good(URL27), INDEX: PAGE.replace('2026/irpf', '2027/irpf').replace('IRPF2026', 'IRPF2027').replace('v1.5', 'v1.0').encode()})
        maker = self.maker()
        release = maker.resolve()
        self.assertTrue(maker.newer(release))
        maker.keep(maker.install(maker.checked(release)))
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

    def test_the_program_that_does_not_start_is_removed_again(self):
        self.use(self.good(java_ok=False))
        maker = self.maker()
        result = maker.install(maker.checked(maker.resolve()))
        good, why = maker.answer('1.5')
        self.assertFalse(good)
        maker.undo(result)
        self.nothing_left()
        self.untouched()


    def reinstall_whose_java_does_not_start(self):
        """A working edition of the year, then the same year again from an installer whose Java does not start."""
        self.use(self.good())
        first = self.maker()
        first.keep(first.install(first.checked(first.resolve())))
        folder = self.home / '.local/share/receita-federal/IRPF2026'
        (folder / 'irpf.jar').write_bytes(b'the working one')
        entry = self.home / '.local/share/applications/receita-irpf2026.desktop'
        before = entry.read_text()
        self.use(self.good(java_ok=False))
        maker = self.maker()
        result = maker.install(maker.checked(maker.resolve()))
        good, why = maker.answer('1.5')
        self.assertFalse(good)
        return maker, result, folder, entry, before

    def test_a_reinstall_whose_java_does_not_start_gives_back_the_edition_that_worked(self):
        maker, result, folder, entry, before = self.reinstall_whose_java_does_not_start()
        self.assertTrue(maker.undo(result), 'undo says that the earlier edition was kept')
        self.assertEqual((folder / 'irpf.jar').read_bytes(), b'the working one')
        self.assertTrue((folder / '.aptus-receita').is_file() and (folder / 'IRPF2026').is_file())
        self.assertEqual(maker.answer('1.5')[0], True)
        self.assertEqual(entry.read_text(), before)
        self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])
        self.untouched()

    def test_a_good_reinstall_replaces_the_edition_and_leaves_nothing_beside_it(self):
        self.use(self.good())
        first = self.maker()
        first.keep(first.install(first.checked(first.resolve())))
        (self.home / '.local/share/receita-federal/IRPF2026/irpf.jar').write_bytes(b'the old one')
        maker = self.maker()
        result = maker.install(maker.checked(maker.resolve()))
        self.assertTrue(maker.answer('1.5')[0])
        maker.keep(result)
        self.assertNotEqual((self.home / '.local/share/receita-federal/IRPF2026/irpf.jar').read_bytes(), b'the old one')
        self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])

    def test_a_first_install_whose_java_does_not_start_is_removed_and_says_no_earlier_one_was_kept(self):
        self.use(self.good(java_ok=False))
        maker = self.maker()
        result = maker.install(maker.checked(maker.resolve()))
        self.assertFalse(maker.answer('1.5')[0])
        self.assertFalse(maker.undo(result))
        self.nothing_left()

    def test_an_interruption_between_the_two_renames_does_not_lose_the_program(self):
        self.use(self.good())
        first = self.maker()
        first.keep(first.install(first.checked(first.resolve())))
        folder = self.home / '.local/share/receita-federal/IRPF2026'
        (folder / 'irpf.jar').write_bytes(b'the working one')
        real = Path.rename
        calls = []

        def rename(path, target):
            calls.append(str(target))
            if str(target) == str(folder) and len(calls) > 1:
                raise KeyboardInterrupt  # the process is killed after the old edition was put aside
            return real(path, target)
        self.use(self.good())
        maker = self.maker()
        release = maker.checked(maker.resolve())
        # a killed process runs none of its own cleanup: only the next reader's recovery is left
        with patch.object(Path, 'rename', rename), patch.object(makers.Receita, 'recover', lambda self: None), \
                patch.object(makers.Receita, 'busy_done', lambda self: None), self.assertRaises(KeyboardInterrupt):
            maker.install(release)
        self.assertFalse(folder.exists(), 'the state of the cut: the working edition is aside')
        # the next time anything asks, the edition that worked is back where it was, mark and menu entry
        again = self.maker()
        self.assertTrue(again.present())
        self.assertEqual((folder / 'irpf.jar').read_bytes(), b'the working one')
        self.assertEqual(again.report(), 'IRPF 2026 1.5')
        self.assertTrue((self.home / '.local/share/applications/receita-irpf2026.desktop').is_file())
        self.assertEqual(sorted(p.name for p in (self.home / '.local/share/receita-federal').iterdir()), ['IRPF2026'])
        self.untouched()

    def test_a_running_install_is_not_undone_by_a_reader(self):
        self.use(self.good())
        first = self.maker()
        first.keep(first.install(first.checked(first.resolve())))
        base = self.home / '.local/share/receita-federal'
        (base / '.sparky-aptus-previous-2026').mkdir()
        (base / '.sparky-aptus-previous-2026' / '.aptus-receita').write_text('{}')
        (base / '.sparky-aptus-busy').write_text(f'{os.getppid()}\n')  # the parent is alive and is not this process
        self.maker()
        self.assertTrue((base / '.sparky-aptus-previous-2026').is_dir())

    def test_the_sentence_for_a_kept_edition_exists_in_ten_languages(self):
        import json as j
        for path in sorted((Path(makers.__file__).parent / 'lang').glob('*.json')):
            data = j.loads(path.read_text(encoding='utf8'))
            if 'receita_note' not in data:
                continue
            self.assertIn('receita_silent_kept', data, path.name)
            self.assertIn('{why}', data['receita_silent_kept'], path.name)


if __name__ == '__main__':
    unittest.main()

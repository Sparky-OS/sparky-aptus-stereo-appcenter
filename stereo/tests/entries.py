#!/usr/bin/python3
"""Transaction controls independent of package-manager and network side effects."""
import hashlib
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import os
import unittest
from unittest.mock import patch

SOURCE = Path(sys.argv.pop(1)).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
# the one reader of the install-time download declaration lives in sparky-stereo-apt: layout.py finds it
sys.path.append(str(Path(__file__).resolve().parent))
import layout
READER = layout.reader(SOURCE)
import common
SOURCE = layout.assembled(SOURCE)
sys.path.insert(0, str(SOURCE))
common.BASE = SOURCE
common.LANGDIR = SOURCE / 'lang'
import catalogue
spec = importlib.util.spec_from_loader('entry_action', importlib.machinery.SourceFileLoader('entry_action', str(SOURCE / 'actions/entry')))
action = importlib.util.module_from_spec(spec)
spec.loader.exec_module(action)


class Transactions(unittest.TestCase):
    def setUp(self):
        policy = patch.object(action, 'only_ours', return_value={'bino'})
        policy.start()
        self.addCleanup(policy.stop)

    def test_vibe_existing_entry_installs_its_pack(self):
        import mainpages
        mainpages.BASE = SOURCE
        row = catalogue.entry('vibe')
        self.assertEqual(mainpages.request('aptus://accbot_vibe'), (row, None))
        self.assertEqual(mainpages.request('aptus://debinst_vibe'), (row, 'install'))
        self.assertEqual(action.package_set(row), ['vibe', 'sparky-stereo-vibe'])
        version = types.SimpleNamespace(version='3.3.5-1+lc1')
        with patch.dict(sys.modules, apt=types.SimpleNamespace(Cache=lambda: {'vibe': types.SimpleNamespace(candidate=version)})), patch.object(action, 'held'), patch.object(action, 'run_said') as run:
            action.apt_change(row, 'install')
            self.assertEqual(run.call_args.args[1][-3:], ['install', 'vibe=3.3.5-1+lc1', 'sparky-stereo-vibe'])
        for name in ('aptus-app', 'aptus-package-install', 'aptus-package-reinstall', 'aptus-package-remove'):
            self.assertIn('vinci|kamlynk|vibe|betterbird|codex)', (SOURCE / 'main/bin' / name).read_text())
        state = dict(installed=False, tools=None, download=None, declared=[])
        with patch.object(mainpages, 'apt_state', return_value=state), patch.object(mainpages, 'problem_text', return_value=''):
            html = mainpages.render(row)
        self.assertIn('aptus://debinst_vibe', html)
        self.assertIn('Make captions (Vibe)', html)

    def test_codex_archive_matches_the_page_and_tools(self):
        import mainpages
        import vendortree
        import tools
        row = catalogue.entry('codex')
        self.assertEqual(mainpages.request('aptus://accbot_codex'), (row, None))
        self.assertIn('aptus://accbot_codex', (SOURCE / 'main' / row['page']).read_text())
        found = vendortree.listing(row)
        self.assertEqual(row['size'], found['archive']['size'])
        self.assertEqual(row['url'], found['base'] + found['archive']['file'])
        self.assertEqual(row['version'], found['version'])
        self.assertEqual(found['archive']['root'], found['files'][0]['src'])
        self.assertEqual(tools.declared(row), ['bubblewrap'])
        self.assertEqual(row['launcher'], {'/usr/bin/codex': 'codex'})
        for code in ('en', 'pl', 'pt_BR', 'fr', 'de', 'es', 'ja', 'ko', 'zh_CN', 'zh_TW'):
            words = json.loads((SOURCE / 'lang' / (code + '.json')).read_text())
            for term in ('OpenAI', 'Apache-2.0', 'codex', 'AppCenter', words['reinstall']):
                self.assertIn(term, words[row['note']])
            self.assertIn('Codex CLI', words[row['removal_note']])
            self.assertIn('gone.tgz', words['archive_gone'].format(host='example.org', file='gone.tgz'))

    def test_codex_reinstall_remains_available_after_a_pin_change(self):
        import mainpages
        import vendortree
        with tempfile.TemporaryDirectory() as tmp, patch.object(mainpages, 'problem_text', return_value=''), \
                patch.object(mainpages.tools, 'plan', return_value=None), \
                patch.object(common.install_downloads(), 'metered', return_value=('yes', 'yes')):
            base = Path(tmp)
            link = base / 'command'
            row = dict(catalogue.entry('codex'), prefix=tmp, launcher={str(link): 'codex'})
            marker = base / '.aptus-managed'
            program = base / 'codex'
            program.write_bytes(b'older copy')
            program.chmod(0o755)
            link.symlink_to(program)
            marker.write_text(vendortree.marker_text(dict(row, version='0.0.1', manifest_sha256='a' * 64)))
            self.assertFalse(vendortree.installed(row))
            page = mainpages.render(row)
            for item in ('0.0.1', row['version'], row['url'], 'aptus://debrein_codex', 'aptus://debremo_codex'):
                self.assertIn(item, page)
            self.assertNotIn('aptus://debinst_codex', page)
            for invalid in (vendortree.marker_text(row), 'other\n0.0.1\n' + 'a' * 64 + '\n', 'codex\ninvalid'):
                marker.write_text(invalid)
                self.assertNotIn('aptus://debrein_codex', mainpages.render(row))

    def test_removal_confirmation_only_follows_success(self):
        import mainpages
        row = catalogue.entry('codex')
        with patch.dict(os.environ, YAD_PID='1'), patch.object(mainpages, 'replace_window') as reopen, \
                patch.object(mainpages, 'problem_records', return_value=[{'key': 'codex'}]), \
                patch.object(mainpages.subprocess, 'run') as run:
            for operation, status, expected in [('remove', 1, False), ('remove', 0, True), ('install', 0, False)]:
                run.return_value.returncode = status
                mainpages.handle(row, operation)
                self.assertEqual('--removed' in reopen.call_args.args[0], expected)

    def test_exact_routes_only(self):
        for row in catalogue.entries():
            for operation in ('install', 'remove', 'repair'):
                # a store link changes nothing on the system: no route, no pkexec (tests/store.py)
                self.assertEqual(catalogue.route(f"aptus://stereo_entry_{row['id']}_{operation}"),
                                 None if row['kind']=='store' else [str(SOURCE/'actions/entry'),row['id'],operation])
        for uri in ('aptus://stereo_other','aptus://stereo_entry_bino_install?x=1',
                    'aptus://sysoth_bleachbit','file:///usr/lib/sparky-aptus-appcenter/system.html'):
            self.assertIsNone(catalogue.route(uri))

    def test_edition_candidate(self):
        row=catalogue.entry('bino')
        version=types.SimpleNamespace(version='2.8+stereo3d9+lc1',origins=[types.SimpleNamespace(origin='Sparky Stereo OS',trusted=True)])
        with patch.dict(sys.modules,apt=types.SimpleNamespace(Cache=lambda: {'bino':types.SimpleNamespace(candidate=version)})), patch.object(action.subprocess,'run') as run:
            action.apt_change(row,'install')
            self.assertEqual(run.call_args.args[0],['/usr/bin/apt-get','-y','--no-remove','--no-allow-unauthenticated','install','bino=2.8+stereo3d9+lc1'])
            for origin,trusted in [('Debian',True),('Sparky Stereo OS',False)]:
                version.origins=[types.SimpleNamespace(origin=origin,trusted=trusted)]
                run.reset_mock()
                with self.assertRaisesRegex(RuntimeError,'bino'):
                    action.apt_change(row,'install')
                run.assert_not_called()

    def test_configured_archive_candidate(self):
        row=catalogue.entry('simple-scan')
        version=types.SimpleNamespace(version='50.0-2', origins=[types.SimpleNamespace(origin='Debian',trusted=True)])
        with patch.dict(sys.modules,apt=types.SimpleNamespace(Cache=lambda: {'simple-scan':types.SimpleNamespace(candidate=version)})), patch.object(action.subprocess,'run') as run:
            action.apt_change(row,'install')
            self.assertEqual(run.call_args.args[0],['/usr/bin/apt-get','-y','--no-remove','--no-allow-unauthenticated','install','simple-scan=50.0-2'])

    def test_spirula_is_native_and_its_dependencies_are_entry_owned(self):
        row = catalogue.entry('spirula-studio')
        self.assertEqual((row['section'], row['kind'], row['package']), ('media', 'apt', 'spirula-studio'))
        version = types.SimpleNamespace(version='2026.11.12-1+stereo3d1+lc1', origins=[types.SimpleNamespace(origin='Sparky Stereo OS', trusted=True)], downloadable=True)
        cache = {'spirula-studio': types.SimpleNamespace(candidate=version)}
        self.assertTrue(action.visible(row, cache, {'bino'}))
        self.assertFalse(action.visible(row, {}, {'bino'}))
        with patch.dict(sys.modules, apt=types.SimpleNamespace(Cache=lambda: cache)), patch.object(action.subprocess, 'run') as run:
            action.apt_change(row, 'install')
            self.assertEqual(run.call_args.args[0][-2:], ['install', 'spirula-studio=2026.11.12-1+stereo3d1+lc1'])

    def test_profile_uses_graphical_consent_before_owner_transfer(self):
        row=dict(id='spirula-studio-model-fixture',name='Fixture',package='spirula-studio-model-fixture',kind='apt',section='profiles',model_profile=True)
        candidate=types.SimpleNamespace(version='1+lc1')
        with patch.dict(sys.modules,apt=types.SimpleNamespace(Cache=lambda:{row['package']:types.SimpleNamespace(candidate=candidate)})),patch.object(action.subprocess,'run') as run:
            action.apt_change(row,'install')
            self.assertEqual(run.call_args.args[0],['/usr/lib/sparky-stereo-apt/model-install-gui','spirula-studio-model-fixture=1+lc1'])
            self.assertNotIn('--consented',run.call_args.args[0])

    def test_cloudcompare_is_an_apt_entry_of_the_stereo_players_editors_and_tools(self):
        row=catalogue.entry('cloudcompare')
        self.assertEqual((row['section'],row['kind'],row['package']),('media','apt','cloudcompare'))
        self.assertEqual(row['name'],'CloudCompare')
        version=types.SimpleNamespace(version='2.13.2+git20240821+ds-7+stereo3d1+lc1',origins=[types.SimpleNamespace(origin='Sparky Stereo OS',trusted=True)],downloadable=True)
        cache={'cloudcompare':types.SimpleNamespace(candidate=version)}
        self.assertTrue(action.visible(row,cache,{'bino'}))
        self.assertFalse(action.visible(row,{},{'bino'}))
        with patch.dict(sys.modules,apt=types.SimpleNamespace(Cache=lambda: cache)), patch.object(action.subprocess,'run') as run:
            run.return_value.returncode=0
            action.apt_change(row,'install')
            self.assertEqual(run.call_args.args[0],['/usr/bin/apt-get','-y','--no-remove','--no-allow-unauthenticated','install','cloudcompare=2.13.2+git20240821+ds-7+stereo3d1+lc1'])

    def test_model_viewer_is_an_apt_entry_of_the_stereo_players_editors_and_tools(self):
        row=catalogue.entry('stereo-model-viewer')
        self.assertEqual((row['section'],row['kind'],row['package']),('media','apt','sparky-stereo-model-viewer'))
        self.assertEqual(row['name'],'Stereo Model Viewer')
        version=types.SimpleNamespace(version='0.1.0+lc1',origins=[types.SimpleNamespace(origin='Sparky Stereo OS',trusted=True)],downloadable=True)
        cache={'sparky-stereo-model-viewer':types.SimpleNamespace(candidate=version)}
        self.assertTrue(action.visible(row,cache,{'bino'}))
        self.assertFalse(action.visible(row,{},{'bino'}))
        with patch.dict(sys.modules,apt=types.SimpleNamespace(Cache=lambda: cache)), patch.object(action.subprocess,'run') as run:
            run.return_value.returncode=0
            action.apt_change(row,'install')
            self.assertEqual(run.call_args.args[0],['/usr/bin/apt-get','-y','--no-remove','--no-allow-unauthenticated','install','sparky-stereo-model-viewer=0.1.0+lc1'])

    def test_stereo_werkkzeug_is_an_apt_entry_of_the_stereo_players_editors_and_tools(self):
        # row 1012: procedural textures made with AI partners, beside the editors of stereo content; apt's sizes and the
        # sentence of what it is for are said before the install, in the ten languages
        row=catalogue.entry('stereo-werkkzeug')
        self.assertEqual((row['section'],row['kind'],row['package']),('media','apt','stereo-werkkzeug'))
        self.assertEqual(row['name'],'Stereo Werkkzeug')
        self.assertTrue(row['sizes'])
        for lang in ('en','pl','pt_BR','fr','de','es','ja','ko','zh_CN','zh_TW'):
            said=json.loads((SOURCE/'lang'/(lang+'.json')).read_text())[row['note']]
            self.assertIn('Farbrausch',said,lang)
            self.assertIn('3D',said,lang)
        version=types.SimpleNamespace(version='0.9-1+lc1',origins=[types.SimpleNamespace(origin='Sparky Stereo OS',trusted=True)],downloadable=True)
        cache={'stereo-werkkzeug':types.SimpleNamespace(candidate=version)}
        self.assertTrue(action.visible(row,cache,{'bino'}))
        self.assertFalse(action.visible(row,{},{'bino'}))
        # with its sizes said, the action takes apt's download-only step first, then the install (as DisplayCAL's)
        ran=[]

        def popen(command,**kwargs):
            ran.append(command)
            return types.SimpleNamespace(returncode=0,stdout=iter(()),wait=lambda: 0)
        with patch.dict(sys.modules,apt=types.SimpleNamespace(Cache=lambda: cache)), patch.object(action,'only_ours',return_value=set()), \
                patch.object(action,'held'), patch.object(action.subprocess,'Popen',side_effect=popen):
            action.apt_change(row,'install')
        self.assertEqual(ran,[['/usr/bin/apt-get','--download-only','-y','--no-remove','--no-allow-unauthenticated','install','stereo-werkkzeug=0.9-1+lc1'],
                              ['/usr/bin/apt-get','-y','--no-remove','--no-allow-unauthenticated','install','stereo-werkkzeug=0.9-1+lc1']])

    def test_stereo_werkkzeug_card_links_its_guide_in_the_page_language(self):
        # row 1012, continuation 2: the card links the program's guide in the person's language; a language the guide
        # is not written in gets the English guide, and the link says it is English
        spec = importlib.util.spec_from_loader('page', importlib.machinery.SourceFileLoader('page', str(SOURCE/'appcenter')))
        page = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(page)
        zram = dict(installed=False,title='zram',description='',state='absent',restart='',error='',button='Install')
        states = {row['id']:dict(installed=False,error='',visible=True) for row in catalogue.entries()}
        base = 'https://github.com/Sparky-OS/sparky-stereo-os/blob/main/docs/guides/stereo-werkkzeug.'
        for env, tag, label in (('pt_BR.UTF-8','pt-BR','Ler o guia'), ('en_US.UTF-8','en','Read the guide'), ('es_AR.UTF-8','es','Leer la guía'),
                                ('zh_TW.UTF-8','zh-TW','閱讀指南'), ('it_IT.UTF-8','en','Read the guide (in English)')):
            results = [subprocess.CompletedProcess([],0,json.dumps(zram)),subprocess.CompletedProcess([],0,json.dumps(states))]
            with patch.dict(os.environ,{'LANG':env,'LANGUAGE':'','LC_ALL':'','LC_MESSAGES':''}), patch.object(page.subprocess,'run',side_effect=results):
                html = page.render()
            card = html[html.index('id="entry-stereo-werkkzeug"'):]
            card = card[:card.index('</article>')]
            self.assertIn(f'<a href="{base}{tag}.md">{label}</a>',card,env)
            if env.startswith('es_AR'):
                # the country's own file (SparkyLinux's es_AR) lacks the edition's sentence: it is said in Spanish, not English
                self.assertIn('texturas procedurales',card.lower(),card)
        # control: an entry without a guide shows no guide link
        results = [subprocess.CompletedProcess([],0,json.dumps(zram)),subprocess.CompletedProcess([],0,json.dumps(states))]
        with patch.object(page.subprocess,'run',side_effect=results):
            html = page.render()
        card = html[html.index('id="entry-blender"'):] if 'id="entry-blender"' in html else html[html.index('id="entry-bino"'):]
        self.assertNotIn('class="guide"',card[:card.index('</article>')])

    def test_visibility_follows_archive_and_edition_policy(self):
        cache={'simple-scan':types.SimpleNamespace(candidate=types.SimpleNamespace(downloadable=True))}
        self.assertTrue(action.visible(catalogue.entry('simple-scan'),cache,{'bino'}))
        self.assertFalse(action.visible(catalogue.entry('openrv'),cache,{'bino'}))
        self.assertTrue(action.visible(catalogue.entry('bino'),cache,{'bino'}))
        cache['simple-scan'].candidate.downloadable=False
        self.assertFalse(action.visible(catalogue.entry('simple-scan'),cache,{'bino'}))

    def test_absent_edition_candidate(self):
        with patch.dict(sys.modules,apt=types.SimpleNamespace(Cache=lambda:{})), patch.object(action.subprocess,'run') as run:
            with self.assertRaises(RuntimeError): action.apt_change(catalogue.entry('bino'),'install')
            run.assert_not_called()

    def test_remove_does_not_require_available_archive(self):
        with patch.object(action.subprocess,'run') as run:
            action.apt_change(catalogue.entry('bino'),'remove')
            self.assertEqual(run.call_args.args[0],['/usr/bin/apt-get','-y','remove','bino'])

    def test_flatpak_never_creates_remote(self):
        # the entry's own tool (flatpak) is the subject of tests/tools.py; here it is present
        tools_present = patch.object(action.tools,'ensure')
        tools_present.start()
        self.addCleanup(tools_present.stop)
        with patch.object(action.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'','')) as run:
            with self.assertRaisesRegex(RuntimeError,'Flathub'): action.flatpak_change(catalogue.entry('slimevr'),'install')
            self.assertEqual(run.call_count,1)
        with patch.object(action.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'flathub\n','')) as run:
            action.flatpak_change(catalogue.entry('slimevr'),'install')
            self.assertEqual(run.call_args.args[0],['/usr/bin/flatpak','install','--system','--noninteractive','flathub','dev.slimevr.SlimeVR'])

    def test_second_credited_download(self):
        import mainpages
        from io import StringIO
        payload = b'new example'
        row = dict(id='second-example', kind='download', section='media', page='graphics-editors.html',
                   name='Second example', version='2', filename='other.ply', url='https://example.org/other.ply',
                   documentation='https://example.org/credit', author='A & B', licence='CC0',
                   licence_url='https://example.org/licence', size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        rows = catalogue.entries() + [row]
        with patch.object(catalogue, 'entries', return_value=rows):
            self.assertEqual(mainpages.request('aptus://graedi_second-example'), (row, None))
            self.assertEqual(mainpages.request('aptus://debinst_second-example'), (row, 'install'))
            self.assertEqual(catalogue.route('aptus://stereo_entry_second-example_install')[1:], [row['id'], 'install'])
        reader = common.install_downloads()
        with patch.object(mainpages, 'BASE', SOURCE), patch.object(mainpages, 'problem_text', return_value=''), \
             patch.object(mainpages, 'apt_state', return_value={'installed': False}), \
             patch.object(reader, 'metered', return_value=('yes', 'yes')), patch.object(reader, 'declaring', return_value=({}, None)), \
             patch.object(action, 'announce_setting', return_value='metered'), patch('sys.stdout', new_callable=StringIO) as said:
            page = mainpages.render(row)
            action.announce(row, None)
            notes = action.downloads_note({}, {row['id']: False}, [row])
        self.assertEqual(notes[row['id']]['downloads'][0]['size'], len(payload))
        self.assertIn('A & B', said.getvalue())
        self.assertIn('11 B', said.getvalue())
        for fact in ('A &amp; B', 'CC0', row['documentation'], row['licence_url'], '11 B'):
            self.assertIn(fact, page.split('aptus://debinst_second-example')[0])
        self.assertIn('aptus://debinst_second-example', page)

        def transfer(command, **kwargs):
            self.assertIn('--max-filesize', command)
            Path(command[command.index('--output')+1]).write_bytes(payload)

        with tempfile.TemporaryDirectory() as tmp, patch.object(action, 'DOWNLOADS', Path(tmp)):
            catalogue.download_records([row], Path(tmp))
            record = json.loads((Path(tmp) / 'second-example.json').read_text())
            self.assertEqual(record['path'], str(catalogue.DOWNLOADS / row['filename']))
            for field in ('author', 'licence', 'size', 'sha256'):
                self.assertEqual(record[field], row[field])
            with patch.object(action.subprocess, 'run', side_effect=transfer):
                action.download(row, 'install')
                self.assertTrue(action.installed(row))
                for bad in (dict(row, size=12), dict(row, sha256='0'*64)):
                    with self.assertRaisesRegex(RuntimeError, 'SHA-256'):
                        action.download(bad, 'install')
                    self.assertTrue(action.installed(row))
            with patch.object(action.subprocess, 'run', side_effect=subprocess.CalledProcessError(6, 'curl')):
                with self.assertRaisesRegex(RuntimeError, 'Cannot reach'):
                    action.download(row, 'install')
            action.download(row, 'remove')
            self.assertFalse(action.installed(row))

    def test_checksum_refusal_and_download_removal(self):
        row=dict(catalogue.entry('slimevr-driver'))
        row['sha256']=hashlib.sha256(b'verified').hexdigest()
        with tempfile.TemporaryDirectory() as tmp, patch.object(action,'DOWNLOADS',Path(tmp)):
            def download(command,**kwargs):
                Path(command[command.index('--output')+1]).write_bytes(b'tampered')
            with patch.object(action.subprocess,'run',side_effect=download):
                with self.assertRaisesRegex(RuntimeError,'SHA-256'): action.download(row,'install')
                self.assertEqual(list(Path(tmp).iterdir()),[])
            def download_good(command,**kwargs):
                Path(command[command.index('--output')+1]).write_bytes(b'verified')
            with patch.object(action.subprocess,'run',side_effect=download_good): action.download(row,'install')
            self.assertTrue(action.installed(row))
            # A failed refresh must retain the already verified file.
            with patch.object(action.subprocess,'run',side_effect=download):
                with self.assertRaises(RuntimeError): action.download(row,'install')
            self.assertTrue(action.installed(row))
            action.download(row,'remove')
            self.assertFalse(action.installed(row))

    def test_download_failure_has_visible_repair(self):
        spec = importlib.util.spec_from_loader('page', importlib.machinery.SourceFileLoader('page', str(SOURCE/'appcenter')))
        page = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(page)
        zram = dict(installed=False,title='zram',description='',state='absent',restart='',error='',button='Install')
        states = {row['id']:dict(installed=False,error='',visible=True) for row in catalogue.entries()}
        states['slimevr-driver']['error']='SHA-256 mismatch'
        states['openrv']['visible']=False
        states['xstudio']['visible']=False
        results = [subprocess.CompletedProcess([],0,json.dumps(zram)),subprocess.CompletedProcess([],0,json.dumps(states))]
        with patch.object(page.subprocess,'run',side_effect=results):
            html = page.render()
        self.assertIn('aptus://stereo_entry_slimevr-driver_repair',html)
        self.assertIn('SHA-256 mismatch',html)
        self.assertNotIn('entry-openrv',html)
        self.assertNotIn('entry-xstudio',html)
        sections = ['stereo-emulation','stereo-media','stereo-vr','stereo-vpn','stereo-tools','stereo-drivers','stereo-system','pawel-categories']
        self.assertEqual(sorted(sections,key=lambda name:html.index('id="'+name+'"')),sections)

    def test_entry_with_companions_installs_and_removes_them_together(self):
        row=catalogue.entry('syncthing')
        self.assertEqual(row['also'],['syncthingtray-kde-plasma'])
        version=types.SimpleNamespace(version='1.29.5~ds1-5',origins=[types.SimpleNamespace(origin='Debian',trusted=True)])
        with patch.dict(sys.modules,apt=types.SimpleNamespace(Cache=lambda: {'syncthing':types.SimpleNamespace(candidate=version)})), patch.object(action.subprocess,'run') as run:
            action.apt_change(row,'install')
            self.assertEqual(run.call_args.args[0],['/usr/bin/apt-get','-y','--no-remove','--no-allow-unauthenticated','install','syncthing=1.29.5~ds1-5','syncthingtray-kde-plasma'])
        with patch.object(action.subprocess,'run') as run:
            action.apt_change(row,'remove')
            self.assertEqual(run.call_args.args[0],['/usr/bin/apt-get','-y','remove','syncthing','syncthingtray-kde-plasma'])
        # control: an entry without companions keeps the one-package command
        with patch.object(action.subprocess,'run') as run:
            action.apt_change(catalogue.entry('keepassxc'),'remove')
            self.assertEqual(run.call_args.args[0],['/usr/bin/apt-get','-y','remove','keepassxc'])

    def test_entry_is_visible_only_when_all_its_packages_are_offered(self):
        ok=types.SimpleNamespace(candidate=types.SimpleNamespace(downloadable=True))
        no=types.SimpleNamespace(candidate=types.SimpleNamespace(downloadable=False))
        row=catalogue.entry('syncthing')
        self.assertTrue(action.visible(row,{'syncthing':ok,'syncthingtray-kde-plasma':ok},set()))
        self.assertFalse(action.visible(row,{'syncthing':ok,'syncthingtray-kde-plasma':no},set()))
        self.assertFalse(action.visible(row,{'syncthing':ok},set()))
        self.assertFalse(action.visible(catalogue.entry('hplip'),{},set()))

    def test_vpn_section_offers_the_plain_plugins_only(self):
        vpn=[row for row in catalogue.entries() if row['section']=='vpn']
        self.assertGreaterEqual(len(vpn),6)
        for row in vpn:
            self.assertRegex(row['package'],r'^network-manager-[a-z0-9]+$')
            self.assertNotIn('gnome',row['package'])
        self.assertNotIn('network-manager-vpnc-gnome',[row.get('package') for row in catalogue.entries()])

    def test_catalogue_shape_and_section_titles_in_every_language(self):
        rows=catalogue.entries()
        self.assertEqual(len({row['id'] for row in rows}),len(rows))
        for row in rows:
            # the five sections of the stereo page, and 'main': Paweł's pages' own entries (Vinci, KamLynk), ORDER 553 (0.1.8)
            self.assertIn(row['section'],('emulation','media','vr','vpn','tools','main'))
            self.assertIn(row['kind'],('apt','flatpak','download','appimage','store','tree'))   # tree: a maker's prebuilt program fetched from the maker, SenseCom 0.1.19 (ORDER 40); appimage: Vinci and KamLynk, 0.1.7 (ORDER 553); store: a link to a vendor's store page, 0.1.15 (ORDER 10)
            if 'also' in row:
                self.assertEqual(row['kind'],'apt')
                self.assertTrue(all(isinstance(name,str) and name for name in row['also']))
        for path in sorted((SOURCE/'lang').glob('*.json')):
            titles=json.loads(path.read_text())
            for key in ('vpn','tools'):
                self.assertTrue(titles.get(key),path.name+' lacks '+key)
        for code in ('en','pl','pt_BR','fr','de','ja','ko','zh_CN','zh_TW'):
            self.assertTrue((SOURCE/'lang'/(code+'.json')).is_file(),code)

    def test_zram_does_not_show_another_entry_failure(self):
        spec = importlib.util.spec_from_loader('zram_status', importlib.machinery.SourceFileLoader('zram_status', str(SOURCE/'actions/zram')))
        zram = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(zram)
        records=[dict(key='slimevr-driver',text='checksum failure',output='SHA-256')]
        results=[subprocess.CompletedProcess([],1,''),subprocess.CompletedProcess([],0,''),
                 subprocess.CompletedProcess([],0,json.dumps(records))]
        with patch.object(zram.subprocess,'run',side_effect=results), patch.object(zram,'active',return_value=False):
            self.assertEqual(zram.status()['error'],'')


    def test_install_time_download_notice(self):
        """A package an entry brings along declares a download: the note has its size and source, on a metered connection only."""
        reader = common.install_downloads()
        declared = {'flightgear-data-installer': {'size': 1883333376, 'source': 'https://sourceforge.net/x/download', 'version': '2024.1.5-1'}}
        cache = {'flightgear': object(), 'bino': object()}
        row = {'id': 'flightgear', 'kind': 'apt', 'package': 'flightgear'}
        def notes(state, present=False, brings=('flightgear-data-installer',), installed=None, found=None, rows=None):
            with patch.object(reader, 'metered', return_value=state), patch.object(action, 'announce_setting', return_value='metered'), \
                 patch.object(reader, 'declaring', return_value=(declared if found is None else found, None)), \
                 patch.object(reader, 'dependants', return_value={'flightgear', 'flightgear-data-installer'}), \
                 patch.object(reader, 'installed_declaration', return_value=installed), \
                 patch.object(action, 'new_depcache', return_value=None), \
                 patch.object(action, 'brought_in', side_effect=lambda depcache, apt_cache, names, entry: list(brings)):
                return action.downloads_note(cache, {'flightgear': present, 'bino': False}, rows or [row])
        shown = notes(('yes', 'yes'))
        self.assertEqual(list(shown), ['flightgear'])
        self.assertEqual(shown['flightgear']['downloads'][0]['size_text'], '1.75 GiB')
        self.assertEqual(shown['flightgear']['downloads'][0]['source'], 'https://sourceforge.net/x/download')
        self.assertTrue(any('1.75 GiB from https://sourceforge.net/x/download' in line for line in shown['flightgear']['text']))
        self.assertFalse(any('Answer n' in line for line in shown['flightgear']['text']))
        self.assertIn('metered', ' '.join(shown['flightgear']['text']))
        self.assertEqual(notes(('no', 'no')), {})
        self.assertIn('Could not tell', ' '.join(notes(('unknown', 'NetworkManager did not answer'))['flightgear']['text']))
        self.assertEqual(notes(('yes', 'yes'), present=True), {})
        self.assertEqual(notes(('yes', 'yes'), brings=()), {})
        self.assertEqual(notes(('yes', 'yes'), found={}), {})
        # an entry that cannot bring a declaring package in is never resolved
        self.assertEqual(notes(('yes', 'yes'), rows=[{'id': 'bino', 'kind': 'apt', 'package': 'bino'}]), {})
        # a package whose installed version declares the same download keeps its data
        self.assertEqual(notes(('yes', 'yes'), installed={'size': 1883333376, 'source': 'https://sourceforge.net/x/download'}), {})
        self.assertEqual(list(notes(('yes', 'yes'), installed={'size': 1, 'source': 'https://old'})), ['flightgear'])
        said = notes(('yes', 'yes'), found={'flightgear-data-installer': ValueError('Sparky-Install-Download-Size is "many", not a number of bytes')})
        self.assertIn('could not be checked', said['flightgear']['error'])
        self.assertIn('flightgear-data-installer', said['flightgear']['error'])

    def test_page_shows_the_note_beside_the_entry(self):
        spec = importlib.util.spec_from_loader('page2', importlib.machinery.SourceFileLoader('page2', str(SOURCE/'appcenter')))
        page = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(page)
        zram = dict(installed=False,title='zram',description='',state='absent',restart='',error='',button='Install')
        states = {row['id']:dict(installed=False,error='',visible=True,download=None) for row in catalogue.entries()}
        states['flightgear']['download'] = {'state': 'yes', 'downloads': [], 'text': ['This connection is metered (NetworkManager says: yes).',
            'These packages download more data while they are installed:', '  flightgear-data-installer: 1.75 GiB from https://sourceforge.net/x/download']}
        results = [subprocess.CompletedProcess([],0,json.dumps(zram)),subprocess.CompletedProcess([],0,json.dumps(states))]
        with patch.object(page.subprocess,'run',side_effect=results):
            html = page.render()
        card = html[html.index('id="entry-flightgear"'):]
        card = card[:card.index('</article>')]
        self.assertIn('1.75 GiB from https://sourceforge.net/x/download', card)
        self.assertIn('class="download"', card)
        self.assertNotIn('class="download"', html[html.index('id="entry-bino"'):html.index('id="entry-bino"') + 400])

    def test_catalogues(self):
        english=json.loads((SOURCE/'lang/en.json').read_text())
        import string
        def fields(s): return sorted(x[1] for x in string.Formatter().parse(s) if x[1])
        # The ten languages the edition requires hold every key of English. The eleven older page languages (Paweł's list) hold
        # the sentences of the older versions; a key they lack is read in English (common.messages), and none holds a key English lacks.
        # ORDER 565 and 575 added sentences "in the ten languages" (CHANGELOG 0.1.9, 0.1.10).
        required={'en','pl','pt_BR','fr','de','es','ja','ko','zh_CN','zh_TW'}
        self.assertEqual(required-{path.stem for path in (SOURCE/'lang').glob('*.json')},set())
        for path in (SOURCE/'lang').glob('*.json'):
            texts=json.loads(path.read_text())
            if path.stem in required:
                self.assertEqual(set(texts),set(english),path.name)
            else:
                self.assertEqual(set(texts)-set(english),set(),path.name)
            for key in texts:
                self.assertEqual(fields(texts[key]),fields(english[key]),(path.name,key))
                self.assertEqual(texts[key].count('%s'),english[key].count('%s'),(path.name,key))
            self.assertIn('LOCAL91=',path.with_suffix('').read_text())

class GeneratedPolicy(unittest.TestCase):
    def test_installed_pin_records_and_architectures(self):
        try:
            import apt_pkg
        except ImportError:
            self.fail('python3-apt is not installed: the package Depends on it, run these tests where it is (a container)')
        apt_pkg.init_config()
        native=apt_pkg.config.find('APT::Architecture')
        other='arm64' if native!='arm64' else 'amd64'
        with tempfile.TemporaryDirectory() as tmp:
            policy=Path(tmp)/'only-ours'
            policy.write_text(f'Package: bino:{native} foreign:{other} global:any plain\nPin: release o=Debian\nPin-Priority: -1\n\nPackage: carried:any\nPin: release o=Sparky Stereo OS\nPin-Priority: 400\n')
            with patch.object(action,'ONLY_OURS',policy):
                self.assertEqual(action.only_ours(),{'bino','global','plain'})
            policy.unlink()
            with patch.object(action,'ONLY_OURS',policy):
                with self.assertRaises(FileNotFoundError): action.only_ours()

if __name__=='__main__': unittest.main()

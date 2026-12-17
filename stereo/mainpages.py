# SPDX-FileCopyrightText: 2026 Daniel Campos Ramos
# SPDX-License-Identifier: GPL-3.0-or-later
"""Localized vendor entries reached from the same main pages and protocol keys."""
import html
import json
import os
from pathlib import Path
import signal
import re
import subprocess
import tempfile
from common import BASE, PACKAGE, messages, language, install_downloads, problem_records
from catalogue import main_entries, entry, credited_download, download_details
import appimage
import tools
import vendortree
import storelink


def request(uri):
    for row in main_entries():
        if uri == f'aptus://{row["key"]}_{row["id"]}':
            return row, None
        for prefix, action in (('debinst', 'install'), ('debrein', 'reinstall'), ('debremo', 'remove')):
            if uri == f'aptus://{prefix}_{row["id"]}':
                return row, action
    match=re.fullmatch(r'aptus://(graedi|debinst|debrein|debremo)_([a-z0-9][a-z0-9-]*)',uri)
    if match:
        try:row=entry(match[2])
        except StopIteration:return None
        if row.get('model_profile') or row['id'] == 'spirula-studio' or credited_download(row):
            return row,dict(graedi=None,debinst='install',debrein='reinstall',debremo='remove')[match[1]]
    return None


def problem_text(owner, key):
    """The sentences the one engine keeps for OWNER's problem KEY (all of OWNER's when KEY is None), in the person's language."""
    records = problem_records(owner)
    return '\n'.join(record.get('text', record.get('text_en', '')) + '\n' + record.get('output', '')
                     for record in records if key is None or record['key'] == key)


def apt_state(row):
    """What the action says about an apt entry without the cost of the whole page: installed, the tools and the install-time
    download of its package (sizes said first), or the reason they cannot be read."""
    result = subprocess.run([str(BASE / 'actions/entry'), 'status', row['id']], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip() or 'actions/entry status: %d' % result.returncode)
    return json.loads(result.stdout)


def render(row, removed=False):
    text, main, e = messages(), BASE / 'main', html.escape
    if row.get('model_profile') or row['id'] == 'spirula-studio':
        from packagepages import render as native_render
        return native_render(row)
    if row['kind'] == 'apt':
        return render_apt(row, text, main, e)
    if row['kind'] == 'store':
        return render_store(row, text, main, e)
    if row['kind'] == 'maker':
        return render_maker(row, text, main, e, removed)
    if row['kind'] == 'signed-deb':
        return render_signed_deb(row, text, main, e)
    # a maker's tree (Betterbird's archive, ORDER 70) is installed when every pinned file is in place, as on the stereo pages
    download = credited_download(row)
    if download:
        selected = apt_state(row)['installed']
    else:
        selected = vendortree.installed(row) if row['kind'] == 'tree' else appimage.installed(row)
    errors = problem_text(PACKAGE, row['id'])
    reader = install_downloads()
    import apt_pkg
    apt_pkg.init_config()
    mode, problem = reader.announce_mode(apt_pkg.config.find(reader.OPTION, ''))
    if problem:
        raise RuntimeError(problem)
    # the tools this entry brings, with apt's sizes, said before the person installs; a tool that cannot be installed is said too
    downloads, needs = [dict(package=row['name'], version=row['version'], size=row['size'], source=row['url'])], ''
    if not selected:
        try:
            found = tools.plan(row)
        except tools.Refused as error:
            found, errors = None, '\n'.join(filter(None, [errors, str(error)]))
        if found:
            downloads.append(tools.download(found))
            needs = ''.join('<p class="tools">' + e(line) + '</p>' for line in tools.lines(row, found))
    notice = reader.assess(downloads, mode, 'asked')
    lines = ''.join('<p>' + e(line) + '</p>' for line in notice['text'][:-1]) if notice['announce'] else ''
    # the pin said before the download: the maker's archive, its checksum, the unpacked size, the licence
    facts = '<p>' + e(vendortree.facts(row)) + '</p>' if row['kind'] == 'tree' and not selected else ''
    if download:
        note = f'<p>{e(text[row["note"]])}</p>' if row.get('note') else ''
        operation, label = ('debremo', 'remove') if selected else ('debinst', 'download')
        button = f'<a class="buttonmenu" href="aptus://{operation}_{row["id"]}">{e(text[label])}</a>'
        return in_page(row, text, main, e, f'<p><b>{e(row["name"])}</b></p>' + download_details(row, text) + note + needs
                       + f'<p>{e(errors)}</p>' + ('' if selected else lines) + f'<p>{button}</p>')
    status = text['installed' if selected else 'absent']
    operation, label = ('debremo', 'remove') if selected else ('debinst', 'install')
    buttons = f'<a class="buttonmenu" href="aptus://{operation}_{row["id"]}">{e(text[label])}</a>'
    if selected:
        buttons += f' <a class="buttonmenu" href="aptus://debrein_{row["id"]}">{e(text["reinstall"])}</a>'
    removal = ''
    if 'removal_note' in row:
        note = vendortree.removal_message(row, text) if removed and not selected else text[row['removal_note']]
        removal = f'<p>{e(note)}</p>'
    return in_page(row, text, main, e, f'''<p><b>{e(row['name'])}</b></p><p>{e(text[row['id'] + '_note'])}</p>{removal}
<p>{e(row.get('author', 'Dionatan Simioni'))} · {e(row['version'])}</p>
<p>{e(text['download_size'])}: {row['size']:,} B</p>{facts}{needs}
<p>{e(status)}</p>
<div style="color:#9a1818;white-space:pre-wrap">{e(errors)}</div>{lines}<p>{buttons}</p>''')


def in_page(row, text, main, e, card):
    """Retain the main page's header, navigation, language script, style and footer around the entry's card."""
    page = (main / row['page']).read_text()
    table = re.search(r'<table\b[^>]*>', page)
    if table is None or '</table>' not in page[table.end():]:
        raise RuntimeError(text['appimage_payload'])
    before = page[:table.start()]
    after = page[page.index('</table>', table.end()) + len('</table>'):]
    return before.replace('<head>', '<head><meta charset="utf-8"><base href="' + main.as_uri() + '/">') + card + after


def handle(row, operation):
    removed = False
    if operation:
        command = [str(BASE / 'actions/entry'), row['id'], operation]
        if os.geteuid() != 0:
            command.insert(0, '/usr/bin/pkexec')
        result = subprocess.run(command, capture_output=True, text=True)
        removed = operation == 'remove' and not result.returncode and 'removal_note' in row
        if result.returncode:
            records = problem_records()
            if not any(record.get('key') == row['id'] for record in records):
                raise RuntimeError(result.stderr.strip() or result.stdout.strip() or
                                   str(subprocess.CalledProcessError(result.returncode, command)))
    if os.environ.get('YAD_PID', '').isdigit():
        replace_window([str(BASE / 'main-entry'), row['id']] + (['--removed'] if removed else []))
        return
    show(row, removed)


def replace_window(command):
    child_env = dict(os.environ)
    child_env.pop('YAD_PID', None)
    subprocess.Popen(command, env=child_env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    if os.environ.get('YAD_PID', '').isdigit():
        os.kill(int(os.environ['YAD_PID']), signal.SIGUSR1)


def show(row, removed=False):
    with tempfile.TemporaryDirectory(prefix='aptus-main-entry-') as directory:
        page = Path(directory) / 'index.html'
        page.write_text(render(row, removed))
        code = {'pt_BR': 'pt'}.get(language(), language())
        if not (BASE / 'main/lang/main' / (code + '.js')).exists():
            code = 'en'
        subprocess.run(['yad', '--html', '--browser', '--width=900', '--height=780',
                        '--title=APTus AppCenter', '--uri=' + page.as_uri(), '--user-agent=' + code,
                        '--uri-handler=' + str(BASE / 'handler')])


def render_apt(row, text, main, e):
    """An entry that installs a package of the edition: what it brings is said before the button, with apt's sizes and the
    package's own install-time download (its size and where it comes from), then the metered notice when the setting asks for it."""
    state = apt_state(row)
    selected = state['installed']
    errors = '\n'.join(filter(None, [problem_text(PACKAGE, row['id']), problem_text(row['package'], None)]))
    lines = ''
    if not selected:
        if state.get('tools') and state['tools'].get('error'):
            errors = '\n'.join(filter(None, [errors, state['tools']['error']]))
        elif state.get('tools'):
            lines += ''.join('<p class="tools">' + e(line) + '</p>' for line in state['tools']['text'])
        note = state.get('download')
        if note and note.get('error'):
            errors = '\n'.join(filter(None, [errors, note['error']]))
        elif note:
            lines += ''.join('<p>' + e(line) + '</p>' for line in note['text'])
        elif state.get('declared'):
            lines += ''.join('<p>' + e(line) + '</p>' for line in state['declared'])
    # the pin said before the download: the maker's archive, its checksum, the unpacked size, the licence
    facts = '<p>' + e(vendortree.facts(row)) + '</p>' if row['kind'] == 'tree' and not selected else ''
    operation, label = ('debremo', 'remove') if selected else ('debinst', 'install')
    buttons = f'<a class="buttonmenu" href="aptus://{operation}_{row["id"]}">{e(text[label])}</a>'
    return in_page(row, text, main, e, f'''<p><b>{e(row['name'])}</b></p><p>{e(text[row['id'] + '_note'])}</p>
<p>{e(row.get('author', ''))}</p>{lines}
<p>{e(text['installed' if selected else 'absent'])}</p>
<div style="color:#9a1818;white-space:pre-wrap">{e(errors)}</div><p>{buttons}</p>''')


def render_maker(row, text, main, e, removed=False):
    """A tool whose maker releases often and updates itself (makers.py): what it is, who makes it, its licence and the account
    it needs; that it is installed for this person alone, where the maker's installer puts it, and how it updates; what is
    verified; then, read from the maker just now, the release and its size, the tools and the metered notice. Installed: the
    version as the tool itself reports it, and Uninstall. Nothing on the card names a version or size of ours."""
    import makers
    user = makers.person()
    if user is None:
        return in_page(row, text, main, e, f'<p><b>{e(row["name"])}</b></p><p>{e(text["maker_no_person"].format(name=row["name"]))}</p>')
    reported = makers.installed(row, user)
    errors = problem_text(PACKAGE, row['id'])
    facts, lines, needs, newer = '', '', '', ''
    # a program with a yearly edition (the Receita's) asks, while installed, whether the Receita now offers a year the person lacks
    if reported is None or row['maker'] == 'receita':
        try:
            release = makers.resolve(row, user)
            if reported is not None and not makers.MAKERS['receita'](Path(user.pw_dir), row).newer(release):
                release = None
        except makers.Refused as error:
            # the same sentence the engine already keeps for the last attempt is said once
            release, errors = None, errors if str(error) in errors else '\n'.join(filter(None, [errors, str(error)]))
        downloads = []
        if release:
            facts = '<p>' + e(makers.size_text(release)) + '</p>'
            if release.get('uncounted'):
                facts += '<p>' + e(text['maker_npm_uncounted'].format(names=', '.join(release['uncounted']))) + '</p>'
            downloads.append(dict(package=row['name'], version=release['version'], size=release['size'], source=release['source']))
        try:
            found = tools.plan(row)
        except tools.Refused as error:
            found, errors = None, errors if str(error) in errors else '\n'.join(filter(None, [errors, str(error)]))
        if found:
            downloads.append(tools.download(found))
            needs = ''.join('<p class="tools">' + e(line) + '</p>' for line in tools.lines(row, found))
        if downloads:
            reader = install_downloads()
            import apt_pkg
            apt_pkg.init_config()
            mode, problem = reader.announce_mode(apt_pkg.config.find(reader.OPTION, ''))
            if problem:
                raise RuntimeError(problem)
            notice = reader.assess(downloads, mode, 'asked')
            lines = ''.join('<p>' + e(line) + '</p>' for line in notice['text'][:-1]) if notice['announce'] else ''
    status = text['maker_installed_status'].format(version=reported) if reported else text['absent']
    removal = ''
    if 'removal_note' in row:
        removal = f'<p>{e(text["tree_removed"].format(name=row["name"]) + " " if removed and not reported else "")}{e(text[row["removal_note"]])}</p>'
    operation, label = ('debremo', 'remove') if reported else ('debinst', 'install')
    button = f'<a class="buttonmenu" href="aptus://{operation}_{row["id"]}">{e(text[label])}</a>'
    if reported and facts:
        newer = '<p>' + e(text['receita_newer'].format(name=row['name'])) + '</p>'
        button = f'<a class="buttonmenu" href="aptus://debinst_{row["id"]}">{e(text["install"])}</a> ' + button
    # a harness's own facts: its preview state, the window it serves on this computer, what leaves the computer
    notes = ''.join(f'<p>{e(text[key])}</p>' for key in row.get('notes', []))
    other = makers.shadowed(row)
    if other:
        notes += '<p>' + e(text['maker_command_shadow'].format(command=row['command'], path=other, name=row['name'])) + '</p>'
    return in_page(row, text, main, e, f'''<p><b>{e(row['name'])}</b></p><p>{e(text[row['note']])}</p>{notes}
<p>{e(text[row.get('how', 'maker_how')].format(name=row['name'], maker=row['author'], place=makers.place(row, user)))} {e(text[row['update_note']])}</p>
<p>{e(text[row['verify_note']])}</p>{removal}
<p>{e(row['author'])} · {e(text[row['licence']['note']] if 'note' in row['licence'] else row['licence']['name'])}</p>{facts}{needs}
<p>{e(status)}</p>{newer}
<div style="color:#9a1818;white-space:pre-wrap">{e(errors)}</div>{lines}<p>{button}</p>''')


def render_signed_deb(row, text, main, e):
    """A program whose maker publishes a signed Debian package (signeddeb.py): what it is, who makes it, its licence, that the
    package is installed for the whole computer with apt, what is verified; then, read from the maker just now, the release and
    its size, the tools and the metered notice. Installed: its version and Uninstall (and Install again, which reads the maker's
    current release). Nothing on the card names a version or size of ours."""
    import makers
    import signeddeb
    version = signeddeb.installed_version(row)
    errors = problem_text(PACKAGE, row['id'])
    facts, lines, needs = '', '', ''
    try:
        release = signeddeb.resolve(row, signeddeb.reader_account())
    except makers.Refused as error:
        release, errors = None, errors if str(error) in errors else '\n'.join(filter(None, [errors, str(error)]))
    downloads = []
    if release:
        facts = '<p>' + e(makers.size_text(release)) + '</p>'
        downloads.append(dict(package=row['name'], version=release['version'], size=release['size'], source=release['source']))
    if version is None:
        try:
            found = tools.plan(row)
        except tools.Refused as error:
            found, errors = None, errors if str(error) in errors else '\n'.join(filter(None, [errors, str(error)]))
        if found:
            downloads.append(tools.download(found))
            needs = ''.join('<p class="tools">' + e(line) + '</p>' for line in tools.lines(row, found))
    if downloads:
        reader = install_downloads()
        import apt_pkg
        apt_pkg.init_config()
        mode, problem = reader.announce_mode(apt_pkg.config.find(reader.OPTION, ''))
        if problem:
            raise RuntimeError(problem)
        notice = reader.assess(downloads, mode, 'asked')
        lines = ''.join('<p>' + e(line) + '</p>' for line in notice['text'][:-1]) if notice['announce'] else ''
    status = text['maker_installed_status'].format(version=version) if version else text['absent']
    # Install (or Install again, which reads the maker's current release) only while the release could be read: a card with no size
    # to say has no button that would download it
    button = ''
    if release:
        button = f'<a class="buttonmenu" href="aptus://debinst_{row["id"]}">{e(text["reinstall" if version else "install"])}</a>'
    if version:
        button += f' <a class="buttonmenu" href="aptus://debremo_{row["id"]}">{e(text["remove"])}</a>'
    notes = ''.join(f'<p>{e(text[key])}</p>' for key in row.get('notes', []))
    return in_page(row, text, main, e, f'''<p><b>{e(row['name'])}</b></p><p>{e(text[row['note']])}</p>{notes}
<p>{e(text[row['how']])}</p><p>{e(text[row['verify_note']])}</p><p>{e(text[row['removal_note']])}</p>
<p>{e(row['author'])} · {e(row['licence']['name'])}</p>{facts}{needs}
<p>{e(status)}</p>
<div style="color:#9a1818;white-space:pre-wrap">{e(errors)}</div>{lines}<p>{button}</p>''')


def render_store(row, text, main, e):
    """An entry that is a link to the vendor's store page: what the program is, who makes it, what the button does and what it does not, the
    address as text; the button is an aptus:// address that the handler opens with the person's browser. The page reads nothing from the network."""
    lines = ''.join('<p>' + e(line) + '</p>' for line in storelink.sentences(row, text))
    button = f'<a class="buttonmenu" href="aptus://storeopen_{row["id"]}">{e(text["store_button"].format(store=row["store"]))}</a>'
    return in_page(row, text, main, e, f'''<p><b>{e(row['name'])}</b></p>{lines}<p>{button}</p>''')

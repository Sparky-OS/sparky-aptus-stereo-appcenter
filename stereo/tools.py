# SPDX-FileCopyrightText: 2026 Daniel Ramos (Capitain Jack)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The tools an entry's program needs, brought by the entry's own action when the person installs that entry.

An entry declares them once, as package names ("tools" in its row; an entry kind may declare them for all its entries).
The app center package never depends on them: a system that never installs the entry never gets them.

    plan     what apt would install for the tools that are missing, with apt's own sizes (a simulation, nothing changes);
             it refuses, with apt's reason, when a tool cannot be installed
    lines    the sentences that say it, for the entry's page and the action's output
    download the same plan as a row of the install-time download notice (the metered notice of sparky-stereo-apt's reader)
    ensure   downloads, then installs, the missing tools; a failure is said and stops the entry. A tool that is there
             already is left as it is, except its mark: one apt installed automatically is marked manual while the entry
             is installed, or apt's autoremove could take it from under the program
    release  when the entry is removed: the tools it brought or marked stay, marked as automatically installed again unless
             another installed entry needs them, so apt's own rule decides when they go
"""
import json
import contextlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import time
from common import PACKAGE, messages

APT = '/usr/bin/apt-get'
OPTIONS = ['--no-remove', '--no-install-recommends', '--no-allow-unauthenticated']
RECORDS = Path('/var/lib') / PACKAGE / 'tools'
# what an entry of a kind needs before its own installer can run
KIND_TOOLS = {'flatpak': ['flatpak']}
INST = re.compile(r'^Inst (\S+) (?:\[[^\]]*\] )?\((\S+) (.*?)\s*\[[^\]]+\]\)')
ENV = dict(os.environ, PATH='/usr/sbin:/usr/bin:/sbin:/bin', DEBIAN_FRONTEND='noninteractive')
ENV.pop('PKEXEC_UID', None)


class Refused(RuntimeError):
    """A tool cannot be installed; the text says what failed, why and what to do."""


def declared(row):
    return list(row.get('tools', KIND_TOOLS.get(row['kind'], [])))


def announced(row):
    """What the entry's page and action say apt's sizes for: its declared tools, or, for an entry whose own program brings
    packages (row["sizes"], DisplayCAL: Debian's package and what it depends on), the program's own packages."""
    if declared(row):
        return declared(row)
    return [row['package']] + list(row.get('also', [])) if row.get('sizes') else []


def present(name):
    result = subprocess.run(['/usr/bin/dpkg-query', '-W', '-f=${db:Status-Status}', name], capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr.strip())
    return result.returncode == 0 and result.stdout == 'installed'


def missing(row):
    return [name for name in announced(row) if not present(name)]


def automatic(name):
    result = subprocess.run(['/usr/bin/apt-mark', 'showauto', name], capture_output=True, text=True, check=True, env=ENV)
    return name in result.stdout.split()


def human(count):
    if count >= 1 << 30:
        return '%.2f GiB' % (count / (1 << 30))
    if count >= 1 << 20:
        return '%.1f MiB' % (count / (1 << 20))
    return '%.1f KiB' % (count / 1024)


def sizes(packages):
    """Download size and added disk space of (name, version) pairs, from apt's own records, in bytes."""
    import apt_pkg
    apt_pkg.init()
    cache = apt_pkg.Cache(None)
    download = disk = 0
    for name, wanted in packages:
        base, _, arch = name.partition(':')
        package = cache[base, arch] if arch else cache[base]
        version = next(each for each in package.version_list if each.ver_str == wanted)
        download += version.size
        disk += version.installed_size - (package.current_ver.installed_size if package.current_ver else 0)
    return download, disk


def plan(row):
    """None when the entry needs no tool that is missing. Otherwise what apt would install for the missing ones:
    {tools, packages [(name, version)], download, disk, sources}. Nothing is changed."""
    names = missing(row)
    if not names:
        return None
    # the entry's own program is simulated as its action installs it (with its Recommends); a declared tool without them
    options = [option for option in OPTIONS if option != '--no-install-recommends'] if not declared(row) else OPTIONS
    result = subprocess.run([APT, '-s', *options, 'install', *names], capture_output=True, text=True, env=ENV)
    unavailable = 'tools_unavailable' if declared(row) else 'program_unavailable'
    if result.returncode:
        said = [line[3:].strip().rstrip('.') for line in (result.stderr + result.stdout).splitlines() if line.startswith('E: ')]
        raise Refused(messages()[unavailable].format(name=row['name'], tools=', '.join(names),
                                                     why=('; '.join(said) or 'apt-get: %d' % result.returncode) + '.'))
    packages, sources = [], []
    for line in result.stdout.splitlines():
        found = INST.match(line)
        if not found:
            continue
        packages.append((found.group(1), found.group(2)))
        for origin in found.group(3).split(', '):
            origin = origin.split(':')[0]
            if origin and origin not in sources:
                sources.append(origin)
    absent = [name for name in names if name not in [package.split(':')[0] for package, _ in packages]]
    if absent:
        raise Refused(messages()[unavailable].format(name=row['name'], tools=', '.join(absent),
                                                     why='apt-get -s: ' + ' '.join(result.stdout.split()[-12:]) + '.'))
    download, disk = sizes(packages)
    return {'tools': names, 'packages': packages, 'download': download, 'disk': disk, 'sources': sources}


def lines(row, found):
    """What the person reads before anything starts: the tools, how many packages they bring and apt's sizes."""
    if not found:
        return []
    text = messages()
    if row.get('kind') == 'signed-deb':
        # the checker is fetched to check the maker's signature and is not installed (signeddeb.change)
        return [text['tools_staged'].format(name=row['name'], tools=', '.join(found['tools']), count=len(found['packages']),
                                            source=', '.join(found['sources']) or 'apt', download=human(found['download']))]
    said = [] if not declared(row) else [text['tools_needed'].format(name=row['name'], tools=', '.join(found['tools']))]
    said += [text['tools_sizes'].format(count=len(found['packages']), source=', '.join(found['sources']) or 'apt',
                                       download=human(found['download']), disk=human(max(found['disk'], 0)))]
    if row.get('size'):
        said.append(text['tools_total'].format(name=row['name'], size=human(found['download'] + row['size'])))
    return said


def download(found):
    """The plan as a row of the install-time download notice: one reader, one metered test, the same words."""
    return {'package': ', '.join(found['tools']), 'version': '', 'size': found['download'],
            'source': ', '.join(found['sources']) or 'apt'}


def record(identifier):
    return RECORDS / (identifier + '.json')


def answers_for(identifier):
    """What an installed entry answers for: {'brought': tools its action installed, 'held': tools that were there as
    automatic packages and that it marked manual}."""
    path = record(identifier)
    found = json.loads(path.read_text()) if path.is_file() else {}
    return {kind: list(found.get(kind, [])) for kind in ('brought', 'held')}


def answered_elsewhere(name, identifier):
    """'brought' or 'held' when another entry's record names this tool (that entry installed or marked it, and this one
    needs it too), else None."""
    if not RECORDS.is_dir():
        return None
    for path in sorted(RECORDS.glob('*.json')):
        if path.stem != identifier:
            for kind, names in answers_for(path.stem).items():
                if name in names:
                    return kind
    return None


def fetch(row, found):
    """Fetch the plan through apt's authenticated download-only path without changing package state."""
    if not found:
        return
    fetched = subprocess.run([APT, '-y', '--download-only', *OPTIONS, 'install', *found['tools']], env=ENV)
    if fetched.returncode:
        raise Refused(messages()['tools_download_failed'].format(name=row['name'], tools=', '.join(found['tools']),
                                                                 code=fetched.returncode))


@contextlib.contextmanager
def private_folder(prefix):
    """A folder of root's in the temporary folder, mode 0700, that says which process made it (a killed install leaves it behind:
    remove_leftovers takes it away at the next install)."""
    with tempfile.TemporaryDirectory(prefix=prefix) as folder:
        os.chmod(folder, 0o700)
        Path(folder, '.owner').write_text(str(os.getpid()))
        yield folder


LEFTOVERS = ('aptus-verifier-', 'aptus-signed-deb-')
YOUNG = 60   # seconds: a folder changed less than this long ago may belong to an install that is starting at this moment


def held(folder):
    """Whether a running process holds FOLDER: it made it and is alive, or has its working folder or an open file inside it."""
    try:
        owner = int(Path(folder, '.owner').read_text())
        if Path('/proc', str(owner)).is_dir():
            return True
    except (OSError, ValueError):
        pass
    prefix = str(folder) + '/'
    for process in Path('/proc').glob('[0-9]*'):
        for link in [process / 'cwd', *process.glob('fd/*')]:
            try:
                where = str(link.readlink())
            except OSError:
                continue
            if where == str(folder) or where.startswith(prefix):
                return True
    return False


def remove_leftovers(base=None):
    """A folder of an earlier install that was killed: root's own, not writable by others, not changed in the last minute (a folder
    exists before its owner note is written, so two installs at the same moment must not take each other's) and held by no running
    process, is removed, and that is said in one line. Returns the names removed. The age is the folder's modification time:
    a change time cannot be set back, so a test could not age it."""
    gone = []
    now = time.time()
    for path in sorted(Path(base or tempfile.gettempdir()).iterdir()):
        if not path.name.startswith(LEFTOVERS):
            continue
        try:
            info = path.lstat()
        except OSError:
            continue
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022 or now - info.st_mtime < YOUNG \
                or held(path):
            continue
        shutil.rmtree(path, ignore_errors=True)
        gone.append(path.name)
    if gone:
        print(messages()['leftover_removed'].format(count=len(gone), folders=', '.join(gone)), flush=True)
    return gone


@contextlib.contextmanager
def staged_command(row, command):
    """A verifier can authenticate the vendor before its tool is installed: stage apt's own archives and libraries."""
    existing = Path('/usr/bin') / command
    if existing.is_file():
        yield str(existing), ENV
        return
    found = plan(row)
    if found is None:
        raise Refused(messages()['appimage_requirements'].format(command=command))
    fetch(row, found)
    import apt_pkg
    apt_pkg.init_config()
    archives = Path(apt_pkg.config.find_dir('Dir::Cache::archives'))
    native = subprocess.run(['/usr/bin/dpkg', '--print-architecture'], capture_output=True,
                            text=True, check=True, env=ENV).stdout.strip()
    with private_folder('aptus-verifier-') as folder:
        root = Path(folder) / 'root'
        # only the archives of the plan, by apt's own cache file names (name_version_architecture.deb, ":" of an epoch written
        # %3a): any other file in the cache, readable or not, is not looked at
        for name, version in found['packages']:
            package, _, architecture = name.partition(':')
            names = [f"{package}_{version.replace(':', '%3a')}_{kind}.deb" for kind in dict.fromkeys((architecture or native, 'all'))]
            for archive in (archives / each for each in names):
                if archive.is_file():
                    extracted = subprocess.run(['/usr/bin/dpkg-deb', '--extract', str(archive), str(root)], env=ENV)
                    if extracted.returncode:
                        raise Refused(messages()['tools_extract_failed'].format(
                            name=row['name'], archive=archive.name, code=extracted.returncode))
                    break
            else:
                raise Refused(messages()['tools_archive_missing'].format(
                    name=row['name'], package=package, version=version, folder=archives, file=' or '.join(names)))
        verifier = root / 'usr/bin' / command
        if not verifier.is_file():
            raise Refused(messages()['appimage_requirements'].format(command=command))
        libraries = [root / 'usr/lib', root / 'lib']
        libraries += sorted(root.glob('usr/lib/*-linux-gnu')) + sorted(root.glob('lib/*-linux-gnu'))
        environment = dict(ENV, LD_LIBRARY_PATH=':'.join(str(path) for path in libraries))
        yield str(verifier), environment


def ensure(row, found):
    """Install the missing tools: every archive is downloaded first, so a failed download changes nothing. Then record
    what this entry answers for: the tools it installed, and the ones that were there but only as automatic packages."""
    names, text = (found['tools'] if found else []), messages()
    if names:
        said = dict(name=row['name'], tools=', '.join(names))
        fetch(row, found)
        installed = subprocess.run([APT, '-y', *OPTIONS, 'install', *names], env=ENV)
        still = [name for name in names if not present(name)]
        if installed.returncode or still:
            raise Refused(text['tools_failed'].format(code=installed.returncode, **dict(said, tools=', '.join(still or names))))
    held = [name for name in declared(row) if name not in names and automatic(name)]
    if held:
        subprocess.run(['/usr/bin/apt-mark', 'manual', *held], check=True, env=ENV, stdout=subprocess.DEVNULL)
    mine = answers_for(row['id'])
    mine['brought'] += names
    mine['held'] += held
    # a tool another entry already answers for is shared: whichever of the two is removed last gives the mark back
    for name in declared(row):
        kind = None if name in names + held else answered_elsewhere(name, row['id'])
        if kind:
            mine[kind].append(name)
    mine['held'] = sorted(set(mine['held']) - set(mine['brought']))
    mine['brought'] = sorted(set(mine['brought']))
    if mine['brought'] or mine['held']:
        RECORDS.mkdir(mode=0o755, parents=True, exist_ok=True)
        record(row['id']).write_text(json.dumps(mine) + '\n')


def release(row, needed_elsewhere):
    """The entry is gone, or its installation failed after its tools arrived. The tools it brought or marked stay installed;
    those no other installed entry needs are marked as automatically installed, so apt offers to remove them only when
    nothing else needs them. Nothing is removed here. Only the tools the entry itself brought are named to the person:
    the others are simply back as they were."""
    mine = answers_for(row['id'])
    free = {kind: [name for name in names if present(name) and name not in needed_elsewhere] for kind, names in mine.items()}
    if free['brought'] or free['held']:
        subprocess.run(['/usr/bin/apt-mark', 'auto', *free['brought'], *free['held']], check=True, env=ENV, stdout=subprocess.DEVNULL)
    if free['brought']:
        print(messages()['tools_kept'].format(name=row['name'], tools=', '.join(free['brought'])), flush=True)
    record(row['id']).unlink(missing_ok=True)

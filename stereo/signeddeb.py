# SPDX-FileCopyrightText: 2026 Daniel Campos Ramos
# SPDX-License-Identifier: GPL-3.0-or-later
"""A Debian package of a program's maker (the entry kind "signed-deb": OpenLogi), installed from the maker's current release.

Nothing of the release is written in this package: no version, no size, no checksum, and nothing refreshes one. When the person
(or Hardware Setup) asks, the entry reads the maker's latest release from the maker, says its size, fetches the package, its
detached minisign signature and the release's SHA256SUMS, verifies the package the way the maker's own installer does (the
signature against the maker's public key, then exactly one valid SHA256SUMS entry), and only then lets apt install it.

The network is read by an account with no rights (makers.py resolve and fetch, as the person who started the app center, or
"nobody" when the administrator runs it alone, as Hardware Setup does). The administrator copies the three files into a folder
no one else can enter, verifies those copies and installs the copy that was verified: the account that read the network never
touches what is verified. The verifier (minisign) is fetched from apt's authenticated archives and run from a private folder
before anything is installed (tools.staged_command), so a rejected package leaves the packages and dpkg's log as they were.

    resolve   the maker's current release: version, files with their sizes, read just now
    change    install: copy, verify, install with apt (--no-remove); a newer copy the maker's own update put there is left
              remove: apt remove; the person's OpenLogi settings are not ours and stay
    installed dpkg's answer for the package
"""
import hashlib
import os
from pathlib import Path
import pwd
import re
import shutil
import stat
import subprocess
import tempfile
import json
import makers
import tools
from common import messages

DPKG = '/usr/bin/dpkg'


def say(key, **fields):
    return messages()[key].format(**fields)


def reader_account(environ=os.environ):
    """The account that reads the network: the person who started the app center, else the person pkexec or sudo names, else
    "nobody". Never root."""
    named = next((environ[key] for key in ('SPARKY_APTUS_PERSON', 'PKEXEC_UID', 'SUDO_UID') if environ.get(key, '').isdigit()), '')
    user = makers.person(dict(environ, SPARKY_APTUS_PERSON=named))
    if user is None:
        try:
            user = pwd.getpwnam('nobody')
        except KeyError:
            raise makers.Refused(say('maker_no_person', name='the maker'))
    return user


def installed(row):
    return tools.present(row['package'])


def installed_version(row):
    result = subprocess.run(['/usr/bin/dpkg-query', '-W', '-f=${Version}', row['package']], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 and tools.present(row['package']) else None


def resolve(row, user):
    """The maker's current release, read as USER (an account with no rights): version, files (name, url, size), total size."""
    lines = makers.run_as(user, 'resolve', row).splitlines()
    return json.loads(lines[-1])


def newer(left, right):
    """dpkg's own order: LEFT is newer than RIGHT."""
    return subprocess.run([DPKG, '--compare-versions', left, 'gt', right]).returncode == 0


def fetch_private(row, user, release, folder):
    """The release's files, fetched by USER into a folder of USER's, copied into FOLDER (root's, mode 0700) as plain files of
    exactly the size the host gave. Returns {name: path}."""
    net = Path(tempfile.mkdtemp(prefix='net-', dir=folder))
    try:
        if os.geteuid() == 0:
            os.chown(net, user.pw_uid, user.pw_gid)
            # the account must reach its folder through the parent: the parent is entered, never listed, by others
            os.chmod(folder, 0o711)
        net.chmod(0o700)
        makers.run_as(user, 'fetch', row, stdin=json.dumps(release), extra=(str(net),))
        kept = Path(folder) / 'verified'
        kept.mkdir(mode=0o700)
        found = {}
        for item in release['files']:
            source = net / item['name']
            # the account owns its folder: a link or a named pipe may stand where the file should be. Nothing is followed, the
            # open does not wait for a writer (O_NONBLOCK), and only a regular file of exactly the size the host gave is read
            try:
                descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError:
                raise makers.Refused(say('maker_unverified', name=row['name'], what=item['name'] + ': size')) from None
            with os.fdopen(descriptor, 'rb') as stream:
                data = stream.read(item['size'] + 1) if stat.S_ISREG(os.fstat(stream.fileno()).st_mode) else None
            if data is None or len(data) != item['size']:
                raise makers.Refused(say('maker_unverified', name=row['name'], what=item['name'] + ': size'))
            target = kept / item['name']
            target.write_bytes(data)
            target.chmod(0o600)
            found[item['name']] = target
        return found
    finally:
        shutil.rmtree(net, ignore_errors=True)


def checksum_entry(sums, name):
    """The digest of NAME in SHA256SUMS: exactly one valid entry, as the maker's installer requires (64 hexadecimal digits)."""
    found = []
    for line in sums.read_text(errors='replace').splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[1] == name and re.fullmatch(r'[0-9A-Fa-f]{64}', fields[0]):
            found.append(fields[0].lower())
    return found[0] if len(found) == 1 else None


def verify(row, files, release, verifier, environment):
    """The maker's two checks, in the maker's order, on the copies: the minisign signature against the maker's key, then the
    SHA256SUMS entry. A failure is its own sentence and installs nothing."""
    deb = files[release['files'][0]['name']]
    signature = files[release['files'][1]['name']]
    sums = files[release['files'][2]['name']]
    # How minisign tells its answers apart (read by running minisign 0.12-1+b1; its manual lists no statuses): 0 is "verified"; 1 is
    # "Signature verification failed" or "Signature key id ... but the key id in the public key is ...", the signature does not match;
    # 2 is an error before any check: a signature or a package it could not read, or a key it could not read, with its words on stderr;
    # anything else (126 or 127 for a program or a library that is missing, 128+N or a negative number for a crash) is a checker that
    # did not run. Status 1 says the package is not what its maker signed, status 2 says the download may be damaged, any other
    # status says the check could not be made.
    try:
        checked = subprocess.run([verifier, '-V', '-P', row['signer'], '-m', str(deb), '-x', str(signature)],
                                 env=environment, capture_output=True, text=True, errors='replace')
    except OSError as error:
        raise makers.Refused(say('checker_failed', name=row['name'], checker=Path(verifier).name, why=str(error))) from None
    if checked.returncode == 1:
        raise makers.Refused(say('signature_failed', name=row['name']))
    if checked.returncode:
        words = [line.strip() for line in (checked.stderr + checked.stdout).splitlines() if line.strip()]
        why = words[0] if words else ('killed by signal %d' % -checked.returncode if checked.returncode < 0
                                      else 'exit status %d' % checked.returncode)
        raise makers.Refused(say('signature_unreadable' if checked.returncode == 2 else 'checker_failed',
                                 name=row['name'], checker=Path(verifier).name, why=why))
    wanted = checksum_entry(sums, deb.name)
    if wanted is None:
        raise makers.Refused(say('sums_line_failed', name=row['name'], file=deb.name))
    with deb.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != wanted:
        raise makers.Refused(say('release_checksum_failed', name=row['name'], file=deb.name))
    print(say('maker_verified', name=row['name'], version=release['version'],
              how='minisign, key ' + row['signer'] + '; SHA256SUMS'), flush=True)
    return deb


def version_follows(found, release):
    """The package's own Version is the release's version: equal, or the release's followed by a packaging suffix (- or +). A tilde
    is not one: it sorts before anything (Debian Policy, the section on version numbers), so release~rc1 is older than the release. SHA256SUMS is not signed
    and the signature covers the package only, so an older signed release served under a newer name would otherwise install and be
    announced as the newer one."""
    return found == release or (found.startswith(release) and found[len(release)] in '-+')


def control(deb, field):
    result = subprocess.run(['/usr/bin/dpkg-deb', '--field', str(deb), field], capture_output=True, text=True, check=True)
    return result.stdout.strip()


def change(row, operation, run_apt, release=None, user=None):
    """INSTALL: RELEASE is what the action said before it started (resolved as the reader account)."""
    if operation == 'remove':
        run_apt(['/usr/bin/apt-get', '-y', 'remove', row['package']])
        return
    user = user or reader_account()
    release = makers.MAKERS[row['maker']](Path('/nonexistent'), row).checked(release)
    tools.remove_leftovers()
    with tools.private_folder('aptus-signed-deb-') as folder:
        files = fetch_private(row, user, release, folder)
        # an absent verifier is extracted from authenticated apt archives and run from there: it is never installed
        # (dpkg -s minisign still says not installed and nothing of it needs a release later). What stays is apt's own cache of the
        # two archives it fetched (apt-get clean empties it); a killed install can leave a folder of root's in the temporary folder,
        # which the next install removes (tools.remove_leftovers)
        with tools.staged_command(row, 'minisign') as (verifier, environment):
            deb = verify(row, files, release, verifier, environment)
        if control(deb, 'Package') != row['package'] or control(deb, 'Architecture') != release['architecture']:
            raise makers.Refused(say('maker_unverified', name=row['name'], what=deb.name + ': package'))
        offered = control(deb, 'Version')
        if not version_follows(offered, release['version']):
            raise makers.Refused(say('maker_older', name=row['name'], found=offered, release=release['version']))
        now = installed_version(row)
        if now and newer(now, offered):
            # the maker's own update (or the person's) put a newer copy there: it stays
            print(say('openlogi_newer', name=row['name'], installed=now, version=offered), flush=True)
            return
        run_apt(['/usr/bin/apt-get', '-y', '--no-remove', '--no-install-recommends', '--no-allow-unauthenticated',
                 'install', str(deb)])
    print(say('openlogi_done', name=row['name'], version=offered), flush=True)

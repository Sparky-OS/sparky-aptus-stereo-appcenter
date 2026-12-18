# SPDX-FileCopyrightText: 2026 Daniel Ramos (Capitain Jack)
# SPDX-License-Identifier: GPL-3.0-or-later
"""A tool whose maker releases often and updates itself (the entry kind "maker"): Codex CLI, Claude Code.

Nothing of the tool is pinned in this package: no version, no size, no checksum, and nothing refreshes one. When the person
asks, the entry reads the maker's current release from the maker, says its size, fetches it, verifies it against what the
maker signs at that moment, and places it for that person, in their home folder, where the maker's own installer puts it,
so that the tool's own update reaches it afterwards. The maker's first run, sign-in and self-update are the tool's own:
nothing here starts, patches or wraps them, and nothing accepts terms or touches credentials.

Everything that reads the network or writes in the person's home runs as that person (setpriv, as storelink.py opens a
browser), never as root; root only installs the entry's tools (the verifier) through tools.py, and never runs a file the
person owns.

    person     the account the entry is for: the one pkexec names when the app center runs as administrator, or the caller
    resolve    the maker's current release: its version, the files with their sizes and the maker's digests, the address
    install    a new private folder, every file fetched and checked, the release verified, then placed; the tool asked
    remove     what the maker's own uninstall removes; the person's settings and sign-in stay
    installed  the tool's own answer to --version, asked as the person, or None

Run as a program (only as the person): makers.py resolve ID | install ID (the resolved release on stdin) | remove ID | version ID
| fetch ID FOLDER (a Debian package of the maker's own, signeddeb.py: the release on stdin, its files into FOLDER).
"""
import contextlib
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASE, messages
import npmtree

SETPRIV = '/usr/bin/setpriv'
PYTHON = '/usr/bin/python3'
# no --fail: the host's own answer (its HTTP status and headers) is read and said for what it is
CURL = ['/usr/bin/curl', '--location', '--proto', '=https', '--proto-redir', '=https', '--silent', '--show-error',
        '--connect-timeout', '30']
# curl's exit codes (curl(1), EXIT CODES) for a host that could not be reached, and for a secure connection that could not be
# set up because a certificate is not trusted or the TLS handshake failed
OFFLINE = {5, 6, 7, 28, 52, 55, 56}
UNTRUSTED = {35, 51, 53, 54, 58, 59, 60, 64, 66, 77, 80, 82, 83, 90, 91}
HEX64 = re.compile(r'[0-9a-f]{64}')
VERSION = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+')
# what the person's own programs need from the environment; nothing of root's
KEEP = ('LANG', 'LANGUAGE', 'LC_ALL', 'LC_MESSAGES')


class Refused(RuntimeError):
    """The entry did not install or remove the tool; the text says what failed, why and what to do, in the person's language."""


class Kept(Refused):
    """A refusal after which the work folder stays, because the person's earlier edition is in it (the text names the path)."""


def say(key, **fields):
    return messages()[key].format(**fields)


def human(size):
    value, unit = float(size), 'B'
    for unit in ('B', 'KiB', 'MiB', 'GiB'):
        if value < 1024 or unit == 'GiB':
            break
        value /= 1024
    return f'{size:,} B' if unit == 'B' else f'{value:.1f} {unit}'


# --- the person -------------------------------------------------------------------------------------------------------------

def person(environ=os.environ, euid=None):
    """The account to install for: run as root (the app center starts through pkexec), the user pkexec names; otherwise the
    caller. None when root runs it with no such user: nobody is installed for then."""
    if (os.geteuid() if euid is None else euid) != 0:
        return pwd.getpwuid(os.getuid())
    raw = environ.get('SPARKY_APTUS_PERSON', environ.get('PKEXEC_UID', ''))
    if not raw.isdigit() or int(raw) == 0:
        return None
    try:
        return pwd.getpwuid(int(raw))
    except KeyError:
        return None


def as_person(user, argv, environ=os.environ):
    """(argv, env) that run ARGV as USER with that user's home and nothing of root's environment but the language."""
    env = {key: environ[key] for key in KEEP if key in environ}
    env.update(HOME=user.pw_dir, USER=user.pw_name, LOGNAME=user.pw_name, PATH='/usr/bin:/bin', SHELL=user.pw_shell or '/bin/sh')
    if os.geteuid() != 0:
        return list(argv), env
    return [SETPRIV, '--reuid', str(user.pw_uid), '--regid', str(user.pw_gid), '--init-groups', '--', *argv], env


def run_as(user, command, row, stdin=None, echo=False, extra=()):
    """Run makers.py COMMAND ROW-ID [EXTRA] as USER; the person's side says its own failures in their language on stderr. Returns stdout."""
    argv, env = as_person(user, [PYTHON, '-I', str(BASE / 'makers.py'), command, row['id'], *extra])
    process = subprocess.Popen(argv, env=env, cwd='/', stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, errors='replace')
    out, err = process.communicate(stdin)
    if echo:
        for line in out.splitlines():
            if not line.startswith('{'):
                print(line, flush=True)
    if process.returncode:
        raise Refused(err.strip() or f'{row["name"]}: makers.py {command} exit {process.returncode}')
    return out


def resolve(row, user):
    """The maker's current release, read as the person: version, files (name, url, size, digest) and the size to download."""
    lines = run_as(user, 'resolve', row).splitlines()
    return json.loads(lines[-1])


def install(row, user, release):
    out = run_as(user, 'install', row, json.dumps(release), echo=True)
    return json.loads(out.splitlines()[-1])


def remove(row, user):
    out = run_as(user, 'remove', row, echo=True)
    return json.loads(out.splitlines()[-1])


def installed(row, user):
    """The tool's own answer to --version when it is in the maker's place in USER's home, else None. The paths are read as they
    are; the program is asked as its owner, never as root."""
    if user is None:
        return None
    maker = MAKERS[row['maker']](Path(user.pw_dir), row)
    if not maker.present():
        return None
    if hasattr(maker, 'report'):
        # a program that opens a window has no --version, and starting it here would open it: its own record says what it is
        return maker.report()
    argv, env = as_person(user, [str(maker.command), '--version'])
    try:
        result = subprocess.run(argv, env=env, cwd='/', capture_output=True, text=True, timeout=30, errors='replace')
    except (OSError, subprocess.TimeoutExpired) as error:
        return say('maker_reported_nothing', why=str(error))
    answer = ' '.join(result.stdout.split())
    if result.returncode or not answer:
        return say('maker_reported_nothing', why=f'exit {result.returncode}')
    return answer[:120]


# --- the person's side: network, checks, placement ---------------------------------------------------------------------------

def last_headers(path):
    """The headers of the last answer curl wrote with --dump-header (after any redirect), names in lower case."""
    try:
        text = Path(path).read_text(errors='replace')
    except OSError:
        return {}
    blocks = [block for block in text.replace('\r\n', '\n').split('\n\n') if block.startswith('HTTP/')]
    headers = {}
    for line in (blocks[-1].split('\n')[1:] if blocks else []):
        key, sep, value = line.partition(':')
        if sep:
            headers[key.strip().lower()] = value.strip()
    return headers


def wait_until(headers, now=None):
    """The time a refusing host names for trying again, as HH:MM UTC, or None: Retry-After (seconds, or an HTTP date;
    RFC 9110, section 10.2.3), else a rate limit's reset (x-ratelimit-reset: seconds since 1970, as GitHub sends it;
    ratelimit-reset: seconds from now)."""
    import email.utils
    import time
    now = time.time() if now is None else now
    when = None
    value = headers.get('retry-after', '')
    if value.isdigit():
        when = now + int(value)
    elif value:
        try:
            when = email.utils.parsedate_to_datetime(value).timestamp()
        except (TypeError, ValueError):
            when = None
    if when is None and headers.get('x-ratelimit-reset', '').isdigit():
        when = int(headers['x-ratelimit-reset'])
    if when is None and headers.get('ratelimit-reset', '').isdigit():
        when = now + int(headers['ratelimit-reset'])
    return time_text(max(when, now)) if when is not None else None


def time_text(epoch):
    """A moment as the sentences say it, the same in every language: 21:44 UTC."""
    import time
    return time.strftime('%H:%M UTC', time.gmtime(epoch))


def answered(url, name, status, headers):
    """The sentence for a host's answer that is not success, each for what it is: no such file, this address refused or
    limited (with the time to try again when the host names one), the host failing, or any other answer by its number."""
    host, what = url.split('/')[2], url.rsplit('/', 1)[-1]
    if status in (404, 410):
        return say('maker_missing', name=name, host=host, what=what)
    if status in (403, 429):
        when = wait_until(headers)
        if when:
            return say('maker_refused_until', name=name, host=host, status=status, when=when)
        return say('maker_refused', name=name, host=host, status=status)
    if status >= 500:
        return say('maker_host_failed', name=name, host=host, status=status)
    return say('maker_host_answer', name=name, host=host, status=status, what=what)


def shown(text, limit=120):
    """What a host sent, as a person can read it in a sentence: printable characters only, cut at LIMIT."""
    clean = ''.join(character if character.isprintable() else '?' for character in text)
    return (clean[:limit] + '...' if len(clean) > limit else clean) or 'no address'


def curl(url, output, limit, name, head=False):
    """Fetch URL into OUTPUT (bytes at most LIMIT), or with HEAD only its headers; returns the answer's headers. A failure is
    the sentence for what happened: curl's exit status when no answer came, otherwise the host's own HTTP answer."""
    host = url.split('/')[2]
    with tempfile.TemporaryDirectory(prefix='sparky-aptus-answer-') as directory:
        dump = Path(directory) / 'headers'
        argv = [*CURL, '--max-time', '1800', '--dump-header', str(dump), '--write-out', '%{http_code}']
        argv += ['--head', '--output', os.devnull] if head else ['--max-filesize', str(limit), '--output', str(output)]
        # curl's own lines (English) are not shown: the sentence says what failed, with curl's exit status or the HTTP answer
        result = subprocess.run([*argv, url], capture_output=True, text=True, errors='replace')
        code, headers = result.returncode, last_headers(dump)
    status = int(result.stdout.strip()[-3:]) if result.stdout.strip()[-3:].isdigit() else 0
    if code in UNTRUSTED:
        raise Refused(say('maker_untrusted', name=name, host=host, code=code))
    if code == 23:
        raise Refused(say('maker_space_write', name=name, path=str(Path(output).parent)))
    if code == 63:
        raise Refused(say('maker_unverified', name=name, what=url.rsplit('/', 1)[-1] + ': size'))
    if status and not 200 <= status < 300:
        raise Refused(answered(url, name, status, headers))
    if code or not status:
        raise Refused(say('maker_offline', name=name, host=host, code=code))
    return headers


def length(url, name):
    """The size the host gives for URL now (a HEAD's Content-Length): said before the download and enforced as its bound."""
    value = curl(url, None, None, name, head=True).get('content-length', '')
    if not value.isdigit() or int(value) <= 0:
        raise Refused(say('maker_no_size', name=name, host=url.split('/')[2], what=url.rsplit('/', 1)[-1]))
    return int(value)


def read(url, limit, name):
    with tempfile.TemporaryDirectory(prefix='sparky-aptus-') as directory:
        path = Path(directory) / 'record'
        curl(url, path, limit, name)
        return path.read_bytes()


ABBREVIATED = 'application/vnd.npm.install-v1+json'
MANY = '%{urlnum}\\t%{http_code}\\t%{exitcode}\\t%header{content-range}\\t%header{retry-after}\\t%header{x-ratelimit-reset}\\n'


def fetch_many(items, name, limit=64 << 20):
    """Many answers from one host in one curl process (HTTP/2 shares one connection): ITEMS are (url, mode), mode 'record'
    (a body; npm's abbreviated record when the address is a package's), 'body' (a body as it is) or 'length' (a one-byte
    ranged GET whose Content-Range names the file's length, since the registry's HEAD answer names none). Returns
    {url: bytes or length}. Every answer is read for what it is, as curl() reads one."""
    results = {}
    with tempfile.TemporaryDirectory(prefix='sparky-aptus-many-') as directory:
        for start in range(0, len(items), 200):
            batch = items[start:start + 200]
            argv = [CURL[0], '--parallel', '--parallel-max', '16']
            for index, (url, mode) in enumerate(batch):
                argv += [*CURL[1:], '--max-time', '600', '--write-out', MANY, '--output', f'{directory}/{index}']
                if mode == 'record':
                    argv += ['--compressed', '--header', 'Accept: ' + ABBREVIATED, '--max-filesize', str(limit)]
                elif mode == 'body':
                    argv += ['--compressed', '--max-filesize', str(limit)]
                else:
                    argv += ['--range', '0-0']
                argv += [url] + (['--next'] if index < len(batch) - 1 else [])
            result = subprocess.run(argv, capture_output=True, text=True, errors='replace')
            seen = {}
            for line in result.stdout.splitlines():
                fields = (line.split('\t') + [''] * 6)[:6]
                if fields[0].isdigit():
                    seen[int(fields[0])] = fields
            for index, (url, mode) in enumerate(batch):
                fields = seen.get(index)
                host = url.split('/')[2]
                code = int(fields[2]) if fields and fields[2].isdigit() else result.returncode or 6
                status = int(fields[1]) if fields and fields[1].isdigit() else 0
                if code in UNTRUSTED:
                    raise Refused(say('maker_untrusted', name=name, host=host, code=code))
                if status and not 200 <= status < 300:
                    headers = {'retry-after': fields[4], 'x-ratelimit-reset': fields[5]}
                    raise Refused(answered(url, name, status, {k: v for k, v in headers.items() if v}))
                if code or not status:
                    raise Refused(say('maker_offline', name=name, host=host, code=code))
                if mode == 'length':
                    total = fields[3].rpartition('/')[2].strip()
                    if not total.isdigit():
                        raise Refused(say('maker_no_size', name=name, host=host, what=url.rsplit('/', 1)[-1]))
                    results[url] = int(total)
                else:
                    results[url] = Path(f'{directory}/{index}').read_bytes()
    return results


def digest(path, algorithm='sha256'):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def fetch_checked(item, folder, name):
    """Fetch one file of the release into FOLDER and check its size and the maker's digest; returns its path."""
    path = folder / item['name']
    curl(item['url'], path, item['size'], name)
    if path.stat().st_size != item['size'] or digest(path) != item['sha256']:
        raise Refused(say('maker_unverified', name=name, what=item['name'] + ': SHA-256'))
    return path


def room(name, home, need):
    free = shutil.disk_usage(home).free
    if free < need:
        raise Refused(say('maker_space', name=name, need=human(need), path=str(home), free=human(free)))


def machine():
    return {'x86_64': 'x86_64', 'amd64': 'x86_64', 'aarch64': 'aarch64', 'arm64': 'aarch64'}.get(platform.machine())


class Maker:
    """One maker's way, read from that maker's own installer and documentation; see each subclass."""

    def __init__(self, home, row):
        self.home, self.row, self.name = home, row, row['name']

    def present(self):
        """The maker's own command link is in place and leads into the maker's own folder."""
        link = self.command
        if not link.is_symlink():
            return False
        target = Path(os.readlink(link))
        return self.owns(target) and link.exists()

    def check_free_command(self):
        """The command's place holds nothing that this way of installing did not put there."""
        link = self.command
        if (link.exists() or link.is_symlink()) and not (link.is_symlink() and self.owns(Path(os.readlink(link)))):
            raise Refused(say('maker_not_ours', name=self.name, path=str(link)))

    @staticmethod
    def link(path, target):
        temporary = path.parent / f'.{path.name}.sparky-aptus.{os.getpid()}'
        if temporary.is_symlink() or temporary.exists():
            temporary.unlink()
        temporary.symlink_to(target)
        temporary.replace(path)

    @staticmethod
    def write(path, text):
        temporary = path.parent / f'.{path.name}.sparky-aptus.{os.getpid()}'
        temporary.write_text(text)
        temporary.replace(path)

    def answer(self, version):
        """The installed tool answers --version with the version just placed."""
        try:
            result = subprocess.run([str(self.command), '--version'], capture_output=True, text=True, timeout=60,
                                    stdin=subprocess.DEVNULL, errors='replace')
        except (OSError, subprocess.TimeoutExpired) as error:
            return False, str(error)
        text = ' '.join(result.stdout.split())
        return (result.returncode == 0 and version in text.split()), text or f'exit {result.returncode}'


class Codex(Maker):
    """OpenAI's standalone installer (https://chatgpt.com/codex/install.sh), read on 2026-12-13: it reads the latest release from
    OpenAI's own release host (releases.openai.com/codex/channels/latest; GitHub's API only when that host is unavailable, which
    this entry does not do: a code host's API limits an address without a sign-in to 60 requests an hour); the package archive goes to ~/.codex/packages/standalone/releases/VERSION-TARGET, "current" points at it, ~/.local/bin/codex points at
    current/bin/codex, and auto-update-version names the release. Codex recognises that place as its standalone installation and
    updates itself there (codex update runs the installer again); a copy anywhere else is "Other" and cannot update itself.
    Verified here: the archive against the Sigstore bundle OpenAI's release workflow signed for it (identity and issuer below), and
    its SHA-256 against the release record and the release's own codex-package_SHA256SUMS."""
    CHANNEL = 'https://releases.openai.com/codex/channels/latest'
    DOWNLOAD = 'https://releases.openai.com/codex/releases/{version}/{file}'
    IDENTITY = 'https://github.com/openai/codex/.github/workflows/rust-release.yml@refs/tags/rust-v{version}'
    ISSUER = 'https://token.actions.githubusercontent.com'
    TARGETS = {'x86_64': 'x86_64-unknown-linux-musl', 'aarch64': 'aarch64-unknown-linux-musl'}
    SUMS = 'codex-package_SHA256SUMS'
    REQUIRED = ('codex-package.json', 'bin/codex', 'bin/codex-code-mode-host', 'codex-path/rg', 'codex-resources/bwrap')
    PROGRAMS = ('bin/codex', 'bin/codex-code-mode-host', 'codex-path/rg', 'codex-resources/bwrap', 'bin/codex-exec-server')

    def checked(self, release):
        """A release as resolve made it: each address is the maker's own form for that version and file."""
        for item in release['files']:
            if item['url'] != self.DOWNLOAD.format(version=release['version'], file=item['name']) \
                    or not HEX64.fullmatch(item['sha256']) or not isinstance(item['size'], int):
                raise Refused(say('maker_unverified', name=self.name, what=item['name'] + ': record'))
        return release

    @property
    def root(self):
        return self.home / '.codex' / 'packages' / 'standalone'

    @property
    def command(self):
        return self.home / '.local' / 'bin' / 'codex'

    def owns(self, target):
        return target == self.root / 'current' / 'bin' / 'codex'

    def resolve(self):
        target = self.TARGETS.get(machine() or '')
        if not target:
            raise Refused(say('maker_missing', name=self.name, host='releases.openai.com', what=platform.machine()))
        record = json.loads(read(self.CHANNEL, 16 << 20, self.name))
        match = re.fullmatch(r'rust-v([0-9]+\.[0-9]+\.[0-9]+)', str(record.get('tag_name', '')))
        if not match or record.get('draft') or record.get('prerelease'):
            raise Refused(say('maker_missing', name=self.name, host='releases.openai.com', what=str(record.get('tag_name'))))
        version = match[1]
        wanted = {f'codex-package-{target}.tar.gz', f'codex-package-{target}.tar.gz.sigstore', self.SUMS}
        files = []
        for asset in record.get('assets', []):
            if asset.get('name') not in wanted:
                continue
            algorithm, _, value = str(asset.get('digest', '')).partition(':')
            url = self.DOWNLOAD.format(version=version, file=asset['name'])
            if algorithm != 'sha256' or not HEX64.fullmatch(value) or asset.get('browser_download_url') != url:
                raise Refused(say('maker_unverified', name=self.name, what=asset['name'] + ': record'))
            files.append(dict(name=asset['name'], url=url, sha256=value))
        if {item['name'] for item in files} != wanted:
            raise Refused(say('maker_missing', name=self.name, host='releases.openai.com', what=f'codex-package-{target}.tar.gz'))
        files.sort(key=lambda item: item['name'] != f'codex-package-{target}.tar.gz')
        # the record names no size: each file's is read from the host for that exact address, said, and the download's bound
        for item in files:
            item['size'] = length(item['url'], self.name)
        return dict(version=version, target=target, files=files, size=sum(item['size'] for item in files),
                    source=files[0]['url'], host='releases.openai.com')

    def install(self, release):
        version, target = release['version'], release['target']
        archive_name = f'codex-package-{target}.tar.gz'
        self.check_free_command()
        releases = self.root / 'releases'
        releases.mkdir(parents=True, exist_ok=True)
        room(self.name, self.home, release['size'])
        with tempfile.TemporaryDirectory(prefix='.sparky-aptus.', dir=releases) as directory:
            folder = Path(directory)
            paths = {item['name']: fetch_checked(item, folder, self.name) for item in release['files']}
            archive = paths[archive_name]
            sums = paths[self.SUMS].read_text(errors='replace').split('\n')
            if f'{release["files"][0]["sha256"]}  {archive_name}' not in sums:
                raise Refused(say('maker_unverified', name=self.name, what=self.SUMS))
            self.verify_signature(folder, archive, paths[archive_name + '.sigstore'], version)
            print(say('maker_verified', name=self.name, version=version, how='Sigstore, ' + self.IDENTITY.format(version=version)),
                  flush=True)
            with tarfile.open(archive) as tar:
                unpacked = sum(member.size for member in tar.getmembers())
            room(self.name, self.home, unpacked)
            stage = folder / 'release'
            stage.mkdir()
            try:
                with tarfile.open(archive) as tar:
                    tar.extractall(stage, filter='data')
            except (tarfile.TarError, OSError) as error:
                raise Refused(say('maker_unpack', name=self.name, why=str(error)))
            for name in self.REQUIRED:
                if not (stage / name).is_file():
                    raise Refused(say('maker_unpack', name=self.name, why=name))
            # the modes the maker's installer sets, after the same check of completeness
            for name in self.PROGRAMS:
                if (stage / name).is_file():
                    os.chmod(stage / name, 0o755)
            (stage / 'codex').symlink_to('bin/codex')
            name = f'{version}-{target}'
            final = releases / name
            if final.exists() or final.is_symlink():
                shutil.rmtree(final) if final.is_dir() and not final.is_symlink() else final.unlink()
            stage.rename(final)
        previous = os.path.realpath(self.root / 'current') if (self.root / 'current').is_symlink() else ''
        self.link(self.root / 'current', final)
        self.command.parent.mkdir(parents=True, exist_ok=True)
        self.link(self.command, self.root / 'current' / 'bin' / 'codex')
        self.write(self.root / 'auto-update-version', name)
        if previous != str(final):
            stat = os.lstat(self.root / 'current')
            self.write(self.root / 'selection-history',
                       f'{name}\n{os.path.basename(previous)}\n{stat.st_dev} {stat.st_ino} '
                       f'{stat.st_ctime_ns // 10**9}.{stat.st_ctime_ns % 10**9:09d}\n')
        return dict(version=version, place=str(final), command=str(self.command))

    def verify_signature(self, folder, archive, bundle, version):
        tuf = folder / 'sigstore'
        tuf.mkdir()
        env = dict(os.environ, TUF_ROOT=str(tuf))
        result = subprocess.run(['/usr/bin/cosign', 'verify-blob', '--new-bundle-format=false', '--bundle', str(bundle),
                                 '--certificate-identity', self.IDENTITY.format(version=version),
                                 '--certificate-oidc-issuer', self.ISSUER, str(archive)],
                                env=env, capture_output=True, text=True, errors='replace')
        if result.returncode or 'Verified OK' not in result.stdout + result.stderr:
            lines = [line for line in (result.stderr + result.stdout).splitlines() if line.strip() and 'deprecated' not in line]
            raise Refused(say('maker_unverified', name=self.name,
                              what='Sigstore: ' + (lines[-1][:240] if lines else f'cosign exit {result.returncode}')))

    def remove(self):
        removed = []
        if self.command.is_symlink() and self.owns(Path(os.readlink(self.command))):
            self.command.unlink()
            removed.append(str(self.command))
        if self.root.is_dir():
            shutil.rmtree(self.root)
            removed.append(str(self.root))
        return removed


class Claude(Maker):
    """Anthropic's native installer (https://claude.ai/install.sh), read on 2026-12-13: it reads the latest version, the release's
    manifest.json (each platform's SHA-256 and size), fetches the platform's binary, checks its SHA-256 and runs it as
    "claude install", which places it in ~/.local/share/claude/versions/VERSION with ~/.local/bin/claude pointing at it; Claude
    Code updates itself there (claude update, and in the background, Anthropic's page says). Verified here, before the binary
    runs: manifest.json against Anthropic's detached OpenPGP signature, made by the key whose fingerprint Anthropic's setup page
    names (the row's "signer"; the key itself is fetched from Anthropic at that moment), then the binary against the manifest."""
    BASE = 'https://downloads.claude.ai/claude-code-releases'
    KEY = 'https://downloads.claude.ai/keys/claude-code.asc'
    PLATFORMS = {'x86_64': 'linux-x64', 'aarch64': 'linux-arm64'}

    @property
    def command(self):
        return self.home / '.local' / 'bin' / 'claude'

    @property
    def share(self):
        return self.home / '.local' / 'share' / 'claude'

    def owns(self, target):
        return target.parent == self.share / 'versions'

    def platform(self):
        name = self.PLATFORMS.get(machine() or '')
        if name and any(Path(path).exists() for path in ('/lib/ld-musl-x86_64.so.1', '/lib/ld-musl-aarch64.so.1')):
            name += '-musl'
        return name

    def resolve(self):
        name = self.platform()
        if not name:
            raise Refused(say('maker_missing', name=self.name, host='downloads.claude.ai', what=platform.machine()))
        version = read(f'{self.BASE}/latest', 64, self.name).decode(errors='replace').strip()
        if not VERSION.fullmatch(version):
            raise Refused(say('maker_missing', name=self.name, host='downloads.claude.ai', what='latest'))
        manifest = json.loads(read(f'{self.BASE}/{version}/manifest.json', 1 << 20, self.name))
        entry = manifest.get('platforms', {}).get(name)
        if not isinstance(entry, dict) or not isinstance(entry.get('size'), int) or not HEX64.fullmatch(str(entry.get('checksum'))):
            raise Refused(say('maker_missing', name=self.name, host='downloads.claude.ai', what=f'{version}/{name}'))
        url = f'{self.BASE}/{version}/{name}/claude'
        # the size is the manifest's as read now; the signature is checked before anything is fetched by it
        return dict(version=version, platform=name, size=entry['size'], source=url, host='downloads.claude.ai',
                    files=[dict(name='claude', url=url, size=entry['size'], sha256=entry['checksum'])])

    def checked(self, release):
        """A release as resolve made it: the binary's address is the maker's own form for that version and platform."""
        if release['platform'] not in self.PLATFORMS.values() and release['platform'][:-5] not in self.PLATFORMS.values() \
                or not VERSION.fullmatch(release['version']) \
                or release['files'][0]['url'] != f'{self.BASE}/{release["version"]}/{release["platform"]}/claude':
            raise Refused(say('maker_unverified', name=self.name, what='claude: record'))
        return release

    def install(self, release):
        version, name = release['version'], release['platform']
        self.check_free_command()
        cache = self.home / '.cache'
        cache.mkdir(parents=True, exist_ok=True)
        room(self.name, self.home, 2 * release['size'])
        with tempfile.TemporaryDirectory(prefix='sparky-aptus-', dir=cache) as directory:
            folder = Path(directory)
            curl(f'{self.BASE}/{version}/manifest.json', folder / 'manifest.json', 1 << 20, self.name)
            curl(f'{self.BASE}/{version}/manifest.json.sig', folder / 'manifest.json.sig', 1 << 16, self.name)
            curl(self.KEY, folder / 'key.asc', 1 << 20, self.name)
            self.verify_signature(folder)
            manifest = json.loads((folder / 'manifest.json').read_bytes())
            entry = manifest.get('platforms', {}).get(name, {})
            if manifest.get('version') != version or not HEX64.fullmatch(str(entry.get('checksum'))) \
                    or not isinstance(entry.get('size'), int):
                raise Refused(say('maker_unverified', name=self.name, what='manifest.json: ' + str(manifest.get('version'))))
            print(say('maker_verified', name=self.name, version=version, how='OpenPGP ' + self.row['signer']), flush=True)
            binary = fetch_checked(dict(name='claude', url=f'{self.BASE}/{version}/{name}/claude', size=entry['size'],
                                        sha256=entry['checksum']), folder, self.name)
            binary.chmod(0o700)
            # the maker's own placement: the verified binary installs itself, as Anthropic's installer has it do
            result = subprocess.run([str(binary), 'install', version], cwd=folder, stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, timeout=600, errors='replace')
            for line in result.stdout.splitlines():
                if line.strip():
                    print(line, flush=True)
            if result.returncode:
                raise Refused(say('maker_place_failed', name=self.name,
                                  why=(result.stderr.strip().splitlines() or [f'exit {result.returncode}'])[-1][-200:]))
        return dict(version=version, place=str(self.share / 'versions' / version), command=str(self.command))

    def verify_signature(self, folder):
        key = folder / 'key.gpg'
        key.write_bytes(dearmor((folder / 'key.asc').read_text(errors='replace')))
        result = subprocess.run(['/usr/bin/gpgv', '--status-fd', '1', '--keyring', str(key),
                                 str(folder / 'manifest.json.sig'), str(folder / 'manifest.json')],
                                capture_output=True, text=True, errors='replace')
        valid = [line.split() for line in result.stdout.splitlines() if line.startswith('[GNUPG:] VALIDSIG ')]
        others = sorted({fields[-1] for fields in valid} - {self.row['signer']})
        if others:
            # a good signature, but by another key than the one the maker's page names
            raise Refused(say('maker_unverified', name=self.name,
                              what=f'OpenPGP: signed by {others[0]}, not {self.row["signer"]}'))
        if result.returncode or not valid:
            lines = [line for line in result.stderr.splitlines() if line.strip()]
            raise Refused(say('maker_unverified', name=self.name,
                              what='OpenPGP: ' + (lines[-1][:240] if lines else f'gpgv exit {result.returncode}')))

    def remove(self):
        removed = []
        if self.command.is_symlink() and self.owns(Path(os.readlink(self.command))):
            self.command.unlink()
            removed.append(str(self.command))
        if self.share.is_dir():
            shutil.rmtree(self.share)
            removed.append(str(self.share))
        return removed


def npm_name(package):
    """A package name as the registry writes it in an address: @scope%2fname."""
    return package.replace('/', '%2f')


def node_version():
    """The Node.js this computer runs, or the one apt would install now (Debian's candidate), as X.Y.Z; None for neither."""
    if Path('/usr/bin/node').exists():
        result = subprocess.run(['/usr/bin/node', '--version'], capture_output=True, text=True, errors='replace')
        found = re.search(r'([0-9]+\.[0-9]+\.[0-9]+)', result.stdout)
        if found:
            return found[1]
    result = subprocess.run(['/usr/bin/apt-cache', 'policy', 'nodejs'], capture_output=True, text=True, errors='replace',
                            env=dict(os.environ, LC_ALL='C.UTF-8'))
    found = re.search(r'Candidate:\s*(?:[0-9]+:)?([0-9]+\.[0-9]+\.[0-9]+)', result.stdout)
    return found[1] if found else None


class Npm(Maker):
    """A maker that publishes its tool as a package on npm's registry, read on 2026-12-14 at each maker's repository: DeepSeek
    Harness (`npx @deepseek-ai/dsh web`), Gemini CLI (`npm install -g @google/gemini-cli`), Qwen Code and Kimi Code CLI (each
    also offers it so). The tool's own update installs the newest release with npm into the same place: Gemini CLI runs
    `npm install -g @google/gemini-cli@latest` for a global npm copy (packages/cli/src/utils/installationInfo.ts), `qwen update`
    does the same, `kimi update` names that command ("Detected install source: npm-global"). So the copy goes where the
    person's own `npm install -g` puts a package: the prefix their ~/.npmrc names, or ~/.local, written to ~/.npmrc as npm's
    own documentation advises for installing without the administrator (npm config set prefix, user location).

    Verified before anything is placed: the package's tarball against the SHA-512 the registry records for the version, the
    registry's ECDSA signature over that record (openssl, the key the signature names, from the registry's key list), the
    SLSA build provenance the maker's GitHub workflow signed for that tarball where the row names the maker's repository
    (cosign: a workflow under that repository, GitHub's issuer, the tarball's digest); then the tree npm installs, staged in
    a private folder with no install script run, by npm's own `npm audit signatures` (every package's registry signature,
    and its attestations where it has them). Only then is the staged package moved into the prefix and its commands linked
    as npm links them."""
    REGISTRY = 'https://registry.npmjs.org'
    ISSUER = 'https://token.actions.githubusercontent.com'
    SLSA = 'https://slsa.dev/provenance/v1'
    SYSTEMS = {'x86_64': dict(os='linux', cpu='x64', libc='glibc'), 'aarch64': dict(os='linux', cpu='arm64', libc='glibc')}

    def prefix(self):
        """(the prefix the person's npm installs into, whether their ~/.npmrc names it); without one, ~/.local."""
        try:
            lines = (self.home / '.npmrc').read_text(errors='replace').splitlines()
        except OSError:
            lines = []
        for line in lines:
            key, sep, value = line.partition('=')
            if sep and key.strip() == 'prefix':
                value = value.strip().strip('"\'').replace('${HOME}', str(self.home)).replace('$HOME', str(self.home))
                if value.startswith('~/'):
                    value = str(self.home) + value[1:]
                if value.startswith('/'):
                    return Path(value), True
        return self.home / '.local', False

    @property
    def package(self):
        return self.row['package']

    @property
    def folder(self):
        return self.prefix()[0] / 'lib' / 'node_modules' / self.package

    @property
    def command(self):
        return self.prefix()[0] / 'bin' / self.row['command']

    def owns(self, target):
        """A command link of this way leads into the package's folder (npm writes it relative: ../lib/node_modules/...)."""
        resolved = Path(os.path.normpath(self.command.parent / target))
        return self.folder in resolved.parents

    def system(self):
        found = self.SYSTEMS.get(machine() or '')
        if not found:
            raise Refused(say('maker_missing', name=self.name, host='registry.npmjs.org', what=platform.machine()))
        return found

    def need_node(self, version, need):
        """The maker's own Node.js requirement (engines.node of this release), against this computer's Node.js."""
        found = node_version()
        if need and found and not npmtree.satisfies(found, need):
            raise Refused(say('maker_node_old', name=self.name, version=version, need=need, found=found))
        return found

    def resolve(self, version=None):
        """The maker's current release (the registry's `latest` tag) and the tree npm installs for it. VERSION is only for a
        proof that places an earlier release by this same way, so that the tool's own update can be watched reaching it;
        no card, action or command line passes one."""
        system = self.system()
        if version is None:
            tags = json.loads(read(f'{self.REGISTRY}/-/package/{npm_name(self.package)}/dist-tags', 1 << 20, self.name))
            version = str(tags.get('latest', ''))
        if not npmtree.VERSION.match(version):
            raise Refused(say('maker_missing', name=self.name, host='registry.npmjs.org', what=self.package + '@latest'))
        counted = {'requests': 1}

        def records(names):
            urls = {f'{self.REGISTRY}/{npm_name(name)}': name for name in names}
            counted['requests'] += len(urls)
            answers = fetch_many([(url, 'record') for url in urls], self.name)
            return {urls[url]: json.loads(data) for url, data in answers.items()}

        def detail(pairs):
            urls = {f'{self.REGISTRY}/{npm_name(name)}/{version}': (name, version) for name, version in pairs}
            counted['requests'] += len(urls)
            answers = fetch_many([(url, 'body') for url in urls], self.name)
            return {urls[url]: json.loads(data) for url, data in answers.items()}

        try:
            tree, uncounted = npmtree.resolve(self.package, version, records, system, detail)
        except npmtree.Unsupported as error:
            raise Refused(say('maker_missing', name=self.name, host='registry.npmjs.org', what=str(error)))
        root = tree[0]
        need = (root.get('engines') or {}).get('node', '')
        node = self.need_node(version, need)
        for manifest in tree:
            tarball = (manifest.get('dist') or {}).get('tarball', '')
            if not tarball.startswith(self.REGISTRY + '/'):
                raise Refused(say('maker_unverified', name=self.name, what=f'{manifest.get("name")}: record'))
        lengths = fetch_many([(manifest['dist']['tarball'], 'length') for manifest in tree], self.name)
        counted['requests'] += len(lengths)
        size = sum(lengths.values())
        unpacked = sum(int((manifest.get('dist') or {}).get('unpackedSize') or 0) for manifest in tree)
        dist = root['dist']
        return dict(version=version, package=self.package, size=size, unpacked=unpacked, count=len(tree), need=need, node=node,
                    uncounted=uncounted, requests=counted['requests'], source=dist['tarball'], host='registry.npmjs.org',
                    files=[dict(name=dist['tarball'].rsplit('/', 1)[-1], url=dist['tarball'], size=lengths[dist['tarball']],
                                integrity=dist.get('integrity', ''))])

    def checked(self, release):
        """A release as resolve made it: the package's own name, a version, the registry's address for its tarball."""
        item = release['files'][0]
        if release['package'] != self.package or not npmtree.VERSION.match(release['version']) \
                or not item['url'].startswith(f'{self.REGISTRY}/{self.package}/-/') \
                or not str(item.get('integrity', '')).startswith('sha512-') or not isinstance(item['size'], int):
            raise Refused(say('maker_unverified', name=self.name, what=self.package + ': record'))
        return release

    def npm_env(self, folder):
        """npm as the person, but with a private cache and configuration in FOLDER and npm's registry named: what is verified
        is what npm installs, whatever the person's own ~/.npmrc points at."""
        (folder / 'npmrc').write_text('')
        return dict(os.environ, HOME=str(self.home), PATH='/usr/bin:/bin', npm_config_cache=str(folder / 'cache'),
                    npm_config_userconfig=str(folder / 'npmrc'), npm_config_registry=self.REGISTRY + '/',
                    npm_config_update_notifier='false', npm_config_fund='false', npm_config_audit='false')

    def install(self, release):
        version, item = release['version'], release['files'][0]
        need = release.get('need', '')
        if need and not Path('/usr/bin/node').exists():
            raise Refused(say('maker_failed', name=self.name, why='/usr/bin/node'))
        self.need_node(version, need)
        self.check_free_command()
        prefix, named = self.prefix()
        room(self.name, self.home, release['size'] + 2 * release.get('unpacked', 0))
        cache = self.home / '.cache'
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='sparky-aptus-', dir=cache) as directory:
            folder = Path(directory)
            tarball = folder / item['name']
            curl(item['url'], tarball, item['size'], self.name)
            import base64
            with open(tarball, 'rb') as stream:
                own = 'sha512-' + base64.b64encode(hashlib.file_digest(stream, 'sha512').digest()).decode()
            # the record read again now: the signature and the provenance are checked against the registry's present answer
            manifest = json.loads(read(f'{self.REGISTRY}/{npm_name(self.package)}/{version}', 4 << 20, self.name))
            if own != item['integrity'] or manifest.get('dist', {}).get('integrity') != own \
                    or manifest.get('name') != self.package or manifest.get('version') != version:
                raise Refused(say('maker_unverified', name=self.name, what=item['name'] + ': SHA-512'))
            how = [self.verify_registry(folder, manifest)]
            if self.row.get('provenance'):
                how.append(self.verify_provenance(folder, tarball, version))
            print(say('maker_verified', name=self.name, version=version, how='; '.join(how)), flush=True)
            stage = folder / 'stage'
            env = self.npm_env(folder)
            result = subprocess.run(['/usr/bin/npm', 'install', '--global', '--prefix', str(stage), '--ignore-scripts',
                                     '--no-audit', '--no-fund', f'{self.package}@{version}'], cwd=folder, env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3600, errors='replace')
            staged = stage / 'lib' / 'node_modules' / self.package
            if result.returncode or not (staged / 'package.json').is_file():
                lines = [line for line in (result.stderr + result.stdout).splitlines() if line.strip()]
                raise Refused(say('maker_place_failed', name=self.name,
                                  why=(lines[-1][-200:] if lines else f'npm exit {result.returncode}')))
            if json.loads((staged / 'package.json').read_text()).get('version') != version:
                raise Refused(say('maker_unverified', name=self.name, what=self.package + ': version'))
            count = self.audit(staged, env)
            if count + 1 != release.get('count', count + 1):
                print(say('maker_npm_count', name=self.name, said=release['count'], count=count + 1), flush=True)
            bins = self.bins(staged)
            if self.row['command'] not in bins:
                raise Refused(say('maker_unpack', name=self.name, why='bin ' + self.row['command']))
            # place: the package's folder, then its command links, as npm makes them
            self.folder.parent.mkdir(parents=True, exist_ok=True)
            old = folder / 'previous'
            if self.folder.exists():
                shutil.move(str(self.folder), str(old))
            shutil.move(str(staged), str(self.folder))
            (prefix / 'bin').mkdir(parents=True, exist_ok=True)
            for name, target in bins.items():
                link = prefix / 'bin' / name
                if link.is_symlink() or not link.exists():
                    self.link(link, os.path.relpath(self.folder / target, link.parent))
        if not named:
            # the person's own npm global place from now on, as npm's documentation sets it (npm config set prefix)
            npmrc = self.home / '.npmrc'
            text = npmrc.read_text(errors='replace') if npmrc.exists() else ''
            self.write(npmrc, text + ('' if not text or text.endswith('\n') else '\n') + f'prefix={prefix}\n')
            print(say('maker_npm_prefix', path=str(npmrc), prefix=str(prefix)), flush=True)
        return dict(version=version, place=str(self.folder), command=str(self.command))

    def verify_registry(self, folder, manifest):
        """The registry's signature over NAME@VERSION:INTEGRITY, with the public key whose id the signature names (the
        registry's own key list, read now); openssl checks ECDSA P-256 with SHA-256, as npm audit signatures does."""
        import base64
        keys = json.loads(read(f'{self.REGISTRY}/-/npm/v1/keys', 1 << 20, self.name)).get('keys', [])
        signed = f'{manifest["name"]}@{manifest["version"]}:{manifest["dist"]["integrity"]}'
        (folder / 'signed').write_text(signed)
        for signature in manifest['dist'].get('signatures', []):
            key = next((key for key in keys if key.get('keyid') == signature.get('keyid')), None)
            if key is None:
                continue
            (folder / 'key.der').write_bytes(base64.b64decode(key['key']))
            (folder / 'signature').write_bytes(base64.b64decode(signature['sig']))
            pem = subprocess.run(['/usr/bin/openssl', 'pkey', '-pubin', '-inform', 'DER', '-in', str(folder / 'key.der'),
                                  '-out', str(folder / 'key.pem')], capture_output=True, text=True)
            result = subprocess.run(['/usr/bin/openssl', 'dgst', '-sha256', '-verify', str(folder / 'key.pem'), '-signature',
                                     str(folder / 'signature'), str(folder / 'signed')], capture_output=True, text=True)
            if not pem.returncode and not result.returncode and 'Verified OK' in result.stdout:
                return 'npm registry signature ' + signature['keyid']
        raise Refused(say('maker_unverified', name=self.name, what='npm registry signature'))

    def verify_provenance(self, folder, tarball, version):
        """The SLSA provenance the maker's GitHub workflow signed for this very tarball (cosign: the bundle npm keeps, a
        workflow under the maker's repository, GitHub's issuer, the tarball's digest in the statement)."""
        address = f'{self.REGISTRY}/-/npm/v1/attestations/{npm_name(self.package)}@{version}'
        path = folder / 'attestations.json'
        try:
            curl(address, path, 16 << 20, self.name)
        except Refused:
            raise Refused(say('maker_unverified', name=self.name, what='SLSA provenance: ' + address.split('/', 3)[3]))
        bundles = [item.get('bundle') for item in json.loads(path.read_bytes()).get('attestations', [])
                   if item.get('predicateType') == self.SLSA]
        if not bundles:
            raise Refused(say('maker_unverified', name=self.name, what='SLSA provenance: none'))
        (folder / 'provenance.json').write_text(json.dumps(bundles[0]))
        repository = self.row['provenance']
        tuf = folder / 'sigstore'
        tuf.mkdir()
        result = subprocess.run(['/usr/bin/cosign', 'verify-blob-attestation', '--new-bundle-format', '--bundle',
                                 str(folder / 'provenance.json'), '--type', 'slsaprovenance1', '--certificate-identity-regexp',
                                 '^' + re.escape(repository) + r'/\.github/workflows/', '--certificate-oidc-issuer', self.ISSUER,
                                 str(tarball)], env=dict(os.environ, TUF_ROOT=str(tuf)), capture_output=True, text=True,
                                errors='replace')
        if result.returncode or 'Verified OK' not in result.stdout + result.stderr:
            lines = [line for line in (result.stderr + result.stdout).splitlines() if line.strip() and 'deprecated' not in line]
            raise Refused(say('maker_unverified', name=self.name,
                              what='SLSA provenance: ' + (lines[-1][:240] if lines else f'cosign exit {result.returncode}')))
        return 'SLSA provenance, ' + repository

    def audit(self, staged, env):
        """npm's own check of every package it brought for the tool (their registry signatures, and attestations where
        they have them), run in the staged package's folder; returns how many packages npm placed under it."""
        count = packages(staged / 'node_modules')
        if not count:
            return 0
        result = subprocess.run(['/usr/bin/npm', 'audit', 'signatures', '--json'], cwd=staged, env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=1800, errors='replace')
        try:
            answer = json.loads(result.stdout)
        except ValueError:
            answer = None
        if result.returncode or not isinstance(answer, dict) or answer.get('invalid') or answer.get('missing'):
            names = [f'{item.get("name")}@{item.get("version")}' for item in
                     ((answer or {}).get('invalid', []) + (answer or {}).get('missing', []))] if isinstance(answer, dict) else []
            lines = [line for line in result.stderr.splitlines() if line.strip()]
            raise Refused(say('maker_unverified', name=self.name, what='npm audit signatures: ' +
                              (', '.join(names[:5]) or (lines[-1][:200] if lines else f'exit {result.returncode}'))))
        return count

    @staticmethod
    def bins(folder):
        """The commands a package links (package.json "bin"), as {name: path inside the package}."""
        try:
            manifest = json.loads((folder / 'package.json').read_text())
        except (OSError, ValueError):
            return {}
        found = manifest.get('bin') or {}
        if isinstance(found, str):
            found = {manifest['name'].rsplit('/', 1)[-1]: found}
        return {name: os.path.normpath(path) for name, path in found.items()
                if re.fullmatch(r'[A-Za-z0-9._-]+', name) and not os.path.normpath(path).startswith('..')}

    def present(self):
        link = self.command
        return link.is_symlink() and self.owns(Path(os.readlink(link))) and link.exists()

    def remove(self):
        """What npm uninstall --global takes: the package's folder and the command links that lead into it."""
        removed = []
        for name in {*self.bins(self.folder), self.row['command']}:
            link = self.command.parent / name
            if link.is_symlink() and self.owns(Path(os.readlink(link))):
                link.unlink()
                removed.append(str(link))
        if self.folder.is_dir():
            shutil.rmtree(self.folder)
            removed.append(str(self.folder))
        # a scope's folder (@google) goes with its last package, as npm uninstall leaves none behind
        scope = self.folder.parent
        if scope.name.startswith('@') and scope.is_dir() and not any(scope.iterdir()):
            scope.rmdir()
        return removed



def packages(modules):
    """How many packages npm placed under a node_modules folder (a scope's folder holds packages; each package may hold its
    own node_modules)."""
    count = 0
    if not modules.is_dir():
        return 0
    for entry in sorted(modules.iterdir()):
        if entry.name.startswith('.') or not entry.is_dir() or entry.is_symlink():
            continue
        for package in (sorted(entry.iterdir()) if entry.name.startswith('@') else [entry]):
            if (package / 'package.json').is_file():
                count += 1 + packages(package / 'node_modules')
    return count


def place(row, user):
    """Where the copy goes, as the card says it: the row's place, and for the npm way the person's own npm prefix."""
    if row.get('maker') != 'npm' or user is None:
        return row['place']
    maker = Npm(Path(user.pw_dir), row)
    home = str(Path(user.pw_dir))

    def short(path):
        return '~' + str(path)[len(home):] if str(path).startswith(home + '/') else str(path)
    return f'{short(maker.folder)}, {short(maker.command)}'


def shadowed(row):
    """Another program of the system with the same command name (Debian's dsh, the distributed shell, against DeepSeek
    Harness's dsh), or None: the person's own copy comes first in their PATH, and the card says so."""
    for folder in ('/usr/local/bin', '/usr/bin', '/bin'):
        path = Path(folder) / row['command']
        if path.exists() and not (folder == '/bin' and Path('/bin').resolve() == Path('/usr/bin')):
            return str(path)
    return None


def size_text(release):
    """The sentence a card and an action say before the download, read from the maker just now."""
    if 'count' in release:
        return say('maker_size_npm', size=human(release['size']), bytes=f"{release['size']:,}", count=release['count'],
                   unpacked=human(release['unpacked']), version=release['version'], host=release['host'])
    return say('maker_size', size=human(release['size']), bytes=f"{release['size']:,}", version=release['version'],
               host=release['host'])


def dearmor(text):
    """The binary key of an ASCII-armoured OpenPGP public key block (RFC 9580, section 6), for gpgv's --keyring."""
    import base64
    lines = text.replace('\r', '').split('\n')
    try:
        start = lines.index('-----BEGIN PGP PUBLIC KEY BLOCK-----') + 1
        end = lines.index('-----END PGP PUBLIC KEY BLOCK-----', start)
    except ValueError:
        raise Refused(say('maker_unverified', name='OpenPGP', what='key'))
    body = lines[start:end]
    while body and ':' in body[0]:
        body.pop(0)
    data = ''.join(line.strip() for line in body if line.strip() and not line.startswith('='))
    return base64.b64decode(data, validate=True)


class Receita(Maker):
    """The Receita Federal's income tax program (IRPF), installed from the Receita's own Linux installer, read on 2026-12-17.
    The Receita's download page lists every year's installer; the newest year's Linux file is the current one, found when the
    person asks (nothing of it is pinned here: the year changes each March and the version several times a season). The file is
    an install4j installer that carries its own Java 17, runs with no administrator and no terms screen (-q -dir DIR), and
    leaves a program that updates itself from the Receita's own update record (latest.xml) and keeps the person's declarations in
    ~/ProgramasRFB, outside its folder. A year is a folder of its own, so last year's program stays for a rectification.
    The Receita publishes no checksum for the file, so what is checked is: the connection to the Receita's host (TLS), the size
    its HEAD gave, and, after the installer ran, SERPRO's signature on the launcher archive irpf.jar (receitajar.py). The
    installer runs as the person into a private folder next to the final one; on any failure all of it is removed."""
    INDEX = 'https://www.gov.br/receitafederal/pt-br/centrais-de-conteudo/download/pgd/dirpf'
    HOST = 'downloadirpf.receita.fazenda.gov.br'
    LINK = re.compile(r'https://downloadirpf\.receita\.fazenda\.gov\.br/irpf/([0-9]{4})/irpf/arquivos/IRPF\1Linux-x86_64v([0-9]+(?:\.[0-9]+)*)\.(?:sh\.)?bin')
    SIGNER = 'SERVICO FEDERAL DE PROCESSAMENTO DE DADOS (SERPRO)'
    MARK = '.aptus-receita'
    done = 'receita_installed'
    silent = 'receita_silent'
    # the installer's own files and the program's, about three times the download (measured: 110 MB file, 150 MB installed)
    TIMES = 3

    # one record, one lock and one work-folder name with SparkyLinux's own app center, which this package depends on: both install
    # into the same folder (the shell's `.aptus-receita` is key=value lines, its lock `.aptus-lock`, its work folders `.aptus.*`)
    LOCK = '.aptus-lock'
    WORK = '.aptus.'
    # what the entry placed (every path of the edition's folder, NUL-separated, written by both app centers) and the mark of a folder
    # that holds only what is the person's after a removal
    PLACED = '.aptus-placed'
    KEPT = '.aptus-kept'
    # the program's own saved options: its node in Java's file-backed preferences (read from the program: PlataformaIRPFPGD and
    # ControladorGui.getIRPFPreferences keep CacheNILigado and CacheNIMsgInicial there). Nothing else is an option: the
    # declarations and every other file of the program are the person's
    OPTIONS = ('.java', '.userPrefs', 'serpro', 'ppgd', 'irpf')

    @property
    def base(self):
        return self.home / '.local' / 'share' / 'receita-federal'

    @property
    def menu(self):
        return self.home / '.local' / 'share' / 'applications'

    def folders(self):
        """The editions this entry placed: folders IRPFyyyy holding its mark, newest year first."""
        found = []
        if self.base.is_dir():
            for folder in sorted(self.base.iterdir(), reverse=True):
                if re.fullmatch(r'IRPF[0-9]{4}', folder.name) and folder.is_dir() and not folder.is_symlink() \
                        and (folder / self.MARK).is_file():
                    found.append(folder)
        return found

    @property
    def command(self):
        folders = self.folders()
        return (folders[0] / folders[0].name) if folders else self.base / 'IRPF'

    def present(self):
        return any((folder / folder.name).is_file() for folder in self.folders())

    def years(self):
        return [folder.name[4:] for folder in self.folders()]

    def report(self):
        """What the newest placed edition says it is, from the mark the entry wrote: 'IRPF 2026 1.5'."""
        folder = self.folders()[0]
        mark = self.read_mark(folder)
        try:
            return f'IRPF {mark["year"]} {mark["version"]}'
        except KeyError:
            return f'IRPF {folder.name[4:]}'

    @staticmethod
    def read_mark(folder, name=None):
        """The record both app centers write: key=value lines (year, version, source, size). Read as text, never run."""
        found = {}
        try:
            for line in (folder / (name or Receita.MARK)).read_text(errors='replace').splitlines():
                key, _, value = line.partition('=')
                if key in ('year', 'version', 'source', 'size'):
                    found[key] = value.strip()
        except OSError:
            pass
        return found

    def owns(self, target):
        return any(Path(target) == folder / folder.name for folder in self.folders())

    def resolve(self):
        if machine() != 'x86_64':
            raise Refused(say('maker_missing', name=self.name, host=self.HOST, what=platform.machine()))
        page = read(self.INDEX, 16 << 20, self.name).decode('utf-8', 'replace')
        found = {(int(m[1]), tuple(int(n) for n in m[2].split('.'))): m[0] for m in self.LINK.finditer(page)}
        if not found:
            raise Refused(say('receita_page', name=self.name, page=self.INDEX))
        year, numbers = max(found)
        url = found[(year, numbers)]
        version = '.'.join(map(str, numbers))
        size = length(url, self.name)
        return dict(version=f'{version} (IRPF {year})', number=version, year=str(year), files=[dict(name=url.rsplit('/', 1)[-1], url=url, size=size)],
                    size=size, source=url, host=self.HOST)

    def checked(self, release):
        match = self.LINK.fullmatch(str(release['files'][0]['url'])) if len(release.get('files', [])) == 1 else None
        if not match or match[1] != release['year'] or match[2] != release['number'] or not isinstance(release['files'][0]['size'], int):
            raise Refused(say('maker_unverified', name=self.name, what='the Receita’s address'))
        return release

    def newer(self, release):
        """The Receita now offers a year this person has not got."""
        return release['year'] not in self.years()

    @contextlib.contextmanager
    def locked(self):
        """One installation or removal at a time for this person: a lock on a file of the base folder (the file is the lock, so it
        is checked to be the one the path names now). A second run says so and changes nothing. The lock file goes with the last
        of the base folder, and an empty base folder made for this try goes too."""
        existed = self.base.is_dir()
        self.base.mkdir(parents=True, exist_ok=True)
        path = self.base / self.LOCK
        held = None
        try:
            for _ in range(5):
                held = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
                try:
                    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    os.close(held)
                    held = None
                    raise Refused(say('receita_busy', name=self.name))
                try:
                    if os.fstat(held).st_ino == os.stat(path).st_ino:
                        break
                except OSError:
                    pass
                os.close(held)
                held = None
            else:
                raise Refused(say('receita_busy', name=self.name))
            yield
        finally:
            if held is not None:
                try:
                    path.unlink()
                except OSError:
                    pass
                os.close(held)
            if self.base.is_dir() and not any(self.base.iterdir()) and (held is not None or not existed):
                try:
                    self.base.rmdir()
                except OSError:
                    pass

    def install(self, release):
        with self.locked():
            # a work folder left by a run that was killed (a few hundred megabytes) goes first, under the lock, after the working
            # edition a two-rename swap cut between its renames left in it goes back to its place
            self.return_previous()
            self.clean_work()
            # the terminal closed or SIGTERM: leave through the work folder's own cleanup
            try:
                for number in (signal.SIGHUP, signal.SIGTERM):
                    signal.signal(number, lambda *_: sys.exit(1))
            except ValueError:
                pass
            return self._install(release)

    def placed(self, folder):
        """The paths this entry placed in FOLDER (relative), or None when the list is missing or cannot be read."""
        try:
            data = (folder / self.PLACED).read_bytes()
        except OSError:
            return None
        return {item.decode('utf-8', 'surrogateescape') for item in data.split(b'\0') if item}

    def write_placed(self, folder):
        paths = []
        for root, dirs, files in os.walk(folder):
            for name in dirs + files:
                relative = os.path.relpath(os.path.join(root, name), folder)
                if relative != self.PLACED:
                    paths.append(relative)
            # a link to a folder is listed and never entered
            dirs[:] = [name for name in dirs if not os.path.islink(os.path.join(root, name))]
        (folder / self.PLACED).write_bytes(b''.join(item.encode('utf-8', 'surrogateescape') + b'\0' for item in sorted(paths)))

    def theirs(self, folder, placed):
        """What the entry did not place: the top-most paths of FOLDER that are not in PLACED (the person's files and folders)."""
        found = []
        for root, dirs, files in os.walk(folder):
            for name in sorted(dirs + files):
                relative = os.path.relpath(os.path.join(root, name), folder)
                if relative in (self.PLACED, self.KEPT, self.MARK) and root == str(folder):
                    continue
                if relative not in placed:
                    found.append(relative)
            dirs[:] = [name for name in dirs if os.path.relpath(os.path.join(root, name), folder) in placed
                       and not os.path.islink(os.path.join(root, name))]
        return found

    @staticmethod
    def same(first, second):
        if first.is_symlink() or second.is_symlink():
            return first.is_symlink() and second.is_symlink() and os.readlink(first) == os.readlink(second)
        if first.is_dir() and second.is_dir():
            names = sorted(os.listdir(first))
            return names == sorted(os.listdir(second)) and all(Receita.same(first / name, second / name) for name in names)
        return first.is_file() and second.is_file() and first.read_bytes() == second.read_bytes()

    def put(self, source, target, conflicts):
        """One of the person's paths into the new edition's folder, at the same place, with the same bytes (verified); where the
        new edition has something of that name, both are kept and the person's gets '.yours' (the pair goes into CONFLICTS)."""
        if source.is_dir() and not source.is_symlink() and target.is_dir() and not target.is_symlink():
            for name in sorted(os.listdir(source)):
                self.put(source / name, target / name, conflicts)
            return
        if not os.path.lexists(target):
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir() and not source.is_symlink():
                shutil.copytree(source, target, symlinks=True)
            else:
                shutil.copy2(source, target, follow_symlinks=False)
        elif self.same(source, target):
            return
        else:
            number, alternative = 1, target.with_name(target.name + '.yours')
            while os.path.lexists(alternative):
                number += 1
                alternative = target.with_name(f'{target.name}.yours{number}')
            if source.is_dir() and not source.is_symlink():
                shutil.copytree(source, alternative, symlinks=True)
            else:
                shutil.copy2(source, alternative, follow_symlinks=False)
            conflicts.append((target, alternative))
            target = alternative
        if not self.same(source, target):
            raise OSError(5, f'the copy of {source} is not the same as the original')

    def keep_theirs(self, old, new, placed):
        """Everything in OLD that the entry did not place goes into NEW, verified; nothing is removed from OLD. Returns the
        conflicts. Raises OSError when a copy fails, before anything was changed."""
        conflicts = []
        for relative in self.theirs(old, placed):
            self.put(old / relative, new / relative, conflicts)
        for mine, kept in conflicts:
            print(say('receita_yours', name=self.name, mine=str(mine.relative_to(new)), kept=str(kept.relative_to(new))), flush=True)
        return conflicts

    def discard(self, edition, year=None):
        """An edition of this entry goes: the files it placed (by its list), never anything else. What is the person's stays, with
        its path said and a mark so that a later installation of this year keeps it; where the list is missing nothing is
        deleted. Returns 'gone' (the folder is gone), 'kept' (the program is gone, files of the person's are left) or
        'untouched' (the list is missing: nothing was deleted, the program is still there)."""
        placed = self.placed(edition)
        if placed is None:
            print(say('receita_no_list', name=self.name, path=str(edition)), flush=True)
            return 'untouched'
        # files and links first, then the folders, deepest first, only the empty ones
        for relative in sorted(placed, key=lambda item: -item.count('/')):
            path = edition / relative
            try:
                if path.is_symlink() or path.is_file():
                    path.unlink()
                elif path.is_dir():
                    path.rmdir()
            except OSError:
                pass
        for name in (self.PLACED, self.MARK):
            try:
                (edition / name).unlink()
            except OSError:
                pass
        try:
            edition.rmdir()
            return 'gone'
        except OSError:
            pass
        (edition / self.KEPT).write_text(f'year={year or edition.name[4:]}\n')
        print(say('receita_data_stays', name=self.name, path=str(edition)), flush=True)
        return 'kept'

    def discard_aside(self, aside, year):
        """discard() for an edition in a work folder; a program that went from there counts for the removal (its options go too)."""
        state = self.discard(aside, year)
        if state != 'untouched':
            self.went_aside = True
        return state

    def running(self):
        """The program is open: a process of this person whose command line holds the program's own Java in this folder."""
        mark = str(self.base) + '/IRPF'
        for entry in Path('/proc').iterdir():
            if not entry.name.isdigit():
                continue
            try:
                if entry.stat().st_uid != os.geteuid():
                    continue
                if mark in (entry / 'cmdline').read_bytes().decode('utf-8', 'replace'):
                    return True
            except OSError:
                continue
        return False

    def clear_options(self):
        """The program's saved options go (a fault kept in them goes with them); the declarations and every other data stay."""
        node = self.home.joinpath(*self.OPTIONS)
        if node.is_dir():
            shutil.rmtree(node, ignore_errors=True)
        # said only after looking: a node that could not be deleted is still there
        if os.path.lexists(node):
            print(say('receita_options_stay', name=self.name, path=str(node), data=str(self.home / 'ProgramasRFB')), flush=True)
            return False
        print(say('receita_options_cleared', name=self.name, data=str(self.home / 'ProgramasRFB')), flush=True)
        return True

    def return_previous(self, strict=True):
        """Under the lock, before any work folder is deleted: an edition left in a work folder by a run that was cut off is
        settled, and nothing of the person's is deleted.
        - `previous` whose year has no folder goes back to its place (and its menu entry is written again);
        - a `previous` that cannot go back, or whose year folder is not ours: an installation stops there (Kept, naming the
          path); a removal goes on, and discards what the entry placed in it (its list), keeping the person's files;
        - an edition (`previous`, or the old one left in the work folder by an exchange) whose year folder is one of ours is
          stale: what is the person's in it goes into the year's folder first, then it goes (where its list is missing it stays).
        - an edition in a work folder whose year has no folder (a stage cut before its swap, or the earlier edition a reinstall
          kept because its list was missing) goes only by its list (discard): never a whole folder at once.
        What stays in a work folder is not the installed program (no menu entry, not reported): its path is said, and it does not
        make a removal fail."""
        for work in sorted(self.base.glob(self.WORK + '*')):
            for aside in sorted(work.iterdir()) if work.is_dir() else []:
                if aside.name != 'previous' and not re.fullmatch(r'IRPF[0-9]{4}', aside.name):
                    continue
                if aside.is_symlink():
                    continue
                edition = (aside / self.MARK).is_file()
                if not edition and not (aside / self.KEPT).is_file():
                    continue
                year = self.read_mark(aside, None if edition else self.KEPT).get('year', '')
                if not re.fullmatch(r'[0-9]{4}', year):
                    continue
                final = self.base / f'IRPF{year}'
                if not os.path.lexists(final):
                    if edition and aside.name != 'previous':
                        self.discard_aside(aside, year)
                        continue
                    try:
                        aside.rename(final)
                    except OSError:
                        if strict:
                            raise Kept(say('receita_not_returned', name=self.name, year=year, path=str(aside), place=str(final)))
                        self.discard_aside(aside, year)
                        continue
                    if edition:
                        self.menu.mkdir(parents=True, exist_ok=True)
                        self.write_menu(year, final)
                        print(say('receita_returned', name=self.name, year=year), flush=True)
                    continue
                ours = final.is_dir() and not final.is_symlink() and ((final / self.MARK).is_file() or (final / self.KEPT).is_file())
                if not ours:
                    if strict:
                        raise Kept(say('receita_not_returned', name=self.name, year=year, path=str(aside), place=str(final)))
                    self.discard_aside(aside, year)
                    continue
                placed = self.placed(aside) if edition else set()
                if placed is None:
                    print(say('receita_no_list', name=self.name, path=str(aside)), flush=True)
                    continue
                try:
                    self.keep_theirs(aside, final, placed)
                except OSError:
                    if strict:
                        raise Kept(say('receita_not_returned', name=self.name, year=year, path=str(aside), place=str(final)))
                    continue
                # everything of the person's in it is now in the year's folder, verified, and what is left was placed by the entry
                shutil.rmtree(aside, ignore_errors=True)

    def clean_work(self):
        """The work folders that hold no edition any more go; one that still holds an edition (its list missing, a copy that
        failed) stays, and its path was said."""
        for leftover in self.base.glob(self.WORK + '*'):
            if leftover.is_dir() and any(child.is_dir() and not child.is_symlink() and ((child / self.MARK).is_file() or (child / self.KEPT).is_file())
                                         for child in leftover.iterdir()):
                continue
            shutil.rmtree(leftover, ignore_errors=True)

    @staticmethod
    def exchange(first, second):
        """Two folders change places in one rename of the kernel (renameat2 with RENAME_EXCHANGE); raises OSError where the
        file system or the system refuses."""
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.renameat2(-100, os.fsencode(first), -100, os.fsencode(second), 2) != 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))

    def swap(self, stage, final, folder):
        """The tested new edition takes the place of the year's old one, which goes into the work folder with it. One exchange
        where the file system allows it; where it refuses, two renames in a row with the signals held, the old edition going back
        if the second fails. Returns what was done, for the person to read."""
        if not final.exists():
            stage.rename(final)
            return 'placed'
        try:
            self.exchange(stage, final)
            return 'exchanged'
        except OSError:
            pass
        held = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGHUP, signal.SIGINT, signal.SIGTERM})
        try:
            try:
                final.rename(folder / 'previous')
            except OSError:
                raise Refused(say('receita_move', name=self.name))
            try:
                stage.rename(final)
            except OSError:
                try:
                    (folder / 'previous').rename(final)
                except OSError:
                    raise Kept(say('receita_kept_work', name=self.name, path=str(folder / 'previous')))
                raise Refused(say('receita_move', name=self.name))
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, held)
        return 'renamed'

    def _install(self, release):
        year, number, item = release['year'], release['number'], release['files'][0]
        final = self.base / f'IRPF{year}'
        if os.path.lexists(final) and not (final / self.MARK).is_file() and not (final / self.KEPT).is_file():
            raise Refused(say('maker_not_ours', name=self.name, path=str(final)))
        # told before the download, not after some hundred megabytes (checked again just before the swap)
        if os.path.lexists(final) and self.running():
            raise Refused(say('receita_running', name=self.name))
        self.base.mkdir(parents=True, exist_ok=True)
        room(self.name, self.home, item['size'] * self.TIMES)
        directory = tempfile.mkdtemp(prefix=self.WORK, dir=self.base)
        keep = False
        try:
            folder = Path(directory)
            installer = folder / item['name']
            curl(item['url'], installer, item['size'], self.name)
            if installer.stat().st_size != item['size']:
                raise Refused(say('maker_unverified', name=self.name, what=item['name'] + ': size'))
            stage = folder / f'IRPF{year}'
            # the installer's own unattended mode: no window, no terms screen, a folder of the person's own, no administrator
            env = {key: value for key, value in os.environ.items() if key in KEEP or key in ('HOME', 'USER', 'LOGNAME', 'PATH')}
            env['TMPDIR'] = str(folder)
            try:
                result = subprocess.run(['/bin/sh', str(installer), '-q', '-dir', str(stage)], env=env, cwd=str(folder),
                                        stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace', timeout=900)
            except subprocess.TimeoutExpired:
                raise Refused(say('maker_place_failed', name=self.name, why='900 s'))
            if result.returncode or not (stage / f'IRPF{year}').is_file() or not (stage / 'irpf.jar').is_file():
                # the installer's own last two lines (its first line only names the folder), in its own words
                lines = [line.strip() for line in (result.stderr + result.stdout).splitlines() if line.strip()]
                why = ' '.join(lines[-2:])[:240] or f'exit {result.returncode}'
                raise Refused(say('maker_place_failed', name=self.name, why=why))
            try:
                import receitajar
                subject, count = receitajar.verify(stage / 'irpf.jar', self.SIGNER)
            except receitajar.Unchecked as error:
                raise Refused(say('receita_unchecked', name=self.name, why=str(error)[:240]))
            except (receitajar.Unsigned, OSError, ValueError) as error:
                raise Refused(say('maker_unverified', name=self.name, what='irpf.jar: ' + str(error)[:240]))
            print(say('maker_verified', name=self.name, version=release['version'],
                      how=f'irpf.jar, {count} files, signed by {self.SIGNER}, certificate chain trusted by this computer; the signature\u2019s date and revocation are not checked'), flush=True)
            (stage / self.MARK).write_text(f"year={year}\nversion={number}\nsource={item['url']}\nsize={item['size']}\n")
            self.write_placed(stage)
            # the new edition is tested where it stands, in the work folder, before it takes any place
            good, java = self.check(stage)
            if not good:
                raise Refused(say('receita_silent', name=self.name, command=self.row['command'], why=java[-200:]))
            print(say('receita_tested', name=self.name, java=java), flush=True)
            self.menu.mkdir(parents=True, exist_ok=True)
            reinstall = (final / self.MARK).is_file()
            if os.path.lexists(final):
                if self.running():
                    raise Refused(say('receita_running', name=self.name))
                # what the entry did not place in the earlier edition is the person's: it goes into the new one first, verified,
                # so a failure here changes nothing; where the list of placed files is missing nothing of the old one is deleted
                placed = self.placed(final) if reinstall else set()
                if placed is None:
                    print(say('receita_no_list', name=self.name, path=str(final)), flush=True)
                    keep = True
                else:
                    try:
                        self.keep_theirs(final, stage, placed)
                    except OSError as error:
                        raise Refused(say('maker_failed', name=self.name, why=str(error)[-300:]))
            self.swap(stage, final, folder)
            if os.path.lexists(final / self.KEPT):
                (final / self.KEPT).unlink()
            self.write_menu(year, final)
            if reinstall:
                self.clear_options()
        except Kept:
            keep = True
            raise
        finally:
            if not keep:
                shutil.rmtree(directory, ignore_errors=True)
        return dict(version=release['version'], place=str(final), command=str(final / f'IRPF{year}'))

    def write_menu(self, year, final):
        """The program's own launcher and icon (the installer's), in a menu entry of the person's own."""
        wm = ''
        for source in sorted((final / '.install4j').glob(f'install4j_*-IRPF{year}.desktop')):
            wm = next((line for line in source.read_text(errors='replace').splitlines() if line.startswith('StartupWMClass=')), '')
        lines = ['[Desktop Entry]', 'Type=Application', f'Name=IRPF {year}', 'Comment=Receita Federal',
                 f'Exec="{final}/IRPF{year}"', f'Icon={final}/.install4j/IRPF{year}.png', 'Categories=Office;Finance;', wm,
                 'X-Sparky-APTus=receita']
        self.write(self.menu / f'receita-irpf{year}.desktop', '\n'.join(line for line in lines if line) + '\n')

    def check(self, folder):
        """The program's own Java starts, and the libraries its window needs are on this computer, in FOLDER (the work folder
        before the swap, the place after it): (True, Java's first line) or (False, what failed)."""
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.home)}
        try:
            java = subprocess.run([str(folder / 'jre' / 'bin' / 'java'), '-Djava.awt.headless=true', '-version'], capture_output=True, text=True,
                                  timeout=60, stdin=subprocess.DEVNULL, errors='replace', env=env)
            text = ' '.join((java.stderr or java.stdout).split())
            if java.returncode:
                return False, text or f'exit {java.returncode}'
            ldd = subprocess.run(['/usr/bin/ldd', str(folder / 'jre' / 'lib' / 'libawt_xawt.so')], capture_output=True, text=True,
                                 timeout=60, errors='replace', env=dict(env, LD_LIBRARY_PATH=f'{folder}/jre/lib/server:{folder}/jre/lib'))
        except (OSError, subprocess.TimeoutExpired) as error:
            return False, str(error)
        absent = sorted({line.split()[0] for line in ldd.stdout.splitlines() if 'not found' in line})
        if absent:
            return False, 'missing: ' + ', '.join(absent)
        return True, ' '.join((java.stderr or java.stdout).splitlines()[0].split())

    def answer(self, version):
        """The same answer in the edition's place, after the swap."""
        good, text = self.check(self.folders()[0])
        return (True, self.report()) if good else (False, text)

    def undo(self, result):
        """Nothing to undo: the new edition is tested in the work folder before it takes any place, so a failed test never
        touched what the person had. (Without this the generic undo would remove every edition.)"""
        return False

    def remove(self):
        """Every edition this entry placed, by its list of placed files, and its menu entries, and the program's saved options.
        What the entry did not place is the person's and stays (the declarations in ~/ProgramasRFB, the program's records and
        any file of the person's inside the program's folder); the text says where."""
        removed = []
        if not self.base.is_dir():
            return removed
        with self.locked():
            if self.running():
                raise Refused(say('receita_running', name=self.name))
            left = []
            self.went_aside = False
            self.return_previous(strict=False)
            went = self.went_aside
            for folder in self.folders():
                state = self.discard(folder)
                if state == 'untouched':
                    # nothing was deleted: the program is still there, so its menu entry and its saved options stay
                    left.append(str(folder))
                    continue
                went = True
                if state == 'gone':
                    removed.append(str(folder))
                entry = self.menu / f'receita-irpf{folder.name[4:]}.desktop'
                if entry.is_file() and 'X-Sparky-APTus=receita' in entry.read_text(errors='replace'):
                    entry.unlink()
                    removed.append(str(entry))
            self.clean_work()
            if left:
                # a program that uses the saved options is still there: they stay, and the person is told what was not removed
                raise Refused(say('receita_not_removed', name=self.name, path=', '.join(left)))
            if went:
                self.clear_options()
        return removed


class OpenLogi(Maker):
    """AprilNEA's OpenLogi, a Debian package of its maker's own (packaging/linux/install.sh, read on 2026-12-17 at the maker's
    main branch): the installer asks https://github.com/AprilNEA/OpenLogi/releases/latest where it leads (a redirect to
    releases/tag/vX.Y.Z; no API, so no hourly limit of a code host's API), downloads openlogi-vX.Y.Z-linux-ARCH.deb, its .minisig
    and SHA256SUMS from releases/download/vX.Y.Z/, verifies the package with minisign against the public key written in that
    script, then against exactly one valid entry of SHA256SUMS, and only then runs the package manager as the administrator.
    This class is the first half, run as an account with no rights (makers.py resolve and fetch): it reads the tag the same way
    and the three sizes from the host, and fetches the three files into a folder of its own. The administrator's half
    (signeddeb.py) copies them, verifies them and installs. Nothing of the release is written in this package: no version, no
    size, no digest; the public key is the maker's trust anchor and the row's "signer"."""
    RELEASES = 'https://github.com/AprilNEA/OpenLogi/releases'
    ARCHITECTURES = {'amd64': 'amd64', 'x86_64': 'amd64', 'aarch64': 'arm64', 'arm64': 'arm64'}
    # the grammar of the maker's own validate_version
    VERSION = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z]+(?:[.-][0-9A-Za-z]+)*)?')
    LIMIT = 1 << 30

    @property
    def command(self):
        return Path('/usr/bin/openlogi-desktop')

    def present(self):
        result = subprocess.run(['/usr/bin/dpkg-query', '-W', '-f=${db:Status-Status}', self.row['package']],
                                capture_output=True, text=True)
        return result.returncode == 0 and result.stdout == 'installed'

    def architecture(self):
        return self.ARCHITECTURES.get(platform.machine())

    def names(self, version, architecture):
        deb = f'openlogi-v{version}-linux-{architecture}.deb'
        return [deb, deb + '.minisig', 'SHA256SUMS']

    def url(self, version, name):
        return f'{self.RELEASES}/download/v{version}/{name}'

    def latest(self):
        """The version the maker's own page calls the latest release: where /releases/latest redirects (one page request that
        is not followed, as the maker's installer reads it)."""
        url = self.RELEASES + '/latest'
        host = url.split('/')[2]
        with tempfile.TemporaryDirectory(prefix='sparky-aptus-answer-') as directory:
            dump = Path(directory) / 'headers'
            argv = [part for part in CURL if part != '--location']
            argv += ['--head', '--output', os.devnull, '--max-time', '60', '--dump-header', str(dump), '--write-out', '%{http_code}', url]
            result = subprocess.run(argv, capture_output=True, text=True, errors='replace')
            headers = last_headers(dump)
        status = int(result.stdout.strip()[-3:]) if result.stdout.strip()[-3:].isdigit() else 0
        if result.returncode in UNTRUSTED:
            raise Refused(say('maker_untrusted', name=self.name, host=host, code=result.returncode))
        if result.returncode or not status:
            raise Refused(say('maker_offline', name=self.name, host=host, code=result.returncode))
        if not 300 <= status < 400:
            raise Refused(answered(url, self.name, status, headers))
        where = headers.get('location', '')
        prefix = self.RELEASES + '/tag/'
        if not where.startswith(prefix):
            raise Refused(say('maker_moved', name=self.name, host=host, where=shown(where)))
        tag = where[len(prefix):]
        if not (tag.startswith('v') and self.VERSION.fullmatch(tag[1:])):
            raise Refused(say('maker_tag', name=self.name, host=host, tag=shown(tag)))
        return tag[1:]

    def resolve(self):
        architecture = self.architecture()
        if not architecture:
            raise Refused(say('vendor_architecture', name=self.name, architecture=platform.machine()))
        version = self.latest()
        files = []
        for name in self.names(version, architecture):
            url = self.url(version, name)
            files.append(dict(name=name, url=url, size=length(url, self.name)))
        return dict(version=version, architecture=architecture, files=files, size=sum(item['size'] for item in files),
                    source=files[0]['url'], host='github.com')

    def checked(self, release):
        """A release as resolve made it: every address is the maker's own form for that version, architecture and file."""
        version, architecture = str(release.get('version')), str(release.get('architecture'))
        if not self.VERSION.fullmatch(version) or architecture not in ('amd64', 'arm64') or architecture != self.architecture():
            raise Refused(say('maker_unverified', name=self.name, what='release: record'))
        wanted = self.names(version, architecture)
        files = release.get('files', [])
        if [item.get('name') for item in files] != wanted:
            raise Refused(say('maker_unverified', name=self.name, what='release: files'))
        for item in files:
            if item['url'] != self.url(version, item['name']) or not isinstance(item['size'], int) \
                    or not 0 < item['size'] <= self.LIMIT:
                raise Refused(say('maker_unverified', name=self.name, what=item['name'] + ': record'))
        return release

    def fetch(self, release, folder):
        """The three files of the checked release into FOLDER, each bounded by the size the host gave; nothing here trusts them."""
        folder = Path(folder)
        for item in release['files']:
            path = folder / item['name']
            curl(item['url'], path, item['size'], self.name)
            if path.stat().st_size != item['size']:
                raise Refused(say('maker_unverified', name=self.name, what=item['name'] + ': size'))
        return dict(folder=str(folder))


MAKERS = {'codex': Codex, 'claude': Claude, 'npm': Npm, 'receita': Receita, 'openlogi': OpenLogi}


def main(argv):
    from catalogue import entry
    if argv[1:2] == ['fetch'] and len(argv) == 4:
        extra = argv[3]
        argv = argv[:3]
    else:
        extra = None
    if len(argv) != 3 or argv[1] not in ('resolve', 'install', 'remove', 'version', 'fetch') or os.geteuid() == 0 \
            or (argv[1] == 'fetch') != (extra is not None):
        return 2
    row = entry(argv[2])
    maker = MAKERS[row['maker']](Path(os.environ['HOME']), row)
    try:
        if argv[1] == 'resolve':
            result = maker.resolve()
        elif argv[1] == 'install':
            # the release this person's resolve read a moment ago (its size was said); its addresses are checked again
            result = maker.install(maker.checked(json.loads(sys.stdin.read())))
            good, answer = maker.answer(result['version'])
            if not good:
                getattr(maker, 'undo', lambda _: maker.remove())(result)
                raise Refused(say(getattr(maker, 'silent', 'maker_silent'), name=row['name'], command=row['command'], why=answer[-200:]))
            result['answer'] = answer
            print(say(getattr(maker, 'done', 'maker_installed'), name=row['name'], version=answer, path=str(maker.command)), flush=True)
        elif argv[1] == 'fetch':
            # the release this account's resolve read a moment ago, its addresses checked again; the files go to the folder named
            result = maker.fetch(maker.checked(json.loads(sys.stdin.read())), extra)
        elif argv[1] == 'remove':
            result = dict(removed=maker.remove())
        else:
            result = dict(present=maker.present())
    except Refused as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as error:
        print(say('maker_failed', name=row['name'], why=str(error)[-300:]), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))

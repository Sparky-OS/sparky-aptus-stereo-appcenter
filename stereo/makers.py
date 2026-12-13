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

Run as a program (only as the person): makers.py resolve ID | install ID (the resolved release on stdin) | remove ID | version ID.
"""
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASE, messages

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


def run_as(user, command, row, stdin=None, echo=False):
    """Run makers.py COMMAND ROW-ID as USER; the person's side says its own failures in their language on stderr. Returns stdout."""
    argv, env = as_person(user, [PYTHON, '-I', str(BASE / 'makers.py'), command, row['id']])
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


MAKERS = {'codex': Codex, 'claude': Claude}


def main(argv):
    from catalogue import entry
    if len(argv) != 3 or argv[1] not in ('resolve', 'install', 'remove', 'version') or os.geteuid() == 0:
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
                maker.remove()
                raise Refused(say('maker_silent', name=row['name'], command=row['command'], why=answer[-200:]))
            result['answer'] = answer
            print(say('maker_installed', name=row['name'], version=answer, path=str(maker.command)), flush=True)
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

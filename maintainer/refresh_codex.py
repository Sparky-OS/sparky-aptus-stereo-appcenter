#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Refresh the reviewed Linux x86-64 Codex CLI pin before an offline build."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

API = 'https://api.github.com/repos/openai/codex/releases/'
PROJECT = 'https://github.com/openai/codex'
ISSUER = 'https://token.actions.githubusercontent.com'
MEMBER = 'codex-x86_64-unknown-linux-musl'
ARCHIVE = MEMBER + '.tar.gz'
BUNDLE = MEMBER + '.sigstore'
TAG = re.compile(r'rust-v(\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?)', re.ASCII)


def fetch(url, path, limit):
    result = subprocess.run(['curl', '-q', '-4fsSL', '--proto', '=https', '--proto-redir', '=https',
                             '--max-time', '300', '--max-filesize', str(limit), '-o', str(path), url])
    if result.returncode == 63:
        raise ValueError(f'{url} exceeds its size limit of {limit} bytes.')
    if result.returncode:
        raise ValueError(f'Could not fetch {url} (curl exit {result.returncode}).')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def asset(record, base, name, work):
    matches = [a for a in record['assets'] if a['name'] == name]
    if len(matches) != 1 or matches[0]['browser_download_url'] != base + name:
        raise ValueError(f'Expected exactly one release asset at {base}{name}.')
    size, checksum = matches[0]['size'], matches[0]['digest']
    if type(size) is not int or size <= 0 or not re.fullmatch('sha256:[0-9a-f]{64}', checksum or ''):
        raise ValueError(f'Invalid release size or SHA-256 for {name}.')
    path = work / name / name
    path.parent.mkdir()
    fetch(base + name, path, size)
    if path.stat().st_size != size:
        raise ValueError(f'Wrong size for {name}, expected {size} bytes.')
    if 'sha256:' + digest(path) != checksum:
        raise ValueError(f'SHA-256 mismatch for {name}.')
    return path, checksum[7:]


def verified_manifest(request, work):
    if request != 'latest' and not TAG.fullmatch(request):
        raise ValueError('Expected a release tag such as rust-v0.177.4 or latest.')
    record_path = work / 'release.json'
    fetch(API + ('latest' if request == 'latest' else 'tags/' + request), record_path, 8 << 20)
    record = json.loads(record_path.read_bytes())
    tag = record['tag_name']
    match = TAG.fullmatch(tag)
    unexpected = record['prerelease'] is not False if request == 'latest' else request != tag
    if not match or record['draft'] is not False or unexpected:
        raise ValueError(f'Unexpected release {tag!r} for {request}.')
    base = f'{PROJECT}/releases/download/{tag}/'
    archive, checksum = asset(record, base, ARCHIVE, work)
    bundle, _ = asset(record, base, BUNDLE, work)
    program = work / 'codex'
    with tarfile.open(archive, 'r:gz') as source:
        member = source.next()
        if not member or member.name != MEMBER or not member.isfile() or member.size <= 0 or source.next():
            raise ValueError(f'Expected only the regular file {MEMBER} in {ARCHIVE}.')
        with source.extractfile(member) as data, program.open('xb') as target:
            shutil.copyfileobj(data, target)

    identity = f'{PROJECT}/.github/workflows/rust-release.yml@refs/tags/{tag}'
    result = subprocess.run(['cosign', 'verify-blob', '--new-bundle-format=false', '--offline',
                             '--bundle', str(bundle), '--certificate-identity', identity,
                             '--certificate-oidc-issuer', ISSUER, str(program)])
    if result.returncode:
        raise ValueError(f'Sigstore verification failed for {identity} with issuer {ISSUER}.')
    return dict(format=1, id='codex', version=match[1], base=base,
                archive=dict(file=ARCHIVE, size=archive.stat().st_size, sha256=checksum, root=MEMBER),
                files=[dict(src=MEMBER, dest='codex', size=program.stat().st_size,
                            sha256=digest(program), mode='0755')])


def encode(value, indent):
    return (json.dumps(value, ensure_ascii=False, indent=indent) + '\n').encode()


def refresh(request, source):
    catalogue = source / 'main-entries.json'
    original = catalogue.read_bytes()
    rows = json.loads(original)
    entries = [row for row in rows if row['id'] == 'codex']
    if len(entries) != 1:
        raise ValueError('Expected one Codex CLI entry.')
    row = entries[0]
    vendor = source / 'vendor'
    previous = vendor / row['manifest']
    if previous.parent != vendor or previous.is_symlink() or previous.name != f"codex-{row['version']}.json":
        raise ValueError('Unexpected Codex manifest path.')
    previous_digest = row['manifest_sha256']
    if digest(previous) != previous_digest:
        raise ValueError('The existing Codex manifest does not match its catalogue digest.')
    with tempfile.TemporaryDirectory() as directory:
        manifest = verified_manifest(request, Path(directory))
    version = manifest['version']
    body = encode(manifest, 1)
    current = vendor / f'codex-{version}.json'
    row.update(version=version, size=manifest['archive']['size'], url=manifest['base'] + ARCHIVE,
               source_page=f'{PROJECT}/releases/tag/rust-v{version}', manifest=current.name,
               manifest_sha256=hashlib.sha256(body).hexdigest())
    updated = encode(rows, 2)
    if current.is_symlink() or (current.exists() and current.read_bytes() != body):
        raise ValueError(f'Conflicting manifest for {version}. Review the release before replacing this pin.')
    if catalogue.read_bytes() != original or digest(previous) != previous_digest:
        raise ValueError('The catalogue or current pin changed during verification.')
    if updated == original:
        return version

    # Publish the verified file first. Switch the catalogue in one rename, then retire the old pin.
    with tempfile.TemporaryDirectory(dir=source) as directory:
        pending = Path(directory)
        (pending / 'entries').write_bytes(updated)
        (pending / 'original').write_bytes(original)
        created = not current.exists()
        if created:
            (pending / 'manifest').write_bytes(body)
            (pending / 'manifest').replace(current)
        try:
            (pending / 'entries').replace(catalogue)
            if current != previous:
                previous.unlink()
        except OSError:
            if catalogue.read_bytes() == updated:
                (pending / 'original').replace(catalogue)
            if created:
                current.unlink()
            raise
    return version


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release', metavar='TAG|latest')
    try:
        version = refresh(parser.parse_args().release, Path(__file__).resolve().parents[1] / 'stereo')
    except (KeyError, TypeError, ValueError, EOFError, OSError, tarfile.TarError) as error:
        sys.exit(f'Codex CLI pin refresh failed: {error}')
    print(f'Verified Codex CLI {version}. Review the catalogue and manifest before building.')

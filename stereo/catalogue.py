# SPDX-FileCopyrightText: 2026 Daniel Ramos (Capitain Jack)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The package-owned allowlist shared by the page and privileged action."""
import json
from pathlib import Path
from common import BASE, PACKAGE

DOWNLOADS = Path("/var/cache") / PACKAGE


def entries():
    return json.loads((BASE / 'catalogue.json').read_text()) + main_entries()


def main_entries():
    return json.loads((BASE / 'main-entries.json').read_text())


def entry(identifier):
    for row in entries():
        if row['id']==identifier:return row
    from packagepages import profile_entry
    return profile_entry(identifier)


def route(uri):
    for row in entries():
        if row['kind'] == 'store':
            continue
        for operation in ('install', 'remove', 'repair', 'reinstall'):
            if uri == f"aptus://stereo_entry_{row['id']}_{operation}":
                return [str(BASE / 'actions/entry'), row['id'], operation]
    return None


def store_request(uri):
    """The store-link entry that URI opens (the stereo page's button or a main page's), or None. It changes nothing on the system, so it has no route."""
    for row in entries():
        if row['kind'] == 'store' and uri in (f"aptus://stereo_entry_{row['id']}_open", f"aptus://storeopen_{row['id']}"):
            return row
    return None


def credited_download(row):
    """Sized, credited files have a page and a transfer notice of their own."""
    return row['kind'] == 'download' and 'size' in row


def download_records(rows, directory):
    """Install the same catalogue facts for applications that open verified files."""
    for row in rows:
        if not credited_download(row):
            continue
        record = {key: row[key] for key in ('name', 'author', 'licence', 'size', 'sha256')}
        record['path'] = str(DOWNLOADS / row['filename'])
        directory.mkdir(exist_ok=True)
        (directory / (row['id'] + '.json')).write_text(json.dumps(record, ensure_ascii=False) + '\n')


def download_details(row, text):
    """Credit, licence and transfer size on both entry pages."""
    from html import escape as e
    return (f'<p><a href="{e(row["documentation"])}">{e(row["author"])}</a> · '
            f'<a href="{e(row["licence_url"])}">{e(row["licence"])}</a> · '
            f'{e(text["download_size"])} {row["size"]:,} B</p>')

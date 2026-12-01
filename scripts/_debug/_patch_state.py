# -*- coding: utf-8 -*-
"""The state of the 12-02 window patch - computed here, never transcribed.

A hand-copied sha256 is a source of errors: one of them was already caught
this way (a publisher hash was written down with one character missing, 63
characters instead of 64).  So nothing in this repository should ever carry
a copied hash.  This script answers the question "is the patch in place?"
by reading the bytes, and prints the answer as JSON.

    python -X utf8 scripts/_debug/_patch_state.py

What it looks at:

  src/ai_ledger.py               the patched page.  It is compared with the
                                 patched copy that the window's gate 1
                                 produces (scripts/_debug/_shadow_ai_ledger_patched.py),
                                 and with the certified bytes the marker
                                 recorded.  If the two are equal, the patch
                                 is in place; if not, it is not.
  scripts/publish_ghpages_daily.ps1
                                 the publisher has two copies (repo and
                                 runtime) and the certification requires them
                                 to be byte-identical.  The patch is in place
                                 when the two copies agree AND they no longer
                                 equal the certified bytes.

Read-only.  It reads the marker and the two price copies; it writes nothing.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from datetime import datetime

REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
RUNTIME = r'C:\Users\icemo\.claude\skills\tw-invest-suite\scripts'
DEBUG = os.path.join(REPO, 'scripts', '_debug')

PAGE = os.path.join(REPO, 'src', 'ai_ledger.py')
PAGE_PATCHED = os.path.join(DEBUG, '_shadow_ai_ledger_patched.py')
PUB_REPO = os.path.join(REPO, 'scripts', 'publish_ghpages_daily.ps1')
PUB_RUNTIME = os.path.join(RUNTIME, 'publish_ghpages_daily.ps1')
MARKER = os.path.join(RUNTIME, '_debug', 'last_completed.json')

# only the patched page prints the plain t next to the corrected one
PAGE_MARKER = '\u6a3e\u7d20 t='


def sha256(path: str):
    if not os.path.isfile(path):
        return None
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def read_marker() -> dict:
    try:
        with io.open(MARKER, 'r', encoding='utf-8-sig') as fh:
            value = json.load(fh)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def main() -> int:
    marker = read_marker()
    certified = marker.get('source_hashes') or {}

    page_sha = sha256(PAGE)
    page_patched_sha = sha256(PAGE_PATCHED)
    certified_page = certified.get('src/ai_ledger.py')
    page_text = ''
    if os.path.isfile(PAGE):
        page_text = open(PAGE, encoding='utf-8', errors='replace').read()
    page_applied = False
    page_how = 'no'
    if page_patched_sha and page_sha == page_patched_sha:
        page_applied, page_how = True, 'the repo file equals the patched copy'
    elif PAGE_MARKER in page_text:
        page_applied, page_how = True, 'the patched marker string is in the file'
    elif certified_page and page_sha == certified_page:
        page_how = 'the repo file is still the certified one (not patched)'

    pub_repo_sha = sha256(PUB_REPO)
    pub_runtime_sha = sha256(PUB_RUNTIME)
    certified_pub = certified.get('publish_ghpages_daily.ps1')
    pub_identical = (pub_repo_sha is not None and pub_repo_sha == pub_runtime_sha)
    pub_applied = bool(pub_identical and certified_pub and pub_repo_sha != certified_pub)
    pub_how = ('the two copies agree and no longer equal the certified bytes'
               if pub_applied else
               'the two copies agree and still equal the certified bytes'
               if pub_identical else 'the two copies differ')

    out = {
        'generated_at': datetime.now().isoformat(),
        'page': {
            'file': PAGE,
            'repo_sha256': page_sha,
            'patched_copy': PAGE_PATCHED,
            'patched_copy_sha256': page_patched_sha,
            'certified_sha256': certified_page,
            'applied': page_applied,
            'how': page_how,
        },
        'publisher': {
            'repo': PUB_REPO,
            'runtime': PUB_RUNTIME,
            'repo_sha256': pub_repo_sha,
            'runtime_sha256': pub_runtime_sha,
            'certified_sha256': certified_pub,
            'copies_identical': pub_identical,
            'applied': pub_applied,
            'how': pub_how,
        },
        'marker': {
            'path': MARKER,
            'found': bool(marker),
            'marker_version': marker.get('marker_version'),
            'status': marker.get('status'),
            'data_date': marker.get('data_date'),
            'nightly_id': marker.get('nightly_id'),
        },
        'verdict': ('the patch is in place' if (page_applied and pub_applied)
                    else 'the patch is NOT in place'),
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

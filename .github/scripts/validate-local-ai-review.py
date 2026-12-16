"""Validate recorded local review evidence; this never calls an AI service."""
import calendar
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = '.github/review-evidence/windows-fixes.json'
# Effort suffixes the Antigravity catalog appends to a model id, weakest first.
EFFORT_RANK = {'low': 1, 'medium': 2, 'high': 3, 'xhigh': 4, 'max': 5}
ISO_UTC = r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z'
# A read-only quota snapshot must come from the same working session as the review.
SNAPSHOT_WINDOW_SECONDS = 6 * 60 * 60


def safe_path(name):
    return (isinstance(name, str) and bool(name) and not PurePosixPath(name).is_absolute()
            and '\\' not in name and ':' not in name
            and all(part not in ('', '.', '..') for part in name.split('/'))
            and not any(ord(char) < 32 or ord(char) == 127 for char in name))


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def load(path):
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_object)


def git(*args):
    return subprocess.check_output(['git', '-C', str(ROOT), *args])


def model_key(model, pattern):
    """Version and effort of a catalog id, or None when the family pattern does not name it.

    The family pattern lives in ai-review-policy.json so a catalog rename is one
    string edit there rather than a change to this validator.
    """
    match = re.fullmatch(pattern, model)
    if not match:
        return None
    version = tuple(int(n) for n in re.split(r'[.-]', match[1]))
    return version, EFFORT_RANK.get(match[2] or '', 0)


def unclassified(models, families):
    """Catalog ids that no family and no recorded other tier names.

    An id the policy does not name must not be dropped silently: it could be the
    newest member of the reviewed family, which would let an older model pass the
    newest check, and a renamed id must fail here rather than go unread.
    """
    patterns = [spec['pattern'] for spec in families.values()]
    patterns += [spec['other_tiers'] for spec in families.values() if spec.get('other_tiers')]
    return [model for model in models if not any(re.fullmatch(pattern, model) for pattern in patterns)]


def evidence_digest(evidence):
    """sha256 of the whole evidence record except the digest itself.

    Sealing every field means the kept quota output, the percentages read from
    it, the reviewed snapshot and the review result stop being separately
    negotiable parts that can be edited after the fact.
    """
    sealed = json.loads(json.dumps(evidence))
    sealed['quota_recovery'].pop('evidence_reference_sha256', None)
    return hashlib.sha256(json.dumps(sealed, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')).hexdigest()


def weekly_limits(raw):
    """The 'Weekly Limit Remaining' percentages of a kept `agy usage` table, by its row label."""
    limits = {}
    for line in [line for line in str(raw).splitlines() if line.strip()]:
        match = re.fullmatch(r'(.+?)\t+Weekly Limit Remaining\t+(\d+)%\t*\S*', line.strip())
        if match:
            limits[match[1].strip()] = int(match[2])
    return limits


def check_quota(evidence, quota, families, active, fallback, head):
    assert quota['status'] == 'recovered', 'Fallback family is not recorded as recovered'
    assert quota['mechanism'] == 'read-only-status', 'Quota evidence is not a read-only status'
    assert re.fullmatch(ISO_UTC, str(quota['observed_at_utc'])), 'Quota snapshot time is not an ISO-8601 UTC instant'
    observed = calendar.timegm(time.strptime(quota['observed_at_utc'], '%Y-%m-%dT%H:%M:%SZ'))
    assert observed <= time.time() + 60, 'Quota snapshot time is in the future'
    reviewed_at = int(git('show', '-s', '--format=%ct', head))
    assert abs(observed - reviewed_at) <= SNAPSHOT_WINDOW_SECONDS, 'Quota snapshot is not from around the reviewed head'
    assert quota['evidence_reference'], 'Missing quota snapshot reference'
    raw = quota['raw_output']
    assert isinstance(raw, str) and raw.strip(), 'Missing the kept quota output'
    kept = weekly_limits(raw)
    limits = quota['limits']
    for family in families:
        remaining = limits[family]['weekly_remaining_percent']
        assert type(remaining) is int and 0 <= remaining <= 100, f'Weekly remaining percent is not recorded for {family}'
        label = families[family]['quota_label']
        assert label in kept, f'The kept quota output has no weekly limit row for {label}'
        assert kept[label] == remaining, f'Recorded percent for {family} differs from the kept output'
    assert limits[active]['weekly_remaining_percent'] == 0, 'Fallback review recorded while the active family is not exhausted'
    assert limits[fallback]['weekly_remaining_percent'] > 0, 'Fallback family has no weekly quota left'
    assert evidence_digest(evidence) == quota['evidence_reference_sha256'], 'Evidence digest does not match the recorded review'


def validate():
    if not __debug__:
        raise ValueError('Optimized Python disables assertions; validation refused')
    policy = load(ROOT / '.github/ai-review-policy.json')
    evidence = load(ROOT / EVIDENCE)
    families = policy['families']
    active = policy['active_family']
    assert active in families, 'Unsupported reviewer family'
    assert policy.get('fallback_family') != active, 'The fallback family must differ from the active family'
    family = evidence['family']
    assert family in families, 'Unsupported reviewer family'
    assert family in (active, policy.get('fallback_family')), 'Review does not match active policy'
    assert evidence['provider'] == 'antigravity' and evidence['mechanism'] == 'local-cli'
    requested = evidence['requested_model']
    assert evidence['confirmed_model'] == requested, 'Runtime model is unverified or substituted'
    spec = families[family]
    available = [model for model in evidence['catalog_models'] if model_key(model, spec['pattern']) is not None]
    assert available and requested in available, 'Selected model is absent from recorded catalog'
    assert model_key(requested, spec['pattern']) == max(model_key(model, spec['pattern']) for model in available), 'Review did not select the newest available family model'
    unread = unclassified(evidence['catalog_models'], families)
    assert not unread, f'Catalog entries no family or other tier names: {sorted(unread)}'
    head = evidence['reviewed_fix_head']
    baseline = evidence['baseline']
    assert re.fullmatch(r'[0-9a-f]{40}', head), 'Reviewed head is not a full commit id'
    assert re.fullmatch(r'[0-9a-f]{40}', baseline), 'Baseline is not a full commit id'
    expected_base = os.environ.get('EXPECTED_REVIEW_BASE') or git('merge-base', 'HEAD', 'origin/main').decode().strip()
    assert baseline == expected_base, 'Evidence baseline differs from PR base'
    assert git('merge-base', '--is-ancestor', head, 'HEAD') == b''
    assert git('merge-base', '--is-ancestor', baseline, head) == b''
    tree = git('rev-parse', f'{head}^{{tree}}').decode().strip()
    assert evidence['reviewed_tree'] == tree, 'Reviewed tree mismatch'
    if family != active:
        check_quota(evidence, evidence['quota_recovery'], families, active, family, head)
    assert evidence['review_result']['reviewed_head'] == head, 'Reviewer returned a different head'
    assert evidence['review_result']['findings'] == [], 'Findings must be resolved and re-reviewed'
    assert evidence['review_result']['verdict'].lower() in ('approve', 'approve_with_limitations', 'pass')
    reviewed = evidence['reviewed_files']
    expected = set(git('diff', '--name-only', '-z', baseline, head).decode().split('\0')) - {''}
    expected.discard(EVIDENCE)
    assert expected, 'Empty reviewed patch'
    assert set(reviewed) == expected, 'Evidence must cover every fix file'
    changed_now = set(git('diff', '--name-only', '-z', head, 'HEAD').decode().split('\0')) - {''}
    assert changed_now <= {EVIDENCE}, 'Additional changes require a fresh review'
    for name, digest in reviewed.items():
        assert safe_path(name), 'Unsafe evidence path'
        assert re.fullmatch(r'[0-9a-f]{64}', digest)
        assert hashlib.sha256(git('show', f'HEAD:{name}')).hexdigest() == digest, f'Review is stale for {name}'
    print(f'Recorded local Antigravity review validated: {family}, {requested}, fix head {head}.')
    print('This workflow validates a maintainer-recorded attestation; it does not run Antigravity or independently authenticate the reviewer.')


if __name__ == '__main__':
    try:
        validate()
    except (AssertionError, KeyError, ValueError, TypeError, AttributeError, OSError, subprocess.CalledProcessError) as error:
        print(f'Local AI review evidence is missing, invalid, or stale: {error}', file=sys.stderr)
        sys.exit(1)

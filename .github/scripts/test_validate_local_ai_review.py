"""Policy checks use synthetic repositories and never invoke a model."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('review_check', Path(__file__).with_name('validate-local-ai-review.py'))
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)

# The shipped policy, so a regression in the real family patterns fails these tests.
SHIPPED_POLICY = Path(__file__).resolve().parents[2] / '.github/ai-review-policy.json'
# The catalog the fallback review actually saw on 2026-12-16, both Windows machines merged.
LIVE_CATALOG = [
    'gemini-4-nano-high', 'gemini-4-nano-xhigh', 'gemini-4-nano-medium', 'gemini-4-nano-low',
    'gemini-4-carbon-medium', 'gemini-4-carbon-high', 'gemini-4-carbon-low',
    'gemini-4-hydrogen-high', 'gemini-4-hydrogen-xhigh', 'gemini-4-hydrogen-medium', 'gemini-4-hydrogen-low',
    'gemini-pro-orchestrator-nano', 'gemini-pro-orchestrator', 'gemini-pro-orchestrator-argon',
    'claude-opus-5-5-low', 'claude-opus-5-5-medium', 'claude-opus-5-5-high',
    'claude-sonnet-5-5-low', 'claude-sonnet-5-5-medium', 'claude-sonnet-5-5-high',
]
USAGE_OUTPUT = ('Gemini Models\tWeekly Limit Remaining\t0%\t2026-12-20T07:31:07Z\r\n'
                'Claude and GPT models\tWeekly Limit Remaining\t24%\t2026-12-17T02:17:13Z\r\n')


class ReviewEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        review.ROOT = self.root
        self.git('init', '-q')
        (self.root / 'example.py').write_text('value = 1\n', encoding='utf-8')
        self.commit()
        self.baseline = self.git('rev-parse', 'HEAD').decode().strip()
        env = patch.dict(os.environ, {'EXPECTED_REVIEW_BASE': self.baseline})
        env.start()
        self.addCleanup(env.stop)
        (self.root / 'example.py').write_text('value = 2\n', encoding='utf-8')
        self.commit()
        self.head = self.git('rev-parse', 'HEAD').decode().strip()
        self.policy = json.loads(SHIPPED_POLICY.read_text(encoding='utf-8'))
        self.evidence = {
            'provider': 'antigravity', 'mechanism': 'local-cli', 'family': 'gemini-flash',
            'requested_model': 'gemini-9.10-flash-high', 'confirmed_model': 'gemini-9.10-flash-high',
            'catalog_models': ['gemini-9.9-flash-high', 'gemini-9.10-flash-high', 'gemini-10.0-carbon-high'],
            'reviewed_fix_head': self.head, 'baseline': self.baseline,
            'reviewed_tree': self.git('rev-parse', f'{self.head}^{{tree}}').decode().strip(),
            'review_result': {'reviewed_head': self.head, 'findings': [], 'verdict': 'PASS'},
            'reviewed_files': {'example.py': hashlib.sha256(b'value = 2\n').hexdigest()},
        }
        self.save()

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.root), *args], stderr=subprocess.DEVNULL)

    def commit(self):
        self.git('add', '.')
        self.git('-c', 'user.name=ReviewTest', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'fixture')

    def save(self):
        for path, data in [('.github/ai-review-policy.json', self.policy), (review.EVIDENCE, self.evidence)]:
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data), encoding='utf-8')

    def rehash_quota(self):
        self.evidence['quota_recovery']['evidence_reference_sha256'] = review.evidence_digest(self.evidence)

    def use_sonnet_fallback(self):
        self.evidence['family'] = 'claude-sonnet'
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'claude-sonnet-9-2-high'
        self.evidence['catalog_models'] = ['claude-sonnet-9-1-high', 'claude-sonnet-9-2-high', 'claude-opus-9-1-high']
        self.evidence['quota_recovery'] = {
            'status': 'recovered', 'mechanism': 'read-only-status',
            'observed_at_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'evidence_reference': 'agy usage on doyunLee', 'raw_output': USAGE_OUTPUT,
            'limits': {'gemini-flash': {'weekly_remaining_percent': 0}, 'claude-sonnet': {'weekly_remaining_percent': 24}},
        }
        self.rehash_quota()

    def test_valid_flash_attestation_and_numeric_latest_selection(self):
        review.validate()

    def test_rejects_actual_model_substitution(self):
        self.evidence['confirmed_model'] = 'gemini-9.9-flash-high'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'substituted'):
            review.validate()

    def test_rejects_older_available_flash(self):
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'gemini-9.9-flash-high'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'newest'):
            review.validate()

    def test_accepts_the_shipped_policy_against_the_live_catalog(self):
        self.evidence['catalog_models'] = list(LIVE_CATALOG)
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'gemini-4-nano-xhigh'
        self.save()
        review.validate()

    def test_nano_is_required_for_a_nano_only_newest_model(self):
        self.evidence['catalog_models'] = ['gemini-4-neon-high', 'gemini-4-nano-xhigh']
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'gemini-4-nano-xhigh'
        self.save()
        review.validate()

    def test_neon_is_required_for_a_neon_only_newest_model(self):
        self.evidence['catalog_models'] = ['gemini-4-nano-high', 'gemini-4-neon-xhigh']
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'gemini-4-neon-xhigh'
        self.save()
        review.validate()

    def test_xhigh_outranks_high(self):
        self.evidence['catalog_models'] = ['gemini-4-neon-high', 'gemini-4-neon-xhigh']
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'gemini-4-neon-high'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'newest'):
            review.validate()

    def test_hydrogen_is_not_treated_as_the_flash_family(self):
        self.evidence['catalog_models'] = ['gemini-4-hydrogen-xhigh', 'gemini-4-neon-high']
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'gemini-4-neon-high'
        self.save()
        review.validate()

    def test_rejects_a_catalog_entry_no_tier_names(self):
        self.evidence['catalog_models'] = ['gemini-4-neon-high', 'gemini-4-orion-xhigh']
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'gemini-4-neon-high'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'no family or other tier names'):
            review.validate()

    def test_rejects_an_oddly_shaped_gemini_id(self):
        self.evidence['catalog_models'] = ['gemini-4-neon-high', 'gemini-nano-5-high']
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'gemini-4-neon-high'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'no family or other tier names'):
            review.validate()

    def test_rejects_a_differently_cased_catalog_id(self):
        self.evidence['catalog_models'] = ['gemini-4-neon-high', 'Gemini-5-neon-max']
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'gemini-4-neon-high'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'no family or other tier names'):
            review.validate()

    def test_pro_orchestrator_ids_are_a_recorded_other_tier(self):
        self.evidence['catalog_models'] = ['gemini-4-neon-high', 'gemini-pro-orchestrator-nano', 'gemini-pro-orchestrator', 'gemini-pro-orchestrator-argon']
        self.evidence['requested_model'] = self.evidence['confirmed_model'] = 'gemini-4-neon-high'
        self.save()
        review.validate()

    def test_accepts_the_recorded_fallback_family_with_quota_evidence(self):
        self.use_sonnet_fallback()
        self.save()
        review.validate()

    def test_rejects_a_fallback_while_the_active_family_still_has_quota(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['limits']['gemini-flash']['weekly_remaining_percent'] = 100
        self.evidence['quota_recovery']['raw_output'] = USAGE_OUTPUT.replace('Gemini Models\tWeekly Limit Remaining\t0%', 'Gemini Models\tWeekly Limit Remaining\t100%')
        self.rehash_quota()
        self.save()
        with self.assertRaisesRegex(AssertionError, 'not exhausted'):
            review.validate()

    def test_rejects_a_fallback_with_no_quota_left(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['limits']['claude-sonnet']['weekly_remaining_percent'] = 0
        self.evidence['quota_recovery']['raw_output'] = USAGE_OUTPUT.replace('Claude and GPT models\tWeekly Limit Remaining\t24%', 'Claude and GPT models\tWeekly Limit Remaining\t0%')
        self.rehash_quota()
        self.save()
        with self.assertRaisesRegex(AssertionError, 'no weekly quota'):
            review.validate()

    def test_rejects_a_fallback_marked_exhausted(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['status'] = 'exhausted'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'not recorded as recovered'):
            review.validate()

    def test_rejects_quota_evidence_that_is_not_a_read_only_status(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['mechanism'] = 'model-invocation'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'not a read-only status'):
            review.validate()

    def test_rejects_a_quota_record_without_a_reference(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['evidence_reference'] = ''
        self.save()
        with self.assertRaisesRegex(AssertionError, 'Missing quota snapshot reference'):
            review.validate()

    def test_rejects_an_out_of_range_remaining_percent(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['limits']['claude-sonnet']['weekly_remaining_percent'] = 150
        self.save()
        with self.assertRaisesRegex(AssertionError, 'not recorded for'):
            review.validate()

    def test_rejects_a_bool_as_a_remaining_percent(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['limits']['claude-sonnet']['weekly_remaining_percent'] = True
        self.save()
        with self.assertRaisesRegex(AssertionError, 'not recorded for'):
            review.validate()

    def test_rejects_a_quota_snapshot_from_outside_the_review_session(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['observed_at_utc'] = '2026-01-01T00:00:00Z'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'not from around the reviewed head'):
            review.validate()

    def test_rejects_a_quota_snapshot_from_the_future(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['observed_at_utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() + 48 * 3600))
        self.save()
        with self.assertRaisesRegex(AssertionError, 'in the future'):
            review.validate()

    def test_rejects_a_quota_record_without_the_kept_output(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['raw_output'] = '  '
        self.save()
        with self.assertRaisesRegex(AssertionError, 'Missing the kept quota output'):
            review.validate()

    def test_rejects_a_quota_hash_that_does_not_cover_the_output(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['raw_output'] = USAGE_OUTPUT + 'edited later\r\n'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'Evidence digest does not match'):
            review.validate()

    def test_rejects_a_percent_that_the_kept_output_does_not_show(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['limits']['claude-sonnet']['weekly_remaining_percent'] = 30
        self.rehash_quota()
        self.save()
        with self.assertRaisesRegex(AssertionError, 'differs from the kept output'):
            review.validate()

    def test_rejects_a_kept_output_without_the_family_row(self):
        self.use_sonnet_fallback()
        self.evidence['quota_recovery']['raw_output'] = 'Gemini Models\tWeekly Limit Remaining\t0%\t2026-12-20T07:31:07Z\r\n'
        self.rehash_quota()
        self.save()
        with self.assertRaisesRegex(AssertionError, 'no weekly limit row'):
            review.validate()

    def test_rejects_a_bool_or_range_violation_in_the_active_family(self):
        for value in (False, 150, -1, 0.0):
            with self.subTest(value=value):
                self.use_sonnet_fallback()
                self.evidence['quota_recovery']['limits']['gemini-flash']['weekly_remaining_percent'] = value
                self.rehash_quota()
                self.save()
                with self.assertRaisesRegex(AssertionError, 'not recorded for'):
                    review.validate()

    def test_rejects_a_reviewed_head_that_is_not_a_commit_id(self):
        for head in ('HEAD~1', '--output=x'):
            with self.subTest(head=head):
                self.evidence['reviewed_fix_head'] = head
                self.save()
                with self.assertRaisesRegex(AssertionError, 'Reviewed head is not a full commit id'):
                    review.validate()

    def test_rejects_a_baseline_that_is_not_a_commit_id(self):
        self.evidence['baseline'] = '--output=x'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'Baseline is not a full commit id'):
            review.validate()

    def test_rejects_editing_the_review_result_after_the_snapshot(self):
        self.use_sonnet_fallback()
        self.rehash_quota()
        self.evidence['review_result']['verdict'] = 'APPROVE'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'Evidence digest does not match'):
            review.validate()

    def test_rejects_a_policy_whose_fallback_is_the_active_family(self):
        self.policy['fallback_family'] = self.policy['active_family']
        self.save()
        with self.assertRaisesRegex(AssertionError, 'must differ'):
            review.validate()

    def test_rejects_a_family_the_policy_does_not_offer(self):
        self.policy['families']['claude-opus'] = self.policy['families']['claude-sonnet']
        self.use_sonnet_fallback()
        self.evidence['family'] = 'claude-opus'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'does not match active policy'):
            review.validate()

    def test_rejects_a_family_outside_the_policy(self):
        self.evidence['family'] = 'gemini-pro'
        self.save()
        with self.assertRaisesRegex(AssertionError, 'Unsupported reviewer family'):
            review.validate()

    def test_rejects_changed_reviewed_source(self):
        (self.root / 'example.py').write_text('value = 3\n', encoding='utf-8')
        self.commit()
        with self.assertRaisesRegex(AssertionError, 'Additional'):
            review.validate()

    def test_rejects_unreviewed_additional_source(self):
        (self.root / 'other.py').write_text('value = 3\n', encoding='utf-8')
        self.commit()
        with self.assertRaisesRegex(AssertionError, 'Additional'):
            review.validate()

    def test_rejects_unresolved_findings(self):
        self.evidence['review_result']['findings'] = [{'severity': 'high'}]
        self.save()
        with self.assertRaisesRegex(AssertionError, 'resolved'):
            review.validate()

    def test_rejects_forged_tree(self):
        self.evidence['reviewed_tree'] = '0' * 40
        self.save()
        with self.assertRaisesRegex(AssertionError, 'tree'):
            review.validate()

    def test_rejects_changed_workflow(self):
        target = self.root / '.github/workflows/claude.yml'
        target.parent.mkdir(parents=True)
        target.write_text('changed', encoding='utf-8')
        self.commit()
        with self.assertRaisesRegex(AssertionError, 'Additional'):
            review.validate()

    def test_rejects_path_injection(self):
        for path in ('../x', '/x', 'C:/x', 'a\\b', 'a\nb', 'a//b', 'a/./b', ':x'):
            with self.subTest(path=path):
                self.assertFalse(review.safe_path(path))

    def test_rejects_duplicate_json_keys(self):
        (self.root / review.EVIDENCE).write_text('{"family":"gemini-flash","family":"claude-sonnet"}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            review.validate()

    def test_rejects_malformed_json(self):
        (self.root / review.EVIDENCE).write_text('{', encoding='utf-8')
        with self.assertRaises(ValueError):
            review.validate()

    def test_rejects_forged_baseline(self):
        self.evidence['baseline'] = self.head
        self.save()
        with self.assertRaisesRegex(AssertionError, 'baseline'):
            review.validate()

    def test_rejects_deleted_reviewed_file(self):
        (self.root / 'example.py').unlink()
        self.commit()
        with self.assertRaisesRegex(AssertionError, 'Additional'):
            review.validate()

    def test_rejects_missing_fields(self):
        del self.evidence['confirmed_model']
        self.save()
        with self.assertRaises(KeyError):
            review.validate()


if __name__ == '__main__':
    unittest.main()

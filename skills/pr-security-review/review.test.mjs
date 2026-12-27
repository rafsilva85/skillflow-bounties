import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import action, { review } from './review.mjs';

const head = '1'.repeat(40);
const old = '2'.repeat(40);
const example = name => JSON.parse(readFileSync(new URL('./examples/' + name + '.json', import.meta.url)));
const check = (kind, result = 'pass', revision = head) => ({ kind, result, revision });
const change = path => ({ path, status: 'modified' });
const sample = path => ({ head, changes: [change(path)], checks: [], approvals: [] });
const request = (body, options = {}, path = '/review') => action.fetch(new Request('https://example.org' + path, {
  method: 'POST', headers: { 'content-type': 'application/json' }, body, ...options,
}));

test('a rename still requires review on the old workflow path', () => {
  assert.deepEqual(review(example('workflow-moved')), {
    outcome: 'review_needed', files: 1, required: ['owner', 'tests', 'workflow'],
    findings: [
      { index: 0, side: 'previousPath', kind: 'workflow', state: 'stale' },
      { index: 0, side: 'previousPath', kind: 'owner', state: 'missing' },
    ],
  });
});

test('approved dependency change with current CI', () => {
  assert.deepEqual(review(example('lockfile-reviewed')), {
    outcome: 'evidence_present', files: 1, required: ['dependencies', 'owner', 'tests'], findings: [],
  });
});

test('failed access check and stale owner approval for a deletion', () => {
  assert.deepEqual(review(example('permissions-failed')).findings, [
    { index: 0, side: 'path', kind: 'access', state: 'fail' },
    { index: 0, side: 'path', kind: 'owner', state: 'stale' },
  ]);
});

test('no applicable rules is distinct from passing checks', () => {
  assert.equal(review(example('docs-only')).outcome, 'no_rules_matched');
  assert.equal(review(sample('src/unknown.xyz')).outcome, 'review_needed');
});

test('renaming between two sensitive paths needs separate approvals', () => {
  const input = example('workflow-moved');
  input.changes[0].path = 'services/auth/build.yml';
  input.approvals = [{ path: input.changes[0].path, revision: head }];
  input.checks = [check('access'), check('workflow'), check('tests')];
  assert.deepEqual(review(input).findings, [
    { index: 0, side: 'previousPath', kind: 'owner', state: 'missing' },
  ]);
});

test('tests alone do not cover dependency files with text extensions', () => {
  for (const path of ['requirements.txt', 'Requirements_prod.txt', 'src/requirements/dev.txt']) {
    assert.deepEqual(review(sample(path)).required, ['dependencies', 'owner', 'tests']);
  }
  assert.deepEqual(review(sample('CMakeLists.txt')).required, ['tests']);
});

test('overlapping rules produce one owner request per side', () => {
  const input = sample('docs/intro.md');
  input.changes.push(change('auth/package.json'));
  const report = review(input);
  assert.deepEqual(report.required, ['access', 'dependencies', 'owner', 'tests']);
  assert.equal(report.findings.length, 4);
  assert.ok(report.findings.every(f => f.index === 1));
});

test('same-head fail beats pending, then pass, regardless of order', () => {
  const input = sample('a.js');
  input.checks = [check('tests'), check('tests', 'pending')];
  assert.equal(review(input).findings[0].state, 'pending');
  input.checks.push(check('tests', 'fail'));
  assert.equal(review(input).findings[0].state, 'fail');
  input.checks.reverse();
  assert.equal(review(input).findings[0].state, 'fail');
  input.checks = [check('tests', 'fail', old), check('tests')];
  assert.equal(review(input).outcome, 'evidence_present');
});

test('owner paths are exact even when matching a rule ignores case', () => {
  const input = sample('CODEOWNERS');
  input.changes.push(change('docs/codeowners'));
  input.approvals = [{ path: 'CODEOWNERS', revision: head }];
  const owners = review(input).findings.filter(f => f.kind === 'owner');
  assert.deepEqual(owners, [{ index: 1, side: 'path', kind: 'owner', state: 'missing' }]);
});

test('reject unsupported paths, empty lists and ambiguous renames', () => {
  for (const path of ['../x', '/x', 'a//b', '.', 'a/./b', 'a.', 'a\\b', 'a'.repeat(241), 1]) {
    assert.throws(() => review(sample(path)), TypeError);
  }
  for (const changes of [
    [], [change('x'), change('x')], [{ path: 'x', status: 'renamed' }],
    [{ path: 'x', previousPath: 'x', status: 'renamed' }],
    [{ ...change('x'), previousPath: 'y' }], [{ ...change('x'), patch: 'extra' }],
  ]) {
    assert.throws(() => review({ ...sample('x'), changes }), TypeError);
  }
});

test('unsupported evidence cannot pass', () => {
  for (const fields of [
    { head: '1'.repeat(7) }, { approvals: [{ revision: head, path: 'unknown' }] },
    { checks: [check('tests', 'skipped')] }, { checks: [check('other')] },
    { approvals: [{}] }, { checks: [check('tests', 'pass', [head])] },
    { checks: Array(41).fill(check('tests')) }, { approvals: Array(101).fill(null) },
    { changes: Array.from({ length: 51 }, (_, i) => change(String(i))) },
  ]) {
    assert.throws(() => review({ ...sample('main.js'), ...fields }), TypeError);
  }
});

test('POST accepts JSON, suppresses caching and returns only fixed labels and indexes', async () => {
  const input = sample('roles/payroll.conf');
  const res = await request(JSON.stringify(input), {
    headers: { 'content-type': 'application/json; charset=utf-8' },
  });
  assert.equal(res.status, 200);
  assert.equal(res.headers.get('cache-control'), 'no-store');
  const data = await res.json();
  assert.deepEqual(data, review(input));
  assert.doesNotMatch(JSON.stringify(data), /payroll|111111/);
});

test('reject large declared and streamed requests', async () => {
  assert.equal((await request('x'.repeat(65537))).status, 413);
  assert.equal((await request('{}', {
    headers: { 'content-type': 'application/json', 'content-length': '70000' },
  })).status, 413);
});

test('invalid requests get actionable statuses without echoing input', async () => {
  const get = await request(undefined, { method: 'GET' });
  assert.equal(get.status, 405);
  assert.equal(get.headers.get('allow'), 'POST');
  assert.equal((await request('{}', {}, '/elsewhere')).status, 404);
  assert.equal((await request('{}', { headers: {} })).status, 415);
  assert.equal((await request('{')).status, 400);
  assert.equal((await request(new Uint8Array([255]))).status, 400);
  const res = await request(JSON.stringify({ ...sample('x'), raw: 'private' }));
  assert.equal(res.status, 422);
  assert.deepEqual(await res.json(), { error: 'invalid_metadata' });
});

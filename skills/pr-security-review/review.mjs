// The caller supplies sanitized metadata. Never fetch the repository or copy
// caller-controlled strings into the response.
const REVISION = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/;
const CHECKS = ['tests', 'dependencies', 'workflow', 'access'];
const MAX_BYTES = 65536;

function shape(obj, required, optional = []) {
  return obj !== null && typeof obj === 'object' && !Array.isArray(obj)
    && required.every(k => Object.hasOwn(obj, k))
    && Object.keys(obj).every(k => required.includes(k) || optional.includes(k));
}

function validPath(path) {
  // A narrow, portable subset. Reject ambiguous paths instead of silently normalizing.
  return typeof path === 'string' && path.length <= 240
    && path.split('/').every(part => /^[A-Za-z0-9._@+-]+$/.test(part)
      && !part.endsWith('.'));
}

function validRevision(id) {
  return typeof id === 'string' && REVISION.test(id);
}

function requirements(path) {
  const p = path.toLowerCase();
  const base = p.split('/').at(-1);
  const checks = [];
  if (p.startsWith('.github/workflows/') || p.startsWith('.github/actions/')
      || ['action.yml', 'action.yaml', 'jenkinsfile', '.gitlab-ci.yml'].includes(base)) {
    checks.push('workflow');
  }
  if (['package.json', 'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml',
       'pyproject.toml', 'poetry.lock', 'uv.lock', 'pipfile', 'pipfile.lock',
       'cargo.toml', 'cargo.lock', 'go.mod', 'go.sum', 'pom.xml'].includes(base)
      || /^requirements(?:[-._][\w.-]+)?\.txt$/.test(base)
      || /(?:^|\/)requirements\/.+\.txt$/.test(p)) {
    checks.push('dependencies');
  }
  if (base === 'codeowners' || /(?:^|[./_-])(?:auth|authn|authz|permissions|roles|iam|policies|sessions)(?:[./_-]|$)/.test(p)) {
    checks.push('access');
  }
  const docs = /\.(?:md|rst)$/.test(base) || /^(?:license|readme|notice)\.txt$/.test(base);
  return { checks, tests: checks.length > 0 || !docs };
}

function evidence(entries, head) {
  if (!entries.length) return 'missing';
  const current = entries.filter(e => e.revision === head);
  if (!current.length) return 'stale';
  if (current.some(e => e.result === 'fail')) return 'fail';
  if (current.some(e => e.result === 'pending')) return 'pending';
  return 'pass';
}

export function review(input) {
  if (!shape(input, ['head', 'changes', 'checks', 'approvals']) || !validRevision(input.head)) {
    throw new TypeError('invalid_input');
  }
  const { head, changes, checks, approvals } = input;
  if (!Array.isArray(changes) || changes.length < 1 || changes.length > 50
      || !Array.isArray(checks) || checks.length > 40
      || !Array.isArray(approvals) || approvals.length > 100) {
    throw new TypeError('invalid_input');
  }
  const paths = new Set();
  const destinations = new Set();
  for (const change of changes) {
    if (!shape(change, ['path', 'status'], ['previousPath']) || !validPath(change.path)
        || destinations.has(change.path)
        || !['added', 'modified', 'removed', 'renamed'].includes(change.status)
        || (change.status === 'renamed') !== Object.hasOwn(change, 'previousPath')
        || (change.status === 'renamed'
          && (!validPath(change.previousPath) || change.previousPath === change.path))) {
      throw new TypeError('invalid_change');
    }
    destinations.add(change.path);
    paths.add(change.path);
    if (change.previousPath) paths.add(change.previousPath);
  }
  for (const check of checks) {
    if (!shape(check, ['kind', 'result', 'revision']) || !CHECKS.includes(check.kind)
        || !['pass', 'pending', 'fail'].includes(check.result) || !validRevision(check.revision)) {
      throw new TypeError('invalid_check');
    }
  }
  for (const approval of approvals) {
    if (!shape(approval, ['path', 'revision']) || !paths.has(approval.path)
        || !validRevision(approval.revision)) {
      throw new TypeError('invalid_approval');
    }
  }

  const findings = [];
  const required = new Set();
  for (const [index, change] of changes.entries()) {
    for (const side of ['path', 'previousPath']) {
      const path = change[side];
      if (!path) continue;
      const policy = requirements(path);
      const needed = policy.tests ? ['tests', ...policy.checks] : [];
      for (const kind of needed) {
        required.add(kind);
        const state = evidence(checks.filter(c => c.kind === kind), head);
        if (state !== 'pass') findings.push({ index, side, kind, state });
      }
      if (policy.checks.length) {
        required.add('owner');
        const state = evidence(approvals.filter(a => a.path === path), head);
        if (state !== 'pass') findings.push({ index, side, kind: 'owner', state });
      }
    }
  }
  const outcome = findings.length ? 'review_needed'
    : required.size ? 'evidence_present' : 'no_rules_matched';
  return { outcome, files: changes.length, required: [...required].sort(), findings };
}

function respond(data, status = 200) {
  return Response.json(data, { status, headers: { 'Cache-Control': 'no-store' } });
}

export default {
  async fetch(request) {
    if (new URL(request.url).pathname !== '/review') return respond({ error: 'not_found' }, 404);
    if (request.method !== 'POST') {
      const res = respond({ error: 'post_required' }, 405);
      res.headers.set('Allow', 'POST');
      return res;
    }
    const type = request.headers.get('content-type')?.split(';')[0].trim().toLowerCase();
    if (type !== 'application/json') return respond({ error: 'json_required' }, 415);
    const tooLarge = () => respond({ error: 'too_large' }, 413);
    if (Number(request.headers.get('content-length')) > MAX_BYTES) return tooLarge();
    if (!request.body) return respond({ error: 'invalid_json' }, 400);

    let input;
    try {
      const reader = request.body.getReader();
      const buffer = new Uint8Array(MAX_BYTES);
      let size = 0;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (size + value.length > MAX_BYTES) {
          await reader.cancel();
          return tooLarge();
        }
        buffer.set(value, size);
        size += value.length;
      }
      input = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(buffer.subarray(0, size)));
    } catch {
      return respond({ error: 'invalid_json' }, 400);
    }
    try {
      return respond(review(input));
    } catch (error) {
      if (error instanceof TypeError) return respond({ error: 'invalid_metadata' }, 422);
      throw error;
    }
  },
};

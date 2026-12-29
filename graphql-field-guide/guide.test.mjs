import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { buildSchema } from 'graphql';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';
import { guide } from './guide.mjs';

const path = name => fileURLToPath(new URL(name, import.meta.url));
const file = path('catalogue.graphql');
const schema = buildSchema(readFileSync(file, 'utf8'));
const search = guide(schema, 'query', 'search');

test('honors custom root names and non-null arguments with defaults', () => {
  assert.ok(search.includes('# query · Catalogue.search'));
  assert.ok(search.includes('limit: Int! = 10, filter: Filter): [Match!]!'));
  assert.ok(search.includes('`term` · `String!` · required'));
  assert.ok(search.includes('`limit` · `Int!` · optional, has a default'));
  assert.ok(search.includes('`filter` · `Filter` · optional\n'));
});

test('visits each reachable type once across recursive inputs, unions and interfaces', () => {
  const headings = [...search.matchAll(/^## (\w+)$/gm)].map(m => m[1]).sort();
  assert.deepEqual(headings, ['Arguments', 'Collection', 'Entry', 'Filter', 'Match', 'Money', 'Order', 'Product']);
  assert.ok(search.includes('anyOf: [Filter!]'));
  assert.ok(search.includes('order: Order = NAME'));
  assert.ok(search.includes('@deprecated(reason: "Use name")'));
});

test('does not assume every operation is a query', () => {
  const write = guide(schema, 'mutation', 'rename');
  assert.ok(write.includes('input Rename'));
  assert.ok(!write.includes('input Filter'));
  const events = guide(schema, 'subscription', 'changed');
  assert.ok(events.includes('Implementations: `Product`, `Collection`'));
  assert.ok(!events.includes('## Match'));
});

test('scalar leaf, missing root and wrong field', () => {
  const simple = buildSchema('type Query { total: Int! }');
  assert.equal(guide(simple, 'query', 'total'), '# query · Query.total\n\n    total: Int!\n');
  assert.throws(() => guide(simple, 'subscription', 'total'), /no subscription/);
  assert.throws(() => guide(simple, 'query', 'constructor'), /Unknown field/);
});

test('preserves nested arguments and isolates description markup', () => {
  const custom = buildSchema('type Query { item: A } type A { """<img>""" cost(unit: Unit!): Int } enum Unit { USD EUR }');
  const doc = guide(custom, 'query', 'item');
  assert.ok(doc.includes('## Unit'));
  assert.match(doc, /^ {6}"""<img>"""$/m);
});

test('stdio client lists the tool, handles errors and renders all three operations', { timeout: 15000 }, async () => {
  const client = new Client({ name: 'guide-test', version: '1' });
  const transport = new StdioClientTransport({ command: process.execPath, args: [path('server.mjs'), file] });
  try {
    await client.connect(transport);
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map(t => t.name), ['graphql_field_guide']);
    const call = (operation, field) => client.callTool({ name: tools[0].name, arguments: { operation, field } });
    assert.equal((await call('query', 'missing')).isError, true);
    assert.equal((await call('query', '../other')).isError, true);
    for (const [op, field] of [['query', 'search'], ['mutation', 'rename'], ['subscription', 'changed']]) {
      const result = await call(op, field);
      assert.ok(!result.isError);
      assert.equal(result.content[0].text, guide(schema, op, field));
    }
  } finally {
    await client.close();
  }
});

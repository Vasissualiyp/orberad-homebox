import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  UUID,
  countText,
  crumbs,
  initial,
  openSet,
  pages,
  parseRoute,
  pathText,
  photoUrl,
  routeOf,
  safeActions,
  safeBadges,
  shouldSearch,
  tagText,
} from '../../src/orberad_homebox/static/logic.js';

const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;

test('UUID takes lower-case ids only', () => {
  assert.ok(UUID.test(id(1)));
  assert.ok(!UUID.test('nope'));
  assert.ok(!UUID.test(`${id(1)}x`));
});

// what core puts into `route.rest` for a path of this page
const rest = (path) => path.slice('/app/x/homebox/'.length);

test('parseRoute and routeOf are inverse', () => {
  assert.deepEqual(parseRoute(''), { screen: 'home' });
  assert.deepEqual(parseRoute(rest(routeOf('place', id(1)))), { screen: 'place', id: id(1) });
  assert.deepEqual(parseRoute(rest(routeOf('item', id(2)))), { screen: 'item', id: id(2) });
  assert.equal(routeOf('home'), '/app/x/homebox');
  assert.equal(routeOf('place', id(1)), `/app/x/homebox/loc/${id(1)}`);
});

test('parseRoute sends bad ids and unknown paths home', () => {
  for (const path of ['loc/nope', 'item/../x', `other/${id(1)}`, `item/${id(1)}/more`]) {
    assert.deepEqual(parseRoute(path), { screen: 'home' }, path);
  }
  assert.equal(routeOf('item', '../x'), '/app/x/homebox');
});

test('countText', () => {
  assert.equal(countText(1, 0), '1 item');
  assert.equal(countText(0, 0), '0 items');
  assert.equal(countText(4, 9), '4 items · 9 inside');
  assert.equal(countText(null, 0), 'no count');
});

test('tagText and pathText', () => {
  assert.equal(tagText({ type: 'item', quantity: 3 }), 'item ×3');
  assert.equal(tagText({ type: 'item', quantity: 1 }), 'item');
  assert.equal(tagText({ type: 'item', quantity: null }), 'item');
  assert.equal(tagText({ type: 'location' }), 'place');
  assert.equal(pathText(['Storeroom', 'Pegboard']), 'Storeroom › Pegboard');
  assert.equal(pathText([]), '');
});

test('photoUrl refuses bad ids and photos', () => {
  assert.equal(photoUrl(id(1), 'thumb'), `/api/x/homebox/items/${id(1)}/photo?which=thumb`);
  assert.equal(photoUrl(id(1), 7), `/api/x/homebox/items/${id(1)}/photo?which=7`);
  assert.equal(photoUrl('../x', 'thumb'), null);
  assert.equal(photoUrl(null, 'thumb'), null);
  assert.equal(photoUrl(id(1), '9'), null);
  assert.equal(photoUrl(id(1), 'thumb&x=1'), null);
});

test('pages', () => {
  assert.deepEqual(pages({ page: 1, pages: 3 }), {
    page: 1,
    pages: 3,
    prev: false,
    next: true,
    text: 'Page 1 of 3',
  });
  assert.equal(pages({ page: 3, pages: 3 }).next, false);
  assert.equal(pages({ page: 1, pages: 0 }).text, 'Page 1 of 1');
});

test('shouldSearch and initial', () => {
  assert.ok(shouldSearch(' ab '));
  assert.ok(!shouldSearch(' a '));
  assert.ok(!shouldSearch('a'.repeat(81)));
  assert.equal(initial('  drill'), 'D');
  assert.equal(initial('​zip'), 'Z');
  assert.equal(initial('   '), '?');
  assert.equal(initial(undefined), '?');
});

test('crumbs of a place end with the place itself', () => {
  const row = {
    type: 'location',
    id: id(2),
    chain: [id(2), id(1)],
    chain_names: ['Pegboard', 'Storeroom'],
  };
  assert.deepEqual(crumbs(row), [
    { label: 'All places', route: '/app/x/homebox' },
    { label: 'Storeroom', route: routeOf('place', id(1)) },
    { label: 'Pegboard', route: routeOf('place', id(2)) },
  ]);
});

test('crumbs of a nested item lead through the containing item', () => {
  const item = {
    type: 'item',
    id: id(9),
    parent: { id: id(8), name: 'Spare box' },
    path: ['Storeroom', 'Pegboard', 'Spare box'],
    chain: [id(9), id(8), id(2), id(1)],
  };
  assert.deepEqual(
    crumbs(item).map((c) => [c.label, c.route]),
    [
      ['All places', '/app/x/homebox'],
      ['Storeroom', routeOf('place', id(1))],
      ['Pegboard', routeOf('place', id(2))],
      ['Spare box', routeOf('item', id(8))],
    ],
  );
});

test('safeBadges drops failures and junk and cuts long texts', (t) => {
  t.mock.method(console, 'warn', () => {});
  const made = safeBadges(
    {},
    [
      {
        id: 'boom',
        render: () => {
          throw new Error('boom');
        },
      },
      { id: 'none', render: () => null },
      { id: 'junk', render: () => 'text' },
      { id: 'number', render: () => ({ text: 4 }) },
      { id: 'norender' },
      { id: 'long', render: () => ({ text: 'x'.repeat(40), tone: 'loud' }) },
      { id: 'ok', render: (row, ctx) => ({ text: ctx.where, tone: 'warn' }) },
    ],
    { where: 'result' },
  );
  assert.deepEqual(made, [
    { id: 'long', text: 'x'.repeat(24), tone: 'info' },
    { id: 'ok', text: 'result', tone: 'warn' },
  ]);
});

test('safeActions keeps only what applies', (t) => {
  t.mock.method(console, 'warn', () => {});
  const run = () => {};
  const made = safeActions(
    { type: 'item' },
    [
      { id: 'a', label: 'A', run },
      { id: 'b', label: 'B', run, applies: () => false },
      {
        id: 'c',
        label: 'C',
        run,
        applies: () => {
          throw new Error('c');
        },
      },
      { id: 'd', label: 'D' },
      { id: 'e', run },
      { id: 'f', label: 'F', icon: 'sun', run, applies: (row) => row.type === 'item' },
    ],
    {},
  );
  assert.deepEqual(made, [
    { id: 'a', label: 'A', icon: undefined, run },
    { id: 'f', label: 'F', icon: 'sun', run },
  ]);
});

test('openSet reads what was stored and survives junk', () => {
  assert.deepEqual([...openSet(JSON.stringify([id(1), 5]))], [id(1)]);
  for (const raw of [null, '', '{', '{"a":1}']) assert.equal(openSet(raw).size, 0);
});

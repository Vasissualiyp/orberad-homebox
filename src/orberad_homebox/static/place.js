// The tree of places, one place with its sub-places, and the grid of the things in a container.

import {
  actions,
  badges,
  button,
  crumbBar,
  h,
  muted,
  note,
  picture,
  problem,
  setupCard,
} from './dom.js';
import { PAUSE_MS, countText, openSet, pages } from './logic.js';

const OPEN_KEY = 'orberad.homebox.open';

function storedOpen() {
  try {
    return openSet(sessionStorage.getItem(OPEN_KEY));
  } catch {
    return new Set();
  }
}

function keepOpen(open) {
  try {
    sessionStorage.setItem(OPEN_KEY, JSON.stringify([...open]));
  } catch {
    // without storage the tree just starts closed next time
  }
}

/** The name of a place and its counts, as a button that opens it. */
function placeButton(node, ctx, testid) {
  return h(
    'button',
    {
      type: 'button',
      class: 'homebox-main',
      'data-testid': testid,
      onclick: () => ctx.go('place', node.id),
    },
    h('span', { class: 'homebox-name' }, node.name),
    h('span', { class: 'homebox-path' }, countText(node.count, node.inside)),
  );
}

function treeNode(node, open, ctx) {
  const item = h('li', { 'data-testid': `homebox-node-${node.id}` });
  const row = h('div', { class: 'homebox-row' });
  item.append(row);
  if (!node.children.length) {
    row.append(h('span', { class: 'homebox-gap' }), placeButton(node, ctx));
    return item;
  }
  const sub = h(
    'ul',
    { class: 'homebox-list homebox-sub' },
    node.children.map((child) => treeNode(child, open, ctx)),
  );
  const toggle = button('', () => {
    if (open.has(node.id)) open.delete(node.id);
    else open.add(node.id);
    keepOpen(open);
    show();
  });
  toggle.classList.add('homebox-toggle');
  toggle.setAttribute('data-testid', `homebox-toggle-${node.id}`);
  toggle.setAttribute('aria-label', `Places in ${node.name}`);
  function show() {
    const opened = open.has(node.id);
    sub.hidden = !opened;
    toggle.setAttribute('aria-expanded', String(opened));
    toggle.replaceChildren(ctx.sdk.ui.icon(opened ? 'chevron-down' : 'chevron-right'));
  }
  show();
  row.append(toggle, placeButton(node, ctx));
  item.append(sub);
  return item;
}

function itemCard(item, ctx) {
  return h(
    'li',
    {},
    h(
      'button',
      {
        type: 'button',
        class: 'homebox-tile',
        'data-testid': `homebox-card-${item.id}`,
        onclick: () => ctx.go('item', item.id),
      },
      picture(item.img ? item.id : null, 'thumb', item.name, 'homebox-thumb'),
      h('span', { class: 'homebox-name' }, item.name),
      item.qty > 1 && h('span', { class: 'homebox-tag' }, `×${item.qty}`),
      item.in && h('span', { class: 'homebox-path' }, `in ${item.in}`),
    ),
  );
}

function filterField(onText) {
  const input = h('input', {
    type: 'search',
    class: 'homebox-filter',
    placeholder: 'Filter items here',
    'aria-label': 'Filter items here',
    maxlength: 80,
    'data-testid': 'homebox-filter',
  });
  input.addEventListener('input', () => onText(input.value));
  return input;
}

/**
 * A page of the things in a place or in an item, with its pager.
 * `title` makes a section that stays hidden while there is nothing in it.
 * @returns {{el: HTMLElement, destroy(): void}}
 */
export function itemGrid(ctx, kind, id, { filter = false, title = '' } = {}) {
  let alive = true;
  let asked = 0;
  let number = 1;
  let q = '';
  let timer = null;
  const body = h('div', { class: 'homebox-items-body' });
  const el = h('section', { 'data-testid': 'homebox-items' }, title && h('h3', {}, title));
  el.hidden = Boolean(title);
  const narrow = (value) => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      q = value.trim();
      number = 1;
      load();
    }, PAUSE_MS);
  };
  if (filter) el.append(filterField(narrow));
  el.append(body);

  function turn(by) {
    number += by;
    load();
  }

  function draw(page) {
    body.replaceChildren();
    if (page.stale) body.append(note('Homebox unreachable: showing a saved copy'));
    if (!page.items.length) body.append(muted(q ? 'No items match' : 'No items here'));
    else {
      const cards = page.items.map((item) => itemCard(item, ctx));
      body.append(h('ul', { class: 'homebox-grid' }, cards));
    }
    const at = pages(page);
    if (at.pages > 1) {
      body.append(
        h(
          'div',
          { class: 'homebox-pager' },
          button('Previous', () => turn(-1), { disabled: !at.prev, 'data-testid': 'homebox-prev' }),
          h('span', {}, at.text),
          button('Next', () => turn(1), { disabled: !at.next, 'data-testid': 'homebox-next' }),
        ),
      );
    }
    el.hidden = Boolean(title) && !page.total;
  }

  async function load() {
    const mine = ++asked;
    body.setAttribute('aria-busy', 'true');
    try {
      const query = { type: kind, id, page: number, q };
      const page = await ctx.sdk.api.get('/api/x/homebox/items', query);
      if (!alive || mine !== asked) return;
      number = page.page;
      draw(page);
    } catch (error) {
      if (!alive || mine !== asked) return;
      body.replaceChildren(problem(error, load, 'Could not load the items: '));
      el.hidden = false;
    }
    body.removeAttribute('aria-busy');
  }

  load();
  return {
    el,
    destroy() {
      alive = false;
      clearTimeout(timer);
    },
  };
}

function mountTree(host, ctx) {
  let alive = true;
  const box = h('section', { 'data-testid': 'homebox-tree' });
  host.append(box);

  function draw(answer) {
    if (!answer.configured) return box.replaceChildren(setupCard(answer.setup));
    if (!answer.ok && !answer.stale) {
      return box.replaceChildren(problem({ message: answer.error }, load));
    }
    box.replaceChildren();
    if (answer.stale) {
      const at = new Date(answer.at).toLocaleString();
      box.append(note(`Homebox unreachable: showing places saved at ${at}`));
    }
    if (!answer.tree.length) box.append(muted('No places yet'));
    const open = storedOpen();
    const nodes = answer.tree.map((node) => treeNode(node, open, ctx));
    box.append(h('ul', { class: 'homebox-list' }, nodes));
  }

  async function load() {
    box.replaceChildren(muted('Loading…'));
    try {
      const answer = await ctx.sdk.api.get('/api/x/homebox/tree');
      if (alive) draw(answer);
    } catch (error) {
      if (alive) box.replaceChildren(problem(error, load));
    }
  }

  load();
  return {
    destroy() {
      alive = false;
    },
  };
}

function childRow(child, ctx) {
  return h('li', { class: 'homebox-row' }, placeButton(child, ctx, `homebox-child-${child.id}`));
}

function mountOne(host, ctx) {
  let alive = true;
  let grid = null;
  const box = h('section', { 'data-testid': 'homebox-place' });
  host.append(box);

  function draw({ row, children }) {
    grid = itemGrid(ctx, 'location', row.id, { filter: true });
    box.replaceChildren(
      crumbBar(row, ctx),
      h(
        'div',
        { class: 'homebox-head' },
        h('h2', {}, row.name),
        badges(row, 'place', ctx),
        actions(row, 'place', ctx) ?? '',
      ),
      muted(countText(row.count, row.inside)),
      h(
        'ul',
        { class: 'homebox-list' },
        children.map((child) => childRow(child, ctx)),
      ),
      grid.el,
    );
  }

  async function load() {
    box.replaceChildren(muted('Loading…'));
    try {
      const place = await ctx.sdk.api.get(`/api/x/homebox/places/${ctx.id}`);
      if (alive) draw(place);
    } catch (error) {
      if (!alive) return;
      const top = { type: 'location', chain: [] };
      box.replaceChildren(crumbBar(top, ctx), problem(error, load));
    }
  }

  load();
  return {
    destroy() {
      alive = false;
      grid?.destroy();
    },
  };
}

export function mount(host, ctx) {
  return ctx.id ? mountOne(host, ctx) : mountTree(host, ctx);
}

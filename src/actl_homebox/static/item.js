// One item: where it is, its photos, what is written about it and what lies inside it.

import { actions, badges, button, crumbBar, h, muted, picture, problem } from './dom.js';
import { itemGrid } from './place.js';

function photos(item) {
  const count = item.photos || 0;
  if (!count) return null;
  let at = 0;
  const frame = h('div', { class: 'homebox-frame' });
  const counter = h('span', {});
  const show = (by) => {
    at = (at + by + count) % count;
    frame.replaceChildren(
      picture(item.id, at, item.name, 'homebox-photo', { 'data-testid': 'homebox-photo' }),
    );
    counter.textContent = `${at + 1} / ${count}`;
  };
  show(0);
  return h(
    'div',
    { class: 'homebox-photos' },
    frame,
    count > 1 &&
      h(
        'div',
        { class: 'homebox-pager' },
        button('Previous', () => show(-1), { 'data-testid': 'homebox-photo-prev' }),
        counter,
        button('Next', () => show(1), { 'data-testid': 'homebox-photo-next' }),
      ),
  );
}

function updated(value) {
  const date = new Date(value || '');
  return Number.isNaN(date.getTime()) ? null : muted(`Updated ${date.toLocaleDateString()}`);
}

function details(item, ctx) {
  const row = { ...item, type: 'item' };
  return [
    crumbBar(row, ctx),
    h(
      'div',
      { class: 'homebox-head' },
      h('h2', {}, item.name),
      item.qty > 1 && h('span', { class: 'homebox-tag' }, `×${item.qty}`),
      badges(row, 'item', ctx),
      actions(row, 'item', ctx) ?? '',
    ),
    item.tags?.length > 0 &&
      h(
        'ul',
        { class: 'homebox-chips' },
        item.tags.map((tag) => h('li', { class: 'homebox-tag' }, tag)),
      ),
    photos(item),
    item.description && h('p', { class: 'homebox-text' }, item.description),
    item.notes && h('h3', {}, 'Notes'),
    item.notes && h('p', { class: 'homebox-text' }, item.notes),
    updated(item.updated),
  ];
}

export function mount(host, ctx) {
  let alive = true;
  let inside = null;
  const box = h('article', { 'data-testid': 'homebox-item' });
  host.append(box);

  async function load() {
    box.replaceChildren(muted('Loading…'));
    try {
      const item = await ctx.sdk.api.get(`/api/x/homebox/items/${ctx.id}`);
      if (!alive) return;
      inside = itemGrid(ctx, 'item', item.id, { title: 'Inside' });
      box.replaceChildren(...details(item, ctx).filter(Boolean), inside.el);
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
      inside?.destroy();
    },
  };
}

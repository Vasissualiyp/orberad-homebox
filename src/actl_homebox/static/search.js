// The results of one query.

import { actions, badges, h, muted, note, problem } from './dom.js';
import { pathText, tagText } from './logic.js';

function resultRow(row, index, ctx) {
  const screen = row.type === 'item' ? 'item' : 'place';
  return h(
    'li',
    { class: 'homebox-row', 'data-testid': `homebox-result-${index}` },
    h(
      'button',
      { type: 'button', class: 'homebox-main', onclick: () => ctx.go(screen, row.id) },
      h('span', { class: 'homebox-name' }, row.name),
      h('span', { class: 'homebox-tag' }, tagText(row)),
      badges(row, 'result', ctx),
      h('span', { class: 'homebox-path' }, pathText(row.path)),
    ),
    actions(row, 'result', ctx),
  );
}

export function mount(host, ctx) {
  let alive = true;
  const box = h('section', { 'data-testid': 'homebox-results', 'aria-live': 'polite' });
  host.append(box);

  async function load() {
    box.replaceChildren(muted('Searching…'));
    let found;
    try {
      found = await ctx.sdk.api.get('/api/x/homebox/find', { q: ctx.query });
    } catch (error) {
      if (alive) box.replaceChildren(problem(error, load));
      return;
    }
    if (!alive) return;
    box.replaceChildren();
    if (found.degraded) box.append(note('Homebox unreachable: only place names were searched'));
    if (!found.results.length) box.append(muted(`No match for "${ctx.query}"`));
    else {
      const rows = found.results.map((row, index) => resultRow(row, index, ctx));
      box.append(h('ul', { class: 'homebox-list' }, rows));
    }
  }

  load();
  return {
    destroy() {
      alive = false;
    },
  };
}

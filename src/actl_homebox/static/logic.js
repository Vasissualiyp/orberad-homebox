// Pure functions of the Homebox page: routes, texts, crumbs and what extensions hand back.

/** How long typing has to pause before a search or a filter is sent. */
export const PAUSE_MS = 400;

export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

const BASE = '/app/x/homebox';
const SEGMENT = { place: 'loc', item: 'item' };
const PHOTOS = ['thumb', '0', '1', '2', '3', '4', '5', '6', '7'];
const TONES = ['info', 'ok', 'warn'];
const BADGE_MAX = 24;

/** `rest` is what follows the page's own route: '', 'loc/<id>' or 'item/<id>'. */
export function parseRoute(rest) {
  const found = /^(loc|item)\/([^/]+)\/?$/.exec(String(rest));
  if (!found || !UUID.test(found[2])) return { screen: 'home' };
  return { screen: found[1] === 'loc' ? 'place' : 'item', id: found[2] };
}

export function routeOf(screen, id) {
  if (!Object.hasOwn(SEGMENT, screen) || !UUID.test(id)) return BASE;
  return `${BASE}/${SEGMENT[screen]}/${id}`;
}

export function countText(count, inside) {
  let text = 'no count';
  if (typeof count === 'number') text = count === 1 ? '1 item' : `${count} items`;
  return inside > 0 ? `${text} · ${inside} inside` : text;
}

export function tagText(row) {
  if (row.type !== 'item') return 'place';
  return row.quantity > 1 ? `item ×${row.quantity}` : 'item';
}

export function pathText(path) {
  return (path || []).join(' › ');
}

export function photoUrl(id, which) {
  if (typeof id !== 'string' || !UUID.test(id) || !PHOTOS.includes(String(which))) return null;
  return `/api/x/homebox/items/${id}/photo?which=${which}`;
}

export function pages(page) {
  const total = Math.max(1, page.pages || 1);
  const current = Math.max(1, page.page || 1);
  return {
    page: current,
    pages: total,
    prev: current > 1,
    next: current < total,
    text: `Page ${current} of ${total}`,
  };
}

export function shouldSearch(q) {
  const length = String(q).trim().length;
  return length >= 2 && length <= 80;
}

export function initial(name) {
  const found = /[^\s\p{C}]/u.exec(String(name ?? ''));
  return found ? found[0].toUpperCase() : '?';
}

/**
 * The way from the top to a place or an item. A row names its chain; an item has `path`, which
 * runs from the top and therefore is matched to the chain from its end.
 */
export function crumbs(row) {
  const chain = row.chain || [];
  const own = row.type === 'item' || 'parent' in row ? row.id : null;
  const above = chain.filter((id) => id !== own);
  const path = row.path || [];
  const nameOf = (id, index) => {
    if (row.chain_names) return row.chain_names[chain.indexOf(id)];
    return path[path.length - 1 - index];
  };
  const steps = above.map((id, index) => ({
    label: nameOf(id, index) || '?',
    route: routeOf(row.parent?.id === id ? 'item' : 'place', id),
  }));
  return [{ label: 'All places', route: BASE }, ...steps.reverse()];
}

export function safeBadges(row, items, ctx) {
  const badges = [];
  for (const item of items) {
    try {
      const made = item.render(row, ctx);
      if (!made || typeof made.text !== 'string' || !made.text) continue;
      badges.push({
        id: String(item.id),
        text: Array.from(made.text).slice(0, BADGE_MAX).join(''),
        tone: TONES.includes(made.tone) ? made.tone : 'info',
      });
    } catch (error) {
      console.warn(`homebox: badge ${item?.id} failed`, error);
    }
  }
  return badges;
}

export function safeActions(row, items, ctx) {
  const actions = [];
  for (const item of items) {
    try {
      if (typeof item.label !== 'string' || typeof item.run !== 'function') continue;
      if (item.applies && !item.applies(row, ctx)) continue;
      actions.push({ id: String(item.id), label: item.label, icon: item.icon, run: item.run });
    } catch (error) {
      console.warn(`homebox: action ${item?.id} failed`, error);
    }
  }
  return actions;
}

export function openSet(raw) {
  try {
    const list = JSON.parse(raw);
    return new Set(Array.isArray(list) ? list.filter((id) => typeof id === 'string') : []);
  } catch {
    return new Set();
  }
}

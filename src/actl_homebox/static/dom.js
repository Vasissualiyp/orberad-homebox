// Elements the screens share. Text from the server only ever becomes text nodes.

import { crumbs, initial, photoUrl, safeActions, safeBadges } from './logic.js';

/** `on<event>` adds a listener; false, null and undefined leave an attribute or child out. */
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs || {})) {
    if (value === false || value === null || value === undefined) continue;
    if (name.startsWith('on')) el.addEventListener(name.slice(2), value);
    else el.setAttribute(name, value === true ? '' : String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child !== false && child !== null && child !== undefined) el.append(child);
  }
  return el;
}

export function button(label, onclick, attrs = {}) {
  return h('button', { type: 'button', class: 'btn', ...attrs, onclick }, label);
}

export const note = (text) =>
  h('p', { class: 'homebox-note', role: 'status', 'data-testid': 'homebox-note' }, text);

export const muted = (text, attrs = {}) => h('p', { class: 'homebox-muted', ...attrs }, text);

const EXAMPLE = `[plugins.homebox]
url = "http://homebox.example.com:7745"
token_file = "~/.config/actl-homebox/credentials"`;

export function setupCard(setup) {
  return h(
    'section',
    { class: 'homebox-card homebox-blocked', 'data-testid': 'homebox-setup' },
    h('h2', {}, 'Connect Homebox'),
    h('pre', {}, EXAMPLE),
    h(
      'p',
      {},
      'The file holds either an API token on one line, or two lines EMAIL=… and PASSWORD=… of ' +
        'a Homebox user. Make it readable only by you (chmod 600), then restart agentctl-core.',
    ),
    setup?.text && muted(setup.text),
  );
}

/** What a failed request leaves in place of its content. */
export function problem(error, retry, prefix = '') {
  if (error.code === 'viewer') {
    return h(
      'p',
      { class: 'homebox-card homebox-blocked', 'data-testid': 'homebox-viewer' },
      'Homebox needs an owner device.',
    );
  }
  if (error.code === 'not_configured') return setupCard(error.extra?.setup);
  return h(
    'div',
    { class: 'homebox-problem', role: 'alert' },
    h('p', {}, `${prefix}${error.message}`),
    retry && button('Retry', retry),
  );
}

/** The first letter of a name, shown where there is no picture. */
const letter = (name, cls) =>
  h('span', { class: `${cls} homebox-letter`, 'aria-hidden': 'true' }, initial(name));

export function picture(id, which, name, cls, attrs = {}) {
  const url = photoUrl(id, which);
  if (!url) return letter(name, cls);
  const img = h('img', {
    ...attrs,
    class: cls,
    src: url,
    alt: name,
    loading: 'lazy',
    decoding: 'async',
  });
  img.addEventListener('error', () => img.replaceWith(letter(name, cls)));
  return img;
}

export function crumbBar(row, ctx) {
  const list = crumbs(row);
  return h(
    'nav',
    { class: 'homebox-crumbs', 'aria-label': 'Breadcrumbs' },
    list.map((crumb, index) => [
      index > 0 && h('span', { class: 'homebox-sep', 'aria-hidden': 'true' }, '›'),
      button(crumb.label, () => ctx.goRoute(crumb.route), {
        class: 'homebox-link',
        'data-testid': `homebox-crumb-${index}`,
        'aria-current': row.type === 'location' && index === list.length - 1 ? 'page' : null,
      }),
    ]),
  );
}

export function badges(row, where, ctx) {
  const { sdk } = ctx;
  const made = safeBadges(row, sdk.points.items('homebox.row_badges'), { sdk, where });
  return made.map((badge) =>
    h(
      'span',
      {
        class: `homebox-badge homebox-tone-${badge.tone}`,
        'data-testid': `homebox-badge-${badge.id}`,
      },
      badge.text,
    ),
  );
}

async function runAction(action, row, extension) {
  try {
    await action.run(row, extension);
  } catch (error) {
    console.warn(`homebox: action ${action.id} failed`, error);
  }
}

/** Buttons on a wide screen, one menu button on a phone; null when no action applies. */
export function actions(row, where, ctx) {
  const { sdk } = ctx;
  const extension = { sdk, where };
  const list = safeActions(row, sdk.points.items('homebox.row_actions'), extension);
  if (!list.length) return null;
  const more = button('…', () => {
    const items = list.map((a) => ({
      label: a.label,
      icon: a.icon,
      run: () => runAction(a, row, extension),
    }));
    sdk.ui.menu(more, items, { title: row.name });
  });
  more.classList.add('homebox-more');
  more.setAttribute('aria-label', `Actions for ${row.name}`);
  return h(
    'div',
    { class: 'homebox-actions' },
    list.map((action) =>
      button(
        [action.icon && sdk.ui.icon(action.icon), action.label],
        () => runAction(action, row, extension),
        { class: 'btn homebox-action', 'data-testid': `homebox-action-${action.id}` },
      ),
    ),
    more,
  );
}

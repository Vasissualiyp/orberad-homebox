// The page: a search field that stays, above the results, the tree, a place or an item.

import { button, h } from './dom.js';
import { mount as mountItem } from './item.js';
import { PAUSE_MS, parseRoute, routeOf, shouldSearch } from './logic.js';
import { mount as mountPlace } from './place.js';
import { mount as mountSearch } from './search.js';

/** The search field and the button that empties it, hidden while there is nothing to empty. */
function searchBar(sdk, onClear) {
  const input = h('input', {
    type: 'search',
    class: 'homebox-search',
    placeholder: 'Find an item or a place',
    'aria-label': 'Find an item or a place',
    maxlength: 80,
    enterkeyhint: 'search',
    'data-testid': 'homebox-search',
  });
  const clear = button('', onClear);
  clear.classList.add('homebox-clear');
  clear.setAttribute('aria-label', 'Clear the search');
  clear.append(sdk.ui.icon('close'));
  clear.hidden = true;
  return { input, clear };
}

/** Search when typing pauses, on Enter, and at once when the field is emptied. */
function watchTyping(input, clear, search) {
  let timer = null;
  input.addEventListener('input', () => {
    clear.hidden = !input.value;
    clearTimeout(timer);
    if (input.value) timer = setTimeout(search, PAUSE_MS);
    else search();
  });
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && shouldSearch(input.value)) search({ again: true });
  });
  return { cancel: () => clearTimeout(timer) };
}

function viewOf(screen, query) {
  if (screen === 'item') return mountItem;
  return screen === 'home' && query ? mountSearch : mountPlace;
}

export function createHomeboxPage(el, state, api) {
  const { sdk } = api;
  let route = state.route;
  let view = null;
  let shown = '';
  let query = '';

  const { input, clear } = searchBar(sdk, () => {
    input.value = '';
    search();
    input.focus();
  });
  const content = h('div', { class: 'homebox-content' });
  const root = h(
    'div',
    { class: 'homebox-page', 'data-testid': 'homebox-page' },
    h('div', { class: 'homebox-bar', role: 'search' }, input, clear),
    content,
  );
  el.append(root);

  const screen = () => parseRoute(route.rest).screen;

  function navigate(path) {
    sdk.nav.go(path);
    route = sdk.nav.current();
  }

  function goRoute(path) {
    // "All places" leads to the tree, so it also drops the query
    if (path === routeOf('home')) {
      input.value = '';
      query = '';
      clear.hidden = true;
    }
    navigate(path);
    render();
  }

  function render({ again = false } = {}) {
    const { screen, id } = parseRoute(route.rest);
    const key = `${screen}/${id ?? ''}/${screen === 'home' ? query : ''}`;
    if (key === shown && !again) return;
    shown = key;
    view?.destroy();
    content.replaceChildren();
    el.scrollTop = 0;
    const ctx = { sdk, id, query, goRoute, go: (to, target) => goRoute(routeOf(to, target)) };
    view = viewOf(screen, query)(content, ctx);
  }

  /** Take over what the field holds. `again` repeats a search for the same words. */
  function search({ again = false } = {}) {
    typing.cancel();
    query = shouldSearch(input.value) ? input.value.trim() : '';
    clear.hidden = !input.value;
    if (screen() !== 'home') {
      if (!query) return;
      navigate(routeOf('home'));
    }
    render({ again });
  }

  const typing = watchTyping(input, clear, search);
  render();
  return {
    update(next) {
      if (next?.route) route = next.route;
      render();
    },
    focus: () => input.focus({ preventScroll: true }),
    destroy() {
      typing.cancel();
      view?.destroy();
      root.remove();
    },
  };
}

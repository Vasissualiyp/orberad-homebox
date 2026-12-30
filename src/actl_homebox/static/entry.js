// Registers the Homebox page and the two points through which other plugins extend its rows.

export function register(sdk) {
  sdk.points.define('homebox.row_badges', {
    key: 'id',
    doc: '{id, render(row, ctx) => {text, tone?}|null}',
  });
  sdk.points.define('homebox.row_actions', {
    key: 'id',
    doc: '{id, label, icon?, applies?(row, ctx), run(row, ctx)}',
  });
  sdk.points.contribute('core.pages', {
    id: 'homebox',
    title: 'Homebox',
    icon: { url: new URL('box.svg', import.meta.url).href },
    route: '/app/x/homebox',
    section: 'more',
    order: 51,
    load: () => import('./page.js').then((m) => m.createHomeboxPage),
  });
}

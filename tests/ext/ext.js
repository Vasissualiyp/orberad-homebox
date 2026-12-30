export function register(sdk) {
  sdk.points.contribute('homebox.row_badges', {
    id: 'homebox-ext',
    render: (row) => {
      const where = row.x?.['homebox-ext']?.where;
      return where ? { text: where, tone: 'info' } : null;
    },
  });
  sdk.points.contribute('homebox.row_actions', {
    id: 'homebox-ext',
    label: 'Mark',
    run: (row, ctx) => ctx.sdk.ui.toast('marked ' + row.name),
  });
}

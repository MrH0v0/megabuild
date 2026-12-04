const gallery = document.querySelector('[data-gallery]');
const controls = gallery.querySelector('.gallery-controls');
const views = Array.from(controls.querySelectorAll('button'));
const panels = gallery.querySelectorAll('[data-panel]');

function showView(selected) {
  for (const view of views) {
    view.setAttribute('aria-pressed', String(view === selected));
  }
  for (const panel of panels) {
    panel.hidden = panel.dataset.panel !== selected.dataset.view;
  }
}

controls.hidden = false;
showView(views[0]);
for (const view of views) {
  view.addEventListener('click', () => showView(view));
}

const copyButton = document.querySelector('#copy-commands');
if (navigator.clipboard) {
  copyButton.hidden = false;
  copyButton.addEventListener('click', async () => {
    const status = document.querySelector('#copy-status');
    try {
      await navigator.clipboard.writeText(document.querySelector('#commands').textContent.trim());
      status.textContent = '已复制到剪贴板';
    } catch {
      status.textContent = '复制失败，可选中上方命令手动复制。';
    }
  });
}

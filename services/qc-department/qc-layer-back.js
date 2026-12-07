function cancelLayerDialog(dialog) {
  if (dialog.dispatchEvent(new Event('cancel', {cancelable:true}))) dialog.close();
}

// Reserve a Back step when each layer opens, during the opening interaction.
// A nested Back should not have to push a replacement history entry.
function bindLayerBack(detailDepth = () => 0, leaveDetail = () => {}, dismissDialog = cancelLayerDialog) {
  const owner = Math.random().toString(36);
  const historyDepth = () => history.state?.qcLayer === owner ? history.state.depth : 0;
  let previous = 0, removing = false, handlingBack = false;

  function sync() {
    if (removing || handlingBack) return;
    const target = detailDepth() + document.querySelectorAll('dialog[open]').length;
    previous = historyDepth();
    if (target < previous) {
      removing = true;
      history.go(target - previous);
      return;
    }
    while (previous < target) {
      previous++;
      history.pushState({...history.state, qcLayer:owner, depth:previous}, '');
    }
  }
  window.addEventListener('popstate', async () => {
    const from = previous;
    previous = historyDepth();
    if (removing) {
      removing = false;
      sync(); // A new layer may have opened during this traversal.
      return;
    }
    if (previous >= from || handlingBack) return;
    handlingBack = true;
    try {
      const dialog = [...document.querySelectorAll('dialog[open]')].at(-1);
      if (dialog) await dismissDialog(dialog);
      else if (detailDepth()) await leaveDetail();
    } finally {
      handlingBack = false;
      sync(); // A validation/storage failure keeps the editor and its Back step.
    }
  });
  new MutationObserver(sync).observe(document.body, {
    subtree:true, attributes:true, attributeFilter:['open']
  });
  return sync;
}

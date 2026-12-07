export function editorPolicy(s: {
  editorLoad: string
  sheetEditing: boolean
  saving?: boolean
  exporting?: boolean
  editorDirty?: boolean
  readOnly?: boolean
}) {
  return {
    checkDisabled: s.editorLoad !== 'ready' || s.sheetEditing,
    exportDisabled: s.editorLoad !== 'ready' || s.sheetEditing,
    discardDisabled: !s.editorDirty || s.sheetEditing,
    saveDisabled: s.editorLoad !== 'ready',
    saveBusy: !!s.saving || s.sheetEditing,
    inert: !!s.saving || s.sheetEditing,
    canWrite: !s.readOnly && s.editorLoad === 'ready' && !s.saving,
  }
}

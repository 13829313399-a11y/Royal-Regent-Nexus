'use strict';
// Older arrivals have a single free-form note and a separate roll of photos.
// Expose the text intact; an unassigned photo is never evidence for a specific issue.
const InspectionNotes=(()=>{
  const template='品名/料号：\n问题记录：';
  const emptyLabels=new Set([...template.split('\n'),'品名/货号：','问题描述：','品名/料号','问题记录','品名/货号','问题描述']);
  const twoLineTemplate=/^\s*品名\s*\/\s*(?:货号|料号)\s*[：:]?([^\n]*)\r?\n+\s*问题(?:描述|记录)\s*[：:]?([\s\S]*)$/;
  function hasText(text){
    return (text||'').split('\n').some(line=>line.trim()&&!emptyLabels.has(line.trim()));
  }
  function list(record){
    if(Array.isArray(record.issues))return record.issues;
    return hasText(record.note)?[{id:'original-note',note:record.note}]:[];
  }
  function photos(record,issueId){
    return (record.photos||[]).filter(p=>p.kind==='issue'&&(p.issueId||null)===issueId);
  }
  function editorNote(issue){
    if(!issue?.note)return template;
    // Reformat only the known headers. Keep any custom fields and line breaks below them.
    const lines=issue.note.split('\n'),fields=new Map();
    while(lines.length){
      const match=lines[0].match(/^(料号|品名)[：:](.*)$/);
      if(!match||fields.has(match[1]))break;
      fields.set(match[1],match[2].trim());lines.shift();
    }
    if(fields.size){
      const product=[fields.get('品名'),fields.get('料号')].filter(Boolean).join(' / ');
      return `品名/料号：${product}\n问题记录：${lines.join('\n').replace(/^问题(?:描述|记录)[：:]/,'')}`;
    }
    return issue.note.replace(/^品名\/货号([：:][^\n]*\n)问题描述[：:]/,'品名/料号$1问题记录：');
  }
  function label(issue){
    if('description' in issue)return [issue.materialNo,issue.productName,issue.description].filter(Boolean).join(' · ')||issue.note.trim()||'现场照片';
    const description=issue.note.match(/(?:^|\n)问题(?:描述|记录)[：:]([\s\S]*)/)?.[1].trim();
    return description||issue.note.trim()||'现场照片';
  }
  // Parse the two-line template (even if a colon was accidentally deleted on mobile),
  // or a single prefixed line. Keep free-form and historical text verbatim.
  function present(issue){
    const raw=(issue.note||'').replace(/\r\n?/g,'\n');
    const match=raw.match(twoLineTemplate);
    if(match)return {product:match[1].trim(),description:match[2].trim()};
    const productOnly=raw.match(/^\s*品名\s*\/\s*(?:货号|料号)\s*[：:]([^\n]*)(?:\n([\s\S]*))?$/);
    if(productOnly)return {product:productOnly[1].trim(),description:(productOnly[2]||'').trim()};
    const descOnly=raw.match(/^\s*问题(?:描述|记录)\s*[：:]([\s\S]*)$/);
    if(descOnly)return {product:'',description:descOnly[1].trim()};
    if('description' in issue)return {product:[issue.productName,issue.materialNo].filter(Boolean).join(' / '),description:issue.description};
    return {product:'',description:raw};
  }
  function notebook(record,addPhotos,remark){
    const book=document.createElement('div');book.className='field-notes';
    const issues=list(record);
    for(const [n,issue] of issues.entries()){
      const row=document.createElement('section'),{product,description}=present(issue);
      row.className='field-observation';row.dataset.issue=issue.id;
      const meta=document.createElement('small');
      meta.textContent=[issues.length>1?`问题 ${n+1}`:'',product].filter(Boolean).join(' · ');
      if(meta.textContent)row.append(meta);
      const text=document.createElement('p');text.className='observation-text';text.textContent=description||'现场记录';row.append(text);
      addPhotos(row,photos(record,issue.id),`问题 ${n+1} 的现场照片`);
      const result=remark?.(issue);
      if(result){const line=document.createElement('small');line.className='observation-result';line.textContent=result;row.append(line)}
      book.append(row);
    }
    const older=photos(record,null);
    if(older.length){
      const section=document.createElement('section'),title=document.createElement('small');section.className='field-observation';
      title.textContent='本单现场照片 · 旧记录未分组';section.append(title);
      addPhotos(section,older,'未分组的现场照片');book.append(section);
    }
    return book;
  }
  return {template,hasText,list,photos,editorNote,label,present,notebook};
})();

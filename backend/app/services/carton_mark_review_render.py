"""Apply supplier review edits and render a PDF from verified source evidence."""
import json
import re

from fastapi import HTTPException

from app.services import carton_mark_flexible as flow, carton_mark_model as model
from app.services.carton_mark_artwork import brand_logo_available, brand_logo_bytes
from app.services.carton_mark_barcodes import validate_gtin
from app.services.carton_mark_review_context import read_source, verified_review


def render(original,owner,payload,signature,edits,reviewed,paper,orientation,additions=None,omissions=None,graphics=None,include_sources=True):
    data = verified_review(original, owner, payload, signature)
    try:
        original={**original,"worksheets":data.get("worksheets",[])}
        source=read_source(original);source["notes"] += [model.Evidence.model_validate(n) for n in data["image_notes"]+data.get('question_notes',[])]
        plan=flow.validate(json.dumps(data["plan"],ensure_ascii=False),source,review_mode=True,require_destinations=data.get('mode')!='needs_mapping')
        if paper not in {"A3","A4"} or orientation not in {"portrait","landscape"} or type(include_sources) is not bool:raise ValueError()
        if not isinstance(edits,dict) or len(edits)>150:raise ValueError()
        ids={n.id for n in source["notes"]}
        if not isinstance(reviewed,list) or len(reviewed)>flow.MAX_REVIEW_NOTES or any(not isinstance(n,str) or n not in ids for n in reviewed):raise ValueError()
        po_ids={row["po_id"] for row in source.get("detail_rows",[])};manual=[]
        if additions is None:additions=[]
        if omissions is None:omissions=[]
        if graphics is None:graphics=[]
        if not isinstance(additions,list) or len(additions)>100 or not isinstance(omissions,list) or len(omissions)>150:raise ValueError()
        if not isinstance(graphics,list) or len(graphics)>60:raise ValueError()
        for key,value in edits.items():
            match=re.fullmatch(r"r(\d+)p(\d+)f(\d+)",key)
            if not match or not isinstance(value,str) or not 1<=len(value.strip())<=2000:raise ValueError()
            r,p,f=map(int,match.groups());field=plan.records[r].panels[p].fields[f]
            if any(part.source_id in po_ids for part in field.parts) or (field.label and re.search(r"barcode|gtin|upc|ean",field.label.value,re.I)):
                raise HTTPException(422,"PO身份和条码号码请在原稿中修改后重新读取")
            old=flow.field_value(field.parts)
            if value.strip()==old:continue
            label=field.label.value if field.label else "印刷文字"
            note_id=f"U{len(manual)+1}"
            manual.append(model.Evidence(id=note_id,kind="manual_entry",location=f"页面补充!第{r+1}组/{plan.records[r].panels[p].face}/{label}",text=f"原文：{old}\n本次明确补充：{value.strip()}"))
            field.parts=[flow.Selection(source_id=note_id,value=value.strip())]
            field.role="normal" if field.role=="placeholder" else field.role
        remove=set()
        for key in omissions:
            if not isinstance(key,str) or not re.fullmatch(r"r\d+p\d+f\d+",key):raise ValueError()
            r,p,f=map(int,re.fullmatch(r"r(\d+)p(\d+)f(\d+)",key).groups())
            field=plan.records[r].panels[p].fields[f]
            if any(part.source_id in po_ids for part in field.parts):raise HTTPException(422,"不能移除当前PO或货号身份")
            remove.add((r,p,f))
        for r,record in enumerate(plan.records):
            for p,panel in enumerate(record.panels):panel.fields=[field for f,field in enumerate(panel.fields) if (r,p,f) not in remove]
        cells={c.id:c for c in source["cells"]};notes_locations={n.location for n in source["notes"]}
        for added in additions:
            if not isinstance(added,dict) or set(added)-{"record","face","label","value","source_id","as_barcode"}:raise ValueError()
            r=added.get("record");face=added.get("face");label=added.get("label","");value=added.get("value","");source_id=added.get("source_id","")
            if type(r) is not int or not 0<=r<len(plan.records) or face not in {"front","side"} or not isinstance(label,str) or len(label)>100:raise ValueError()
            record=plan.records[r]
            panel=next((p for p in record.panels if p.face==face),None)
            if source_id:
                cell=cells.get(source_id)
                if not cell or cell.kind=="reference_cell" or cell.location in notes_locations:raise HTTPException(422,"只能添加本次原生印刷字段，参考图和备注不能放入箱面")
                bound={part.source_id for p in record.panels for f in p.fields for part in f.parts}
                current=next((row for row in source.get("detail_rows",[]) if row["po_id"] in bound),None)
                other=next((row for row in source.get("detail_rows",[]) if source_id in row["cell_ids"]),None)
                if current and other and current["id"]!=other["id"]:raise HTTPException(422,"不能把另一PO的数据添加到本组箱唛")
                part=flow.Selection(source_id=cell.id,value=cell.text);value=cell.text;label=""
            else:
                if not isinstance(value,str) or not 1<=len(value.strip())<=2000:raise ValueError()
                part=flow.Selection(source_id=f"U{len(manual)+1}",value=(label+" "+value).strip())
            manual.append(model.Evidence(id=f"U{len(manual)+1}",kind="manual_entry",location=f"页面补充!第{r+1}组/{face}/新增字段",text=f"本次明确新增：{part.value}"+(f"\n来源：{cells[source_id].location}" if source_id else "（用户填写）")))
            as_barcode=added.get("as_barcode",False)
            if type(as_barcode) is not bool:raise ValueError()
            if as_barcode:
                if not source_id:raise HTTPException(422,"条码只能选用本次原稿单元格，不能以自由补充代替原号码")
                kind={12:"UPCA",13:"EAN13",14:"ITF14"}.get(len(part.value))
                if not kind:raise HTTPException(422,"请选择原稿中明确的12/13/14位条码号码")
                validate_gtin(part.value,len(part.value))
                limits=flow.constraints(source)
                bar=flow.Barcode(source=part,kind=kind,width_mm=limits["width"],height_mm=limits["height"],frame="box" if limits["frame"] else "none",note_ids=[])
                if panel is None:
                    panel=flow.Panel(face=face,copies=2,logo=False,fields=[],barcodes=[bar],symbols=[]);record.panels.append(panel)
                else:panel.barcodes.append(bar)
                manual[-1]=manual[-1].model_copy(update={"text":manual[-1].text+"\n按原号码重新生成条码图，尺寸取原稿明确要求。"})
                continue
            field=flow.TextField(label=None,parts=[part],role="normal")
            if panel is None:
                panel=flow.Panel(face=face,copies=2,logo=False,fields=[field],barcodes=[],symbols=[]);record.panels.append(panel)
            else:panel.fields.append(field)
        logo_available=brand_logo_available(source)
        names=dict(fragile="易碎",this_side_up="向上",keep_dry="防潮")
        for setting in graphics:
            if not isinstance(setting,dict) or set(setting)!={"record","face","logo","symbols"}:raise ValueError()
            r,face,show_logo,kinds=(setting[k] for k in ("record","face","logo","symbols"))
            if type(r) is not int or not 0<=r<len(plan.records) or face not in {"front","side"} or type(show_logo) is not bool:raise ValueError()
            if not isinstance(kinds,list) or len(kinds)>3 or any(not isinstance(k,str) or k not in names for k in kinds):raise ValueError()
            if show_logo and not logo_available:raise HTTPException(422,"原稿未提供可核实的ZURU品牌依据，请对照素材后再处理")
            record=plan.records[r];panel=next((p for p in record.panels if p.face==face),None)
            if panel is None:
                if not show_logo and not kinds:continue
                panel=flow.Panel(face=face,copies=2,logo=False,fields=[],barcodes=[],symbols=[]);record.panels.append(panel)
            if panel.logo==show_logo and {s.kind for s in panel.symbols}==set(kinds):continue
            note_id=f"U{len(manual)+1}"
            manual.append(model.Evidence(id=note_id,kind="manual_entry",location=f"页面补充!第{r+1}组/{face}/图案",text=f"用户明确选择：ZURU标志{'使用' if show_logo else '不使用'}；搬运标识："+("、".join(names[k] for k in kinds) or "无")+"。请与原稿要求及实际箱体核对。"))
            panel.logo=show_logo;panel.symbols=[flow.Symbol(kind=k,note_ids=[note_id]) for k in dict.fromkeys(kinds)]
        if any(not (p.fields or p.barcodes or p.symbols or p.logo) for r in plan.records for p in r.panels):raise HTTPException(422,"每个箱面请至少保留一个印刷字段或图案")
        source["notes"]+=manual
        plan.notes += [flow.NoteChoice(source_id=n.id,action="needs_confirmation") for n in manual]
        plan._reviewed_notes=set(reviewed)
        plan._warnings=list(dict.fromkeys(data["warnings"]+plan._warnings))
        if remove:plan._warnings.append(f"本次明确移除{len(remove)}项箱面字段，原文保留在未选入清单。")
        used={part.source_id for r in plan.records for p in r.panels for f in p.fields for part in f.parts}
        used.update(f.label.source_id for r in plan.records for p in r.panels for f in p.fields if f.label)
        used.update(b.source.source_id for r in plan.records for p in r.panels for b in p.barcodes)
        plan.ignored_cells=[flow.Ignored(source_id=key,reason="unused") for key in cells if key not in used]
        if manual:plan._warnings.append(f"有{len(manual)}项本次人工补充，已与原文一并留在来源页；未修改Excel或其他订单。")
        plan.paper=paper;plan.orientation=orientation
        logo = brand_logo_bytes() if any(panel.logo for record in plan.records for panel in record.panels) else None
        try:pdf,pages,warnings=flow.render(plan,source,logo,include_sources=include_sources,note_origin='vision' if data.get('image_consent') else 'model')
        except model.ReadError as exc:
            if "无法完整放入版面" not in str(exc) or (paper=="A3" and orientation=="portrait"):raise
            plan.paper="A3";plan.orientation="portrait";pdf,pages,warnings=flow.render(plan,source,logo,include_sources=include_sources,note_origin='vision' if data.get('image_consent') else 'model')
            warnings.insert(0,"已按内容改为A3竖向；没有缩小条码，也没有再次调用API。")
        if pages>100 or len(pdf)>20*1024*1024:raise HTTPException(422,"结果超过100页/20MB，请拆分原稿")
        return pdf,pages,warnings
    except (ValueError,KeyError,IndexError,TypeError) as exc:
        if isinstance(exc,model.ReadError):raise HTTPException(422,str(exc)) from None
        raise HTTPException(422,"核对内容格式无效，请刷新后重新读取") from None

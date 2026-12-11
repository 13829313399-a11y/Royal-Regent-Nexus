"""Extract and validate a reviewable plan from the current supplier original."""
import re

from fastapi import HTTPException

from app.services import carton_mark_compact_plan as compact
from app.services import carton_mark_flexible as flow
from app.services import carton_mark_images, carton_mark_model as model
from app.services import carton_mark_reading as reading, carton_mark_source_cache as source_cache
from app.services.carton_mark_artwork import brand_logo_available
from app.services.carton_mark_review_context import read_source, review_payload, sign


def inspect(original):
    from collections import defaultdict
    from app.services.carton_mark import CartonMarkDocumentError
    try:doc=source_cache.document(original["excel_file_name"],original["excel_bytes"])
    except CartonMarkDocumentError as exc:raise HTTPException(422,str(exc)) from None
    counts=defaultdict(lambda:dict(cells=0,chars=0))
    for cell in doc.items:
        values=counts[cell.location.rsplit("!",1)[0]];values["cells"]+=1;values["chars"]+=len(cell.text)
    sheets=[dict(name=name,**values) for name,values in counts.items()]
    default=[s["name"] for s in sheets]
    if sum(s["cells"] for s in sheets)>2500 or sum(s["chars"] for s in sheets)>120000:
        default=[next((s["name"] for s in sheets if s["cells"]<=2500 and s["chars"]<=120000),sheets[0]["name"])] if sheets else []
    return dict(worksheets=sheets, selected=default)


def read(original,owner,ai_consent=True):
    if not model.READ_SLOTS.acquire(blocking=False):raise HTTPException(429,"正在读取其他原稿，请稍后重试")
    try:
        source = read_source(original)
        if not ai_consent:
            raise HTTPException(422, "请明确同意后再发送本次原稿的必要内容给 DeepSeek")
        connection, signature = model.provider_configuration()
        image_notes, images, warnings = carton_mark_images.collect(
            original["excel_file_name"], original["excel_bytes"],
            worksheets=original.get("worksheets"), include_pixels=bool(original.get("image_consent")),
        )
        source["_provider_images"] = [
            dict(id=image["id"], location=image["location"], data=image.pop("_pixels"))
            for image in images if "_pixels" in image
        ]
        image_warnings=list(warnings)
        source["notes"]+=image_notes
        from app.services.carton_mark_bound_sources import linked,table_template
        native_layout=linked(source) or table_template(source)
        mode="ai";questions=[];question_notes=[]
        try:
            plan, mode, questions, question_notes = _ai_plan(source, connection, native_layout)
        except (model.ReadError,ValueError,KeyError,TypeError) as exc:
            from app.services.carton_mark_native_plan import build
            from app.services.carton_mark_bound_sources import build as bound_sources
            reason=str(exc)[:400] if isinstance(exc,model.ReadError) else "返回格式不完整，未采用未经核实的排版内容"
            warnings.append('云端读稿未完成核验：'+reason+'；特殊备注仍需确认。')
            plan=native_layout or bound_sources(source)
            if plan is not None:mode='native_layout'
            else:mode="needs_mapping";plan=build(source,reason)
        warnings+=plan._warnings
        payload = review_payload(
            original, signature, mode=mode, image_consent=bool(original.get("image_consent")),
            plan=plan.model_dump(), image_notes=[note.model_dump() for note in image_notes],
            question_notes=[note.model_dump() for note in question_notes], warnings=warnings,
        )
        cells={c.id:c for c in source["cells"]};po_ids={row["po_id"] for row in source.get("detail_rows",[])}
        records=[]
        for r,record in enumerate(plan.records):
            panels=[]
            for p,panel in enumerate(record.panels):
                fields=[]
                for f,field in enumerate(panel.fields):
                    fields.append(dict(id=f"r{r}p{p}f{f}",label=field.label.value if field.label else "印刷文字",
                        value=flow.field_value(field.parts),
                        sources=[cells[part.source_id].location for part in field.parts],
                        locked=any(part.source_id in po_ids for part in field.parts) or bool(re.search(r"barcode|gtin|upc|ean",field.label.value if field.label else "",re.I)),placeholder=field.role=="placeholder"))
                panels.append(dict(face=panel.face,copies=panel.copies,fields=fields,logo=panel.logo,symbols=[s.kind for s in panel.symbols],
                    barcodes=[dict(value=b.source.value,kind=b.kind,width_mm=b.width_mm,height_mm=b.height_mm,frame=b.frame) for b in panel.barcodes]))
            selected_ids={part.source_id for p in record.panels for f in p.fields for part in f.parts}
            row=next((row for row in source.get("detail_rows",[]) if row['id']==record.row_id or row["po_id"] in selected_ids),None)
            records.append(dict(panels=panels,title="PO "+cells[row["po_id"]].text if row else ""))
        return dict(payload=payload,signature=sign(payload, owner),records=records,mode=mode,
            issues=reading.review_issues(records, source, mode, questions, image_warnings),
            notes=[dict(id=n.id,location=n.location,text=n.text,status="needs_confirmation") for n in source["notes"]],
            images=images,warnings=warnings,source_cells=len(cells),paper=plan.paper,orientation=plan.orientation,
            logo_available=brand_logo_available(source),
            unselected_cells=[dict(id=i.source_id,location=cells[i.source_id].location,text=cells[i.source_id].text,
                printable=cells[i.source_id].kind!="reference_cell" and cells[i.source_id].location not in {n.location for n in source["notes"]}) for i in plan.ignored_cells])
    except model.ReadError as exc:raise HTTPException(422,str(exc)) from None
    finally:model.READ_SLOTS.release()


def _ai_plan(source,connection,native_layout):
    mode='ai'
    kwargs={'images':source['_provider_images']} if source.get('_provider_images') else {}
    raw,_=model.request_plan(reading.provider_evidence(source),flow.TEMPLATE,connection,prompt=compact.PROMPT,max_tokens=16000,**kwargs)
    if native_layout is not None:plan=native_layout;mode='native_layout'
    else:plan=flow.validate(compact.expand(raw,source),source,review_mode=True)
    questions=reading.model_issues(raw,source)
    question_notes=[model.Evidence(id=f'Q{i+1}',kind='model_question',location='AI待确认!'+str(i+1),text=q['message']+'\n引用来源：'+'、'.join(q['sources'])) for i,q in enumerate(questions)]
    source['notes']+=question_notes
    plan.notes += [flow.NoteChoice(source_id=n.id,action='needs_confirmation') for n in question_notes]
    if questions:plan._warnings.append(f'模型提出{len(questions)}项需确认内容，详见页面待确认项和完整核对记录；这些问题不是新的业务事实。')
    return plan,mode,questions,question_notes

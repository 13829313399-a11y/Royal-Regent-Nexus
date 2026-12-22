"""制版前只从已核稿的同一批变量生成交接输入。禁止拿 A4 缩放或使用客户来稿作工厂母版。"""
from pathlib import Path
import re,io,itertools,math
from pypdf import PdfReader
import pypdfium2 as fp
from 接单 import require,sha
from 整单核稿 import decode

def strict(obj,keys,name):
    require(type(obj)==dict and set(obj)==set(keys.split()),name+' 项目不完整或有多余字段')
def size(seq,n):
    require(type(seq)==list and len(seq)==n and all(type(q) in (int,float) and math.isfinite(q) and 0<q<=6000 for q in seq),'缺少有效毫米值或超出范围')
    return seq
def source(s):
    require(type(s)==str and s.isprintable() and len(s.strip())>=5 and not any(t in s for t in ['待','下一步','暂用','未给','模拟','示意','未知','参考','试排','测试','暂无','无依据','未确认','占位','样例','未核']),'缺明确的生产资料依据')
def read_asset(folder,name,digest):
    from workflow import normal,token
    file=normal(folder/token(name))
    raw=file.read_bytes()
    require(sha(raw)==digest and raw[:5]==b'%PDF-','工厂文档非 PDF 兼容或版本已变化 '+name)
    pdf=PdfReader(io.BytesIO(raw))
    require(not pdf.is_encrypted and len(pdf.pages)==1,'工厂文件必须单页，无加密')
    root=pdf.trailer['/Root']
    require(not any(k in root for k in ('/OpenAction','/AA','/AcroForm')) and not any(k in (root['/Names'] if '/Names' in root else {}) for k in ('/JavaScript','/EmbeddedFiles')) and '/Annots' not in pdf.pages[0],'请用无动作、附件、表单或批注的工厂文件')
    page=pdf.pages[0]
    require(not page.rotation and page.user_unit==1 and list(page.mediabox)==list(page.cropbox),'页面旋转、缩放或裁切框不同，需核对实尺')
    return raw,[float(a)*25.4/72 for a in (page.mediabox.width,page.mediabox.height)]
def barcode(data,gt,dim,box,module):
    """仅核工厂单黑四边承载条这一种版，矩形以媒体框左上为原点。"""
    require(type(module) in (int,float) and .2<=module<=2,'窄单元超出本工具可核范围')
    W,H=dim
    require(W<=350 and H<=200,'只收独立实尺条码 PDF，不能把样稿当码图')
    size(box,5)
    a,b,c,d,t=box
    require(c<=W and d<H and c-a>2*t+20*module and d-b>2*t+4 and t>=.5,'核对条码外框坐标与宽度')
    with fp.PdfDocument(data) as doc:
        page=doc[0];bm=page.render(scale=10)
        im=bm.to_pil().convert('L');bm.close();page.close()
    x=lambda q:round(q*im.width/W)
    y=lambda q:round(q*im.height/H)
    for left,top,right,bot in [(a+t/2,b+t/2,c-t/2,b+t/2),(a+t/2,d-t/2,c-t/2,d-t/2),
                                 (a+t/2,b+t/2,a+t/2,d-t/2),(c-t/2,b+t/2,c-t/2,d-t/2)]:
        crop=im.crop((x(left),y(top),x(right)+1,y(bot)+1))
        require(crop.getextrema()[1]<125,'承载条缺失或中断，试样不能直接用')
    for frac in (.10,.30,.50,.70,.90):
        row=y(b+t+(d-b-2*t)*frac)
        pixels=im.crop((x(a+t)+2,row,x(c-t)-2,row+1)).tobytes()
        require(decode(pixels)==gt,'码图条纹与本款 GTIN 不符')
        spans=[len(list(v)) for k,v in itertools.groupby(p<128 for p in pixels)]
        require(min(spans[0],spans[-1])+3>=10*module*im.width/W,'左右静区不足，按正式码图复核')
        pairs=spans[1:-1]
        unit=(pairs[0]+pairs[1]+pairs[2]+pairs[3])/4*W/im.width
        require(abs(unit-module)<.06,'与记录的窄单元不符，检查实尺及缩放')
    ink=im.crop((x(a),y(d)+2,x(c),im.height)).getextrema()
    require(ink and ink[0]<120,'下方缺人眼可读区，请核对转曲数字')

def tsv(rows,templates):
    columns=list(rows[0]['values'])
    wa=rows[0]['customer']=='FORMATA'
    head='version customer key template width_mm height_mm'.split()+columns+(['barcode_file','gtin'] if wa else [])
    lines=['\t'.join(head)]
    for j in rows:
        require(set(j['values'])==set(columns) and rows[0]['customer']==j['customer'],'印字字段或客户不一致')
        f,wh=templates[j['item']]
        cells=['DK6',j['customer'],j['key'],f,*[str(v)for v in wh]]+[j['values'][k] for k in columns]
        if wa: cells.extend([j['gtin']+'.pdf',j['gtin']])
        require(all(a.strip() and a.isprintable() and a.isascii() for a in cells),'工厂表不支持空值、控制字符或非英文')
        lines.append('\t'.join(cells))
    return ('\n'.join(lines)+'\n').encode('ascii')

def prepare(rows,plan,digest,factory):
    from workflow import normal,load,token
    strict(plan,'核验码 审定记录 无章核准依据 各款','套版')
    require(plan['核验码']==digest,'核稿版本已改变，请重新核实')
    source(plan['审定记录']);source(plan['无章核准依据'])
    info=plan['各款']
    require(set(info)=={j['item'] for j in rows},'工厂资料漏款或多款')
    files={};mapping={};casefold={}
    for j in rows:
        if j['item'] in mapping:continue
        spec=info[j['item']]
        wa=j['customer']=='FORMATA'
        strict(spec,'母版卡 母版卡摘要 订箱毫米 坑型 订箱依据 工艺依据'+(' 码图' if wa else ''),'工厂单款')
        source(spec['订箱依据']);source(spec['工艺依据'])
        require(j['order_mm'] and j['wall']!='未给','工厂套版需先按原单补全订箱和坑型并重核版本')
        require(j['order_mm']==spec['订箱毫米'] and j['wall']==spec['坑型'],'工厂选版与已核原单的订箱或坑型不符')
        name=token(spec['母版卡'])
        require(name.endswith('.json'),'按核准卡版本匹配')
        cardfile=normal(factory/name)
        require(sha(cardfile.read_bytes())==spec['母版卡摘要'],'母版卡已换版')
        card=load(cardfile)
        strict(card,'客户 文件 摘要 订箱毫米 坑型 画板毫米 母版核准 图文核准 版式','母版卡')
        source(card['母版核准']);source(card['图文核准'])
        require(card['客户']==j['customer'] and card['版式']=='四面单黑无章' and size(card['订箱毫米'],3)==size(spec['订箱毫米'],3)
            and card['坑型']==spec['坑型'] and spec['坑型'] in ('单坑','双坑'),'客户、订箱、坑型或印刷范围与工厂卡不符')
        fname=token(card['文件'])
        require(fname.endswith('.ai') and fname.lower() not in ('edit.ai','outline.ai'),'仅接原生母版 .ai')
        require(casefold.setdefault(fname.lower(),fname)==fname,'母版文件名仅大小写不同')
        raw,dim=read_asset(factory,fname,card['摘要'])
        require(b'/Illustrator' in raw or b'Adobe Illustrator' in raw,'未认出原生 Illustrator 母版')
        wh=size(card['画板毫米'],2)
        require(all(abs(a-b)<.08 for a,b in zip(dim,wh)),'画板实尺与核准资料不同')
        files[fname]=raw
        mapping[j['item']]=(fname,wh)
        if wa:
            bar=spec['码图']
            strict(bar,'摘要 码制 窄单元毫米 外框毫米 承载条及补偿依据 数字核对依据 读回数字 四边版核准记录','正式码图')
            source(bar['承载条及补偿依据']);source(bar['数字核对依据'])
            require(bar['码制']=='ITF-14/四边承载条','此通路只收工厂已核四边版，其他工艺另核')
            source(bar['四边版核准记录'])
            require(bar['读回数字']==j['gtin'],'独立读回的下方数字与原单不符')
            filename=j['gtin']+'.pdf'
            data,dim=read_asset(factory,filename,bar['摘要'])
            barcode(data,j['gtin'],dim,bar['外框毫米'],bar['窄单元毫米'])
            files[filename]=data
    files['DK6.tsv']=tsv(rows,mapping)
    files['DK6.sha256']=''.join(sha(v)+'  '+k+'\n' for k,v in files.items()).encode('ascii')
    files['核对后再制版.txt']=('本批是待套入的输入。请核对工厂卡、核准文件及本批审定记录，使用工作包的套入母版.jsx。形成的 AI 副本须核对字体、实尺、条码、工艺及订单版本，未放行。\n批次 '+digest+'\n'+plan['审定记录']+'\n'+'\n'.join(sha(v)+'  '+k for k,v in files.items())).encode('utf-8-sig')
    return files

def collect(rows,kit,folder,notes,digest):
    """按同一核验码收版，重算来稿、工厂包和两个原生副本的单页、实尺及可见内容。"""
    from workflow import normal,token,fingerprints
    from PIL import ImageChops
    strict(notes,'核验码 目录 逐版实开','收版')
    require(notes['核验码']==digest and set(notes['逐版实开'])=={r['key']for r in rows},'缺本批实开记录')
    for k,data in kit.items():
        require(normal(folder/k).read_bytes()==data,'套版输入已变或文件缺失，重核 '+k)
    name=token(notes['目录'])
    require(re.fullmatch('CHECK_DK6_[0-9]+',name),'只收本次成功目录')
    real=normal(folder/name)
    files=fingerprints(real)
    require(set(files)=={r['key']+s for r in rows for s in ['_EDIT.ai','_OUTLINE.ai']},'缺副本、额外文件或版号不符')
    wh={a[2]:list(map(float,a[4:6])) for a in [line.split('\t') for line in kit['DK6.tsv'].decode('ascii').splitlines()[1:]]}
    result={}
    for r in rows:
        key=r['key']
        record=notes['逐版实开'][key]
        strict(record,'可改摘要 转曲摘要 实开记录','实开')
        source(record['实开记录'])
        pics=[]
        for suffix,field in [('_EDIT.ai','可改摘要'),('_OUTLINE.ai','转曲摘要')]:
            filename=key+suffix
            require(record[field]==files[filename],'实开后文件已变化 '+filename)
            raw,dim=read_asset(real,filename,files[filename])
            require(all(abs(a-b)<.08 for a,b in zip(wh[key],dim)),'成稿尺寸与母版不符')
            with fp.PdfDocument(raw) as doc:
                pg=doc[0]
                bmp=pg.render(scale=min(2,3800/max(pg.get_size())))
                pic=bmp.to_pil().convert('L')
                bmp.close();pg.close()
            require(sum(pic.histogram()[:130])>500,'成稿无有效墨色')
            pics.append(pic)
            result[filename]=raw
        require(pics[0].size==pics[1].size,'转曲画板变化')
        diff=ImageChops.difference(*pics)
        ratio=sum(diff.histogram()[115:])/max(1,sum(pics[0].histogram()[:160]))
        require(ratio<.11,'转曲前后画面差异过大，先对比字形、位置和图样')
    result['实开核对.txt']=('核版副本，印刷仍须工厂核准。已对照来稿版本、每版双文件和实尺，画面只做粗差检查。\n'+digest+'\n'+'\n'.join(k+'    '+v['实开记录'] for k,v in notes['逐版实开'].items())).encode('utf-8-sig')
    return result

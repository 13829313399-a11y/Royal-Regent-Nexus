"""示例供应商 V6。由本机助手在工作包内调用，交稿前必须打开实际文件做逐页复核。"""
from pathlib import Path
import re,sys,io,os,json,hashlib,datetime,xml.etree.ElementTree as E
import stat,tempfile
from pypdf import PdfReader,PdfWriter
import pypdfium2 as fp
from 接单 import BASE,load_xls,SCOPE,sha,require,norm
from 整单核稿 import make as formata_make
import trade
sys.path.insert(0,str(BASE/'03-排稿模板'/'分仓及英文版'))
import groupx,panels
from 出图 import fonts
from reportlab import rl_config
rl_config.invariant=1
INBOX=BASE/'01-本次来稿'
DRAFT=BASE/'09-内部校样'
OUT=BASE/'07-交稿'
SPECS={'FORMATA':SCOPE,'FORMATB':'front1-side1-logo2','FORMATC':'front2-side2'}
def dump(data):
    return (json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')
def load(p):
    return json.loads(p.read_text('utf-8-sig'),object_pairs_hook=groupx.unique)
def token(s):
    require(type(s)==str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}',s) and not s.endswith('.') and '..' not in s
        and not re.match(r'(?i)^(?:CON|NUL|PRN|AUX|COM\d|LPT\d)(?:\.|$)',s),'版本号或文件名不安全，请用英数短名')
    return s
def normal(p):
    require(not p.is_symlink() and not (getattr(p.lstat(),'st_file_attributes',0)&0x400),'请勿使用快捷链接或目录联接 '+p.name)
    return p
def folder(p):
    require(p.is_dir() and normal(p).resolve().is_relative_to(BASE.resolve()),'目录缺失或已跳出工作包')
    return p
def fingerprints(folder):
    entries={}
    def walk(d):
        for p in sorted(d.iterdir()):
            normal(p)
            if p.is_dir():walk(p)
            else:
                require(p.is_file() and p.stat().st_size<150*1024*1024,'超大文件或异常路径，请另行核原件')
                entries[p.relative_to(folder).as_posix()]=sha(p.read_bytes())
    walk(normal(folder))
    return entries
def snapshot():
    files=fingerprints(folder(INBOX))
    require(files,'请把客户原件放进 01-本次来稿')
    return files
def detect(src):
    if src.suffix.lower()=='.xls':
        import xlrd
        ws=xlrd.open_workbook(file_contents=src.read_bytes(),on_demand=True)
        names=ws.sheet_names();ws.release_resources()
        if '模板' in names or '数据' in names:
            sig,rows=load_xls(src)
            return dict(customer='FORMATA',orders=[rows[0]['order']],rows=rows,sha256=sig)
    return trade.inspect(src)
def scan():
    files=snapshot()
    options={}
    for name in files:
        if Path(name).suffix.lower() not in ('.xls','.xlsx'):continue
        try:options[name]=detect(INBOX/name)
        except Exception as ex:options[name]={'需核实':str(ex)}
    return {'原件':files,'识别':options,'提示':'印次、原图、批注、特殊指令和全部补充由助手查完后另记依据。不能仅凭表格识别结果出稿。'}
def evidence(value):
    require(type(value)==str and len(value.strip())>=5 and value.isprintable() and not any(s in value for s in
      ['请填写','下一步','待定','待核','待补','占位','TODO','UNKNOWN','TBD','不清楚']),'还缺本单证据或存在待核项，先查明')
    return value
def validate(st,files):
    keys='原件 主表 订单 版式 逐份依据 版式依据 保证章 字体 变更情况 各款 补充 独立核数'.split()
    require(set(st)==set(keys),'核查依据字段，缺少或多出 '+str(sorted(set(st)^set(keys))))
    require(st['原件']==files and st['主表'] in files,'收到新文件、来稿版本有变或主表选择不符，重读再排')
    require(set(st['逐份依据'])==set(files),'还有附件未核对')
    for note in st['逐份依据'].values():evidence(note)
    evidence(st['版式依据'])
    require(st['变更情况']=='全部要求与所选模板相符','有变更或临时要求需要另排')
    require(st['保证章'] in ('本单未要求，审阅稿不放','明确不印'),'有章或要求不明，请另核')
    require(st['字体'] in ('按指定字体','示意允许窄体替代'),'请核对字体')
    require(re.fullmatch('[0-9]{10}',st['订单']),'订单号需逐位核对')
    require(type(st['各款'])==dict and type(st['补充'])==dict,'核对款式和补充')
    src=INBOX/st['主表']; info=detect(src);customer=info['customer']
    require(info['sha256']==files[st['主表']] and st['版式']==SPECS[customer],'本单版式或文件版本不符')
    require(not os.environ.get('GROUPX_FONT_TTF'),'请在本次进程使用包内已核字体，勿叠加外部字体路径')
    fonts(st['字体'])
    return src,info

def trade_vars(j,p):
    if j['customer']=='FORMATC':
        return {'line'+str(i+1):s for i,s in enumerate(p['lines'])}
    return dict(sender='From: '+p['sender'],po='PO#: '+p['po'],dept='Dept: '+p['dept'],
        **{'to'+str(i+1):s for i,s in enumerate(p['to'])},
        style=p['style'],pack=str(p['pack']),ready='Store Ready: '+p['ready'],ticket='Preticketed: '+p['ticket'],
        cartons='Carton #:  _____   of  '+str(p['cartons']),country='Country of Origin: '+p['country'])
def w_vars(svg):
    tree=E.fromstring(svg)
    def val(k):
        n=tree.find(".//*[@id='field-"+k+"']")
        return n.text if n is not None else ''
    return dict(addr1=val('address1'),addr2=val('address2'),front_item=val('front_item'),origin=val('origin'),
         side_item=val('item'),desc=val('desc1')+('\\n'+val('desc2') if val('desc2') else ''),
         **{k:val(k) for k in 'pack gw nw measurement ctns'.split()})
def totals(rows):
    return f"{len(rows)} 版    /    {sum(j['ctns'] for j in rows):,} 箱    /    {sum(j['ctns']*j['pack'] for j in rows):,} 件"
def generate(st,files):
    src,info=validate(st,files)
    result={};parts=[];links=[];order=st['订单'];kind=info['customer']
    if kind=='FORMATA':
        require(not st['补充'],'FORMATA 额外内容不能漏读，请核实有无变更')
        meta=dict(st,原件SHA256=info['sha256'],本单依据=st['版式依据'],原件图形与补充已读=True,本单标志及颜色已核=True,允许按此版出审阅稿=True,特殊要求已落实=True)
        require(info['orders']==[order],'选单与主表不符')
        made=formata_make(src,meta)
        doc=PdfReader(io.BytesIO(made['正侧唛与试扫.pdf']))
        for i,r in enumerate(info['rows']):
            svg=made[r['item']+'.svg']
            j=dict(r,customer=kind,key=token(order+'-'+r['item']),values=w_vars(svg))
            parts.append((j,svg,doc.pages[i]))
        test=PdfWriter()
        for page in list(doc.pages)[len(parts):]:test.add_page(page)
        data=io.BytesIO();test.write(data);result['02-实际大小试扫样-禁止投产.pdf']=data.getvalue()
        result['明细/原表逐行核对.md']=made['核对单.md']
    else:

        for r in trade.jobs(src,order,st['补充']):
            r['certificate']='明确不印' if st['保证章']=='明确不印' else '本单未要求'
            pages=groupx.validate(r); made=groupx.make(r)
            links.append(r['item']+'    '+r['source'])
            doc=PdfReader(io.BytesIO(made['正侧唛示意-禁止投产.pdf']))
            require(len(doc.pages)==len(pages),'分仓页数不符')
            for i,p in enumerate(pages):
                key=token(order+'-'+r['item']+'-'+p['key'])
                values=trade_vars(r,p)
                j=dict(customer=kind,order=order,item=r['item'],key=key,dc=p['key'],ctns=p['cartons'],pack=p['pack'],
                    po=p.get('po',r['customer_po']),dept=p.get('dept'),customer_item=r.get('customer_item'),origin=r.get('origin'),values=values)
                svg=made[f"{i+1:02d}-{p['key']}.svg"]
                parts.append((j,svg,doc.pages[i]))
    rows=[j for j,svg,p in parts]
    require(rows and len(set(j['key'].lower() for j in rows))==len(rows),'无有效版或文件名冲突')
    attach(rows,st)
    check={}
    for j,svg,p in parts:
        require(all(v and v.isascii() and v.isprintable() for v in j['values'].values()),'变量未填全或含异常字符')
        j['no_cert']=st['保证章']=='明确不印'
        check[j['key']]=[j['pack'],j['ctns'],j.get('gtin',j.get('po'))]
        result['可改源稿/'+j['key']+'.svg']=svg
    require(dump(dict(sorted(check.items())))==dump(dict(sorted(st['独立核数'].items()))),'版数、件箱、印字 PO 或 GTIN 与独立核数不符，按原表逐项复查')
    result['01-整单看稿.pdf']=panels.combine(parts,totals(rows))
    details=[f"示例供应商  /  {kind}  /  {order}",totals(rows),'','逐版核对    每箱件数 × 箱数     印字 PO 或 GTIN']
    for j in rows:
        details.append(f"{j['key']}    {j['pack']} × {j['ctns']} = {j['pack']*j['ctns']}    {check[j['key']][2]}")
    details+=['','印前状态    仅内部核稿，尚未套用工厂母版或放行。',st['版式依据'],st['保证章'],
        '正文按已提供的指定字库' if '替代' not in fonts(st['字体']) else '正文为审阅替代字体，见每版首页。实际母版字体和字高单独检查。',
        '每个 SVG 仅供改字和核稿，不能直接放大制版。改字后同步原件更正、重排核对，防止母版仍用旧数据。',
        '正式码图须有独立工艺依据、补偿、静区及实扫，试样不替代正式码。' if kind=='FORMATA' else '分仓或同文按面数核实，印字、镂空及实尺以核准母版为准。',
        '','原件和更正']+[n+'    '+st['逐份依据'][n] for n in files]+links
    result['03-核对单.txt']=('\n'.join(details)+'\n').encode('utf-8-sig')
    return result,rows

def persist(target,result):
    require(not target.exists(),'同名版本已存在，请保留并另用新编号')
    with tempfile.TemporaryDirectory(dir=folder(DRAFT),prefix='writing-') as build:
        path=Path(build)/'files'
        path.mkdir()
        for key,val in result.items():
            p=path/key
            require(p.resolve().is_relative_to(path.resolve()),'目标越界')
            p.parent.mkdir(exist_ok=True,parents=True)
            with p.open('xb') as f:f.write(val)
        require(fingerprints(path)=={k:sha(v) for k,v in result.items()},'保存后校验不符')
        path.rename(target)
def ticket(st,rows,docs):
    return sha(dump(st)+dump(rows)+dump({k:sha(v) for k,v in docs.items()}))
def resolve_version(v):
    token(v);folder(DRAFT)
    spec=normal(DRAFT/(v+'.json'))
    st=load(spec);files=snapshot()
    docs,rows=generate(st,files)
    digest=ticket(st,rows,docs)
    require(snapshot()==files and load(spec)==st,'排稿中收到更改，重核')
    return st,docs,rows,digest

from decimal import Decimal
def spec_of(f):
    require(f.get('坑型') in ('单坑','双坑','未给'),'本单坑型记录有误')
    if f.get('订箱')=='未给':return None
    parts=re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)\s*(英寸|in|mm|毫米|厘米|cm)\s*',f.get('订箱',''))
    require(parts,'订箱请记长 × 宽 × 高和单位，无资料记未给')
    ratio=Decimal('25.4') if parts[4] in ['英寸','in'] else (10 if parts[4] in ['厘米','cm'] else 1)
    result=[float(Decimal(s)*ratio) for s in parts.groups()[:3]]
    require(all(0<x<6000 for x in result),'订箱超出可读范围')
    return result
def attach(rows,st):
    require(set(st['各款'])=={j['item'] for j in rows},'各款漏项或与原单不符，请查订箱资料')
    for j in rows:
        f=st['各款'][j['item']]
        fields={'坑型','订箱'}|({'核对箱数','核对GTIN'} if j['customer']=='FORMATA' else set())
        require(set(f)==fields,'各款字段多余或缺失')
        j['wall']=f['坑型'];j['order_mm']=spec_of(f)
def start(v,table,order):
    token(v); folder(DRAFT)
    files=snapshot()
    require(table in files and re.fullmatch('[0-9]{10}',order),'主表或订单号有误')
    info=detect(INBOX/table); kind=info['customer']
    require(not info['orders'] or order in info['orders'],'订单不在表内')
    card=dict(原件=files,主表=table,订单=order,逐份依据={name:'' for name in files},版式=SPECS[kind],版式依据='',保证章='',字体='',变更情况='',各款={},补充={},独立核数={})
    for r in info['rows']:
        if r.get('order') and r['order']!=order:continue
        item=r.get('item','')
        card['各款'][item]=dict(坑型='未给',订箱='未给')
        if kind=='FORMATA':card['各款'][item].update(核对GTIN='',核对箱数=None)
        if kind=='FORMATC':
            card['补充']=dict(order=order,item='',customer_po=r['customer_po'],customer_item=r['customer_item'],pack=r['pack'],total_cartons=r['total_cartons'],total_units=None,source='',layout='front2-side2')
        suffixes=['-'+k for k in r['allocations']] if kind=='FORMATB' else (['-FORMATC'] if kind=='FORMATC' else [''])
        for tail in suffixes:card['独立核数'][order+'-'+item+tail]=[None,None,'']
    target=DRAFT/(v+'.json')
    with target.open('xb')as f:f.write(dump(card))
    print('已建未确认依据。助手从原件独立核数、核图、补齐资料后再排。',target)

def run(op,v):
    if op=='看单':
        print(dump(scan()).decode());return
    st,docs,rows,digest=resolve_version(v)
    dest=folder(OUT)/(st['订单']+'-'+v)
    batch=DRAFT/v
    if op=='排稿':
        require(not dest.exists(),'此版本已交稿，改稿请另开版本')
        persist(batch,{**{'稿件/'+k:b for k,b in docs.items()},'核验码.txt':digest.encode(),'本次变量.json':dump(rows)})
        print('内部校样生成。请逐页看图并对回原件。',batch,digest)
        return
    folder(batch)
    review=load(normal(DRAFT/(v+'-终检.json')))
    require(set(review)=={'核验码','核对记录'} and review['核验码']==digest and set(review['核对记录'])=={j['key'] for j in rows},'缺逐版终检记录或版本已变化')
    for note in review['核对记录'].values():evidence(note)
    require(fingerprints(folder(batch/'稿件'))=={k:sha(b)for k,b in docs.items()} and normal(batch/'核验码.txt').read_text()==digest and load(normal(batch/'本次变量.json'))==rows,'内部文件有改动，需按来源重新核对')
    if op=='交稿':
        persist(dest,docs)
        print('已交内部核稿版',dest,totals(rows));return
    require(op in ('套版','收版'),'未识别动作')
    if dest.exists():require(fingerprints(folder(dest))=={k:sha(b)for k,b in docs.items()},'审阅文件缺失或已更改，请确认新版')
    from press import prepare
    factory=folder(BASE/'04-素材'/'工厂档案')
    plan=load(normal(DRAFT/(v+'-套版.json')))
    kit=prepare(rows,plan,digest,factory)
    require(snapshot()==st['原件'],'来稿变化，重核')
    target=folder(BASE/'10-工厂套版')/(st['订单']+'-'+v)
    if op=='收版':
        from press import collect
        dest2=folder(OUT)/(st['订单']+'-'+v+'-工厂核版')
        final=collect(rows,kit,folder(target),load(normal(DRAFT/(v+'-收版.json'))),digest)
        final.update({'核对依据/'+k:b for k,b in docs.items() if not k.endswith('.svg')})
        require(snapshot()==st['原件'],'来稿变化，重核')
        persist(dest2,final)
        print('已收回整单套版副本，仍须按工厂流程核准。',dest2)
        return
    persist(target,kit)
    print('工厂套版输入已核，待本机 Illustrator 运行、核版。禁止自动放行。',target)
if __name__=='__main__':
    try:
        if len(sys.argv)==5 and sys.argv[1]=='建单':
            start(*sys.argv[2:]);sys.exit(0)
        require(sys.argv[1:] == ['看单'] or (len(sys.argv)==3 and sys.argv[1] in ('排稿','交稿','套版','收版')),'用法：看单 或 建单 版本号 主表 订单 或 排稿/交稿/套版/收版 版本号')
        run(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else None)
    except Exception as e:raise SystemExit('停在本次操作前，请助手核实 '+str(e))

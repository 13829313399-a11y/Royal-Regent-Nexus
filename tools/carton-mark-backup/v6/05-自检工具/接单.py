"""读取指定双表版式。仅对状态单已核实的记录调用排版，其他订单交助手按原件处理。"""
from pathlib import Path
import hashlib,io,json,re,struct,sys
import xlrd,olefile
from decimal import Decimal
BASE=Path(__file__).resolve().parents[1]
SCOPE="FORMATA-GROUPX/2+2/CE-letters/ITF14-unframed"
def require(ok,msg):
    if not ok: raise ValueError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def plain(v):
    if isinstance(v,float):return str(int(v)) if v.is_integer() else format(Decimal(str(v)),'f')
    return str(v).strip()
def display_value(value,fmt):
    fmt=re.sub(r'_.','',fmt).strip()
    if fmt.lower() in ('general','@'):return plain(value)
    require(re.fullmatch(r'0{1,32}(\.0{1,12})?',fmt),'单元格含复杂数值格式 '+fmt+'，按显示值核实后另排。')
    digits=len(fmt.partition('.')[2])
    exact=Decimal(str(value))
    printed=f'{exact:.{digits}f}'
    require(Decimal(printed)==exact,'显示精度与原值不符，须先核实取舍。')
    return printed.zfill(len(fmt)+(1 if value<0 else 0))
def shown(wb,c):
    if c.ctype==xlrd.XL_CELL_NUMBER:return display_value(c.value,wb.format_map[wb.xf_list[c.xf_index].format_key].format_str)
    require(c.ctype in (xlrd.XL_CELL_TEXT,xlrd.XL_CELL_BLANK,xlrd.XL_CELL_EMPTY),'复核日期、逻辑值或 Excel 错误。')
    return plain(c.value)
def norm(t):return re.sub(r'\s+','',str(t))
def check_art(b):
    with olefile.OleFileIO(io.BytesIO(b)) as ole:
        raw=ole.openstream('Workbook').read()
    require('Min height 5cm'.encode('utf-16le') in raw,'未找到 5 cm 标注，先查图形，不套用这一版。')
    chunks=[];pos=0;inside=False
    while pos+4<=len(raw):
        typ,n=struct.unpack_from('<HH',raw,pos)
        if typ==n==0:break
        inside=typ==0xEB or (typ==0x3C and inside)
        if inside:chunks.append(raw[pos+4:pos+4+n])
        pos+=4+n
    data=b''.join(chunks)
    a=data.find(b'\x89PNG\r\n\x1a\n');approved=False
    while a>=0:
        e=data.find(b'IEND\xaeB\x60\x82',a)
        if e<0:break
        approved |= sha(data[a:e+8])=='07b9ea7931d168d7441e6122140fee1fa26378432beeea8cd997b06ec99d7a93'
        a=data.find(b'\x89PNG\r\n\x1a\n',e+8)
    require(approved,'内嵌 FORMATA 图样有变，先核对本单黑底和路径。')
    for name,h in [('FORMATA','0b55eb1486596cb55c45df615d0a06e8ce51cd09a46db0a8b40ca71385904ed4'),('GROUPX','d09b9b19e9020b0c13cccec28f9d2ccaad3af3fc94ef25e78e2557ef869739cf')]:
        path=BASE/'04-素材'/'通用标识'/(name+'.svg')
        require(path.exists() and sha(path.read_bytes())==h,name+' 的试排素材缺失或版本变化。')
def load_xls(src):
    raw=src.read_bytes()
    require(src.suffix.lower()=='.xls','该专用读取器只处理 FORMATA 同版式 .xls，其他来稿由助手另读。')
    wb=xlrd.open_workbook(file_contents=raw,formatting_info=True,ragged_rows=False)
    require(wb.sheet_names()==['模板','数据'],'表名、顺序或数量有变，先核对新增内容。')
    t,s=wb.sheets()
    def a(r,col):return shown(wb,t.cell(r-1,ord(col)-65))
    fixed={'A2':'四面GROUPX LOGO ,FORMATA LOGO 印黑底','I4':'侧唛X2','H20':'正唛X2','F29':'CE','F26':'ITEM NO.:','H11':'PCS','H12':'KGS','H13':'KGS','H14':'CM','D4':'SIDE MARK : Left and right side','D20':'MAIN MARK : Front and back side'}
    labels=['ITEM NUMBER :','DESCRIPTION :',"MASTER CARTON Q'TY :", 'GROSS WEIGHT :','NET WEIGHT :','MEASUREMENTS :','CARTON NO :']
    fixed.update({'E'+str(i):v for i,v in enumerate(labels,9)})
    for k,v in fixed.items():
        require(' '.join(a(int(k[1:]),k[0]).split())==' '.join(v.split()),'模板 '+k+' 内容有变，先核对客户说明。')
    heads=['PI','SKU','ITEM NUMBER','物料编码','原文本','DESCRIPTION','Case Pack','CARTON NO','','CARTON NO','GTIN','MEASUREMENTS','Master Shipper G.W','Master Shipper N.W','Actual Factory','工厂','采购订单号']
    require(s.ncols==len(heads) and [norm(x)for x in s.row_values(0)]==[norm(x)for x in heads],'数据表字段有变化，按列名重新映射。')
    require('FORMATA' in a(24,'F') and a(25,'F') and a(28,'F') and a(28,'G'),'收件地址或产地不完整。')
    accepted=set(fixed)|set('A1 G9 G10 G11 G12 G13 G14 G15 F24 F25 G26 F28 G28 N28 J29'.split())
    for i in range(t.nrows):
        for k,cell in enumerate(t.row(i)):
            if not plain(cell.value):continue
            key=xlrd.formula.colname(k)+str(i+1)
            require(key in accepted,'模板出现额外内容 '+key+'，核对新增印字或备注后另排。')
    require(a(1,'A')=='STANDARD CARTON MARK' and a(28,'N') in ('','Example'),'模板说明已改变，先核对。')
    require(not any(ws.visibility or ws.cell_note_map for ws in (t,s)),'有隐藏表或新增批注，请查明后另排。')
    check_art(raw)
    jobs=[]
    for i in range(1,s.nrows):
        row=s.row(i);v=[shown(wb,c)for c in row]
        if not any(v):continue
        field='数据第 '+str(i+1)+' 行'
        require(not any(c.ctype==xlrd.XL_CELL_ERROR for c in row),field+'有 Excel 错误。')
        require(not getattr(s.rowinfo_map.get(i),'hidden',False),field+'已隐藏，先查是否应出。')
        require(all(v[z] for z in (0,1,2,5,6,7,9,10,11,12,13,16)),field+'缺字段，请先查同单来源。')
        require(v[8]=='/' and v[3],field+'物料号缺失或序号栏有变化。')
        require(all(re.fullmatch('[1-9][0-9]*',v[z]) for z in (6,7)) and norm(v[9])=='/'+v[7],field+'装箱数、箱数或箱序留空格式不符。')
        require(all(re.fullmatch(r'\d+(\.\d+)?',v[z])for z in (12,13)) and Decimal(v[12])>=Decimal(v[13])>0,field+'毛净重异常。')
        gt=v[10]
        require(re.fullmatch('[0-9]{14}',gt) and sum(int(d)*(3 if ix%2==0 else 1)for ix,d in enumerate(gt))%10==0,field+' GTIN 号码或校验位错误。')
        require(re.fullmatch(r'[0-9]+',v[2]) and re.fullmatch(r'[0-9]+',v[16]),field+'货号或订单需核对。')
        if not jobs:
            for r,col,idx in [(9,'G',2),(10,'G',5),(11,'G',6),(12,'G',12),(13,'G',13),(14,'G',11),(15,'G',9),(26,'G',2),(29,'J',10)]:
                require(' '.join(a(r,col).split())==' '.join(v[idx].split()),'模板 '+col+str(r)+' 与首行不符，请检查公式缓存及改单。')
        jobs.append(dict(row=i+1,pi=v[0],material=v[3],factory=v[15],order=v[16],sku=v[1],item=v[2],desc=v[5],address=[a(24,'F'),a(25,'F')],origin=a(28,'F')+' '+a(28,'G'),gtin=gt,pack=int(v[6]),ctns=int(v[7]),gw=v[12],nw=v[13],measurement=v[11]))
    require(jobs and len(set(j['order']for j in jobs))==1 and len(set(j['pi']for j in jobs))==1,'空单或订单混合，先分清范围。')
    for key in ['item','gtin']:
        require(len(set(j[key] for j in jobs))==len(jobs),'重复货号或箱码，先核对是否拆版。')
    return sha(raw),jobs
def confirm(st,signature,jobs):
    require(st.get('原件SHA256')==signature,'原件与本次核对不符，变更后须重查。')
    require(st.get('订单')==jobs[0]['order'] and st.get('本单依据','').strip() not in ('','待核'),'缺本单依据或单号不一致。')
    require(st.get('版式')==SCOPE,'先核实四面标志、CE 普通字母和无框 ITF-14 的适用范围。')
    for field in ['原件图形与补充已读','本单标志及颜色已核','允许按此版出审阅稿','特殊要求已落实']:
        require(st.get(field) is True,'尚未完成 '+field+'。')
    require(st.get('保证章') in ('明确不印','本单未要求，审阅稿不放'),'需印章或章要求不清，请换用匹配做法。')
    require(st.get('字体') in ('按指定字体','示意允许窄体替代'),'缺少审阅字体口径。')
    meta=st.get('各款',{})
    require(isinstance(meta,dict) and set(meta)=={j['item']for j in jobs},'核对范围有漏款或多款。')
    for j in jobs:
        f=meta[j['item']]
        require(f.get('坑型') in ['单坑','双坑','未给'] and isinstance(f.get('订箱'),str) and f['订箱'].strip(),j['item']+' 的独立资料栏缺失，未给可记为未给。')
        require(f.get('核对GTIN')==j['gtin'] and f.get('核对箱数')==j['ctns'],j['item']+' 箱数或 GTIN 交叉核对不符。')
def retrieve(src,st):
    signature,jobs=load_xls(src)
    confirm(st,signature,jobs)
    return jobs

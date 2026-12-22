"""对照 XLS 原字段、分面 SVG 和实际 PDF 渲染条纹。首稿供核对，不能证明实物合格。"""
import io,sys,json,itertools,statistics,copy
import xml.etree.ElementTree as ET
from pathlib import Path
from pypdf import PdfReader
import pypdfium2 as fp
from 接单 import BASE,sha,require,norm,SCOPE,retrieve
from 出图 import compose
from reportlab.pdfbase import pdfmetrics
sys.path.insert(0,str(BASE/'03-排稿模板'/'FORMATA'))
import formata
def expected(j):
    return [' '.join(j['address']),'ITEM NO.:'+j['item'],j['origin'],'CE',j['gtin'],
      'ITEM NUMBER :'+j['item'],'DESCRIPTION :'+j['desc'],"MASTER CARTON Q'TY :"+str(j['pack'])+'PCS',
      'GROSS WEIGHT :'+j['gw']+'KGS','NET WEIGHT :'+j['nw']+'KGS',
      'MEASUREMENTS :'+j['measurement']+'CM','CARTON NO :/'+str(j['ctns'])]
def compare_lines(lines,j):
    def flat(s):return ' '.join(s.split())
    v=[flat(s) for s in lines if s and s.strip()]
    require(len(v) in (13,14),'正文行数变动，请复核。')
    require(v[:2]==list(map(flat,j['address'])) and v[2]=='ITEM NO.: '+j['item'] and v[3]==flat(j['origin']) and v[4]=='CE' and norm(v[5])==j['gtin'],'正唛字词、数字或分隔错误。')
    require(v[6]=='ITEM NUMBER : '+j['item'],'侧唛货号错误。')
    desc=v[7]
    if len(v)==14:desc+=('' if v[8].startswith('-') else ' ')+v[8]
    require(desc=='DESCRIPTION : '+flat(j['desc']),'检查品名分行、连字符或空格。')
    end=["MASTER CARTON Q'TY : "+str(j['pack'])+' PCS','GROSS WEIGHT : '+j['gw']+' KGS','NET WEIGHT : '+j['nw']+' KGS','MEASUREMENTS : '+flat(j['measurement'])+' CM','CARTON NO : / '+str(j['ctns'])]
    require(v[-5:]==end,'侧唛明细或词间空格与原表不符。')
def verify_tree(t,j):
    formata.check_frame(t)
    space='{http://www.w3.org/XML/1998/namespace}space'
    allowed={'svg':{'height','width','viewBox',space},'title':set(),'text':{'fill','font-family','font-size','font-weight','id','lengthAdjust','textLength','x','y',space},'g':{'id'},'polygon':{'fill','points','stroke','stroke-width'},'path':{'d','fill','fill-rule'},'rect':{'x','y','width','height','fill'}}
    for el in t.iter():
        kind=el.tag.rsplit('}',1)[-1]
        require(kind in allowed and set(el.attrib)<=allowed[kind],'SVG 样式、透明度或图元需核查。')
        if kind=='path':require(el.get('fill-rule')=='evenodd' and el.get('fill')=='#000000','标志镂空或颜色错误。')
    require([e.tag.rsplit('}',1)[-1] for e in t]==['title','g','g','g'],'根层不可放底图或其他对象。')
    groups=t.findall('{*}g')
    require([g.get('id') for g in groups]==['Guide-DO-NOT-PRINT','Front-x2','Side-x2'],'辅助与正侧分组异常。')
    for group,values in zip(groups[1:],[expected(j)[:5],expected(j)[5:]]):
        require(norm(''.join(a.text or '' for a in group.findall('.//{*}text')))==norm(''.join(values)),'SVG 印刷正文不符。')
        for el in group.iter():
            require(el.tag.rsplit('}',1)[-1] in ('g','text','rect','path') and el.get('fill','#000000')=='#000000' and all(k not in el.attrib for k in ['display','opacity','style','visibility','transform']),'印刷组有异色、隐藏对象或未核图元。')
    compare_lines([n.text for g in groups[1:]for n in g.findall('.//{*}text')],j)
    paths=[sha(p.get('d').encode()) for g in groups[1:]for p in g.findall('.//{*}path')]
    require(paths==['d7708548fbe5a27c3f16e7a9ee4f94312637a293fd9b268b29782324508dc8ce','bb8e61988d1e7e648a4a327d16b7330bac14fe52d343ac4f98093dbbc569cccd','9212410805bfdd5b6c451723cc9a44815fdf1f1e473f5ef28868c6ff9713948a'],'标识缺失、顺序或图形版本不符。')
    require(len(groups[1].findall('.//{*}rect'))==39 and len(groups[2].findall('.//{*}rect'))==0 and len(groups[1].findall('.//{*}path'))==2,'复核标志面数、条码或底色。')
    bars=groups[1].findall('.//{*}rect')
    edges=[v for a in bars for v in (float(a.get('x')),float(a.get('x'))+float(a.get('width')))]
    pixels=[255]*200
    for i,(l,r)in enumerate(zip(edges,edges[1:])):
        n=round(50*r)-round(50*l)
        require(0<n<=48,'条形宽度错误。')
        pixels.extend([255 if i%2 else 0]*n)
    require(decode(pixels+[255]*200)==j['gtin'],'SVG 条纹反读与本款不符。')
    header=norm(''.join(groups[0].itertext()))
    require(j['sku'] in header and j['order'] in header and '正唛×2' in header and '侧唛×2' in header,'页眉或印次错误。')
def decode(row):
    pat=[(key,len(list(run)))for key,run in itertools.groupby(p<128 for p in row)]
    require(len(pat)==79 and pat[0][0]==pat[-1][0]==False,'静区或条纹不清。')
    vals=[v for _,v in pat[1:-1]]
    mid=statistics.median(vals)
    bits=''.join('w' if v>mid*1.65 else 'n' for v in vals)
    require(bits[:4]=='nnnn' and bits[-3:]=='wnn','起止条不符。')
    result=''
    for start in range(4,74,10):
        for offset in [0,1]:
            block=bits[start+offset:start+10:2]
            require(block.count('w')==2,'单字宽条数不符。')
            num=sum(v for tag,v in zip(block,[1,2,4,7,0]) if tag=='w')
            result+=str(num if num!=11 else 0)
    return result
def raster(im,area,gt):
    a,b,c,d=area
    px=lambda t:round(t*im.width/297)
    for i in (1,3,5,7,9):
        y=px(b+(d-b)*i/10)
        data=im.crop((px(a),y,px(c),y+1)).tobytes()
        require(decode(data)==gt,'PDF 条纹反读错误 '+gt)
def check_printed_frame(im):
    """在渲染图上沿每条红线全长检查，容许两个像素栅格误差。"""
    px=lambda x:round(x*im.width/297)
    py=lambda y:round(y*im.height/210)
    def red(color):
        r,g,b=color[:3]
        return r>155 and r>g+70 and r>b+70
    raw=im.load()
    for y in (38,59,187,207):
        line=range(py(y)-2,py(y)+3)
        require(all(any(red(raw[x,z]) for z in line) for x in range(px(9),px(294))),f'PDF 红框横线断开 y={y}。')
    for x in (9,169,294):
        line=range(px(x)-2,px(x)+3)
        require(all(any(red(raw[z,y]) for z in line) for y in range(py(38),py(207))),f'PDF 红框竖线断开 x={x}。')
def pdfcheck(pdf,jobs):
    book=PdfReader(io.BytesIO(pdf))
    require(len(book.pages)==len(jobs)+(len(jobs)+1)//2,'漏页或多页。')
    doc=fp.PdfDocument(pdf);heights=[]
    try:
        for i,page in enumerate(book.pages):
            pg=doc[i];bmp=pg.render(scale=5)
            pil=bmp.to_pil()
            if i<len(jobs):check_printed_frame(pil)
            im=pil.convert('L')
            bmp.close();pg.close()
            s=norm(page.extract_text())
            if i<len(jobs):
                j=jobs[i]
                require(s.endswith(norm(''.join(expected(j)))),'PDF 正文和原表不符。')
                lines=[a.strip() for a in page.extract_text().splitlines() if a.strip()]
                compare_lines(lines[next(k for k,a in enumerate(lines) if a.startswith('FORMATA')):],j)
                raster(im,(105,153,160,164),j['gtin'])
            else:
                start=(i-len(jobs))*2
                for ix,j in enumerate(jobs[start:start+2]):
                    raster(im,(13,52+71*ix,161,89+71*ix),j['gtin'])
                    require(s.count(j['gtin'])==2,'试扫页数字错误。')
                for l,r in [(182,235),(236,286)]:
                    box=im.crop(tuple(round(q*im.width/297)for q in (l,49,r,110))).point(lambda a:255 if a<120 else 0).getbbox()
                    require(box is not None,'缺 CE 字样。')
                    h=(box[3]-box[1])*297/im.width
                    require(h>=50,'试印页 CE 字高不足。');heights.append(round(h,2))
    finally:doc.close()
    return heights
def editable(t,family):
    """文字限宽改用矩阵，与 PDF 共用实际字体和字宽。"""
    e=copy.deepcopy(t)
    for n in e.findall('.//{*}text'):
        if 'Alternate' not in n.get('font-family',''):continue
        missing='替代' in family
        n.set('font-family','Arial Narrow' if missing else "'Alternate Gothic No.2 BT yuanO', 'AlternateGothicNo2BTyuanO-Regular'")
        n.set('font-weight','700' if missing else '400')
        z=float(n.get('font-size'))
        natural=pdfmetrics.stringWidth(n.text,'narrow',z)
        target=float(n.attrib.pop('textLength',str(natural)))
        n.attrib.pop('lengthAdjust',None)
        sx=target/natural
        require(.42<sx<1.45,'文字压缩比例过大，另排')
        x=n.get('x')
        n.set('x','0')
        n.set('transform',f'matrix({sx:.8f} 0 0 1 {x} 0)')
    result=ET.tostring(e,encoding='utf-8',xml_declaration=True)
    parsed=ET.fromstring(result)
    require(list(parsed.itertext())==list(t.itertext()),'改字稿正文变化')
    return result
def make(src,st):
    jobs=retrieve(src,st);trees=[];files={}
    for j in jobs:
        args={k:j[k]for k in 'order sku item desc address origin gtin pack ctns gw nw measurement'.split()}
        raw=formata.render(dict(args,scope=SCOPE,artwork_checked=True,no_stamp=True))
        t=ET.fromstring(raw);verify_tree(t,j);trees.append(t);files[j['item']+'.svg']=raw
    pdf,family=compose(trees,jobs,st['字体'])
    ht=pdfcheck(pdf,jobs)
    for j,t in zip(jobs,trees):files[j['item']+'.svg']=editable(t,family)
    files['正侧唛与试扫.pdf']=pdf
    notes=['# '+jobs[0]['order']+'　整单核对','',
      '用于业务审阅，尚未获准投产。数字由本单模板及数据表读入，另行核对嵌入图、特殊要求和改单。','',
      '|数据行|PI|物料|货号|SKU|件/箱|箱|件|外径 CM|毛/净 KGS|条纹反读|坑型|订箱（不印）|',
      '|---|---|---|---|---|---:|---:|---:|---|---|---|---|---|']
    for j in jobs:
        f=st['各款'][j['item']]
        notes.append('| '+' | '.join(str(u) for u in (j['row'],j['pi'],j['material'],j['item'],j['sku'],j['pack'],j['ctns'],j['pack']*j['ctns'],j['measurement'],j['gw']+' / '+j['nw'],j['gtin'],f['坑型'],f['订箱']))+' |')
    notes.extend(['',f"共 {len(jobs)} 版，{sum(j['ctns'] for j in jobs)} 箱，{sum(j['pack']*j['ctns'] for j in jobs)} 件。正唛、侧唛各两面。GROUPX 四面，黑底 FORMATA 仅正唛。",'',
     '- 订单依据为 '+st['本单依据']+'。保证章处理为'+st['保证章']+'。',
     '- 来源为模板 A2、I4、H20、F24:F29、内嵌字高说明。数据按列 B/C/F/G/H/J/K/L/M/N/Q 逐行取数。未重算 Excel 公式，检查了首行引用缓存。',
     '- 每款正侧 12 项图文内容中的文字及号码已对照，图形核了三个标志路径和条纹。正文和试扫页每码各反读五条扫描线。未使用 CDR 插件，未实物试扫。',
     '- PDF 英文用 '+family+'。红线只分面。独立试印页 C 和 E 的黑字高度约 '+str(ht[0])+'、'+str(ht[1])+' mm，打印须量 100 mm 标尺。',
     '- SVG 与 PDF 共用字宽，均为非实尺参考。工厂套版另用核准的原尺寸空白母版，禁止放大示意图。未在 Illustrator 实开，印前另核字体、标志大小、分色、刀线与实际位置。',
     '- 原件 SHA256 为 '+st['原件SHA256']+'。'])
    files['核对单.md']=('\n'.join(notes)+'\n').encode()
    return files
def save(files,dst):
    require(not dst.exists(),'同名版本已存在，请保留并另选新目录。')
    dst.mkdir(parents=True)
    for key,b in files.items():
        path=dst/key
        with path.open('xb') as w:w.write(b)
        require(path.read_bytes()==b,'保存后复读不符。')
if __name__=='__main__':
    if len(sys.argv)!=4:raise SystemExit('用法：python -B 整单核稿.py 原件.xls 本单依据.json 内部校样新目录')
    try:
        src,params,dst=map(Path,sys.argv[1:])
        require(dst.resolve().is_relative_to((BASE/'09-内部校样').resolve()),'输出必须指向 09-内部校样 内的新目录。')
        files=make(src,json.loads(params.read_text('utf-8-sig')))
        save(files,dst)
        print('机器核对通过，待助手逐页看图、核对特殊要求，再一次交稿。')
    except Exception as e:raise SystemExit('未交稿。请助手先核查 '+str(e))

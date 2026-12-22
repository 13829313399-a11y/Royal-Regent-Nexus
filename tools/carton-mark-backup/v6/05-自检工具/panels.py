"""V6 四面核稿。只取可印对象。每个面按原图等比适配，非刀线。"""
from copy import deepcopy
from xml.etree import ElementTree as E
import io,re
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.lib.colors import HexColor
from pypdf import PdfReader,PdfWriter
import pypdfium2 as fp
from 接单 import require,norm
from 出图 import fonts
from 整单核稿 import decode
import groupx

def faces(root,customer):
    get=lambda k:root.find(".//*[@id='"+k+"']")
    if customer=='FORMATA':
        a=([get('Front-x2')],(9,59,160,128))
        b=([get('Side-x2')],(169,59,125,128))
        return [a,b,a,b]
    ab=[([get(n+'-logo'),get(n+'-text')],(11+140*i,41,135,114)) for i,n in enumerate(['front','side'])]
    if customer=='FORMATB':
        return ab+[([get('Logo-only-x2')],(216.9,136.5,85.2,72))]*2
    return ab*2

def draw(c,groups,box,cx,cy,w,h):
    x,y,bw,bh=box
    scale=min(w/bw,h/bh)
    c.saveState()
    c.translate(cx-scale*(x+bw/2),cy+scale*(y+bh/2))
    c.scale(scale,scale)
    c.setFillColorCMYK(0,0,0,1)
    for group in groups:
        for e in group.iter():
            t=e.tag.split('}')[-1]
            if t=='g': continue
            require(e.get('fill')=='#000000','四面图发现彩色或非印刷对象')
            if t=='path':
                p=c.beginPath()
                for cmd,seq in re.findall('([MLCZ])([^MLCZ]*)',e.get('d')):
                    data=list(map(float,seq.replace(',',' ').split()))
                    data[1::2]=[-k for k in data[1::2]]
                    {'M':p.moveTo,'L':p.lineTo,'C':p.curveTo,'Z':p.close}[cmd](*data)
                c.drawPath(p,stroke=0,fill=1,fillMode=0)
            elif t=='rect':
                a,b,u,v=[float(e.get(k)) for k in ('x','y','width','height')]
                c.rect(a,-b-v,u,v,stroke=0,fill=1)
            elif t=='text':
                c.saveState()
                if e.get('transform'):
                    sx,_,_,_,dx,_=map(float,e.get('transform')[7:-1].split())
                    c.translate(dx,0); c.scale(sx,1)
                face=e.get('font-family')
                font=('ZuruAlt' if 'Alternate' in face and 'transform' not in e.attrib else 'narrow') if ('Alternate' in face or 'Narrow' in face) else ('bold' if e.get('font-weight')=='700' else 'body')
                c.setFont(font,float(e.get('font-size')))
                c.drawString(float(e.get('x')),-float(e.get('y')),e.text)
                c.restoreState()
            else: raise ValueError('四面含未适配图形')
    c.restoreState()

def index_page(j,pages,svg,number,total,summary,font):
    family=fonts('示意允许窄体替代')
    if j['customer']!='FORMATA':
        zu=groupx.names.get('bold')=='ZuruAlt'
        family='Alternate Gothic No.2 BT yuanO' if zu else 'Arial 系列（仅审阅替代）'
    stream=io.BytesIO()
    c=Canvas(stream,pagesize=(297*mm,210*mm),pageCompression=1,invariant=True)
    c.scale(mm,mm)
    dark='#142F3A';ink='#006E63';gray='#45636B';line='#CFDBD9'
    def label(x,y,s,z=3.6,f='zh',color=dark,width=270):
        z=min(z,width/pdfmetrics.stringWidth(str(s),f,1))
        require(z>=2.55 and x+pdfmetrics.stringWidth(str(s),f,z)<=290,'核稿页字段过长 '+str(s))
        c.setFont(f,z);c.setFillColor(HexColor(color));c.drawString(x,210-y,str(s))
    def rect(x,y,w,h,co):
        c.setFillColor(HexColor(co));c.rect(x,210-y-h,w,h,fill=1,stroke=0)
    customer=j['customer'];dc=customer=='FORMATB';wa=customer=='FORMATA'
    rect(10,10,1.8,14,ink)
    label(16,13,customer+'    /    '+j['order']+'    /    '+str(number).zfill(2)+' OF '+str(total).zfill(2),3.7,'bold',ink,136)
    label(16,24,'货号 '+j['item']+('    ·    '+j['dc'] if dc else '    ·    四面核稿'),7,'zhb',dark,141)
    label(159,13,'整单   '+summary,3.6,'zhb',gray,127)
    label(159,23.5,'本版   '+str(j['pack'])+' 件 / 箱     ×     '+str(j['ctns'])+' 箱     =     '+str(j['pack']*j['ctns'])+' 件',4.5,'zhb',dark,127)
    rect(10,30,277,.28,line)
    seq=faces(E.fromstring(svg),customer)
    names=['正面','侧面','背面','另一侧面']
    for i,(groups,box) in enumerate(seq):
        x=10+70*i
        label(x+1,39,names[i]+('    /    仅标志' if dc and i>1 else '    /    正唛' if i%2==0 else '    /    侧唛'),3.7,'zhb',ink,64)
        rect(x,43,67,66,line);rect(x+.28,43.28,66.44,65.44,'#FFFFFF')
        draw(c,groups,box,x+33.5,134,65,62)
    label(11,117,'按印面逐一核图，四格不表示实物方向或开槽。下页放大看字。',3.42,'zh',gray)
    rect(10,124,277,38,'#EDF5F2')
    if wa:
        fields=[('箱码',j['gtin']),('外径 · CM',j['measurement']),('毛重 / 净重 · KGS',j['gw']+' / '+j['nw'])]
        detail='本单按普通字母 CE、黑底镂空 FORMATA、无框试码核稿。正式码图、字高和纸板试扫另核。'
    elif dc:
        fields=[('本仓客户 PO',j['po']),('配送中心',j['dc']),('部门 / 每箱件数',j['dept']+' / '+str(j['pack']))]
        detail='核对收件地址、PO 前缀和本仓箱数。Total Units 印每箱件数，尺寸配比和颜色留空。'
    else:
        fields=[('客户 PO',j['po']),('客户货号',j['customer_item']),('产地',j['origin'])]
        detail='四面同文。只放本单指定图案，数量按同单补充复核。'
    for i,(a,b) in enumerate(fields):
        x=15+i*90
        label(x,132,a,3.4,'zh',gray)
        label(x,143,b,5.7,'bold',dark,85)
    label(15,155,detail,3.6,'zh',dark,266)
    label(11,173,'字体    '+family+'    /    '+('保证章未要求，审阅稿不放' if not j.get('no_cert') else '保证章明确不印'),3.6,'zh',gray)
    label(11,182,'改字    '+j['key']+'.svg',3.6,'zh',gray,270)
    rect(10,189,277,.32,line)
    label(11,199,'内部核稿    /    非实尺    /    禁止直接晒版',4,'zhb','#9B4219')
    label(201,199,'需使用工厂核准母版另行套版',3.7,'zh',gray,85)
    c.showPage();c.save()
    return stream.getvalue()

def combine(items,summary):
    w=PdfWriter()
    for i,(j,svg,page) in enumerate(items,1):
        review=PdfReader(io.BytesIO(index_page(j,None,svg,i,len(items),summary,None))).pages[0]
        w.add_page(review); w.add_page(page)
        w.add_outline_item(j['key'],(i-1)*2)
    data=io.BytesIO()
    w.add_metadata({'/Title':items[0][0]['order']+'  /  四面与正侧核稿  /  非实尺'})
    w.write(data)
    docs=PdfReader(io.BytesIO(data.getvalue()))
    require(len(docs.pages)==2*len(items),'合并漏页')
    with fp.PdfDocument(data.getvalue()) as pdf:
        for i,(j,svg,page) in enumerate(items):
            for n in range(2):
                k=2*i+n
                s=norm(docs.pages[k].extract_text())
                require(j['item'] in s and j['order'] in s,'整单 PDF 订单或货号不符')
                pg=pdf[k];bmp=pg.render(scale=2)
                im=bmp.to_pil().convert('L')
                bmp.close();pg.close()
                if n:
                    require(s==norm(page.extract_text()),'正文页合并不符')
                    for val in j['values'].values():
                        require(norm(val.replace('\\n','')) in s,'正文页变量缺失 '+val)
                    continue
                for q,(groups,box) in enumerate(faces(E.fromstring(svg),j['customer'])):
                    px=lambda a:round(a*im.width/297)
                    ink=im.crop((px(11+70*q),px(44),px(76+70*q),px(108))).histogram()
                    require(sum(ink[:120])>1000,'空白印面 '+str(q+1))
                    for g in groups:
                        for t in g.findall('.//{*}text'):
                            require(norm(t.text) in s,'四面页缺字')
    return data.getvalue()

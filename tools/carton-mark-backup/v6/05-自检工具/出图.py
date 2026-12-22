"""只处理本包生成的 FORMATA 矢量分组。PDF 页面用毫米定位，保留可搜索文字。"""
from pathlib import Path
import io,re,os
from xml.etree import ElementTree as ET
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor,CMYKColor
from 接单 import require,BASE,norm

def fonts(policy):
    win=Path(os.getenv('WINDIR','C:/Windows'))/'Fonts'
    for nm,file in [('body','arial.ttf'),('bold','arialbd.ttf'),('zh','msyh.ttc'),('zhb','msyhbd.ttc')]:
        pdfmetrics.registerFont(TTFont(nm,str(win/file),subfontIndex=0))
    local=BASE/'04-素材'/'字体'/'AlternateGothicNo2BTyuanO-Regular.ttf'
    if local.exists():
        font=TTFont('narrow',str(local))
        require(font.face.name==b'AlternateGothicNo2BTyuanO-Regular' and all(i in font.face.charWidths for i in range(32,127)),'核对窄体字体内部名称。')
        pdfmetrics.registerFont(font)
        return 'Alternate Gothic No.2 BT yuanO'
    require(policy=='示意允许窄体替代','未找到指定 TTF，请按字体说明核实可用字体。')
    pdfmetrics.registerFont(TTFont('narrow',str(win/'ARIALNB.TTF')))
    return 'Arial Narrow Bold（仅审阅替代）'

def color(s):return CMYKColor(0,0,0,1) if s.lower()=='#000000' else HexColor(s)
def sheet(cv,tree):
    cv.scale(mm,mm)
    for node in tree.iter():
        kind=node.tag.split('}')[-1]
        if kind in ('svg','g','title'):continue
        attr=node.get
        require(not attr('transform'),'模板变换需另查。')
        x=float(attr('x',0)); y=float(attr('y',0))
        if kind=='polygon':
            p=cv.beginPath()
            for i,point in enumerate(attr('points').split()):
                a,b=map(float,point.split(','))
                (p.lineTo if i else p.moveTo)(a,210-b)
            p.close();cv.setStrokeColor(color(attr('stroke')));cv.setLineWidth(float(attr('stroke-width')))
            cv.drawPath(p,stroke=1,fill=0)
            continue
        cv.setFillColor(color(attr('fill','#000000')))
        if kind=='path':
            p=cv.beginPath()
            for cmd,pairs in re.findall(r'([MLCZ])([^MLCZ]*)',attr('d')):
                coords=[float(t) for t in re.split('[, \t]+',pairs.strip()) if t]
                coords[1::2]=[210-q for q in coords[1::2]]
                {'M':p.moveTo,'L':p.lineTo,'C':p.curveTo,'Z':p.close}[cmd](*coords)
            cv.drawPath(p,fill=1,stroke=0,fillMode=0)
        elif kind=='rect':
            h=float(attr('height'));cv.rect(x,210-y-h,float(attr('width')),h,fill=1,stroke=0)
        elif kind=='text':
            t=node.text or ''
            if not t:continue
            z=float(attr('font-size'));b=attr('font-weight') in ('700','bold')
            name=attr('font-family','')
            font='narrow' if 'Alternate' in name else (('zhb' if b else 'zh') if 'YaHei' in name else ('bold' if b else 'body'))
            full=pdfmetrics.stringWidth(t,font,z)
            w=float(attr('textLength',full))
            require(x+w<=297.1 and x>=0 and z*.68<y<210,'文字超出画布 '+t)
            cv.saveState();cv.translate(x,210-y);cv.scale(w/full,1);cv.setFont(font,z);cv.drawString(0,0,t);cv.restoreState()
        else:raise ValueError('模板含未识别元素 '+kind)
    cv.showPage()

def scale_page(cv,ts,js,part):
    cv.scale(mm,mm)
    def label(x,y,s,z=4,f='zh',c='#19323E'):
        require(pdfmetrics.stringWidth(s,f,z)+x<296,'试扫页文字溢出')
        cv.setFont(f,z);cv.setFillColor(color(c));cv.drawString(x,210-y,s)
    def block(x,y,w,h,c='#000000'):
        cv.setFillColor(color(c));cv.rect(x,210-y-h,w,h,fill=1,stroke=0)
    label(12,13,js[0]['order']+'   /   FORMATA    ·    '+str(part),4,'bold','#007263')
    label(12,26,'条码与字高试样',7,'zhb')
    label(145,14,'100% 实际大小打印，关闭适应纸张。',4.1,'zhb')
    label(145,24,'先量下方标尺，再逐款扫码。试样参数仅供核对，禁止投产。',3.8)
    block(12,32,273,.35,'#AEC9C3')
    for i,(tree,j) in enumerate(zip(ts,js)):
        y=44+71*i
        label(12,y,'ITEM   '+j['item']+'      /      GTIN   '+j['gtin'],4.55,'bold')
        rects=tree.find(".//*[@id='Bars-"+j['gtin']+"']").findall('{*}rect')
        xs=[(float(a.get('x')),float(a.get('width')))for a in rects]
        scale=1.016/min(b for a,b in xs)
        h=float(rects[0].get('height'))*scale
        require(31<h<45 and len(rects)==39,'试样尺寸需另核。')
        for a,w in xs:block(26+(a-xs[0][0])*scale,y+6,w*scale,h)
        label(58,y+55,j['gtin'],7.6,'body','#000000')
        label(12,y+64,'扫描结果 ______________________________________',3.55,'zh')
    block(174,39,.24,141,'#BBCFCB')
    label(185,45,'共用字样   /   量黑色字高',4.45,'zhb')
    label(185,105,'CE',70.5,'bold','#000000')
    label(185,118,'C 和 E 分别量，均至少 50 mm。',4.32,'zhb','#007263')
    label(185,134,'试扫样与示意图共用同一组条纹。',3.72)
    label(185,143,'窄条 1.016 mm，宽窄比 2.5。',3.72)
    label(185,152,'条高约 %.1f mm，未用 CDR 插件。'%h,3.72)
    label(185,161,'量产前须复核实箱位置和纸板试扫。',3.72)
    block(12,192,100,.3)
    for t in range(11):block(12+10*t-.125,189 if t in [0,10] else 191,.25,6 if t in [0,10]else 2.5)
    label(53,202,'100 mm',4.35,'bold')
    label(132,195,'示意页红线、说明和尺寸引线不印。此页只用于试量和试扫。',3.91)
    cv.showPage()

def compose(trees,jobs,policy):
    family=fonts(policy)
    stream=io.BytesIO()
    cv=Canvas(stream,pagesize=(297*mm,210*mm),pageCompression=1)
    cv.setTitle(jobs[0]['order']+' / FORMATA / 内部审阅')
    cv.setAuthor('箱唛制版工作包')
    for t in trees:sheet(cv,t)
    for start in range(0,len(jobs),2):
        scale_page(cv,trees[start:start+2],jobs[start:start+2],start//2+1)
    cv.save()
    return stream.getvalue(),family

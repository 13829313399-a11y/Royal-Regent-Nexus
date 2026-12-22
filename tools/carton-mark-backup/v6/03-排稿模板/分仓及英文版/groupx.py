"""GROUPX 正侧唛排版工具，仅处理文档列明的两种样式。仅输出内部审阅文件。"""
import hashlib
import io
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

ASSETS = Path(__file__).resolve().parents[2] / '04-素材' / '通用标识'
LAYOUTS = {
    'FORMATC': 'front2-side2',
    'FORMATB': 'front1-side1-logo2',
}
INK='#000000'
NAVY='#143047'
TEAL='#006D68'
MUTED='#466073'
WARN='#9E4217'


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def exact(obj, keys, label):
    require(type(obj) is dict, label + ' 应当是对象')
    need = set(keys.split())
    missing = sorted(need - set(obj))
    extra = sorted(set(obj) - need)
    require(not missing, label + ' 缺字段 ' + ', '.join(missing))
    require(not extra, label + ' 有本模板不处理的字段，请先核实 ' + ', '.join(extra))


def text(value, name):
    require(type(value) is str and value == value.strip() and value and value.isprintable(),
            f'核实 {name} 的内容、空格或不可见字符')
    require(value.upper() not in {'-', '?', 'N/A', 'UNKNOWN', 'NULL', 'NONE', 'TBD', '待核', '待定', '待补', '不明'},
            f'请先确认 {name}，不能用占位值')
    return value


def ascii_text(value, name):
    require(text(value, name).isascii(), f'{name} 含非英文字符，请按原文另排')
    return value


def identifier(value, name):
    require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]*', ascii_text(value, name)), f'核实 {name} 编号，请保留前导零')
    return value


def positive(value, name):
    require(type(value) is int and value > 0, f'{name} 应为正整数')
    return value


def read_asset(job, assets):
    file = job['customer'] + '-原表标识.png'
    catalog = json.loads((assets/'原图索引.json').read_text('utf-8-sig'))
    raw = (assets/file).read_bytes()
    signature = hashlib.sha256(raw).hexdigest()
    require(signature == catalog[file]['sha256'] and catalog[file]['file'] == file,
            '原图与本版索引不一致，请核实标识')
    require(signature == job['logo_sha256'], '所选标识与本单核对记录不一致')
    curves = (assets/'标识轮廓-试排.json').read_bytes()
    require(hashlib.sha256(curves).hexdigest() == '7cb1a75ec1d127a1c3aab143d9367c01930db12d6bbd60adc53b3ca0a105361c',
            '标识轮廓版本变动，请核实后重新适配')
    return json.loads(curves.decode('utf-8-sig'))[signature]


def check_size(job):
    for key in ['order_mm', 'outside_mm']:
        v = job[key]
        if v is not None:
            require(type(v) is list and len(v) == 3 and all(
                type(x) in (float,int) and math.isfinite(x) and x > 0 for x in v),
                f'{key} 只收长、宽、高三个正数，单位 mm。没有就填 null，不能用另一组替代')
    if job['order_mm'] is not None:
        text(job['order_source'], '本单订箱尺寸出处')
    else:
        require(job['order_source'] is None, '只有订箱出处，没有对应的三边尺寸')


def validate(job):
    common = ('sample_only customer layout id item customer_po source wall certificate '
              'order_mm order_source outside_mm marks_checked logo_sha256 total_cartons total_units')
    require(type(job) is dict and isinstance(job.get('customer'),str) and job.get('customer') in LAYOUTS, '仅适用 FORMATC 或 FORMATB')
    dc = job['customer'] == 'FORMATB'
    exact(job, common + (' pack allocations centers' if dc else ' customer_item description origin pack'), '本单')
    require(job['layout'] == LAYOUTS[job['customer']], '印次或面型不同，需另排')
    require(job['marks_checked'] is True, '先核对客户、正侧面文字、印次、图样、是否另有标记及临时更正')
    require(job['certificate'] in ('明确不印', '本单未要求'), '要求印章、章样有歧义或与来稿冲突时请先确认，本模板不带章')
    require(job['wall'] in ('单坑', '双坑', None), '请核实坑型。没有依据可填 null')
    for key in ['id','item','customer_po']:
        identifier(job[key], key)
    text(job['source'], '原表、版本及字段出处')
    require(type(job['sample_only']) is bool, '明确是练习还是内部核稿')
    if job['sample_only']:
        require(job['id'].startswith('DEMO-'), '模拟单号以 DEMO- 开头')
    else:
        content = json.dumps({k:v for k,v in job.items() if k != 'sample_only'}, ensure_ascii=False).upper()
        require(not any(term in content for term in ['DEMO-', '虚构', '模板练习', 'EXAMPLE-', 'EXAMPLE CITY', 'EXAMPLE LAND', 'SAMPLE TOY', 'TEST ROAD', '\"EXAMPLE\"']), '实单里混有练习字段，先查原表')
    check_size(job)
    pack = positive(job['pack'], '每箱件数')
    n = positive(job['total_cartons'], '合计箱数')
    require(n * pack == positive(job['total_units'], '合计件数'), '箱数、装箱数和总件数不一致')
    if not dc:
        identifier(job['customer_item'], '客户货号')
        ascii_text(job['description'], '品名')
        ascii_text(job['origin'], '产地')
        lines = ['FORMATC INC.', 'PO NUMBER:' + job['customer_po'],
                 'FORMATC ITEM NO.: ' + job['customer_item'],
                 'ITEM DESCRIPTION: ' + job['description'], f'QUANTITY : {pack} PCS',
                 f'CTN QTY:                / {n} CTNS', 'COUNTRY OF ORIGIN: ' + job['origin']]
        return [dict(key='FORMATC', pack=pack, cartons=n, lines=lines)]

    centers, allocations = job['centers'], job['allocations']
    require(type(allocations) is dict and allocations and type(centers) is dict, '请提供本单分配表和对应 DC 的地址资料')
    require(set(centers) == set(allocations), '各 DC 分配行与地址区段不齐，按本货号重查')
    pages = []
    for key, cartons in allocations.items():
        require(re.fullmatch(r'DC[0-9]+', key), 'DC 编码须保留原表数字及前导零')
        positive(cartons, key + ' 的箱数')
        p = centers[key]
        exact(p, 'sender prefix dept to ready ticket country', key)
        for field in ['sender', 'ready', 'ticket', 'country']:
            ascii_text(p[field], key + ' ' + field)
        identifier(p['dept'], key + ' 部门号')
        require(re.fullmatch('[0-9]+-', ascii_text(p['prefix'], key + ' PO 前缀')), key + ' 需用该区段数字前缀及连字符')
        require(type(p['to']) is list and len(p['to']) == 4, key + ' 须含收件行和三行地址')
        for row in p['to']:
            ascii_text(row, key + ' 地址')
        require(p['to'][0].startswith('To:') and p['to'][0].endswith('#' + key[2:]), key + ' 与收件行不符')
        pages.append(dict(p, key=key, po=p['prefix'] + job['customer_po'], style=job['item'],
                          cartons=cartons, pack=pack))
    require(len({int(p['key'][2:]) for p in pages}) == len(pages), '疑似重复 DC 号，请核对前导零')
    require(sum(p['cartons'] for p in pages) == n, '分仓箱数之和与本单总箱数不符')
    return pages


def fonts():
    folder=Path('C:/Windows/Fonts')
    for name,file,fallback in [('zh','msyh.ttc','STSong-Light'),('bold','arialbd.ttf','Helvetica-Bold'),('normal','arial.ttf','Helvetica')]:
        if (folder/file).is_file():
            pdfmetrics.registerFont(TTFont(name,str(folder/file)))
            names[name]=name
        else:
            if name=='zh': pdfmetrics.registerFont(UnicodeCIDFont(fallback))
            names[name]=fallback

    default = ASSETS.parent / '字体' / 'AlternateGothicNo2BTyuanO-Regular.ttf'
    supplied = os.environ.get('GROUPX_FONT_TTF') or (default if default.exists() else None)
    if supplied:
        path = Path(supplied)
        require(path.is_absolute() and path.is_file() and path.suffix.lower() == '.ttf',
                'GROUPX_FONT_TTF 需指向本机可用的合法完整 TTF 字库')
        ft = TTFont('ZuruAlt', str(path))
        require(ft.face.name == b'AlternateGothicNo2BTyuanO-Regular', '字库内部名称与本版不匹配')
        require(all(ord(c) in ft.face.charWidths for c in '0123456789 ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'),
                '字库不完整，不能用旧稿字体子集')
        pdfmetrics.registerFont(ft)
        names['bold'] = names['normal'] = 'ZuruAlt'


names={}


def clean(t):
    return str(t).replace('\r',' ').replace('\n',' ')
class Sheet:
    def __init__(self,pdf):
        self.pdf=pdf
        self.svg=['<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="297mm" height="210mm" viewBox="0 0 297 210">','<title>箱唛审阅初稿 · 禁止投产</title>']
    def group(self,key):
        self.svg.append(f'<g id="{key}">')
    def end(self): self.svg.append('</g>')
    def set_color(self,color):
        if color == INK:
            self.pdf.setFillColorCMYK(0,0,0,1)
        else:
            self.pdf.setFillColor(HexColor(color))
    def rect(self,x,y,w,h,color):
        self.set_color(color)
        self.pdf.rect(x*mm,(210-y-h)*mm,w*mm,h*mm,stroke=0,fill=1)
        self.svg.append(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" fill="{color}"/>')
    def txt(self,x,y,text,size=3.2,col=INK,face='bold',align='start',limit=None):
        text=clean(text)
        if face!='zh': require(text.isascii(),'正文工具仅支持英文及 ASCII 字符，其他字符请单独制版')
        font=names[face]
        width=pdfmetrics.stringWidth(text,font,size)
        if limit is not None: require(width<=limit+0.01,f'文字超宽，请调整后再排 {text}')
        origin=x-({'start':0,'middle':.5,'end':1}[align])*width
        require(origin>=0 and origin+width<297 and 0<y<210,'请核实文字边界')
        if font=='ZuruAlt':
            require(all(ord(c) in pdfmetrics.getFont(font).face.charWidths for c in text), '字库缺字符，先核实，请勿直接替换字形')
        self.set_color(col)
        self.pdf.setFont(font,size*mm)
        self.pdf.drawString(origin*mm,(210-y)*mm,text)
        family='Microsoft YaHei, Noto Sans CJK SC, sans-serif' if face=='zh' else 'Arial, Helvetica, sans-serif'
        weight='700' if face=='bold' else '400'
        if font=='ZuruAlt':
            family="'AlternateGothicNo2BTyuanO-Regular', 'Alternate Gothic No.2 BT yuanO', 'Arial Narrow', sans-serif"
            weight='400'
        self.svg.append(f'<text x="{x:g}" y="{y:g}" font-family="{family}" font-size="{size:g}" font-weight="{weight}" text-anchor="{align}" xml:space="preserve" fill="{col}">{escape(text)}</text>')
    def finish(self):
        self.pdf.showPage()
        return '\n'.join(self.svg+['</svg>'])+'\n'
def draw_dc(sheet,page,x,y,w,h):
    # Ratios in the text area. Size and colour values are intentionally blank.
    def put(a,b,text,fs,lim,style='bold'):
        sheet.txt(x+w*a,y+h*b,text,h*fs,INK,style,limit=w*lim)
    put(0,.073,'From: '+page['sender'],.076,.37)
    put(0,.19,'PO#: '+page['po'],.076,.37)
    put(0,.303,'Dept: '+page['dept'],.076,.37)
    for k,ln in enumerate(page['to']):put(.393,.073+k*.096,ln,.072,.607,'normal' if k else 'bold')
    for left,label,space in [(0,'Vendor style',.225),(.25,'Size / Size Ratio',.30),(.57,'Color',.15),(.76,'Total Units',.237)]:
        put(left,.505,label,.07,space)
    put(0,.627,page['style'],.082,.225); put(.76,.627,page['pack'],.082,.237)
    put(0,.815,'Store Ready: '+page['ready'],.075,.43)
    put(0,.952,'Preticketed: '+page['ticket'],.075,.43)
    put(.45,.815,'Carton #:  _____   of  '+str(page['cartons']),.076,.55)
    put(.45,.952,'Country of Origin: '+page['country'],.075,.55)

def mark(sh,contour,cx,cy,w):
    h=w*contour['ratio'];path=sh.pdf.beginPath();tokens=[]
    for loop in contour['loops']:
        for ix,(a,b) in enumerate(loop):
            x=cx+(a-.5)*w;y=cy+(b-.5)*h
            (path.lineTo if ix else path.moveTo)(x*mm,(210-y)*mm)
            tokens.append(('L' if ix else 'M')+f'{x:.5f},{y:.5f}')
        tokens.append('Z')
        path.close()
    sh.pdf.setFillColorCMYK(0,0,0,1)
    sh.pdf.drawPath(path,stroke=0,fill=1,fillMode=0)
    sh.svg.append('<path fill-rule="evenodd" fill="#000000" d="'+' '.join(tokens)+'"/>')

def review_page(canvas, j, p, num, count, art):
    sh = Sheet(canvas)
    t,r = sh.txt,sh.rect
    dc = j['customer'] == 'FORMATB'
    sh.group('Review-information-do-not-print')
    r(11,9,1.4,13,TEAL)
    t(16,13,'GROUPX   /   '+j['id']+'    /    '+p['key'],3.5,TEAL,limit=125)
    t(16,22,('FORMAT B' if dc else 'FORMATC')+'   /   ITEM '+j['item'],5.6,NAVY,limit=125)
    t(177,18,'每箱 '+str(p['pack'])+' 件    /    '+str(p['cartons'])+' 箱',4,NAVY,'zh','middle',64)
    r(213,10,73,12,'#FFF2E4')
    t(249.5,17.7,('虚构练习' if j['sample_only'] else '内部核稿')+'   /   非实尺   /   禁止投产',3.4,WARN,'zh','middle',71)
    r(11,27,275,.3,'#BFCFD0')
    t(11,165,'印次',3.7,TEAL,'zh')
    t(36,165,'正唛和侧唛各一面有正文，另外两面只印标识。' if dc else '正唛和侧唛各两面，标识随面重复。',3.7,NAVY,'zh')
    t(11,174,'合计',3.7,TEAL,'zh')
    t(36,174,f"本款 {j['total_cartons']} 箱、{j['total_units']} 件。箱序留空。保证章（{j['certificate']}）。",3.7,NAVY,'zh',limit=167)
    t(11,183,'核稿',3.7,TEAL,'zh')
    t(36,183,'按原表逐个核对配送中心、PO 前缀和分配箱数。' if dc else '核对客户 PO、客户货号和每箱件数。',3.7,NAVY,'zh')
    r(11,189,275,.27,'#BFCFD0')
    t(11,198,'红线、面名和核稿说明均不印。图框只区分正侧唛，不可用来量尺寸或定位刀线。',3.25,MUTED,'zh')
    t(286,198,f"{num:02d}   /   {count:02d}",3.5,TEAL,'bold','end')
    if dc:
        t(227,174,'仅标识 × 2',3.7,NAVY,'zh','end',35)
        for a,b,c,d in [(233,159,53,.25),(233,186,53,.25),(233,159,.25,27),(286,159,.25,27)]:
            r(a,b,c,d,'#D44437')
    sh.end()
    if dc:
        sh.group('Logo-only-x2')
        mark(sh,art,259.5,172.5,36)
        sh.end()
    for i,face in enumerate(['front','side']):
        x=11+i*140;w=135;y=41;h=114;ctr=x+w/2
        sh.group(face+'-guide-do-not-print')
        t(x,36.3,('侧唛' if i else '正唛')+(' × 1' if dc else ' × 2'),4,NAVY,'zh')
        for a,b,c,d in [(x,y,w,.28),(x,y+h,w,.28),(x,y,.28,h),(x+w,y,.28,h)]:
            r(a,b,c,d,'#D44437')
        sh.end()
        sh.group(face+'-logo')
        mark(sh,art,ctr,y+.30*h,57 if dc else 65)
        sh.end()
        sh.group(face+'-text')
        if dc:
            draw_dc(sh,p,x+13,y+61,109,40)
            r(x+13,y+82.65,109,.28,INK)
        else:
            lines=p['lines']
            width=max(pdfmetrics.stringWidth(s,names['bold'],1) for s in lines)
            fs=min(4.10,105/width)
            require(fs>=3.35,'行太长，请核对并另排')
            for k,s in enumerate(lines):
                t(ctr-fs*width/2,y+65+k*5.9,s,fs,INK,limit=107)
        sh.end()
    return sh.finish().encode('utf-8')


def verify_svg(data, dc, p):
    root = ET.fromstring(data)
    require(len(root.findall('.//{*}path')) == (3 if dc else 2), '标识缺失')
    for face in ['front', 'side']:
        node = root.find(f".//*[@id='{face}-text']")
        lines = [el.text for el in node.findall('{*}text')]
        if not dc:
            require(lines == p['lines'], '正文与参数不符')
        else:
            checks = ['PO#: '+p['po'], 'From: '+p['sender'], 'Dept: '+p['dept'], *p['to'],
                      p['style'], str(p['pack']), 'Carton #:  _____   of  '+str(p['cartons']),
                      'Store Ready: '+p['ready'], 'Preticketed: '+p['ticket'], 'Country of Origin: '+p['country']]
            require(all(v in lines for v in checks), '分仓字段不齐')


def make(job, assets=ASSETS):
    pages = validate(job)
    art = read_asset(job, assets)
    fonts()
    data = io.BytesIO()
    cv = Canvas(data, pagesize=(297*mm,210*mm), pageCompression=1)
    cv.setTitle('GROUPX   /   '+job['id']+'   /   正侧唛示意 · 禁止投产')
    cv.setAuthor('箱唛制版助手')
    docs = {}
    dc = job['customer'] == 'FORMATB'
    for i, p in enumerate(pages, 1):
        svg = review_page(cv, job, p, i, len(pages), art)
        verify_svg(svg, dc, p)
        docs[f"{i:02d}-{p['key']}.svg"] = svg
    cv.save()
    docs['正侧唛示意-禁止投产.pdf'] = data.getvalue()
    summary = {
        '用途':'虚构练习' if job['sample_only'] else '内部核稿',
        '原表记录':job,
        '本次核算':[{'版':p['key'], '印字PO':p.get('po',job['customer_po']),
                     '箱数':p['cartons'], '每箱件数':p['pack'], '件数':p['cartons']*p['pack']} for p in pages],
        '标识与印次':'两面正文相同，另两面仅标识' if dc else '正侧同文，各印两面',
        '字体':('Alternate Gothic No.2 BT yuanO，交前仍要核实本机字形。' if names['bold']=='ZuruAlt' else
              '正文临时替代字体为 Arial，无此字体时 PDF 用 Helvetica。实开核对字形和行宽。'),
        '已验':'参数结构、数量关系、模板标识版本、SVG 文字与参数。无法替代原件核对。' ,
        '交前自查':'逐面核对原件与 PDF，隐藏 SVG 辅助组再检。未查印刷实际尺寸、字体替换、机台或客户放行。'
    }
    docs['内部核算.json'] = json.dumps(summary,ensure_ascii=False,indent=2).encode('utf8')
    return docs


def unique(pairs):
    result = {}
    for key, val in pairs:
        require(key not in result, '重复字段或重复分仓 ' + key)
        result[key] = val
    return result


if __name__ == '__main__':
    try:
        require(len(sys.argv) == 3, '使用 python -B groupx.py 参数.json 内部校样新目录')
        job = json.loads(Path(sys.argv[1]).read_text('utf-8-sig'), object_pairs_hook=unique)
        docs = make(job)
        dest = Path(sys.argv[2])
        dest.mkdir(exist_ok=False, parents=True)
        for filename, data in docs.items():
            with (dest / filename).open('xb') as f:
                f.write(data)
        print(f'内部校样已生成，共 {len(docs)-2} 版。对回原件并检查实际画面后再交稿。')
    except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
        sys.exit(f'不能交稿，请先核实 {exc}')

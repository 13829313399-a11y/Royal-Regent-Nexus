"""FORMATA 单款非实尺审阅图。仅依赖 Python 3 标准库。"""
import argparse
import json
import re
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path

NS = "{http://www.w3.org/2000/svg}"
ET.register_namespace("", NS[1:-1])
SCOPE = "FORMATA-GROUPX/2+2/CE-letters/ITF14-unframed"
TEMPLATE = Path(__file__).with_name("template.svg")

# 版面估宽，单位为千分之一 em。仅用于示意排版，不替代实际字库。
ADV = {
    ' ':203, "'":163, '-':310, '.':215, '/':244, ':':215,
    '0':406, '1':259, '2':395, '3':372, '4':399, '5':384, '6':406, '7':317, '8':372, '9':406,
    'A':386, 'B':424, 'C':415, 'D':430, 'E':368, 'G':416, 'H':438, 'I':220, 'K':410, 'L':338,
    'M':561, 'N':458, 'O':421, 'P':405, 'Q':420, 'R':417, 'S':392, 'T':323, 'U':432, 'W':550,
    'X':373, 'Y':343, 'a':356, 'e':356, 'f':233, 'g':345, 'i':192, 'n':369, 'o':355, 'r':263,
    's':335, 't':266, 'u':369, 'x':303
}
CODES = ("00110", "10001", "01001", "11000", "00101",
         "10100", "01100", "00011", "10010", "01010")
NUM = r"[0-9]+(?:\.[0-9]+)?"


def need(test, why):
    if not test:
        raise ValueError(why)


def line(s, key):
    need(isinstance(s, str) and s.strip() and s.isascii() and s.isprintable()
         and "{" not in s and "}" not in s,
         f"{key} 需要本单实际英文或数字，不能留空、带换行或套用占位符")
    return s.strip()


def scalar(job, key, pattern):
    val = job.get(key)
    need(isinstance(val, (str, int, float)), f"{key} 缺失或格式错误")
    s = str(val).strip()
    need(re.fullmatch(pattern, s), f"{key} 不符合本版格式")
    return s


def width(s, size):
    return size * sum(ADV.get(c, 550 if c.isupper() else 435) for c in s) / 1000


def desc_lines(desc):
    prefix = "DESCRIPTION :  "
    if width(prefix + desc, 5.29) < 104:
        return prefix + desc, ""
    parts = []
    for m in re.finditer(r"[- ]", desc):
        pos = m.start()
        first, second = desc[:pos], desc[pos:]
        if not first.strip() or not second.strip():
            continue
        w1, w2 = width(prefix + first, 5.29), width(second.lstrip(), 5.29)
        if w1 <= 104 and w2 <= 79:
            weight = (0 if second.startswith("-SERIES") else 1 if second.startswith("-") else 2)
            parts.append((weight, abs(w1 - w2), pos))
    need(parts, "品名无法安全分为两行，请另排版，不能截断品名")
    pos = min(parts)[2]
    return prefix + desc[:pos], desc[pos:].lstrip()


def fields(job):
    need(isinstance(job, dict) and job.get("scope") == SCOPE,
         "本模板仅支持 FORMATA 和四面 GROUPX、正侧各两面、普通 CE 字高至少 5 cm、无框 ITF-14")
    need(job.get("artwork_checked") is True, "未核实本单标识、颜色和版式与模板匹配")
    need(job.get("no_stamp") is True, "本版审阅稿不放保证章，若需加章请另排")
    order = line(job.get("order"), "order")
    sku = line(job.get("sku"), "sku")
    item = line(job.get("item"), "item")
    ad = job.get("address")
    need(isinstance(ad, list) and len(ad) == 2, "正唛需两行地址")
    desc1, desc2 = desc_lines(line(job.get("desc"), "desc"))
    pack = scalar(job, "pack", r"[1-9][0-9]*")
    ctns = scalar(job, "ctns", r"[1-9][0-9]*")
    if "units" in job:
        need(str(int(pack) * int(ctns)) == str(job["units"]), "装箱数乘箱数与总件数不符")
    gw, nw = scalar(job, "gw", NUM), scalar(job, "nw", NUM)
    need(Decimal(gw) >= Decimal(nw) > 0, "核实毛重与净重")
    measure = scalar(job, "measurement", rf"{NUM}(?: *[xX] *{NUM}){{2}}")
    need(all(Decimal(q) > 0 for q in re.split("[xX]", measure)), "外径各项须大于零")
    gt = job.get("gtin")
    need(isinstance(gt, str) and re.fullmatch(r"[0-9]{14}", gt), "GTIN 应为 14 位字符串")
    need(gt != "0"*14 and sum(int(a)*b for a,b in zip(gt, [3,1]*7)) % 10 == 0,
         "GTIN 全零或校验位不符，不可自动更改")
    return {
        "header": order + "    " + sku, "footer": order + "     /     " + item,
        "address1": line(ad[0], "address[0]"), "address2": line(ad[1], "address[1]"),
        "front_item": "ITEM NO.:    " + item, "origin": line(job.get("origin"), "origin"),
        "item": "ITEM NUMBER :  " + item, "desc1": desc1, "desc2": desc2,
        "pack": "MASTER CARTON Q'TY :     " + pack + "    PCS",
        "gw": "GROSS WEIGHT : " + gw + "  KGS", "nw": "NET WEIGHT :     " + nw + "  KGS",
        "measurement": "MEASUREMENTS : " + measure + "    CM",
        "ctns": "CARTON NO :                 / " + ctns,
        "gtin": "  ".join([gt[:1], gt[1:3], gt[3:8], gt[8:13], gt[13:]])
    }


def add_bars(svg, gt):
    group = svg.find(".//*[@id='Barcode-position']")
    bars = group.find(NS + "g")
    bars.clear()
    bars.set("id", "Bars-" + gt)
    group.set("id", "Barcode-" + gt)
    pairs = zip(gt[::2], gt[1::2])
    runs = "0000" + "".join(x+y for a,b in pairs
                             for x,y in zip(CODES[int(a)], CODES[int(b)])) + "100"
    x, module = 112.2, 38.2 / 120.5
    for i, bit in enumerate(runs):
        w = module * (2.5 if bit == "1" else 1)
        if i % 2 == 0:
            ET.SubElement(bars, NS+"rect", x=f"{x:.6f}", y="152.050000",
                          width=f"{w:.6f}", height="13.040000", fill="#000000")
        x += w
    need(abs(x-150.4) < 0.00001, "条码宽度异常")


def decode(bars):
    need(len(bars) == 39, "条码缺条或多条")
    edges = []
    for r in bars:
        x = float(r.get("x"))
        edges.extend([x, x+float(r.get("width"))])
    spans = [b-a for a,b in zip(edges, edges[1:])]
    m = 38.2/120.5
    need(all(min(abs(w-m), abs(w-2.5*m)) < 0.00001 for w in spans), "条纹间距异常")
    seq = "".join("1" if w > m*1.65 else "0" for w in spans)
    need(seq[:4]=="0000" and seq[-3:]=="100", "条码首尾错误")
    digits = []
    for j in range(4, 74, 10):
        for a in (seq[j:j+10:2], seq[j+1:j+10:2]):
            need(a.count("1")==2, "条码宽窄条组合错误")
            val = sum(weight for bit,weight in zip(a, [1,2,4,7,0]) if bit=="1")
            digits.append("0" if val==11 else str(val))
    return "".join(digits)


def check_frame(svg):
    """正、侧两栏的上中下三格和左侧粘口都在不印的辅助组。"""
    guide = svg.find(".//*[@id='Guide-DO-NOT-PRINT']")
    need(guide is not None, "缺少非印刷辅助组")
    shapes = {el.get("points") for el in guide.findall(NS+"polygon")
              if el.get("stroke")=="#E63727" and el.get("stroke-width")=="0.32" and el.get("fill")=="none"}
    need({"9,38 294,38 294,207 9,207","9,59 1.6,69 1.6,176 9,187"} <= shapes, "正侧唛上下红框或粘口未闭合")
    segments = {tuple(float(el.get(k)) for k in ("x","y","width","height"))
                for el in guide.findall(NS+"rect") if el.get("fill")=="#E63727"}
    need({(9,58.84,285,.32),(9,186.84,285,.32),(168.84,38,.32,169)} <= segments, "上、下横线或中间分隔线未贯通")


def render(job):
    values = fields(job)
    svg = ET.parse(TEMPLATE).getroot()
    check_frame(svg)
    svg.find(NS+"title").text = job["item"].strip()+" REVIEW ONLY"
    notes = svg.find(".//*[@id='Guide-DO-NOT-PRINT']").findall(NS+"text")
    notes[1].text = "审阅稿     /     红框仅分面，非实尺     /     禁止投产"
    for key, value in values.items():
        node = svg.find(f".//*[@id='field-{key}']")
        need(node is not None, "模板缺少字段 " + key)
        node.text = value
        if not value:
            svg.find(".//*[@id='Side-text']").remove(node)
            continue
        z = float(node.get("font-size"))
        x = float(node.get("x"))
        if key == "footer":
            need(width(value, z)*2 < 88, "页脚单号和货号过长，需另排")
        elif key != "gtin":
            size = width(value, z)
            limit = 174 if key=="header" else 164 if x<169 else 289
            need(x+size <= limit, f"{key} 超过安全版心，需另排")
            node.set("textLength", f"{size:.5f}")
            node.set("lengthAdjust", "spacingAndGlyphs")
    gt = job["gtin"]
    add_bars(svg, gt)
    ET.indent(svg, space="  ")
    result = ET.tostring(svg, encoding="utf-8", xml_declaration=True)
    exported = ET.fromstring(result)
    need(len(exported.findall(".//"+NS+"path")) == 3, "标识路径数量异常")
    need(b"{{" not in result and b"placeholder" not in result, "存在未替换占位")
    for key, value in values.items():
        n = exported.find(f".//*[@id='field-{key}']")
        need((not value and n is None) or (n is not None and value==n.text), f"{key} 输出不符")
    bars = exported.find(f".//*[@id='Bars-{gt}']")
    need(decode(bars)==gt, "导出后条纹反读不符")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="FORMATA 单款非实尺审阅 SVG")
    parser.add_argument("input", type=Path, help="一款 JSON 参数")
    parser.add_argument("output", type=Path, help="不存在的新 SVG 路径")
    args = parser.parse_args()
    try:
        need(args.output.suffix.lower()==".svg", "输出扩展名须为 .svg")
        result = render(json.loads(args.input.read_text(encoding="utf-8-sig")))
        with args.output.open("xb") as target:
            target.write(result)
        print("已生成内部审阅 SVG，需核对原表、渲染版面和实际字体。", args.output)
    except (ValueError, OSError, ET.ParseError) as exc:
        parser.exit(1, "未出稿，" + str(exc) + "\n")

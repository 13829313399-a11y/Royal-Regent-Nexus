"""离线环境预检，不读客户文件或个人目录，不联网，不写入文件。"""
from pathlib import Path
import sys,io,json,hashlib,importlib.metadata as meta
def main():
    if sys.version_info<(3,10):raise RuntimeError('需要 Python 3.10 或更高版本')
    here=Path(__file__).resolve().parent
    root=here.parent
    for req in (here/'requirements.txt').read_text('utf-8-sig').splitlines():
        if not req.strip():continue
        p,ver=req.split('==')
        found=meta.version(p)
        print(p,found,'已测版本' if found==ver else '与本包验证环境不同，先做整单回归')
    import workflow as w
    from press import tsv,barcode
    import pypdfium2 as fp
    from pypdf import PdfReader
    print('FORMATA 审阅字体',w.fonts('示意允许窄体替代'))
    checks=json.loads((root/'程序校验.json').read_text('utf-8-sig'))
    for f,h in checks.items():
        if hashlib.sha256((root/f).read_bytes()).hexdigest()!=h:raise ValueError('随包文件已更改，请先核实版本 '+f)
    for template in sorted((root/'03-排稿模板'/'分仓及英文版').glob('*-虚构示例.json')):
        data=w.load(template)
        docs=w.groupx.make(data)
        raw=docs['正侧唛示意-禁止投产.pdf']
        size=len(w.groupx.validate(data))
        if len(PdfReader(io.BytesIO(raw)).pages)!=size:raise ValueError('英文模板分页异常')
        with fp.PdfDocument(raw) as pdf:
            for pg in pdf:
                bmp=pg.render(scale=1)
                shade=bmp.to_pil().convert('L').getextrema()
                bmp.close();pg.close()
                if shade[0]>100:raise ValueError('页面没有正常渲染')
        print(data['customer'],size,'版虚构数据渲染完成')
    print('依赖与随包文件读取完成。未测试本机国模、真实订单、工厂资料、Illustrator、制码或试印。')
if __name__=='__main__':
    try:main()
    except Exception as ex:raise SystemExit('预检未完成，请管理员核实 '+str(ex))

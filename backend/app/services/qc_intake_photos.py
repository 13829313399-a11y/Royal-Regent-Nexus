"""Associate embedded worksheet images with a single inspection, before preview."""
from collections import defaultdict
import re
from xml.etree import ElementTree as ET

from fastapi import HTTPException
from openpyxl.utils import get_column_letter

from app.services import qc_photo_assets
from app.services.indonesia_master_workbook import NS, cell_image_candidates, relationships


def photo_line(anchor, pic, heights, default_height):
    start, end = anchor.find('xdr:from', NS), anchor.find('xdr:to', NS)
    if start is None:
        raise HTTPException(422, '有照片未绑定单元格，请移至对应记录的 Q 列')

    def marker(element, key):
        return int(element.findtext('xdr:' + key, namespaces=NS))

    row, col = marker(start, 'row') + 1, marker(start, 'col')
    cell = f'{get_column_letter(col + 1)}{row}'
    if end is not None and col == 15 and marker(end, 'col') == 16 and marker(end, 'row') + 1 == row:
        # Some spreadsheet editors anchor a Q photo to P with a large offset.
        extent = pic.find('xdr:spPr/a:xfrm/a:ext', NS)
        if extent is not None and 0 < int(extent.get('cx')) < 2 * marker(end, 'colOff'):
            col = 16
    if col != 16:
        raise HTTPException(422, f'{cell} 的照片无法归入照片列，请移至对应记录的 Q 列')

    offset = marker(start, 'rowOff')
    height = heights.get(row, default_height)
    if height <= 0:
        raise HTTPException(422, f'{cell} 的照片位于隐藏行，请取消隐藏后核对位置')
    if end is not None:
        last = marker(end, 'row') + 1
        bottom = marker(end, 'rowOff')
        if last > row and bottom == 0:
            last -= 1
            bottom = heights.get(last, default_height)
        if last == row:
            if bottom > offset and row >= 7:
                return row
            raise HTTPException(422, f'{cell} 的照片没有明确的记录位置，请移至单条记录内')
        if last != row + 1:
            raise HTTPException(422, f'{cell} 的照片跨行，请移至单条记录的 Q 列内')
    else:
        # One-cell drawings give the displayed height instead of a second marker.
        ext = anchor.find('xdr:ext', NS)
        if ext is None:
            raise HTTPException(422, f'{cell} 的照片缺少定位信息，请重新插入照片')
        bottom = int(ext.get('cy')) - (height - offset)
        if bottom <= 0 and row >= 7:
            return row

    # Worksheet heights are in points; drawing offsets are in EMUs.
    top = height - offset
    if heights.get(row + 1, default_height) <= 0:
        raise HTTPException(422, f'{cell} 的照片跨越隐藏行，请取消隐藏并移至单条记录内')
    if 0 <= top and 0 <= bottom <= heights.get(row + 1, default_height):
        if top > bottom and row >= 7:
            return row
        if bottom > top and row + 1 >= 7:
            return row + 1
    raise HTTPException(422, f'{cell} 的照片无法确定所属记录，请移至单条记录的 Q 列内')


def excel_cell_images(archive, cells):
    """Resolve Excel's cell -> value metadata -> local picture relationship."""
    if not cells:
        return {}
    workbook_parts = relationships(archive, 'xl/workbook.xml').values()

    def part(kind):
        path, = [p for p, t in workbook_parts if t.endswith('/' + kind)]
        return path

    def indexed(sequence, value, base=0):
        index = int(value) - base
        if index < 0 or index >= len(sequence):
            raise ValueError('invalid workbook metadata index')
        return sequence[index]

    row = min(cells)
    try:
        metadata = ET.fromstring(archive.read(part('sheetMetadata')))
        types = metadata.findall('s:metadataTypes/s:metadataType', NS)
        records = metadata.findall('s:valueMetadata/s:bk', NS)
        future = metadata.findall('s:futureMetadata[@name="XLRICHVALUE"]/s:bk', NS)
        values = ET.fromstring(archive.read(part('rdRichValue'))).findall('{*}rv')
        structures = ET.fromstring(archive.read(part('rdRichValueStructure'))).findall('{*}s')
        rel_part = part('richValueRel')
        refs = ET.fromstring(archive.read(rel_part)).findall('{*}rel')
        images = relationships(archive, rel_part)
        result = {}
        for row, vm in cells.items():
            block = indexed(records, vm, base=1)
            rc, = [r for r in block.findall('s:rc', NS) if indexed(types, r.get('t'), base=1).get('name') == 'XLRICHVALUE']
            binding, = indexed(future, rc.get('v')).findall('.//{*}rvb')
            record = indexed(values, binding.get('i'))
            layout = indexed(structures, record.get('s'))
            if layout.get('t') != '_localImage':
                raise ValueError('not a local picture')
            key, = [i for i, k in enumerate(layout.findall('{*}k')) if k.get('n') == '_rvRel:LocalImageIdentifier']
            ref = indexed(refs, record.findall('{*}v')[key].text)
            path, kind = images[ref.get('{%s}id' % NS['r'])]
            if not kind.endswith('/image'):
                raise ValueError('not an embedded image')
            result[row] = path
        return result
    except (IndexError, KeyError, TypeError, ValueError, ET.ParseError) as exc:
        raise HTTPException(422, f'Q{row} 的 Excel 单元格图片无法读取，请重新嵌入或改为浮动图片') from exc


def read_photos(archive, sheet_path, cell_ids, error_rows, expired_rows):
    xml = ET.fromstring(archive.read(sheet_path))
    fmt = xml.find('s:sheetFormatPr', NS)
    default_height = int(float(fmt.get('defaultRowHeight', 15) if fmt is not None else 15) * 12700)
    heights = {}
    for r in xml.iterfind('s:sheetData/s:row', NS):
        if r.get('hidden') in ('1', 'true'):
            heights[int(r.get('r'))] = 0
        elif r.get('ht') is not None:
            heights[int(r.get('r'))] = int(float(r.get('ht')) * 12700)
    photos, cache = defaultdict(list), {}

    def add(row, part):
        if row in expired_rows:
            return
        if row < 7:
            raise HTTPException(422, '请将照片放入第 7 行起对应验货记录的 Q 列')
        if not part:
            raise HTTPException(422, f'第 {row} 行找不到内嵌照片，请重新插入图片后保存')
        if len(photos[row]) >= 50:
            raise HTTPException(422, f'第 {row} 行最多支持 50 张照片')
        if part not in cache:
            raw = archive.read(part)
            try:
                cache[part] = raw, qc_photo_assets.inspect(raw)
            except HTTPException as exc:
                raise HTTPException(exc.status_code, f'第 {row} 行：{exc.detail}') from exc
        photos[row].append(cache[part])

    rels = relationships(archive, sheet_path)
    for drawing in xml.findall('s:drawing', NS):
        part, kind = rels.get(drawing.get('{%s}id' % NS['r']), ('', ''))
        if not kind.endswith('/drawing'):
            raise HTTPException(422, '找不到工作表中的绘图，请重新保存 Excel 文件')
        images = relationships(archive, part)
        for anchor in ET.fromstring(archive.read(part)):
            first = anchor.findtext('xdr:from/xdr:row', namespaces=NS)
            if first is not None and int(first) + 1 in expired_rows:
                row = int(first) + 1
                last = anchor.findtext('xdr:to/xdr:row', namespaces=NS)
                if last is not None and int(last) + 1 == row:
                    continue
                extent = anchor.find('xdr:ext', NS)
                if extent is not None and last is None:
                    offset = int(anchor.findtext('xdr:from/xdr:rowOff', '0', NS))
                    if offset + int(extent.get('cy')) <= heights.get(row, default_height):
                        continue
            for pic in anchor.findall('.//xdr:pic', NS):
                if pic is not anchor.find('xdr:pic', NS):
                    raise HTTPException(422, '请取消照片组合，再将照片放入对应记录的 Q 列')
                row = photo_line(anchor, pic, heights, default_height)
                blip = pic.find('xdr:blipFill/a:blip', NS)
                rid = blip.get('{%s}embed' % NS['r']) if blip is not None else None
                image, kind = images.get(rid, ('', ''))
                add(row, image if kind.endswith('/image') else None)

    rich_cells = {}
    for c in xml.iterfind('s:sheetData/s:row/s:c', NS):
        address = c.get('r', '')
        location = re.fullmatch(r'[A-Z]+(\d+)', address)
        if location and int(location[1]) in expired_rows:
            continue
        if re.fullmatch(r'Q\d+', address):
            if c.get('vm') is not None:
                rich_cells[int(address[1:])] = c.get('vm')
        elif c.get('vm') is not None or re.match(r'(?:_xlfn\.)?DISPIMG\(', c.findtext('s:f', '', NS).strip(), re.I):
            raise HTTPException(422, f'{address} 含单元格图片或富值，请将验货照片放入对应记录的 Q 列')
    if missing := error_rows - rich_cells.keys():
        raise HTTPException(422, f'Q{min(missing)} 的照片单元格含错误值，请重新插入图片')
    cell_parts = excel_cell_images(archive, rich_cells)
    embedded = cell_image_candidates(archive, set(cell_ids.values()))
    for row, identifier in cell_ids.items():
        parts = embedded[identifier]
        if len(parts) != 1 or (row in cell_parts and cell_parts[row] != parts[0]):
            raise HTTPException(422, f'第 {row} 行找不到唯一的内嵌照片，请重新插入图片后保存')
        cell_parts[row] = parts[0]
    for row, part in cell_parts.items():
        add(row, part)
    return photos

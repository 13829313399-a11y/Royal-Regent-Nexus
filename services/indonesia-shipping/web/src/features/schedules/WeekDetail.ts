import {
  Action,
  ChoiceField,
  EditDialog,
  EditDrawer,
  node,
  OrderGrid,
  Stack,
  StatusTag,
  Text,
  TextField,
} from '../orders/controls'
import { DetailView } from './SchedulesDetails'
import type { SchedulesWorkspace } from './SchedulesView'
export function WeekDetail({ workspace }: { workspace: SchedulesWorkspace }) {
  const { openId, drawerFull, detail, setOpenId, setDetail, setDrawerFull } = workspace
  return node(
    EditDrawer,
    {
      rootClassName: 'schedule-editor',
      open: openId !== null,
      width: drawerFull ? '100vw' : '80vw',
      title: detail ? `${detail.customer || 'TOMY'} · 周次 — ${detail.week_label}` : '加载中…',
      onClose: () => {
        setOpenId(null)
        setDetail(null)
        setDrawerFull(false)
      },
      destroyOnClose: true,
    },
    detail && node(DetailView, { key: detail.id, detail: detail }),
  )
}
export function WeekUpload({ workspace }: { workspace: SchedulesWorkspace }) {
  const {
    showUpload,
    closeUpload,
    upload,
    uploading,
    parsing,
    uploadRows,
    selectedUploadName,
    customerOptions,
    changeUploadCustomer,
    uploadCustomer,
    weekLabel,
    changeUploadWeekLabel,
    fileRef,
    parseFile,
  } = workspace
  return node(
    EditDialog,
    {
      rootClassName: 'schedule-upload',
      open: showUpload,
      title: '上传新周次排期',
      width: 780,
      onCancel: closeUpload,
      onOk: upload,
      okText: '上传',
      confirmLoading: uploading,
      okButtonProps: { disabled: parsing || !uploadRows.length },
      closable: !uploading,
      maskClosable: !uploading,
      keyboard: !uploading,
      destroyOnClose: true,
    },
    node(
      Stack,
      { direction: 'vertical', style: { width: '100%' } },
      node(
        Stack,
        null,
        node('span', null, '客户：'),
        node(ChoiceField, {
          allowClear: true,
          showSearch: true,
          placeholder: '选择客户，或从文件识别客户',
          style: { width: 360 },
          value: selectedUploadName,
          options: customerOptions,
          disabled: uploading,
          onChange: changeUploadCustomer,
        }),
        uploadRows.length > 0 && !selectedUploadName && node(StatusTag, null, '文件客名：', uploadCustomer),
      ),
      node(
        Stack,
        null,
        node('span', null, '周次标签：'),
        node(TextField, {
          value: weekLabel,
          disabled: uploading,
          onChange: (e) => changeUploadWeekLabel(e.target.value),
          placeholder: '例如 W23 / 2026-W23 / 2026-06-08',
          style: { width: 280 },
        }),
        node(Action, { disabled: uploading, onClick: () => fileRef.value?.click() }, ' 选 Excel'),
        parsing && node(Text, { type: 'secondary' }, '正在读取文件…'),
        node('input', {
          ref: fileRef,
          name: 'weekly-schedule-import',
          type: 'file',
          accept: '.xlsx,.xls',
          style: { display: 'none' },
          disabled: uploading,
          onChange: (e) => {
            const f = e.target.files?.[0]
            if (f) parseFile(f)
            e.target.value = ''
          },
        }),
      ),
      node(
        Text,
        { type: 'secondary' },
        '支持 KIK总排期、RRM总排期及接单总排期。表内没有客名时，请先选择客户。上传仅覆盖同一客户的同周次，完整货号不拆分，下单状态不依赖单元格底色。',
      ),
      uploadRows.length > 0 &&
        node(OrderGrid, {
          rowKey: (_, i) => String(i),
          size: 'small',
          dataSource: uploadRows.slice(0, 50),
          pagination: false,
          scroll: { x: 1500, y: 320 },
          columns: [
            { title: '#', width: 45, render: (_v, _r, i) => i + 1 },
            { title: '客户', dataIndex: 'customer', width: 110 },
            { title: '来源', dataIndex: 'source', width: 70 },
            { title: '国家', dataIndex: 'country', width: 80 },
            { title: '第三客户', dataIndex: 'endCustomer', width: 130, ellipsis: true },
            { title: '货号', dataIndex: 'code', width: 200 },
            { title: '品名', dataIndex: 'productName', width: 200, ellipsis: true },
            { title: '订单 PO', dataIndex: 'orderNo', width: 110 },
            { title: 'CUST PO', dataIndex: 'customerPO', width: 110 },
            { title: '数量', dataIndex: 'qty', width: 80, align: 'right' },
            { title: '总箱数', dataIndex: 'cartons', width: 80, align: 'right' },
            {
              title: '单价USD',
              dataIndex: 'unitPrice',
              width: 90,
              align: 'right',
              render: (v) => (v ? Number(v).toFixed(3) : ''),
            },
            { title: 'PO走货期', dataIndex: 'eta', width: 110 },
            { title: '验货期', dataIndex: 'inspDate', width: 110 },
          ],
          footer: () => (uploadRows.length > 50 ? `… 还有 ${uploadRows.length - 50} 行` : null),
        }),
    ),
  )
}

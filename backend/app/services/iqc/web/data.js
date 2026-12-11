// Same-origin contract only. No business data is kept in browser storage.
const base='./api';
let workspace;

export class RequestError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

async function request(url, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  try {
    const res = await fetch(url, {credentials:'same-origin', cache:'no-store', redirect:'error',
      ...options, signal:controller.signal});
    const data = await res.json().catch(() => null);
    if (!res.ok || data === null) throw new RequestError(data?.error || data?.detail || `服务返回异常（${res.status}）`, res.status);
    return data;
  } catch (e) {
    if (e instanceof RequestError) throw e;
    throw new RequestError(e.name === 'AbortError' ? '连接超时，请重试。' : '无法连接网络，请检查连接后重试。', 0);
  } finally { clearTimeout(timer); }
}

export const api = {
  async session() {
    const result = await request(base+'/session');
    if (!result.workspace || result.expires*1000<=Date.now() || result.factories?.length!==1)
      throw new RequestError('会话或厂区无效',403);
    workspace=result.workspace;
    return result;
  },
  clear() { workspace = null; },
  get(path, params = {}) {
    const query = new URLSearchParams(Object.entries(params).filter(([,v]) => v != null && v !== ''));
    return request(`${base}/${path}?${query}`, {headers:{'X-IQC-Workspace':workspace}});
  },
  photo(record, photo, thumb) {
    return `${base}/media/${encodeURIComponent(record)}/${encodeURIComponent(photo)}${thumb?'/thumb':''}?`+
      new URLSearchParams({space:workspace});
  },
  report(path) {
    // An integration may expose an authenticated, read-only report route at this agreed prefix.
    return typeof path === 'string' && /^\/iqc-reports\/[A-Za-z0-9_/-]+$/.test(path) ? path : null;
  }
};

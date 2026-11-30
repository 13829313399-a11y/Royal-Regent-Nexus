/* Nexus owns identity and factory scope. */
(function () {
  'use strict';
  const assets = {
    excel: [['vendor/xlsx-js-style.min.js', () => window.XLSX]],
    pdf: [
      ['vendor/jspdf.umd.min.js', () => window.jspdf?.jsPDF || window.jsPDF],
      ['vendor/html2canvas.min.js', () => window.html2canvas],
    ],
    ocr: [['vendor/tesseract/tesseract.min.js', () => window.Tesseract]],
  };
  const pendingAssets = new Map();

  function loadAsset(source, isReady) {
    if (isReady()) return Promise.resolve();
    if (pendingAssets.has(source)) return pendingAssets.get(source);
    const script = document.createElement('script');
    script.src = source;
    const request = new Promise((resolve, reject) => {
      function fail() {
        script.remove();
        pendingAssets.delete(source);
        reject(new Error('工具组件加载失败，请重试。'));
      }
      script.addEventListener('error', fail, { once: true });
      script.addEventListener('load', () => {
        if (!isReady()) { fail(); return; }
        pendingAssets.delete(source);
        resolve();
      }, { once: true });
    });
    pendingAssets.set(source, request);
    document.head.append(script);
    return request;
  }

  window.QcAssets = {
    async load(name) {
      if (!Object.hasOwn(assets, name)) throw new Error('未知的 QC 工具组件。');
      await Promise.all(assets[name].map(([source, isReady]) => loadAsset(source, isReady)));
    },
  };

  window.__QC_SYNC_FAILURE = function () {
    window.__QC_BACKEND_OK = false;
    if (document.getElementById('nexusSyncFailure')) return;
    var panel = document.createElement('div');
    panel.id = 'nexusSyncFailure';
    panel.setAttribute('role', 'alert');
    panel.style.cssText = 'position:fixed;inset:0;z-index:999999;background:#fff;color:#17212f;padding:40px;font:16px/1.7 sans-serif';
    var message = document.createElement('p');
    message.textContent = '保存未完成。连接、账号或权限可能已变化，后续写入已暂停。请重新加载后核对服务器记录，不会自动重试未确认的修改。';
    var button = document.createElement('button');
    button.textContent = '重新加载并核对记录';
    button.onclick = function () { window.parent.location.reload(); };
    panel.append(message, button);
    document.body.appendChild(panel);
  };
  // The parent owns factory selection. Never mutate __QC_COMPANY or a local
  // storage key here: changing factory must recreate the authorized frame.
  var factoryBridge = null;
  window.__QC_PAGE_CHANGED = function (page) { factoryBridge?.navigate?.(page); };
  window.__QC_INITIAL_PAGE = function () {
    var page = factoryBridge?.page;
    return page && document.getElementById('page-' + page) ? page : 'sales-schedule';
  };
  window.__QC_CURRENT_PAGE = function () { return typeof currentPage === 'string' ? currentPage : 'sales-schedule'; };
  window.__QC_SET_FACTORY_BRIDGE = function (bridge) {
    if (!window.__QC_NEXUS || bridge.factory !== window.__QC_NEXUS.factory) return;
    factoryBridge = bridge;
    // Only carry the page name across factories, never filters, selections or data.
    if (window.__QC_WORKBENCH_READY === true && bridge.page && document.getElementById('page-' + bridge.page) && window.showPage
        && window.__QC_CURRENT_PAGE() !== bridge.page) window.showPage(bridge.page);
  };
  window.__QC_CONFIRM_FACTORY_LEAVE = function () {
    var workbook = window.QcReportWorkbook?.navigationState?.() || {};
    if(workbook.dirty||workbook.busy){window.alert('请先在工作簿中保存或放弃更改，再切换厂区或离开。');return false;}
    if(window.QcMonthlyTemplates?.navigationState().dirty){window.alert('月报补充内容尚未保存，请先重试或处理冲突后再离开。');return false;}
    if(window.QcWeeklyTemplates?.navigationState().dirty){window.alert('周报补充内容尚未保存，请先重试或处理冲突后再离开。');return false;}
    if (window.QcInspectionSummary?.busy) { window.showToast?.('历史导入正在保存，请稍候', 'warning'); return false; }
    var workflow = window.QcWorkflow?.navigationState?.() || {};
    var schedule = window.QcSchedule?.navigationState?.() || {};
    if (workflow.busy || schedule.busy || referenceClearInProgress || window.__QC_PENDING_WRITES > 0) {
      window.alert('正在保存、上传或下载，请完成后再切换厂区。');
      return false;
    }
    if (workflow.dirty || schedule.dirty || document.getElementById('nexusSyncFailure')) {
      return window.confirm('当前厂区有未保存或未确认的内容。切换或离开后将丢弃这些内容，是否继续？');
    }
    return true;
  };
  var referenceClearInProgress = false;
  window.clearQcReferenceData = async function () {
    if (referenceClearInProgress) return;
    if (!can('deleteRecord')) { showToast('当前账号无权限清除参考数据', 'error'); return; }
    var reference = window.__QC_REFERENCE_DATA || { count: 0 };
    if (!reference.count) { showToast('当前没有模板参考数据', 'info'); return; }
    if (!confirm('仅清除未修改的模板参考数据。新录入和修改过的参考记录将保留。确认继续？')) return;
    referenceClearInProgress = true;
    var busy = document.createElement('div');
    busy.setAttribute('role', 'status');
    busy.style.cssText = 'position:fixed;inset:0;z-index:999998;background:#fff;color:#17212f;padding:40px;font:16px/1.7 sans-serif';
    busy.textContent = '正在保存当前修改并清除未修改的参考数据，请稍候…';
    document.body.appendChild(busy);
    try {
      if (!window.__QC_SYNC_NOW || !await window.__QC_SYNC_NOW()) throw new Error('Save not confirmed');
      var response = await fetch('api/reference-data/clear', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}'
      });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      var result = await response.json();
      alert('已清除 ' + result.deleted + ' 条参考记录；保留 ' + result.protectedCount + ' 条已修改的参考记录。');
      window.location.reload();
    } catch (error) {
      alert('清除结果尚未确认，请重新加载核对服务器记录。');
      window.__QC_SYNC_FAILURE();
    }
  };
  // Keep the authorized native links (and their navigation guards) as the
  // source for the desktop rail. The phone drawer continues to use them directly.
  function mountNavigationRail() {
    const sidebar = document.getElementById('sidebar');
    if (!sidebar) return;
    const shortcuts = {
      dashboard: ['仪表', 'yb'], 'sales-schedule': ['排期', 'pq'], records: ['验货', 'yh'],
      review: ['审核', 'sh'], 'report-center': ['报告', 'bg'],
    };
    const toolInitials = {
      'inspection-summary': 'yhhz', defectlib: 'blmsk', import: 'sjdr',
      suppliers: 'gyskh', 'supplier-report': 'gyszlbg',
    };
    const rail = document.createElement('nav');
    rail.id = 'qc-nav-rail';
    rail.setAttribute('aria-label', 'QC 工作台导航');
    rail.innerHTML = `
      <div class="qc-rail-tools">
        <button type="button" aria-label="数据中心" aria-expanded="false" aria-controls="qc-rail-menu">
          <svg aria-hidden="true" viewBox="0 0 24 24"><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/></svg>数据
        </button>
        <div id="qc-rail-menu" hidden></div>
      </div>
      <button type="button" class="qc-rail-find" aria-label="快速跳页" title="快速跳页（⌘K / Ctrl+K）">
        <svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/></svg>
      </button>`;
    const tools = rail.querySelector('.qc-rail-tools');
    const toggle = tools.querySelector('button');
    const menu = tools.querySelector('#qc-rail-menu');
    const finder = rail.querySelector('.qc-rail-find');
    const search = document.createElement('dialog');
    search.id = 'qc-rail-search';
    search.setAttribute('aria-label', '快速跳页');
    search.innerHTML = '<input type="search" aria-label="搜索页面" placeholder="搜索页面名或拼音首字母"><div></div>';
    const input = search.querySelector('input');
    const results = search.querySelector('div');
    let hoverTimer;
    let selected = 0;

    function setMenu(open) {
      clearTimeout(hoverTimer);
      menu.hidden = !open;
      toggle.setAttribute('aria-expanded', String(open));
    }
    function navigate(link) {
      link.click();
      // A rejected transition leaves the active link and menu intact.
      if (link.classList.contains('active')) {
        setMenu(false);
        if (search.open) search.close();
        if (menu.contains(document.activeElement)) toggle.focus();
      }
    }
    const entries = Array.from(sidebar.querySelectorAll('.nav-item[data-page]'), link => {
      const key = link.dataset.page;
      const title = link.querySelector('.nav-icon + span').textContent.trim();
      const button = document.createElement('button');
      button.type = 'button';
      button.title = title;
      button.setAttribute('aria-label', title);
      button.append(link.querySelector('svg').cloneNode(true), shortcuts[key]?.[0] || title);
      button.onclick = () => navigate(link);
      if (shortcuts[key]) rail.insertBefore(button, tools);
      else menu.append(button);
      return {link, button, title, initials: shortcuts[key]?.[1] || toolInitials[key] || ''};
    });
    const nativeBadge = sidebar.querySelector('#reviewNavBadge');
    const badge = document.createElement('span');
    badge.className = 'qc-rail-count';
    entries.find(e => e.link.dataset.page === 'review')?.button.append(badge);
    function sync() {
      for (const {link, button} of entries) {
        button.hidden = link.hidden || getComputedStyle(link).display === 'none';
        if (link.classList.contains('active')) button.setAttribute('aria-current', 'page');
        else button.removeAttribute('aria-current');
      }
      badge.textContent = nativeBadge?.textContent || '';
      badge.hidden = !badge.textContent || getComputedStyle(nativeBadge).display === 'none';
      tools.hidden = !menu.querySelector('button:not([hidden])');
      toggle.classList.toggle('active', !!menu.querySelector('[aria-current]:not([hidden])'));
      if (search.open) drawResults();
    }
    function matches() {
      const term = input.value.trim().toLowerCase();
      return entries.filter(e => !e.button.hidden && (e.title.includes(term) || e.initials.includes(term)));
    }
    function drawResults() {
      const list = matches();
      selected = Math.min(selected, Math.max(0, list.length - 1));
      results.replaceChildren(...list.map((entry, index) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = entry.title;
        button.classList.toggle('active', index === selected);
        button.onclick = () => navigate(entry.link);
        return button;
      }));
      if (!list.length) results.textContent = '没有匹配的页面';
    }
    finder.onclick = () => {
      setMenu(false);
      input.value = '';
      selected = 0;
      drawResults();
      search.showModal();
      input.focus();
    };
    input.oninput = () => { selected = 0; drawResults(); };
    input.onkeydown = event => {
      if (event.isComposing) return;
      const list = matches();
      if (!list.length) return;
      if (event.key === 'Enter') {
        event.preventDefault();
        navigate(list[selected].link);
      } else if (['ArrowDown', 'ArrowUp'].includes(event.key)) {
        event.preventDefault();
        selected = (selected + list.length + (event.key === 'ArrowDown' ? 1 : -1)) % list.length;
        drawResults();
        results.children[selected].scrollIntoView({block:'nearest'});
      }
    };
    toggle.onclick = () => setMenu(menu.hidden);
    tools.onpointerenter = () => {
      clearTimeout(hoverTimer);
      hoverTimer = setTimeout(() => setMenu(true), 150);
    };
    tools.onpointerleave = () => {
      clearTimeout(hoverTimer);
      hoverTimer = setTimeout(() => { if (!menu.contains(document.activeElement)) setMenu(false); }, 280);
    };
    tools.onfocusout = event => { if (!tools.contains(event.relatedTarget)) setMenu(false); };
    document.addEventListener('pointerdown', event => { if (!tools.contains(event.target)) setMenu(false); });
    document.addEventListener('keydown', event => {
      if (!rail.offsetWidth || event.defaultPrevented || event.isComposing) return;
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        if (document.querySelector('dialog[open], [aria-modal="true"]:not([hidden])')?.getClientRects().length) return;
        event.preventDefault();
        finder.click();
      } else if (event.key === 'Escape' && !menu.hidden) {
        setMenu(false);
        toggle.focus();
      } else if (event.key === '[' && !event.target.closest('input,textarea,select,[contenteditable="true"],dialog')) {
        event.preventDefault();
        setMenu(menu.hidden);
        toggle.focus();
      }
    });
    sidebar.after(rail);
    document.body.append(search);
    sync();
    new MutationObserver(sync).observe(sidebar, {attributes:true, subtree:true, childList:true, characterData:true});
    document.documentElement.classList.add('qc-rail-ready');
    window.addEventListener('resize', () => {
      if (!rail.offsetWidth) {
        setMenu(false);
        if (search.open) search.close();
      }
    });
  }
  document.addEventListener('DOMContentLoaded', async function () {
    if (!window.__QC_NEXUS) return;
    // A title can be returned safely without building HTML from account data.
    document.title = 'QC 验货工作台';
    var systemMenu = document.getElementById('sysSwitch');
    if (systemMenu) systemMenu.remove();

    await window.__QC_BOOTSTRAP;
    if (window.__QC_BACKEND_OK !== true) return;
    mountNavigationRail();
    var reference = window.__QC_REFERENCE_DATA || { count: 0 };
    var banner = document.getElementById('qcReferenceBanner');
    if (banner && reference.count) {
      banner.hidden = false;
      banner.textContent = '模板参考：' + reference.count + ' 条记录源自东莞兴信原库（含模拟数据），不属于本厂。当前统计和报表包含参考数据；正式使用前可在数据导入页清除未修改的参考记录。';
    }
  });
})();

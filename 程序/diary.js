/* 网页这边出的错交给程序记进 日志.txt（diary.py）。只发给这台电脑上的涂装管家自己，不上网。
   DIARY(哪一种, 说什么, 详细)。给 AI 用的工具在后台开看车页时（网址里有 job=）不发：那边把收到的任何东西都当成画好了。 */
(() => {
  if (/[?&]job=/.test(location.search)) { const no = window.DIARY = () => {}; no.err = no; return; }
  const seen = new Map(); let n = 0;
  const post = o => {
    const body = JSON.stringify({ at: location.pathname + location.search, ...o });
    try { fetch('/api/oops', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body, keepalive: true }).catch(() => {}); } catch { }
  };
  const DIARY = window.DIARY = (kind, text, more = '') => {
    text = String(text ?? '').slice(0, 1000); more = String(more ?? '').slice(0, 4000);
    if (kind === '出错') {                          // 一样的只发一次；一直在出错的页面最多发 40 条
      const k = text + more; if (seen.has(k) || n >= 40) return; seen.set(k, 1); n++;
    }
    post({ kind, text, more });
  };
  /** 接住了的错（页面上已经说了一句的），把来龙去脉也记下来 */
  DIARY.err = (what, e) => DIARY('出错', `${what}：${e?.message ?? e}`, e?.stack || '');
  addEventListener('error', e => {
    if (e.target && e.target !== window) { if (/^(SCRIPT|LINK)$/.test(e.target.tagName)) DIARY('出错', `没加载到 ${e.target.src || e.target.href}`); return; }      // 小图没有的有自己的说法，不算出错
    DIARY('出错', e.message, e.error?.stack || `${e.filename}:${e.lineno}:${e.colno}`);
  }, true);
  addEventListener('unhandledrejection', e => DIARY.err('没接住的', e.reason));
  if (parent !== window) return;                    // 嵌在改图页、一套套拍小图里的看车画面，不用说打开和离开
  addEventListener('pagehide', () => post({ kind: '离开' }));
  const v = navigator.userAgentData?.brands?.map(b => `${b.brand} ${b.version}`).filter(b => !/not/i.test(b)).join('、') || navigator.userAgent;
  addEventListener('pageshow', () => post({ kind: '打开', text: `${innerWidth}×${innerHeight}，${v}` }));
})();

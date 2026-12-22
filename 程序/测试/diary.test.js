// diary.js（网页这边的日志）的测试：node --test 测试/diary.test.js。不开浏览器，假的 window
const test = require('node:test'), eq = require('node:assert').deepStrictEqual, ok = require('node:assert').ok, fs = require('fs'), vm = require('vm'), path = require('path'), APP = path.join(__dirname, '..');
const SRC = fs.readFileSync(path.join(APP, 'diary.js'), 'utf8');
function page(search = '?id=a', top = true) {
  const on = {}, sent = [], w = { location: { pathname: '/look', search }, navigator: { userAgent: 'Edge 159' }, innerWidth: 800, innerHeight: 600, JSON, Map, String, addEventListener: (k, f) => (on[k] ||= []).push(f), fetch: (u, o) => { sent.push({ u, o, ...JSON.parse(o.body) }); return Promise.reject(Error('断了')); } };
  w.window = w; w.parent = top ? w : {};
  const win = vm.runInNewContext(SRC + ';window', w);          // node 里 window 拿到的不是 w 本身
  return { w, win, sent, fire: (k, e = {}) => (on[k] || []).forEach(f => f(e)) };
}
test('没接住的错带着哪一行发出去，一样的只发一次', () => {
  const p = page(), e = Error('坏了');
  for (let i = 0; i < 3; i++) p.fire('error', { target: p.win, message: 'Uncaught 坏了', error: e });
  p.fire('unhandledrejection', { reason: Error('没人接') }); p.fire('unhandledrejection', { reason: undefined });
  eq(p.sent.map(s => s.text), ['Uncaught 坏了', '没接住的：没人接', '没接住的：undefined']);
  ok(p.sent[0].more.includes('diary.test.js') && p.sent[0].u === '/api/oops' && p.sent[0].at === '/look?id=a' && p.sent[0].o.keepalive);
});
test('没有小图不算出错，没加载到程序算', () => {
  const p = page();
  p.fire('error', { target: { tagName: 'IMG', src: 'a.png' } }); eq(p.sent.length, 0);
  p.fire('error', { target: { tagName: 'SCRIPT', src: '/stick.js' } }); ok(p.sent[0].text.includes('/stick.js'));
});
test('一直在出错的页面最多发 40 条，太长的截短', () => {
  const p = page();
  for (let i = 0; i < 200; i++) p.w.DIARY.err('画', Error(i + 'x'.repeat(9000)));
  eq(p.sent.length, 40); ok(p.sent[0].text.length === 1000 && p.sent[0].more.length === 4000);
});
test('打开、离开只有整页的才说；嵌在里面的只说出错', () => {
  const p = page(), q = page('?id=a&dock=1', false);
  for (const x of [p, q]) { x.fire('pageshow'); x.fire('pagehide'); x.w.DIARY.err('画', Error('y')); }
  eq(p.sent.map(s => s.kind), ['打开', '离开', '出错']); eq(q.sent.map(s => s.kind), ['出错']);
});
test('给 AI 用的打开方式（job=）什么都不发，也不会因为叫 DIARY 出错', () => {
  const p = page('?id=x&job=1');
  p.w.DIARY('显卡', 'x'); p.w.DIARY.err('看不了车', Error('x')); p.fire('error', { target: p.win, message: 'x' }); p.fire('pageshow');
  eq(p.sent.length, 0);
});
test('三个网页里的程序都没有写错', () => {
  for (const f of ['page.html', '改图/edit.html', '预览/look.html']) for (const m of fs.readFileSync(path.join(APP, f), 'utf8').matchAll(/<script>([\s\S]*?)<\/script>/g)) new vm.Script(m[1], { filename: f });
});

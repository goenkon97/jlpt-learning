// 第 1 步：列出日语站所有"能发音"的文字 → ja_texts.json
// 原理：在无头浏览器里打开 index.html，把朗读函数 speakJa 换成"收集器"，
//       再用页面自己的 say / sayEx / kana 把所有数据跑一遍（和点 ▶ 时交给朗读的文字完全一样）；
//       动词变形页直接点页面上的按钮。
// 用法：npm i playwright vue@3.4.21 && npx playwright install chromium
//       node list_texts.js        （在 audio 文件夹里运行）
const path = require('path');
const HERE = __dirname;
const { chromium } = require('playwright');
const fs = require('fs');

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(e.message));
  await p.route('**/vue*.js', x => x.fulfill({ path: require.resolve('vue/dist/vue.global.prod.js') }));
  await p.route(/^https?:\/\/(?!cdnjs)/, x => x.abort());           // 不访问外网（后端、字体等）
  await p.goto('file://' + path.join(HERE, '..', 'index.html') + '#/');
  await p.waitForTimeout(1500);

  // 1. 数据驱动：词汇、例句、语法、同义词、文章
  const n1 = await p.evaluate(() => {
    window.__SAID = new Map();               // key = 网站实际交给 speakJa 的文字；value = 带汉字的原文（漢字(かな) 标记）
    window.__SRC = null;
    window.speakJa = t => { if (!window.__SAID.has(t) || (window.__SRC && !window.__SAID.get(t))) window.__SAID.set(t, window.__SRC); window.__SRC = null; };                      // 所有朗读都经过 speakJa
    const vm = [...document.querySelectorAll('*')].find(e => e.__vue_app__).__vue_app__._container._vnode.component.proxy;
    const say = (t, mk) => { window.__SRC = mk || null; vm.say(t); };
    const sayEx = t => { window.__SRC = t; vm.sayEx(t); };
    const wmk = w => (w.k && w.r && w.k !== w.r) ? w.k + '(' + w.r + ')' : null;   // 单词：漢字(かな)
    // N2 / N3 词汇
    for (const list of [vm.n2vocab, vm.n3vocab]) for (const w of list) {
      say(w.r || w.k, wmk(w));
      if (w.r) say(w.r, wmk(w));
      if (w.ex) sayEx(w.ex);
      if (w.ex2) sayEx(w.ex2);
    }
    // 语法：文型、例句、相近语法（文型 + 它的例句）
    for (const g of vm.grammar) {
      sayEx(g.p.replace(/〜/g, '').replace(/[／/]/g, '、'));
      (g.ex || []).forEach(e => sayEx(e[0]));
      for (const s of (g.sim || [])) {
        window.__SRC = s; vm.pickSim(g, s);
        vm.gEx(g).forEach(e => sayEx(e[0]));
      }
      vm.simSel[g.p] = null;
    }
    // 同义词：每个词 + 例句
    for (const grp of vm.synonyms) for (const w of grp.words) {
      say(w.r || w.k, wmk(w));
      if (w.ex) sayEx(w.ex);
    }
    // 文章：重点词汇（读音 + 例句）、N2 词汇（读音）、本文语法（文型 + 两个例句）
    for (const a of vm.articles) {
      (a.paras || []).forEach(pa => sayEx(pa.jp));                  // 文章每一段（翻译行里的「朗读这一段」）
      (a.vocab || []).forEach(v => { say(v[1], v[0] !== v[1] ? v[0] + '(' + v[1] + ')' : null); if (v[3]) sayEx(v[3]); });
      (a.n2 || []).forEach(w => say(w[1], w[0] !== w[1] ? w[0] + '(' + w[1] + ')' : null));
      (a.grammar || []).forEach(g => { sayEx(g[0].replace(/〜/g, '')); [2, 4].forEach(k => g[k] && sayEx(g[k])); });
    }
    return window.__SAID.size;
  });
  console.log('数据部分', n1);

  // 2. 动词变形页：直接点页面上的按钮（规则页 + 每个动词的查变形）
  await p.evaluate(() => { location.hash = '#/verb'; });
  await p.waitForTimeout(800);
  const n2 = await p.evaluate(async () => {
    const tick = () => new Promise(r => setTimeout(r, 0));
    const comp = (() => {                                            // 找到 verb-page 组件实例
      const walk = v => { if (!v) return null; if (v.component) { if (v.component.type && v.component.type.template && v.component.type.template.includes('class="vb"')) return v.component.proxy; const r = walk(v.component.subTree); if (r) return r; } if (Array.isArray(v.children)) for (const c of v.children) { const r = walk(c); if (r) return r; } return null; };
      return walk([...document.querySelectorAll('*')].find(e => e.__vue_app__).__vue_app__._container._vnode);
    })();
    comp.kana = mk => { window.__SRC = mk; return vbKana(mk); };
    const oldSay = comp.say; comp.say = t => { speakJa(t); };
    const clickAll = sel => document.querySelectorAll('.vb ' + sel).forEach(b => b.click());
    for (const t of comp.tabs.map(x => x[0])) {
      comp.setTab(t); await tick(); await tick();
      clickAll('.play'); clickAll('.vb-exc button'); clickAll('.vb-ends button');
      const picks = [...document.querySelectorAll('.vb .vb-pick button')];
      for (let i = 0; i < picks.length; i++) {                         // 每个五段行：点一下，再读这一行的例子
        document.querySelectorAll('.vb .vb-pick button')[i].click(); await tick(); await tick();
        clickAll('.vb-dex .play');
      }
      if (t === 'look') for (const v of VB_LIST) {                    // 查变形：每个内置动词的所有变形
        window.__SRC = vbAlign(v.w, v.r); comp.pickV(v); await tick(); await tick();
        clickAll('.play');
      }
    }
    return window.__SAID.size;
  });
  console.log('加上动词页', n2);

  const all = await p.evaluate(() => [...window.__SAID].filter(([t]) => t && t.trim()).map(([t, mk]) => mk ? [t, mk] : [t]));
  fs.writeFileSync(path.join(HERE, 'ja_texts.json'), JSON.stringify(all, null, 0));
  console.log('共', all.length, '条；示例：', all.slice(0, 5), all.slice(-5));
  console.log('错误', errs);
  await b.close();
})();

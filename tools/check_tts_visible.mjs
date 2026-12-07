// 从阅读窗口 TTS 模块里取出真实源码的 _firstVisibleBlockIndex 做边界验证
// 用法: node tools/check_tts_visible.mjs
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(__dirname, '..', 'src', 'web', 'static', 'js', 'reader', 'reader-tts.js'), 'utf8');

const m = src.match(/function _firstVisibleBlockIndex\(blocks\) \{[\s\S]*?\n        \}/);
if (!m) {
  console.error('未找到 _firstVisibleBlockIndex，可能被改名了');
  process.exit(1);
}

const fn = new Function('window', 'document', `${m[0]}; return _firstVisibleBlockIndex;`);

const mk = (rects, innerHeight = 800) => {
  const win = { innerHeight };
  const doc = { documentElement: { clientHeight: innerHeight } };
  const blocks = rects.map(([top, bottom]) => ({
    el: { getBoundingClientRect: () => ({ top, bottom }) },
  }));
  return { run: fn(win, doc), blocks };
};

const cases = [
  ['空列表 → 0', [], 0],
  ['全部在视口下方 → 0', [[900, 1000], [1050, 1150]], 0],
  ['首段已滚出，取锚线所在的下一段', [[-500, -400], [20, 120], [200, 300]], 2],
  ['锚点 120 内仍在视口 → 该段', [[-50, 130], [200, 300]], 0],
  ['滑过锚点 → 下一段', [[-50, 60], [80, 200]], 1],
  ['整章都滚过、末段仍可见 → 末段', [[-900, -800], [-300, 760]], 1],
  ['视口较小时锚点按比例收敛', [[60, 100], [200, 300]], 0],
  ['可见段都很窄时退回第一个可见段', [[-500, -400], [10, 60], [900, 1000]], 1],
];

let fail = 0;
for (const [name, rects, expect] of cases) {
  const small = name.includes('视口较小');
  const { run, blocks } = mk(rects, small ? 200 : 800);
  const got = run(blocks);
  const ok = got === expect;
  if (!ok) fail++;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}  got=${got} expect=${expect}`);
}

console.log(fail === 0 ? '\n全部通过' : `\n${fail} 个用例失败`);
process.exit(fail === 0 ? 0 : 1);

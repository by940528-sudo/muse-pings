// 计数器分套校验（counter.ts）：
// 一、身份标记优先：带 counter 的窗恒按标记分套，哪怕相位已
//     漂过旧固定分钟线（a 起始 :12、b 起始 :33 也不混）。
// 二、旧窗相位聚类：无标记时按相位连续性分两套，覆盖截图
//     场景（a :33 / b :12 交错）、历史相位（a :51 / b :30）、
//     以及两套相位一起漂移跨过 30 分线的全过程。
// 三、混合：部分窗带标记时标记锚定套名，无标记窗按连续性入套。
// 运行（空间根目录）：bun server/tests/counter.test.ts
// 任一断言失败即以非零码退出。

import {
  assignCounters,
  windowsForCounter,
  type Counter,
  type CounterWindow,
} from "../src/counter";

const HOUR = 3600;
const MIN = 60;
// 整点基准（epoch 秒）；窗起始 = BASE + 小时偏移 + 分钟相位。
const BASE = 1797800000 - (1797800000 % HOUR);

function win(
  hour: number,
  startMinute: number,
  counter?: Counter | null,
): CounterWindow & { tag: string } {
  const start = BASE + hour * HOUR + startMinute * MIN;
  return {
    start,
    resetAt: start + HOUR,
    counter: counter ?? null,
    tag: `${hour}@${startMinute}`,
  };
}

let failures = 0;
function check(name: string, cond: boolean, detail = "") {
  if (cond) {
    console.log(`ok - ${name}`);
  } else {
    failures += 1;
    console.error(`FAIL - ${name}${detail ? ` (${detail})` : ""}`);
  }
}

function tags(windows: Array<{ tag: string }>): string {
  return windows.map((w) => w.tag).join(",");
}

// (a) 身份优先于相位：a 已漂到 :12、b 漂到 :33，旧分钟线
// 会把两套完全对调，标记分套不混。
{
  const ws = [
    win(0, 12, "a"), win(0, 33, "b"),
    win(1, 12, "a"), win(1, 33, "b"),
    win(2, 12, "a"), win(2, 33, "b"),
  ];
  check(
    "(a) 标记分套不看分钟线",
    tags(windowsForCounter(ws, "a")) === "0@12,1@12,2@12" &&
      tags(windowsForCounter(ws, "b")) === "0@33,1@33,2@33",
    `a=${tags(windowsForCounter(ws, "a"))} b=${tags(windowsForCounter(ws, "b"))}`,
  );
}

// (b) 截图场景无标记版：a :33、b :12 交错（旧线把 :12 判 b
// 恰好对、:33 判 a 恰好对，但只要再漂几分钟就混）；聚类按
// 连续性分，套名由历史相位锚定（:33 近 a 锚 :38）。
{
  const ws = [
    win(0, 12), win(0, 33),
    win(1, 12), win(1, 33),
    win(2, 12), win(2, 33),
    win(3, 12), win(3, 33),
  ];
  check(
    "(b) :12/:33 交错聚类分套",
    tags(windowsForCounter(ws, "a")) === "0@33,1@33,2@33,3@33" &&
      tags(windowsForCounter(ws, "b")) === "0@12,1@12,2@12,3@12",
    `a=${tags(windowsForCounter(ws, "a"))} b=${tags(windowsForCounter(ws, "b"))}`,
  );
}

// (c) 历史相位 a :51 / b :30：b 恰在旧线上（>=30 判 a 全混），
// 聚类仍分开。
{
  const ws = [
    win(0, 30), win(0, 51),
    win(1, 30), win(1, 51),
    win(2, 30), win(2, 51),
  ];
  const a = windowsForCounter(ws, "a");
  const b = windowsForCounter(ws, "b");
  check(
    "(c) :51/:30 聚类分套不混",
    a.length === 3 && b.length === 3 &&
      a.every((w) => w.tag.endsWith("@51")) &&
      b.every((w) => w.tag.endsWith("@30")),
    `a=${tags(a)} b=${tags(b)}`,
  );
}

// (d) 相位同向漂移跨线：a :38→:52、b :18→:32（逐窗 +2 分
// 钟），b 中途跨过旧 30 分线——旧线自此把 b 的新窗全混进 a；
// 连续性聚类全程不串套。首窗标记锚定套名。
{
  const ws: Array<CounterWindow & { tag: string }> = [];
  for (let h = 0; h < 8; h++) {
    ws.push({ ...win(h, 38 + 2 * h, h === 0 ? "a" : null), tag: `a${h}` });
    ws.push({ ...win(h, 18 + 2 * h, h === 0 ? "b" : null), tag: `b${h}` });
  }
  const assigned = assignCounters(ws);
  check(
    "(d) 同向漂移跨 30 分线不串套",
    ws.every((w) => assigned.get(w) === w.tag[0]),
    ws.map((w) => `${w.tag}->${assigned.get(w)}`).join(" "),
  );
}

// (d2) 相位漂移跨整点：a :52→:06、b :32→:46，a 的起始分钟
// 从 50 多跳到个位数，旧线把 a 新窗全判 b；聚类不串。
{
  const ws: Array<CounterWindow & { tag: string }> = [];
  for (let h = 0; h < 8; h++) {
    const aTotal = 52 + 2 * h;
    ws.push({
      ...win(h + Math.floor(aTotal / 60), aTotal % 60, h === 0 ? "a" : null),
      tag: `a${h}`,
    });
    ws.push({ ...win(h, 32 + 2 * h, h === 0 ? "b" : null), tag: `b${h}` });
  }
  const assigned = assignCounters(ws);
  check(
    "(d2) 漂移跨整点不串套",
    ws.every((w) => assigned.get(w) === w.tag[0]),
    ws.map((w) => `${w.tag}->${assigned.get(w)}`).join(" "),
  );
}

// (e) 混合：只有最新窗带标记（新采集），历史旧窗无标记；
// 标记锚定套名，旧窗按连续性归位。
{
  const ws = [
    win(0, 12), win(0, 33),
    win(1, 12), win(1, 33),
    win(2, 12, "b"), win(2, 33, "a"),
  ];
  check(
    "(e) 标记锚定+旧窗连续性归位",
    tags(windowsForCounter(ws, "a")) === "0@33,1@33,2@33" &&
      tags(windowsForCounter(ws, "b")) === "0@12,1@12,2@12",
    `a=${tags(windowsForCounter(ws, "a"))} b=${tags(windowsForCounter(ws, "b"))}`,
  );
}

// (f) 单套/空集不崩：只有 a 的窗时 b 为空。
{
  const ws = [win(0, 38, "a"), win(1, 38, "a")];
  check(
    "(f) 单套与空集",
    windowsForCounter(ws, "a").length === 2 &&
      windowsForCounter(ws, "b").length === 0 &&
      windowsForCounter([], "a").length === 0,
  );
}

if (failures > 0) {
  console.error(`${failures} 项断言失败`);
  process.exit(1);
}
console.log("全部断言通过");

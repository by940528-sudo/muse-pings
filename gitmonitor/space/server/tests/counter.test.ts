import {
  selectCounterWindows,
  type Counter,
  type CounterWindow,
} from "../src/counter";
const HOUR = 3600;
const MIN = 60;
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
{
  const ws = [
    win(0, 12, "a"), win(0, 33, "b"),
    win(1, 12, "a"), win(1, 33, "b"),
    win(2, 12, "a"), win(2, 33, "b"),
  ];
  check(
    "(a) 标记分套不看分钟线",
    tags(selectCounterWindows(ws, "a").windows) === "0@12,1@12,2@12" &&
      tags(selectCounterWindows(ws, "b").windows) === "0@33,1@33,2@33",
  );
}
{
  const ws = [
    win(0, 12), win(0, 33, "a"),
    win(1, 12, "b"), win(1, 33),
    win(2, 33, "a"),
  ];
  const a = selectCounterWindows(ws, "a");
  const b = selectCounterWindows(ws, "b");
  check(
    "(b) 无标记窗隔离计数",
    tags(a.windows) === "0@33,2@33" &&
      tags(b.windows) === "1@12" &&
      tags(a.unmarked) === "0@12,1@33" &&
      tags(b.unmarked) === "0@12,1@33",
    `a=${tags(a.windows)} b=${tags(b.windows)} unmarked=${tags(a.unmarked)}`,
  );
}
{
  const ws = [win(0, 12), win(0, 33), win(1, 12), win(1, 33)];
  check(
    "(c) 全无标记不编套",
    selectCounterWindows(ws, "a").windows.length === 0 &&
      selectCounterWindows(ws, "b").windows.length === 0 &&
      selectCounterWindows(ws, "a").unmarked.length === 4,
  );
}
{
  const ws = [win(0, 38, "a"), win(1, 38, "a")];
  check(
    "(d) 单套与空集",
    selectCounterWindows(ws, "a").windows.length === 2 &&
      selectCounterWindows(ws, "b").windows.length === 0 &&
      selectCounterWindows([], "a").windows.length === 0 &&
      selectCounterWindows([], "a").unmarked.length === 0,
  );
}
if (failures > 0) {
  console.error(`${failures} 项断言失败`);
  process.exit(1);
}
console.log("全部断言通过");

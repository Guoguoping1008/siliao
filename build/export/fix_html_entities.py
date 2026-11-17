#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修复语料树里的 HTML 实体残留 —— OCR 把 `<` 转义成 `&lt;` 后没反转义。

## 问题

OCR 输出 HTML 表格时把字面 `<` 和标签 `<sup>` 都转义了:

    <td>辅酶Q10渣&lt;sup&gt;4e&lt;/sup&gt;</td>     ← 应该是 <sup>4e</sup>
    m/z&lt;200 时，其绝对偏差应&lt;1 mDa         ← 应该是 m/z<200

后果:
  1. 用户看到的正文带 `&lt;` 原始标记
  2. **带符号的查询匹配不上** —— 搜 `m/z<200` 命中不了 `m/z&lt;200`
  3. 上标标签彻底不可读

## 为什么改语料树而不是只改 D1

D1 是灌库产物,`ingest_minimax.py` 会从 `minimax/` 重新灌。
只改 D1 的话,下次重灌就把错误带回来了 —— 实测这批文件有 8 个,
涉及 14 条条文(D1 里)。

## ⚠️ 为什么用「按标签逐个反转义」而不是 html.unescape 全量

`html.unescape` 会把**所有** HTML 实体都解码,包括正文里**本就该保留**
的 `&amp;`(表示字面的 & 符号)和 `&nbsp;`。
更危险的是:如果正文里有 `&lt;td&gt;` 这种(转义过的整段标签),
全量 unescape 会把它变成 `<td>` —— 凭空多出一层标签,破坏表格结构。

所以这里只反转义**这几个确切的**实体:
  &lt; → <    &gt; → >    &amp; → &
并且**逐标签配对校验**:反转义后 `<table>/<tr>/<td>/<th>` 的开闭数量必须不变,
否则回滚这一条。

## 用法

  python build/export/fix_html_entities.py --dry-run
  python build/export/fix_html_entities.py --apply
"""
from __future__ import annotations

import argparse
import html
import io
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent.parent
MINIMAX = ROOT / "minimax"

# 只反转义这三个 —— 它们是 OCR 转义 HTML 标签/符号留下的
ENTITIES = {"&lt;": "<", "&gt;": ">", "&amp;": "&"}

# 结构完整性校验:反转义前后这些标签的开闭数量必须一致
STRUCT_TAGS = ["<table", "</table>", "<tr", "</tr>", "<td", "</td>",
               "<th", "</th>", "<thead", "</thead>", "<tbody", "</tbody>"]


def count_tags(s: str) -> dict:
    return {t: s.count(t) for t in STRUCT_TAGS}


def fix_text(s: str) -> str:
    """反转义指定的三个实体。"""
    for ent, ch in ENTITIES.items():
        s = s.replace(ent, ch)
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and not args.apply:
        print("[ERROR] 必须指定 --dry-run 或 --apply")
        return 2

    files = []
    for p in MINIMAX.rglob("*.md"):
        try:
            txt = p.read_text(encoding="utf-8")
        except Exception:
            continue
        if any(e in txt for e in ENTITIES):
            files.append((p, txt))

    print(f"[scan] {len(files)} 个文件含 HTML 实体残留")

    total_before = total_after = 0
    total_hits = 0
    changed = []
    skipped = []

    for p, txt in files:
        n_hits = sum(txt.count(e) for e in ENTITIES)
        fixed = fix_text(txt)

        # 结构校验:标签开闭数量必须一致
        before, after = count_tags(txt), count_tags(fixed)
        bad = [t for t in STRUCT_TAGS if before[t] != after[t]]
        if bad:
            skipped.append((p, bad))
            print(f"[SKIP] {p.relative_to(ROOT)} — 标签数变化 {bad},不动")
            continue

        # 校验:反转义后不能再有残留
        leftover = sum(fixed.count(e) for e in ENTITIES)
        total_before += len(txt)
        total_after += len(fixed)
        total_hits += n_hits
        changed.append((p, txt, fixed, n_hits))
        print(f"[FIX ] {p.relative_to(ROOT)}  {n_hits} 处  {len(txt)} -> {len(fixed)} 字符"
              + (f"  残留 {leftover}" if leftover else ""))

    print()
    print(f"[汇总] {len(changed)} 个文件将修改 · {total_hits} 处实体")
    print(f"       总字符 {total_before} -> {total_after} (差 {total_after - total_before})")
    if skipped:
        print(f"[跳过] {len(skipped)} 个文件因结构校验未通过")

    if args.dry_run:
        print("\n[DRY-RUN] 未写入")
        return 0

    for p, old, new, n in changed:
        p.write_text(new, encoding="utf-8")
    print(f"\n[OK] 已写入 {len(changed)} 个文件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

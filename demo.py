#!/usr/bin/env python3
"""演示脚本：完整走一遍题目要求的业务场景（真实 HTTP 调用）。

场景：
  1) 甲印把第 4 拍拆出 4a、4b，教师只给 4b 签排练页签；
  2) 乙印（同父谱另一分支）把原第 3、4 拍合印作第 7 标记，
     换领只能在第 7 标记下使用属于 4b 的排练口令；
  3) 乙印分支再加入一个也叫 4b 的新拍，换领结果仍只包括原 4b；
  4) 原印本的页签、旧印次与换领回件均可按原号只读回看。
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pointwise.localclient import ServerProc, call


def show(title, obj):
    print(f"\n--- {title} ---")
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def must(cond, msg, obj=None):
    if not cond:
        print(f"\n演示断言失败：{msg}")
        if obj is not None:
            print(json.dumps(obj, ensure_ascii=False, indent=2))
        raise SystemExit(1)


def post(port, path, body, title):
    st, obj = call(port, "POST", path, body)
    show(f"{title}  [POST {path} -> {st}]", obj)
    must(st == 201, f"{title} 应返回 201，实际 {st}", obj)
    return obj


def main():
    print("启动本机服务进程（随机端口）……")
    with ServerProc() as srv:
        port = srv.port
        print(f"服务就绪：http://127.0.0.1:{port}/api")

        print("\n========== 第 1 步：建立乐谱族（同父谱） ==========")
        fam = post(port, "/api/families", {
            "name": "合唱示例曲",
            "beats": [{"label": str(i)} for i in range(1, 6)]},
            "父谱登记初始拍点 1..5")
        fid = fam["family_id"]
        b1, b2, b3, b4, b5 = fam["beat_order"]

        print("\n========== 第 2 步：勘误拆分第 4 拍为 4a、4b ==========")
        split = post(port, f"/api/families/{fid}/splits", {
            "beat_id": b4,
            "parts": [{"label": "4a", "cue": "4a 处换气"},
                      {"label": "4b", "cue": "4b 轻声进入，看指挥"}]},
            "第 4 拍拆出 4a、4b（子拍记录同源链）")
        b4a = split["parts"][0]["beat_id"]
        b4b = split["parts"][1]["beat_id"]

        print("\n========== 第 3 步：登记甲印（拆印 4a/4b，登记即冻结） ==========")
        jia = post(port, "/api/printings", {
            "family_id": fid, "name": "甲印",
            "marks": [
                {"label": "1", "page": 1, "beat_no": "1", "covers": [b1]},
                {"label": "2", "page": 1, "beat_no": "2", "covers": [b2]},
                {"label": "3", "page": 1, "beat_no": "3", "covers": [b3]},
                {"label": "4a", "page": 1, "beat_no": "4a", "covers": [b4a]},
                {"label": "4b", "page": 1, "beat_no": "4b", "covers": [b4b]},
                {"label": "5", "page": 1, "beat_no": "5", "covers": [b5]},
            ]}, "甲印：第 4 拍以子拍 4a、4b 分印")
        pr_jia = jia["printing_id"]

        print("\n========== 第 4 步：教师只给 4b 签发排练页签 ==========")
        tab = post(port, "/api/tabs", {
            "printing_id": pr_jia,
            "entries": [{"beat_id": b4b}],
            "note": "低声部 4b 进入练习"}, "页签只覆盖 4b（追随其拍点身份）")
        t1 = tab["tab_id"]
        must(tab["beat_ids"] == [b4b], "页签应只含 4b", tab)

        print("\n========== 第 5 步：登记乙印（同父谱另一分支，3、4 合印为第 7 标记） ==========")
        yi = post(port, "/api/printings", {
            "family_id": fid, "name": "乙印",
            "marks": [
                {"label": "1", "page": 1, "beat_no": "1", "covers": [b1]},
                {"label": "2", "page": 1, "beat_no": "2", "covers": [b2]},
                {"label": "7", "page": 1, "beat_no": "7", "covers": [b3, b4]},
                {"label": "5", "page": 1, "beat_no": "5", "covers": [b5]},
            ]}, "乙印：原第 3、4 拍合印作第 7 标记")
        pr_yi = yi["printing_id"]

        print("\n========== 第 6 步：页签换领到乙印 ==========")
        ex1 = post(port, f"/api/tabs/{t1}/exchanges",
                   {"target_printing_id": pr_yi}, "换领回件")
        g = ex1["groups"][0]
        must(len(ex1["groups"]) == 1 and g["mark_label"] == "7",
             "换领应落在第 7 标记", ex1)
        must(g["partial"] is True, "第 7 标记为合印标记，应注明部分交付", ex1)
        must(g["usable_cues"] == ["4b 轻声进入，看指挥"],
             "第 7 标记下只能使用属于 4b 的排练口令", ex1)
        must({b["label"] for b in g["outside_beats"]} == {"3", "4a"},
             "页签外拍点应为 3、4a", ex1)
        print(f"\n>> 结论：换领到乙印后，第 7 标记（第 {g['page']} 页、"
              f"页内拍号 {g['beat_no']}）下只能使用口令：{g['usable_cues']}；"
              f"该标记还覆盖页签外拍点 "
              f"{[b['label'] for b in g['outside_beats']]}，不能把整个标记交给页签。")

        print("\n========== 第 7 步：乙印分支新增同名 4b 新拍，登记乙二印 ==========")
        newb = post(port, f"/api/families/{fid}/beats",
                    {"label": "4b", "cue": "新 4b 的口令"},
                    "新增一个也叫 4b 的新拍（全新身份）")
        b_new = newb["beat_id"]
        must(b_new != b4b, "同名新拍必须是不同身份", newb)
        yi2 = post(port, "/api/printings", {
            "family_id": fid, "name": "乙二印", "parent_printing_id": pr_yi,
            "marks": [
                {"label": "1", "page": 1, "beat_no": "1", "covers": [b1]},
                {"label": "2", "page": 1, "beat_no": "2", "covers": [b2]},
                {"label": "7", "page": 1, "beat_no": "7", "covers": [b3, b4]},
                {"label": "5", "page": 1, "beat_no": "5", "covers": [b5]},
                {"label": "4b", "page": 2, "beat_no": "1", "covers": [b_new]},
            ]}, "乙二印：保留第 7 标记，另印新增 4b")
        pr_yi2 = yi2["printing_id"]

        ex2 = post(port, f"/api/tabs/{t1}/exchanges",
                   {"target_printing_id": pr_yi2}, "换领到乙二印")
        must(len(ex2["groups"]) == 1
             and [tb["beat_id"] for tb in ex2["groups"][0]["tab_beats"]] == [b4b],
             "换领结果仍只包括原 4b", ex2)
        must(b_new not in json.dumps(ex2, ensure_ascii=False),
             "新增同名拍不得进入换领结果", ex2)
        print("\n>> 结论：即使乙二印里有一个同名的 4b 新拍，"
              "换领结果仍只包括原 4b（身份而非名称）。")

        print("\n========== 第 8 步：按原号只读回看 ==========")
        st, tab_back = call(port, "GET", f"/api/tabs/{t1}")
        show(f"回看原页签 {t1}（GET -> {st}）", tab_back)
        must(st == 200 and tab_back == tab, "原印本页签应原样可读", tab_back)
        st, jia_back = call(port, "GET", f"/api/printings/{pr_jia}")
        show(f"回看旧印次 {pr_jia}（GET -> {st}）", jia_back)
        must(st == 200 and jia_back == jia, "旧印次应原样可读", jia_back)
        st, ex1_back = call(port, "GET", f"/api/exchanges/{ex1['exchange_id']}")
        show(f"回看换领回件 {ex1['exchange_id']}（GET -> {st}）", ex1_back)
        must(st == 200 and ex1_back == ex1, "换领回件应原样可读", ex1_back)
        print("\n>> 结论：原印本的页签、旧印次与换领回件均可按原号只读回看。")

    print("\n演示完成：全部业务断言通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

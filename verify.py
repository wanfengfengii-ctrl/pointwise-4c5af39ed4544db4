#!/usr/bin/env python3
"""校验脚本：启动真实服务进程，对本机 HTTP API 执行业务校验。

任一检查失败即以非零退出码结束；退出零表示列出的检查全部通过。
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pointwise.localclient import ServerProc, call

FAILURES = []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}"
          + ("" if cond else f" :: {json.dumps(detail, ensure_ascii=False)[:400]}"))
    if not cond:
        FAILURES.append(name)


def run_checks(port):
    # ---------- 健康检查 ----------
    st, health = call(port, "GET", "/api/health")
    check("健康检查", st == 200 and health.get("ok") is True, health)

    # ---------- 乐谱族与勘误拆分 ----------
    st, fam = call(port, "POST", "/api/families", {
        "name": "合唱示例曲",
        "beats": [{"label": "1"}, {"label": "2"}, {"label": "3"},
                  {"label": "4"}, {"label": "5"}]})
    check("创建乐谱族", st == 201 and len(fam.get("beats", [])) == 5, fam)
    fid = fam["family_id"]
    b1, b2, b3, b4, b5 = fam["beat_order"]

    st, split = call(port, "POST", f"/api/families/{fid}/splits", {
        "beat_id": b4,
        "parts": [{"label": "4a", "cue": "4a 处换气"},
                  {"label": "4b", "cue": "4b 轻声进入，看指挥"}]})
    check("勘误拆分第 4 拍为 4a/4b",
          st == 201 and len(split.get("parts", [])) == 2, split)
    b4a = split["parts"][0]["beat_id"]
    b4b = split["parts"][1]["beat_id"]
    check("子拍记录同源链 derived_from",
          all(p["derived_from"] == b4 for p in split["parts"]), split)

    # ---------- 登记甲印（拆印 4a/4b），登记即冻结 ----------
    st, jia = call(port, "POST", "/api/printings", {
        "family_id": fid, "name": "甲印",
        "marks": [
            {"label": "1", "page": 1, "beat_no": "1", "covers": [b1]},
            {"label": "2", "page": 1, "beat_no": "2", "covers": [b2]},
            {"label": "3", "page": 1, "beat_no": "3", "covers": [b3]},
            {"label": "4a", "page": 1, "beat_no": "4a", "covers": [b4a]},
            {"label": "4b", "page": 1, "beat_no": "4b", "covers": [b4b]},
            {"label": "5", "page": 1, "beat_no": "5", "covers": [b5]},
        ]})
    check("登记甲印并冻结", st == 201 and jia.get("frozen") is True, jia)
    pr_jia = jia["printing_id"]

    # ---------- 教师只对 4b 签发排练页签 ----------
    st, tab1 = call(port, "POST", "/api/tabs", {
        "printing_id": pr_jia, "entries": [{"beat_id": b4b}]})
    check("签发页签（仅 4b）", st == 201 and tab1.get("beat_ids") == [b4b], tab1)
    check("页签口令来自拍点口令",
          tab1["entries"][0]["cue"] == "4b 轻声进入，看指挥", tab1)
    check("页签快照记录甲印页与页内拍号",
          tab1["entries"][0]["marks"][0]["page"] == 1
          and tab1["entries"][0]["marks"][0]["beat_no"] == "4b", tab1)
    t1 = tab1["tab_id"]

    # ---------- 登记乙印（同父谱另一分支，3、4 合印为第 7 标记） ----------
    st, yi = call(port, "POST", "/api/printings", {
        "family_id": fid, "name": "乙印",
        "marks": [
            {"label": "1", "page": 1, "beat_no": "1", "covers": [b1]},
            {"label": "2", "page": 1, "beat_no": "2", "covers": [b2]},
            {"label": "7", "page": 1, "beat_no": "7", "covers": [b3, b4]},
            {"label": "5", "page": 1, "beat_no": "5", "covers": [b5]},
        ]})
    check("登记乙印（原 3、4 拍合印为第 7 标记）", st == 201, yi)
    pr_yi = yi["printing_id"]

    # ---------- 换领到乙印：第 7 标记下只能用 4b 的口令 ----------
    st, ex1 = call(port, "POST", f"/api/tabs/{t1}/exchanges",
                   {"target_printing_id": pr_yi})
    check("换领到乙印", st == 201, ex1)
    g = ex1["groups"][0] if st == 201 and ex1.get("groups") else {}
    check("换领返回对应的页与页内拍号（第 7 标记）",
          len(ex1.get("groups", [])) == 1
          and g.get("mark_label") == "7" and g.get("page") == 1
          and g.get("beat_no") == "7", ex1)
    check("合印标记注明只能部分交付（partial）", g.get("partial") is True, g)
    check("只能使用属于 4b 的排练口令",
          g.get("usable_cues") == ["4b 轻声进入，看指挥"], g)
    check("页签外拍点单列（3、4a）",
          {b["label"] for b in g.get("outside_beats", [])} == {"3", "4a"}, g)
    check("换领说明禁止整标记交付",
          isinstance(g.get("note"), str) and "不能将整个标记" in g["note"], g)
    check("本例无已删拍点", ex1.get("deleted_beats") == [], ex1)
    check("跨分支信息完整",
          ex1.get("source_branch") == [pr_jia]
          and ex1.get("target_branch") == [pr_yi]
          and ex1.get("cross_branch") is True, ex1)

    # ---------- 乙印分支新增同名 4b 新拍，登记乙二印 ----------
    st, newb = call(port, "POST", f"/api/families/{fid}/beats",
                    {"label": "4b", "cue": "新 4b 的口令"})
    check("分支上新增同名拍 4b", st == 201, newb)
    b_new = newb["beat_id"]
    check("同名拍身份不同", b_new != b4b, newb)

    st, yi2 = call(port, "POST", "/api/printings", {
        "family_id": fid, "name": "乙二印", "parent_printing_id": pr_yi,
        "marks": [
            {"label": "1", "page": 1, "beat_no": "1", "covers": [b1]},
            {"label": "2", "page": 1, "beat_no": "2", "covers": [b2]},
            {"label": "7", "page": 1, "beat_no": "7", "covers": [b3, b4]},
            {"label": "5", "page": 1, "beat_no": "5", "covers": [b5]},
            {"label": "4b", "page": 2, "beat_no": "1", "covers": [b_new]},
        ]})
    check("登记乙二印（含新增同名 4b）", st == 201, yi2)
    pr_yi2 = yi2["printing_id"]

    st, ex2 = call(port, "POST", f"/api/tabs/{t1}/exchanges",
                   {"target_printing_id": pr_yi2})
    check("换领到乙二印", st == 201, ex2)
    check("换领结果仍只包括原 4b",
          len(ex2.get("groups", [])) == 1
          and [tb["beat_id"] for tb in ex2["groups"][0]["tab_beats"]] == [b4b],
          ex2)
    check("新增同名拍不进入旧页签换领结果",
          b_new not in json.dumps(ex2, ensure_ascii=False), ex2)
    check("分支路径展示跨分支换领",
          ex2.get("target_branch") == [pr_yi, pr_yi2], ex2)

    # ---------- 丙印删去第 4 拍一脉：已删拍点单列 ----------
    st, bing = call(port, "POST", "/api/printings", {
        "family_id": fid, "name": "丙印",
        "marks": [
            {"label": "1", "page": 1, "beat_no": "1", "covers": [b1]},
            {"label": "2", "page": 1, "beat_no": "2", "covers": [b2]},
            {"label": "3", "page": 1, "beat_no": "3", "covers": [b3]},
            {"label": "5", "page": 1, "beat_no": "5", "covers": [b5]},
        ]})
    check("登记丙印（删去第 4 拍一脉）", st == 201, bing)
    pr_bing = bing["printing_id"]

    st, tab2 = call(port, "POST", "/api/tabs", {
        "printing_id": pr_jia,
        "entries": [{"beat_id": b3, "cue": "3 处看指挥"},
                    {"beat_id": b4a},
                    {"beat_id": b4b}]})
    check("签发连续三拍页签（3、4a、4b）", st == 201, tab2)
    t2 = tab2["tab_id"]
    st, ex3 = call(port, "POST", f"/api/tabs/{t2}/exchanges",
                   {"target_printing_id": pr_bing})
    check("换领到丙印", st == 201, ex3)
    check("已删拍点单列",
          {d["beat_id"] for d in ex3.get("deleted_beats", [])} == {b4a, b4b}, ex3)
    check("已删拍点保留原排练口令",
          {d["label"]: d["cue"] for d in ex3.get("deleted_beats", [])}
          == {"4a": "4a 处换气", "4b": "4b 轻声进入，看指挥"}, ex3)
    check("存续拍点正常对应（第 3 标记）",
          len(ex3.get("groups", [])) == 1
          and ex3["groups"][0]["mark_label"] == "3"
          and ex3["groups"][0]["partial"] is False, ex3)

    # ---------- 只读回看 ----------
    st, tab1_back = call(port, "GET", f"/api/tabs/{t1}")
    check("原印本页签按原号只读回看", st == 200 and tab1_back == tab1, tab1_back)
    st, ex1_back = call(port, "GET", f"/api/exchanges/{ex1['exchange_id']}")
    check("换领回件按原号只读回看", st == 200 and ex1_back == ex1, ex1_back)
    st, jia_back = call(port, "GET", f"/api/printings/{pr_jia}")
    check("旧印次按原号只读回看", st == 200 and jia_back == jia, jia_back)
    st, _ = call(port, "PUT", f"/api/printings/{pr_jia}", {"name": "篡改"})
    check("印次不可修改（405）", st == 405, st)
    st, _ = call(port, "DELETE", f"/api/tabs/{t1}")
    check("页签不可删除（405）", st == 405, st)

    # ---------- 校验失败分支（均应 4xx） ----------
    st, e = call(port, "POST", "/api/tabs", {
        "printing_id": pr_jia, "entries": [{"beat_id": b1}, {"beat_id": b4b}]})
    check("非连续拍点拒签", st == 400
          and e["error"]["code"] == "not_consecutive", e)

    st, e = call(port, "POST", "/api/tabs", {
        "printing_id": pr_bing, "entries": [{"beat_id": b4a}]})
    check("未印刷拍点拒签", st == 400
          and e["error"]["code"] == "beat_not_printed", e)

    st, e = call(port, "POST", f"/api/tabs/{t1}/exchanges",
                 {"target_printing_id": pr_jia})
    check("不能向原印次换领", st == 400
          and e["error"]["code"] == "same_printing", e)

    st, fam2 = call(port, "POST", "/api/families",
                    {"name": "另一首曲子", "beats": [{"label": "1"}]})
    fid2 = fam2["family_id"]
    st, other = call(port, "POST", "/api/printings", {
        "family_id": fid2, "name": "丁印",
        "marks": [{"label": "1", "page": 1, "beat_no": "1",
                   "covers": [fam2["beat_order"][0]]}]})
    st, e = call(port, "POST", f"/api/tabs/{t1}/exchanges",
                 {"target_printing_id": other["printing_id"]})
    check("不同源印次拒绝换领", st == 400
          and e["error"]["code"] == "different_family", e)

    st, e = call(port, "POST", "/api/printings", {
        "family_id": fid, "name": "坏印1",
        "marks": [{"label": "X", "page": 1, "beat_no": "9", "covers": [b3, b5]}]})
    check("不连续拍点拒绝合印", st == 400
          and e["error"]["code"] == "not_consecutive", e)

    st, e = call(port, "POST", "/api/printings", {
        "family_id": fid, "name": "坏印2",
        "marks": [{"label": "A", "page": 1, "beat_no": "1", "covers": [b3]},
                  {"label": "B", "page": 1, "beat_no": "2", "covers": [b3]}]})
    check("重复覆盖同一拍点拒绝登记", st == 400
          and e["error"]["code"] == "overlap_covers", e)

    st, e = call(port, "POST", "/api/printings", {
        "family_id": fid, "name": "坏印3",
        "marks": [{"label": "A", "page": 1, "beat_no": "1", "covers": [b4]},
                  {"label": "B", "page": 1, "beat_no": "2", "covers": [b4a]}]})
    check("父子拍重复覆盖拒绝登记", st == 400
          and e["error"]["code"] == "overlap_covers", e)

    st, e = call(port, "POST", f"/api/families/{fid}/splits",
                 {"beat_id": "bp-9999", "parts": [{"label": "x"}, {"label": "y"}]})
    check("未知拍点拒绝拆分", st == 404
          and e["error"]["code"] == "unknown_beat", e)

    st, e = call(port, "POST", "/api/printings", {
        "family_id": fid, "name": "坏印4",
        "marks": [{"label": "A", "page": 1, "beat_no": "1",
                   "covers": ["bp-9999"]}]})
    check("未知拍点拒绝登记印次", st == 404
          and e["error"]["code"] == "unknown_beat", e)

    st, e = call(port, "GET", "/api/tabs/tab-9999")
    check("未知页签 404", st == 404 and e["error"]["code"] == "unknown_tab", e)

    st, e = call(port, "POST", "/api/tabs",
                 {"printing_id": pr_jia, "entries": []})
    check("空页签拒签", st == 400 and e["error"]["code"] == "empty_entries", e)

    st, e = call(port, "POST", "/api/tabs", {
        "printing_id": pr_jia,
        "entries": [{"beat_id": b4b}, {"beat_id": b4b}]})
    check("重复拍点拒签", st == 400
          and e["error"]["code"] == "duplicate_beat", e)

    # ---------- 同名拍并列可见、身份不同 ----------
    st, fam_view = call(port, "GET", f"/api/families/{fid}")
    same_label = [b for b in fam_view.get("beats", []) if b["label"] == "4b"]
    check("族内两个同名 4b 拍身份并列可见",
          len(same_label) == 2
          and len({b["beat_id"] for b in same_label}) == 2, fam_view)


def main():
    print("启动本机服务进程（随机端口）……")
    with ServerProc() as srv:
        print(f"服务就绪：http://127.0.0.1:{srv.port}/api\n")
        run_checks(srv.port)
    print()
    if FAILURES:
        print(f"校验失败：{len(FAILURES)} 项未通过：{FAILURES}")
        return 1
    print("全部校验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

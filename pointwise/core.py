"""核心业务：乐谱族、印次登记、排练页签签发、跨印次换领。

领域概念：
- 乐谱族 family：同父谱的一族印次，共享一份音乐拍点身份注册表。
- 音乐拍点 beat：拥有全局身份 beat_id；label 只是印刷名，不作为身份依据。
  勘误拆分产生子拍（derived_from 指向父拍），同源链用于跨印次解析。
- 印次 printing：登记即冻结，保留自己的页、页内拍号与印刷标记；
  parent_printing_id 为 None 表示直接从父谱印出（分支的起点）。
- 印刷标记 mark：page（页）、beat_no（页内拍号）、label（印刷标识），
  covers 为该标记合印的音乐拍点（必须在父谱中连续）。
- 页签 tab：签发时冻结一组连续拍点身份、排练口令与原印次页/拍号快照。
- 换领回件 exchange：把页签上的拍点身份按同源链解析到另一印次，
  返回对应的页与拍号；已删拍点单列；合印标记只交付可用口令。
"""

import threading


class DomainError(Exception):
    """业务校验错误，由 HTTP 层映射为 4xx。"""

    def __init__(self, message, code="bad_request", status=400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def _require(cond, message, code="bad_request", status=400):
    if not cond:
        raise DomainError(message, code=code, status=status)


def _non_empty_str(value, field):
    _require(isinstance(value, str) and value.strip() != "",
             f"字段 {field} 必须是非空字符串", code="invalid_field")
    return value.strip()


class Store:
    """离线自包含的内存数据仓库；所有资源登记后只读。"""

    def __init__(self):
        self.lock = threading.RLock()
        self.families = {}    # family_id -> family dict
        self.beats = {}       # beat_id -> beat dict
        self.printings = {}   # printing_id -> printing dict
        self.tabs = {}        # tab_id -> tab dict
        self.exchanges = {}   # exchange_id -> receipt dict
        self._counters = {"fam": 0, "bp": 0, "pr": 0, "mk": 0, "tab": 0, "ex": 0}
        self._seq = 0

    # ---------- 基础工具 ----------

    def _next_id(self, kind):
        self._counters[kind] += 1
        return f"{kind}-{self._counters[kind]:04d}"

    def _tick(self):
        self._seq += 1
        return self._seq

    def _family(self, family_id):
        fam = self.families.get(family_id) if isinstance(family_id, str) else None
        _require(fam is not None, f"未知乐谱族：{family_id}",
                 code="unknown_family", status=404)
        return fam

    def _beat(self, beat_id):
        beat = self.beats.get(beat_id) if isinstance(beat_id, str) else None
        _require(beat is not None, f"未知音乐拍点：{beat_id}",
                 code="unknown_beat", status=404)
        return beat

    def _printing(self, printing_id):
        p = self.printings.get(printing_id) if isinstance(printing_id, str) else None
        _require(p is not None, f"未知印次：{printing_id}",
                 code="unknown_printing", status=404)
        return p

    def _tab(self, tab_id):
        t = self.tabs.get(tab_id) if isinstance(tab_id, str) else None
        _require(t is not None, f"未知排练页签：{tab_id}",
                 code="unknown_tab", status=404)
        return t

    def _exchange(self, exchange_id):
        e = self.exchanges.get(exchange_id) if isinstance(exchange_id, str) else None
        _require(e is not None, f"未知换领回件：{exchange_id}",
                 code="unknown_exchange", status=404)
        return e

    def ancestors_of(self, beat_id):
        """父拍链（拆分来源），含多级。"""
        out = set()
        cur = self.beats[beat_id].get("derived_from")
        while cur:
            out.add(cur)
            cur = self.beats[cur].get("derived_from")
        return out

    def descendants_of(self, beat_id):
        """全部子拍（拆分产物），含多级。"""
        out = set()
        stack = list(self.beats[beat_id]["children"])
        while stack:
            b = stack.pop()
            if b in out:
                continue
            out.add(b)
            stack.extend(self.beats[b]["children"])
        return out

    def _branch_path(self, printing_id):
        """从直接印自父谱的印次到当前印次的链，用于展示跨分支。"""
        path = []
        cur = printing_id
        while cur is not None:
            path.append(cur)
            cur = self.printings[cur]["parent_printing_id"]
        return list(reversed(path))

    # ---------- 乐谱族与拍点 ----------

    def create_family(self, name, beats):
        name = _non_empty_str(name, "name")
        _require(isinstance(beats, list) and len(beats) > 0,
                 "乐谱族至少需要一个初始拍点", code="empty_beats")
        fid = self._next_id("fam")
        fam = {"family_id": fid, "name": name, "beat_order": [],
               "created_seq": self._tick()}
        self.families[fid] = fam
        for i, b in enumerate(beats):
            _require(isinstance(b, dict), f"beats[{i}] 必须是对象", code="invalid_beat")
            label = _non_empty_str(b.get("label"), f"beats[{i}].label")
            bid = self._next_id("bp")
            self.beats[bid] = {"beat_id": bid, "family_id": fid, "label": label,
                               "cue": b.get("cue"), "derived_from": None,
                               "origin": "root", "children": []}
            fam["beat_order"].append(bid)
        return self.family_view(fid)

    def add_beat(self, family_id, label, cue=None, after_beat_id=None):
        """新增拍点（新身份，与任何旧拍无关，即使同名）。"""
        fam = self._family(family_id)
        label = _non_empty_str(label, "label")
        bid = self._next_id("bp")
        self.beats[bid] = {"beat_id": bid, "family_id": family_id, "label": label,
                           "cue": cue, "derived_from": None,
                           "origin": "added", "children": []}
        if after_beat_id is not None:
            anchor = self._beat(after_beat_id)
            _require(anchor["family_id"] == family_id,
                     "after_beat_id 不属于该乐谱族", code="different_family")
            fam["beat_order"].insert(fam["beat_order"].index(after_beat_id) + 1, bid)
        else:
            fam["beat_order"].append(bid)
        return self.beat_view(bid)

    def split_beat(self, family_id, beat_id, parts):
        """勘误拆分：把一个拍点拆为多个用于排练的子拍。"""
        fam = self._family(family_id)
        _require(isinstance(beat_id, str), "需要 beat_id", code="invalid_split")
        beat = self._beat(beat_id)
        _require(beat["family_id"] == family_id,
                 "拍点不属于该乐谱族", code="different_family")
        _require(isinstance(parts, list) and len(parts) >= 2,
                 "拆分至少需要两个子拍", code="invalid_split")
        new_ids = []
        for i, part in enumerate(parts):
            _require(isinstance(part, dict), f"parts[{i}] 必须是对象",
                     code="invalid_split")
            label = _non_empty_str(part.get("label"), f"parts[{i}].label")
            nid = self._next_id("bp")
            self.beats[nid] = {"beat_id": nid, "family_id": family_id,
                               "label": label, "cue": part.get("cue"),
                               "derived_from": beat_id,
                               "origin": "split", "children": []}
            beat["children"].append(nid)
            new_ids.append(nid)
        at = fam["beat_order"].index(beat_id) + 1
        fam["beat_order"][at:at] = new_ids
        return [self.beat_view(b) for b in new_ids]

    # ---------- 印次登记（登记即冻结） ----------

    def register_printing(self, family_id, name, marks, parent_printing_id=None):
        fam = self._family(family_id)
        name = _non_empty_str(name, "name")
        if parent_printing_id is not None:
            parent = self._printing(parent_printing_id)
            _require(parent["family_id"] == family_id,
                     "父印次必须属于同一乐谱族", code="different_family")
        _require(isinstance(marks, list) and len(marks) > 0,
                 "印次至少包含一个印刷标记", code="empty_marks")

        pos = {b: i for i, b in enumerate(fam["beat_order"])}
        norm_marks = []
        covered_music_sets = []
        for i, m in enumerate(marks):
            _require(isinstance(m, dict), f"marks[{i}] 必须是对象", code="invalid_mark")
            label = _non_empty_str(m.get("label"), f"marks[{i}].label")
            page = m.get("page")
            _require(isinstance(page, int) and not isinstance(page, bool) and page >= 1,
                     f"marks[{i}].page 必须是 ≥1 的整数", code="invalid_mark")
            beat_no = m.get("beat_no")
            _require(isinstance(beat_no, (str, int)) and not isinstance(beat_no, bool)
                     and str(beat_no).strip() != "",
                     f"marks[{i}].beat_no 必须是非空页内拍号", code="invalid_mark")
            covers = m.get("covers")
            _require(isinstance(covers, list) and len(covers) > 0,
                     f"marks[{i}].covers 至少覆盖一个音乐拍点", code="invalid_mark")
            _require(len(set(covers)) == len(covers),
                     f"marks[{i}].covers 存在重复拍点", code="invalid_mark")
            for b in covers:
                beat = self._beat(b)
                _require(beat["family_id"] == family_id,
                         f"拍点 {b} 不属于该乐谱族", code="different_family")
            # 合印校验：一个标记覆盖的多个拍点在父谱中必须连续
            idxs = sorted(pos[b] for b in covers)
            _require(idxs == list(range(idxs[0], idxs[-1] + 1)),
                     f"印刷标记「{label}」覆盖的拍点在父谱中不连续，不能合印",
                     code="not_consecutive")
            # 同一印次内不得重复覆盖同一段音乐（含父子拍重叠）
            music = set(covers)
            for b in covers:
                music |= self.descendants_of(b)
            for prev in covered_music_sets:
                _require(not (music & prev),
                         f"印刷标记「{label}」与其他标记重复覆盖同一音乐拍点",
                         code="overlap_covers")
            covered_music_sets.append(music)
            norm_marks.append({"mark_id": self._next_id("mk"), "label": label,
                               "page": page, "beat_no": str(beat_no),
                               "covers": list(covers)})

        pid = self._next_id("pr")
        self.printings[pid] = {
            "printing_id": pid, "family_id": family_id, "name": name,
            "parent_printing_id": parent_printing_id, "frozen": True,
            "marks": norm_marks, "created_seq": self._tick(),
        }
        return self.printings[pid]

    # ---------- 页签签发 ----------

    def _resolve_marks(self, printing, beat_id):
        """拍点身份在某印次中对应的印刷标记（按同源链：自身/祖先/后代）。"""
        closure = ({beat_id} | self.ancestors_of(beat_id)
                   | self.descendants_of(beat_id))
        out = []
        for idx, m in enumerate(printing["marks"]):
            if closure & set(m["covers"]):
                out.append((idx, m))
        return out

    def issue_tab(self, printing_id, entries, note=None):
        """针对某印次的连续拍点签发排练页签；签发即冻结身份快照。"""
        p = self._printing(printing_id)
        _require(isinstance(entries, list) and len(entries) > 0,
                 "页签至少包含一个拍点", code="empty_entries")
        norm = []
        seen = set()
        for i, e in enumerate(entries):
            _require(isinstance(e, dict) and isinstance(e.get("beat_id"), str),
                     f"entries[{i}] 需要 beat_id", code="invalid_entry")
            bid = e["beat_id"]
            _require(bid not in seen, f"页签内拍点重复：{bid}", code="duplicate_beat")
            seen.add(bid)
            beat = self._beat(bid)
            _require(beat["family_id"] == p["family_id"],
                     f"拍点 {bid} 不属于该印次所在的乐谱族", code="different_family")
            cue = e.get("cue", beat["cue"])
            norm.append({"beat_id": bid, "label": beat["label"], "cue": cue})

        used_indices = set()
        snap_entries = []
        for ne in norm:
            resolved = self._resolve_marks(p, ne["beat_id"])
            _require(resolved,
                     f"拍点「{ne['label']}」未在印次「{p['name']}」中印刷，无法签发页签",
                     code="beat_not_printed")
            for idx, _m in resolved:
                used_indices.add(idx)
            snap_entries.append({
                **ne,
                "marks": [{"mark_id": m["mark_id"], "label": m["label"],
                           "page": m["page"], "beat_no": m["beat_no"]}
                          for _i, m in resolved],
            })
        idxs = sorted(used_indices)
        _require(idxs == list(range(idxs[0], idxs[-1] + 1)),
                 "页签拍点在该印次中不是连续拍点", code="not_consecutive")

        tab_id = self._next_id("tab")
        tab = {
            "tab_id": tab_id,
            "family_id": p["family_id"],
            "printing_id": printing_id,
            "printing_name": p["name"],
            "entries": snap_entries,
            "beat_ids": [ne["beat_id"] for ne in norm],
            "note": note,
            "created_seq": self._tick(),
        }
        self.tabs[tab_id] = tab
        return tab

    # ---------- 跨印次换领 ----------

    def exchange_tab(self, tab_id, target_printing_id):
        """按另一印次换领：依据同源音乐拍点身份解析页与拍号。"""
        tab = self._tab(tab_id)
        target = self._printing(target_printing_id)
        _require(target_printing_id != tab["printing_id"],
                 "换领必须针对另一印次，不能是签发页签的原印次", code="same_printing")
        _require(target["family_id"] == tab["family_id"],
                 "换领必须在同父谱的印次之间进行（不同源则拒绝）",
                 code="different_family")

        # 页签追随签发时的拍点身份；相关音乐 = 身份自身及其同源链
        tab_beat_ids = list(tab["beat_ids"])
        related = set(tab_beat_ids)
        for b in tab_beat_ids:
            related |= self.ancestors_of(b)
            related |= self.descendants_of(b)

        groups = {}
        order = []
        deleted = []
        for entry in tab["entries"]:
            bid = entry["beat_id"]
            resolved = self._resolve_marks(target, bid)
            if not resolved:
                deleted.append({
                    "beat_id": bid,
                    "label": entry["label"],
                    "cue": entry["cue"],
                    "reason": "目标印次未印刷该音乐拍点（已删）",
                })
                continue
            for _idx, mark in resolved:
                g = groups.get(mark["mark_id"])
                if g is None:
                    g = {"mark": mark, "tab_beats": []}
                    groups[mark["mark_id"]] = g
                    order.append(mark["mark_id"])
                g["tab_beats"].append({"beat_id": bid, "label": entry["label"],
                                       "cue": entry["cue"]})

        fam = self.families[tab["family_id"]]
        pos = {b: i for i, b in enumerate(fam["beat_order"])}

        out_groups = []
        for mid in order:
            g = groups[mid]
            mark = g["mark"]
            covered = set(mark["covers"])
            for c in mark["covers"]:
                covered |= self.descendants_of(c)
            # 标记覆盖、但与页签无关的音乐拍点 => 合印标记只能部分交付
            outside = sorted((b for b in covered if b not in related),
                             key=lambda b: pos.get(b, 1 << 30))
            partial = len(outside) > 0
            usable = [tb["cue"] for tb in g["tab_beats"]]
            note = None
            if partial:
                labels = "、".join(self.beats[b]["label"] for b in outside)
                note = (f"印刷标记「{mark['label']}」为合印标记，同时覆盖页签外的"
                        f"音乐拍点（{labels}）；本页签在该标记下只能使用 "
                        f"usable_cues 列出的排练口令，不能将整个标记交给本页签。")
            out_groups.append({
                "mark_id": mid,
                "mark_label": mark["label"],
                "page": mark["page"],
                "beat_no": mark["beat_no"],
                "tab_beats": g["tab_beats"],
                "usable_cues": usable,
                "partial": partial,
                "outside_beats": [{"beat_id": b, "label": self.beats[b]["label"]}
                                  for b in outside],
                "note": note,
            })

        ex_id = self._next_id("ex")
        source_branch = self._branch_path(tab["printing_id"])
        target_branch = self._branch_path(target_printing_id)
        receipt = {
            "exchange_id": ex_id,
            "tab_id": tab_id,
            "family_id": tab["family_id"],
            "source_printing_id": tab["printing_id"],
            "target_printing_id": target_printing_id,
            "source_branch": source_branch,
            "target_branch": target_branch,
            "cross_branch": source_branch[0] != target_branch[0],
            "groups": out_groups,
            "deleted_beats": deleted,
            "created_seq": self._tick(),
        }
        self.exchanges[ex_id] = receipt
        return receipt

    # ---------- 只读视图 ----------

    def beat_view(self, beat_id):
        b = self._beat(beat_id)
        return {"beat_id": b["beat_id"], "family_id": b["family_id"],
                "label": b["label"], "cue": b["cue"],
                "derived_from": b["derived_from"], "origin": b["origin"]}

    def family_view(self, family_id):
        fam = self._family(family_id)
        return {"family_id": family_id, "name": fam["name"],
                "beat_order": list(fam["beat_order"]),
                "beats": [self.beat_view(b) for b in fam["beat_order"]],
                "created_seq": fam["created_seq"]}

    def printing_view(self, printing_id):
        p = self._printing(printing_id)
        return {
            "printing_id": printing_id,
            "family_id": p["family_id"],
            "name": p["name"],
            "parent_printing_id": p["parent_printing_id"],
            "branch_path": self._branch_path(printing_id),
            "frozen": p["frozen"],
            "marks": [
                {"mark_id": m["mark_id"], "label": m["label"], "page": m["page"],
                 "beat_no": m["beat_no"],
                 "covers": [{"beat_id": b, "label": self.beats[b]["label"]}
                            for b in m["covers"]]}
                for m in p["marks"]
            ],
            "created_seq": p["created_seq"],
        }

    def tabs_of_printing(self, printing_id):
        self._printing(printing_id)
        return {"printing_id": printing_id,
                "tabs": [t for t in self.tabs.values()
                         if t["printing_id"] == printing_id]}

    def printings_of_family(self, family_id):
        self._family(family_id)
        return {"family_id": family_id,
                "printings": [self.printing_view(pid) for pid, p in self.printings.items()
                              if p["family_id"] == family_id]}

    def exchanges_of_tab(self, tab_id):
        self._tab(tab_id)
        return {"tab_id": tab_id,
                "exchanges": [e for e in self.exchanges.values()
                              if e["tab_id"] == tab_id]}

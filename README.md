# 排练页签本机服务（pointwise-rehearsal）

教师用不同印次的纸谱排同一首合唱曲。本服务登记印次、针对某印次的连续拍点
签发排练页签、按另一印次换领，并保证：

- 每个印次登记即**冻结**，保留自己的页、页内拍号和印刷标识；
- 页签追随**签发时那些音乐拍点的身份**（不是名称）；
- 换领返回目标印次中对应的**页与页内拍号**，已删拍点**单列**；
- 新增拍点即使靠在旧拍旁，也**不进入**旧页签；
- 合印标记若同时覆盖页签内外的拍点，结果注明**只能使用哪些排练口令**，
  不把整个标记交给旧页签；
- 换领必须跨分支、依据**同源音乐拍点**，分支上各自新增的同名拍不视为同一拍；
- 旧印次与换领回件均可**按原号只读回看**。

仅使用 Python 3 标准库，数据离线自包含（进程内存存储，无外部依赖）。

## 运行

```bash
python3 -B run_server.py            # 启动服务，默认 http://127.0.0.1:8377/api
python3 -B run_server.py --port 0   # 随机空闲端口（stdout 首行打印 POINTWISE_LISTENING {...}）
python3 -B verify.py                # 校验：启动真实服务进程跑 49 项检查，失败以非零退出
python3 -B demo.py                  # 演示：甲乙印次完整业务场景
```

`.pointwise-runtime.json`（version 1，kind "api"）以参数数组登记：

| 键      | argv |
|---------|------|
| `start` | `["python3", "-B", "run_server.py"]` |
| `verify`| `["python3", "-B", "verify.py"]` |
| `demo`  | `["python3", "-B", "demo.py"]` |

`verify` 与 `demo` 各自以子进程启动真实服务（随机端口），实际调用业务接口；
校验失败返回非零退出码。

## 领域模型

| 概念 | 说明 |
|------|------|
| 乐谱族 family | 同父谱的一族印次，持有全局音乐拍点身份注册表与父谱拍序 |
| 音乐拍点 beat | `beat_id` 为身份；`label` 只是印刷名；`derived_from` 记录拆分来源（同源链）；`cue` 为该拍的默认排练口令 |
| 印次 printing | 登记即冻结；`parent_printing_id=null` 表示直接从父谱印出（分支起点） |
| 印刷标记 mark | `page`（页）、`beat_no`（页内拍号）、`label`（印刷标识）、`covers`（合印的音乐拍点，父谱中必须连续） |
| 页签 tab | 签发时冻结连续拍点身份、口令与原印次页/拍号快照 |
| 换领回件 exchange | 页签拍点身份在另一印次中的解析结果，按号只读回看 |

## API 一览

所有请求/响应均为 JSON（UTF-8）。创建成功返回 201，读取 200；
业务校验失败返回 4xx 及 `{"error": {"code", "message"}}`。

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/health` | 健康检查 |
| POST | `/api/families` | 建立乐谱族与初始拍点 |
| GET | `/api/families/{fid}` | 查看乐谱族与拍点注册表 |
| POST | `/api/families/{fid}/beats` | 新增拍点（全新身份，可同名） |
| POST | `/api/families/{fid}/splits` | 勘误拆分：一拍拆为多个子拍 |
| GET | `/api/families/{fid}/printings` | 列出族内印次 |
| POST | `/api/printings` | 登记印次（登记即冻结） |
| GET | `/api/printings/{pid}` | 按原号只读回看印次 |
| GET | `/api/printings/{pid}/tabs` | 列出该印次签发的页签 |
| POST | `/api/tabs` | 针对某印次的连续拍点签发页签 |
| GET | `/api/tabs/{tid}` | 按原号只读回看页签 |
| POST | `/api/tabs/{tid}/exchanges` | 按另一印次换领，生成回件 |
| GET | `/api/tabs/{tid}/exchanges` | 列出页签的换领回件 |
| GET | `/api/exchanges/{eid}` | 按原号只读回看换领回件 |

PUT/PATCH/DELETE 一律 405：资源登记后只读。

## 请求与响应

### POST /api/families

请求：
```json
{"name": "合唱示例曲", "beats": [{"label": "1"}, {"label": "2"}, {"label": "3"}]}
```
响应 201：
```json
{"family_id": "fam-0001", "name": "合唱示例曲",
 "beat_order": ["bp-0001", "bp-0002", "bp-0003"],
 "beats": [{"beat_id": "bp-0001", "family_id": "fam-0001", "label": "1",
            "cue": null, "derived_from": null, "origin": "root"}],
 "created_seq": 1}
```

### POST /api/families/{fid}/splits（勘误拆分）

请求：`{"beat_id": "bp-0004", "parts": [{"label": "4a", "cue": "4a 处换气"}, {"label": "4b", "cue": "4b 轻声进入，看指挥"}]}`
响应 201：`{"family_id": "fam-0001", "parts": [{"beat_id": "bp-0006", ..., "derived_from": "bp-0004", "origin": "split"}, ...]}`

### POST /api/families/{fid}/beats（新增拍点）

请求：`{"label": "4b", "cue": "新 4b 的口令", "after_beat_id": "bp-0005"}`（`after_beat_id` 可省）
响应 201：新拍点对象，`origin` 为 `"added"`、`derived_from` 为 `null`——
与拆出的旧 4b **身份不同**，换领时不会被当成同一拍。

### POST /api/printings（登记印次，登记即冻结）

请求：
```json
{"family_id": "fam-0001", "name": "乙印", "parent_printing_id": null,
 "marks": [
   {"label": "1", "page": 1, "beat_no": "1", "covers": ["bp-0001"]},
   {"label": "7", "page": 1, "beat_no": "7", "covers": ["bp-0003", "bp-0004"]}
 ]}
```
- `parent_printing_id` 省略/`null` 表示直接从父谱印出（新分支）；
- 一个 `covers` 含多个拍点即**合印**，这些拍点在父谱中必须连续；
- 同一印次内标记不得重复覆盖同一段音乐（含父子拍重叠）。

响应 201：完整印次视图（`frozen: true`、`branch_path`、展开的 `covers`）。

### POST /api/tabs（签发排练页签）

请求：
```json
{"printing_id": "pr-0001",
 "entries": [{"beat_id": "bp-0007"}, {"beat_id": "bp-0006", "cue": "4a 处换气"}],
 "note": "低声部练习"}
```
- `entries[].cue` 可省，缺省继承拍点自身口令；
- 拍点必须是该印次中**已印刷且连续**的拍点，否则 400。

响应 201：页签快照（含原印次的页、页内拍号、口令），此后只读。

### POST /api/tabs/{tid}/exchanges（换领）

请求：`{"target_printing_id": "pr-0002"}`
- 目标必须是**同父谱的另一印次**，否则 400（`same_printing` / `different_family`）。

响应 201（回件，按 `exchange_id` 可只读回看）：
```json
{"exchange_id": "ex-0001", "tab_id": "tab-0001",
 "source_printing_id": "pr-0001", "target_printing_id": "pr-0002",
 "source_branch": ["pr-0001"], "target_branch": ["pr-0002"], "cross_branch": true,
 "groups": [{
    "mark_id": "mk-0009", "mark_label": "7", "page": 1, "beat_no": "7",
    "tab_beats": [{"beat_id": "bp-0007", "label": "4b", "cue": "4b 轻声进入，看指挥"}],
    "usable_cues": ["4b 轻声进入，看指挥"],
    "partial": true,
    "outside_beats": [{"beat_id": "bp-0003", "label": "3"},
                      {"beat_id": "bp-0006", "label": "4a"}],
    "note": "印刷标记「7」为合印标记，同时覆盖页签外的音乐拍点（3、4a）；……不能将整个标记交给本页签。"
 }],
 "deleted_beats": []}
```

字段语义：

- `groups[]`：页签拍点在目标印次中对应的**页（page）与页内拍号（beat_no）**；
- `partial` + `outside_beats` + `note`：合印标记同时覆盖页签外拍点时，
  **只能使用 `usable_cues` 列出的排练口令**，不能把整个标记交给旧页签；
- `deleted_beats`：目标印次中已删（未印刷）的页签拍点，**单列**并保留原口令；
- 目标印次中新增的拍点（即使与旧拍同名、相邻）**不会出现**在回件中。

## 错误码

| code | HTTP | 含义 |
|------|------|------|
| `invalid_json` / `invalid_field` / `invalid_entry` / `invalid_mark` / `invalid_split` / `invalid_beat` | 400 | 请求格式非法 |
| `empty_beats` / `empty_marks` / `empty_entries` | 400 | 必填集合为空 |
| `duplicate_beat` | 400 | 页签内拍点重复 |
| `not_consecutive` | 400 | 页签拍点在印次中不连续，或合印拍点在父谱中不连续 |
| `overlap_covers` | 400 | 同一印次内标记重复覆盖同一音乐（含父子拍重叠） |
| `beat_not_printed` | 400 | 拍点未在该印次印刷，无法签页签 |
| `same_printing` | 400 | 换领目标不能是签发页签的原印次 |
| `different_family` | 400 | 跨乐谱族（不同源）的引用或换领 |
| `unknown_family` / `unknown_beat` / `unknown_printing` / `unknown_tab` / `unknown_exchange` | 404 | 引用的资源不存在 |
| `method_not_allowed` | 405 | 只读资源收到修改/删除请求 |
| `not_found` | 404 | 未知路径 |

## 演示场景（demo.py 实际执行）

1. 建族：父谱拍点 1..5；
2. 勘误：第 4 拍拆出 4a、4b（子拍记录同源链）；
3. 登记甲印：4a、4b 分印；教师只给 4b 签页签；
4. 登记乙印（同父谱另一分支）：原 3、4 拍合印作第 7 标记；
   换领 → 第 7 标记下 `usable_cues` 只有 4b 的口令，`partial=true`，
   `outside_beats` 列出 3、4a；
5. 乙印分支新增同名 4b 新拍并登记乙二印；换领结果仍只包括原 4b；
6. 按原号回看：甲印、页签 tab-0001、回件 ex-0001 均原样可读。

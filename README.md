# 临时缓存 KV Store（场景 8）

> 课程设计：在特定业务负载、故障模型和一致性要求下，设计一个 KV Store，并用实验说明取舍。
>
> 代码仓库：`https://github.com/<your-username>/kvstore-cache`（上传后请把这里替换成真实链接）

## 1. 场景说明

**场景 8：临时缓存服务**

- 数据丢失部分可接受，但必须支持 TTL，内存受限，需要设计淘汰策略；
- 重点：**过期、LRU/LFU、异步复制、缓存击穿**；
- 业务模型：读多写少的临时缓存，存在热点 key；容忍最终一致。

本项目用 Python 从零实现了一个多节点内存缓存：单节点缓存（TTL + LRU/LFU + 内存上限）、
singleflight 击穿防护、异步主从复制，并用 7 个实验脚本模拟了负载与故障模型。

## 2. 架构

```mermaid
flowchart LR
    C[客户端] -->|读| P
    C -->|写| P
    subgraph P[主节点 Primary]
        P1[CacheNode<br/>TTL + LRU/LFU + max_memory] --> P2[Oplog<br/>seq 递增]
        P3[SingleFlight<br/>同 key 回源合并] --> P1
    end
    P2 -.异步复制 / 断点续传.-> R1[副本 replica-1<br/>CacheNode]
    P2 -.异步复制 / 断点续传.-> R2[副本 replica-2<br/>CacheNode]
    C -.miss 回源.-> O[慢速数据源]
```

- 主节点写入成功即返回，不等待副本确认（低延迟）；
- 副本按 seq 顺序异步应用日志，落后时由 oplog 续传，追平后达到最终一致；
- 热点 key 过期瞬间，由 singleflight 合并并发回源，避免缓存击穿。

## 3. 目录结构

```
kvstore-cache/
├── kvstore/
│   ├── ttl.py            # 时钟抽象：单调时钟（生产）/ 模拟时钟（测试）
│   ├── eviction.py       # LRU / LFU 淘汰策略
│   ├── node.py           # 单节点缓存：TTL、淘汰、内存上限、统计
│   ├── singleflight.py   # 缓存击穿防护：同 key 并发回源合并
│   ├── replication.py    # 异步主从复制：oplog、seq 幂等、断点续传
│   └── plotting.py       # 图表输出（matplotlib）
├── demos/
│   ├── demo_ttl.py               # 实验 1：TTL 过期（惰性删除 + 主动清理）
│   ├── demo_clock_rollback.py    # 实验 2：系统时间回拨 60 秒
│   ├── demo_lru_lfu.py           # 实验 3：LRU vs LFU
│   ├── demo_memory.py            # 实验 4：内存受限触发淘汰
│   ├── demo_thundering_herd.py   # 实验 5：缓存击穿防护
│   ├── demo_replication.py       # 实验 6：异步复制与最终一致
│   └── demo_fault_injection.py   # 实验 7：故障注入
├── tests/
│   ├── test_ttl.py
│   ├── test_eviction.py
│   ├── test_singleflight.py
│   └── test_replication.py
├── charts/               # 演示脚本生成的图表（png）
├── run_all.py            # 一键运行全部实验
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

## 4. 快速开始

环境：Python 3.9+，依赖 `matplotlib`（pytest 仅用于测试）。

```bash
pip install -r requirements.txt

# 一键运行全部实验，图表输出到 charts/
python run_all.py

# 单独运行某个实验
python -m demos.demo_lru_lfu

# 单元测试
python -m pytest -v
# 或
python -m unittest discover -s tests -v
```

### 使用 Docker 运行（模拟分布式部署）

```bash
docker compose up --build
```

Compose 会构建镜像并同时运行两个容器：

- `kvstore-cache-demo`：执行 `python run_all.py`，输出 7 个实验的日志和图表；
- `kvstore-cache-tests`：执行单元测试，34 个用例全部通过。

> 说明：分布式节点（primary / replica-1 / replica-2）在进程内以独立线程模拟，
> 便于可控地注入宕机、网络分区、重复/乱序消息；单容器即可复现全部实验。

## 5. 核心设计

### 5.1 TTL 过期

- 每条记录保存 `expire_at = clock.now() + ttl`；
- **惰性删除**：`get` 命中过期记录时移除并计为 miss；
- **主动清理**：`purge_expired()` 扫描并回收过期记录，释放内存；
- 时钟使用 `time.monotonic()`（单调时钟），系统时间回拨不影响过期判断；
- 复制到副本时把 TTL 换算为「剩余 TTL」，避免传输延迟把过期时间拉长。

### 5.2 淘汰策略（LRU / LFU）

- 策略对象只维护元数据并选出 victim，真正的删除与内存统计由 `CacheNode` 完成；
- LRU：`OrderedDict` 维护访问顺序，淘汰最久未访问的 key；
- LFU：频次最低者淘汰，频次相同时按 LRU 兜底（`OrderedDict` 的顺序即最近访问顺序）；
- 触发条件：`len(data) > max_items` 或 `memory_bytes > max_memory`，内存按
  `64 + len(key) + len(value)` 近似估算；
- 刚写入的 key 受保护，不会被立即淘汰；单条数据也永远不会被清空。

### 5.3 缓存击穿防护（SingleFlight）

- 同一 key 的第一个请求成为 leader，真正执行回源；
- 同 key 并发请求成为 follower，等待并复用 leader 的结果；
- 失败时向所有等待者传播异常，并清理记录，后续请求可重新回源；
- 与全局互斥锁的区别：只合并同一 key，不同 key 的请求互不阻塞。

### 5.4 异步复制与一致性

- 主节点每次写操作生成带递增 `seq` 的日志项（set / delete），写入本地缓存后立即返回；
- 后台线程异步推送日志到各副本；
- 副本按 FIFO 顺序应用，并校验 `seq <= last_seq` 的消息直接丢弃（幂等，容忍重复/乱序）；
- 副本崩溃重启后 `epoch` 变化，主节点从 oplog 中 `last_seq + 1` 的位置重放；
- 链路断开（网络分区）时主节点跳过该副本，恢复后从断点续传，直至 `lag = 0`；
- 取舍：**最终一致**。主节点写入不等待副本确认，副本存在短暂滞后；
  主节点宕机或 oplog 截断时可能丢失最近的少量缓存——对临时缓存可接受，回源即可重建。

## 6. 实验与结果

所有脚本均可通过 `python -m demos.<脚本名>` 单独运行，`python run_all.py` 一键运行全部。

| 实验 | 脚本 | 关键结果 | 图表 |
|---|---|---|---|
| 1. TTL 过期 | `demos/demo_ttl.py` | TTL=2s 的 key 2.1s 后访问返回 miss 并惰性删除；`purge_expired()` 清理 5 个过期 key，释放 1385 bytes 内存 | 终端输出 |
| 2. 时间回拨 | `demos/demo_clock_rollback.py` | 墙钟实现在回拨 60s 后把已超时 1s 的缓存仍判为有效；单调时钟实现正确过期 | 终端输出 |
| 3. LRU vs LFU | `demos/demo_lru_lfu.py` | 小序列中 LRU 淘汰热点 key A，LFU 淘汰冷 key B；热点负载（容量 20、8000 请求、60% 热点 + 40% 冷 key）下 LRU 42.15% vs LFU 57.06%，**LFU 高 14.91 个百分点** | `charts/lru_vs_lfu.png` |
| 4. 内存受限 | `demos/demo_memory.py` | max_memory=64KB、写入 400 个 1KB value：内存稳定在 63.7KB，淘汰 339 次，最早的 key 被淘汰、最新 key 命中 | `charts/memory_limit.png` |
| 5. 缓存击穿 | `demos/demo_thundering_herd.py` | 热点 key 过期瞬间 100 并发：无保护回源 **100 次**；全局锁 / singleflight 均回源 **1 次**（P99 延迟约 156ms） | `charts/singleflight.png` |
| 6. 异步复制 | `demos/demo_replication.py` | 主节点写入 400 个 key 期间副本最大落后 199 op，写入结束后两副本追平 `lag=0`，三节点数据一致 | `charts/replication_lag.png` |
| 7. 故障注入 | `demos/demo_fault_injection.py` | 见下方故障模型对照表，所有场景主节点始终可写，恢复后均自动追平 | 终端输出 |

### 故障模型对照（实验 7 + 实验 2）

| 故障 | 场景中的处理 | 验证结果 |
|---|---|---|
| 一个副本突然宕机 | 主节点跳过该副本继续写；副本重启后从 oplog 重放全部缺失操作 | 宕机期间主节点写入 50 key 成功；重启后 `last_seq` 从 0 追平到 150 |
| 网络出现双向分区 | 主节点写本地成功并保留 oplog；链路恢复后从 `last_seq + 1` 断点续传 | 分区期间 replica-1 停在 150、lag=50；恢复后 lag=0 |
| 消息重复 / 乱序到达 | 副本按 `seq <= last_seq` 丢弃重复和迟到的旧消息 | 注入 2 条异常消息：applied 增量 0、ignored 增量 2，旧值未覆盖新值 |
| 节点重启后丢失内存状态 | 缓存定位为临时数据，丢失后可回源重建；副本可由主节点 oplog 重建 | 主节点重启丢失 200 条缓存，读取触发回源并重新写入 |
| 系统时间突然倒退一分钟 | TTL 基于单调时钟计算 | 墙钟实现被延长约 60s，本实现正确过期（实验 2） |
| 热点 key 并发访问（50% 请求集中） | singleflight 合并同 key 并发回源 | 100 并发只回源 1 次（实验 5） |
| 磁盘写成功但响应在途中丢失 | 写操作基于 key 覆盖，重试幂等；副本复制按 seq 幂等 | 重复消息不重复应用（实验 7 场景 3） |

## 7. 测试

```bash
python -m pytest -v
```

共 34 个用例，覆盖：

- **TTL**：惰性过期、边界时刻、默认 TTL、覆盖写重置 TTL、主动清理释放内存、时间回拨免疫；
- **淘汰**：LRU 顺序、LFU 频次与 LRU tie-break、条数/内存上限、覆盖写不重复计内存、单条不被淘汰；
- **SingleFlight**：同 key 并发只执行一次、不同 key 并行、异常传播后可重试；
- **异步复制**：set/delete 传播、分区恢复、崩溃重启重建、重复/乱序消息幂等、TTL 剩余时间传递。

## 8. 设计取舍总结

| 取舍点 | 选择 | 理由 |
|---|---|---|
| 一致性 vs 延迟 | 异步复制、最终一致 | 临时缓存允许短暂不一致，写路径不等副本，延迟最低 |
| 数据可靠性 vs 可用性 | 可用性优先，允许部分数据丢失 | 缓存是临时数据，主节点宕机后丢数据可回源重建 |
| LRU vs LFU | 默认 LRU，可切换 LFU | LRU 实现简单、开销低；热点场景 LFU 命中率更高，但需维护频次且存在旧热点问题 |
| 击穿防护 | singleflight 而非全局锁 | 只合并同一 key，不同 key 互不阻塞，且直接复用回源结果 |
| TTL 计时 | 单调时钟 | 避免系统时间回拨导致缓存“复活”或提前失效 |
| 内存计量 | `64 + len(key) + len(value)` 近似 | Python 无法精确统计对象内存，近似值足以演示容量约束与淘汰行为 |

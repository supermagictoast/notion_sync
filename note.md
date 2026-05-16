# 完整架构
notion_sync/
├─ README.md
├─ examples/
│  ├─ sample_clipboard_payload.json
│  └─ sample_error_payload.json
|─ scripts/
|  ├─ check_config.py
|  ├─ inspect_queue.py
|  └─ replay_queue_file.py
|
│
├─ configs/
│  └─ internal_evidence_assets.yaml
│
├─ queue/
│  ├─ pending/
│  ├─ processing/
│  ├─ done/
│  └─ error/
│
├─ runtime/
│  ├─ session.lock
│  ├─ session_state.json
│  ├─ clipboard_state.json
│  ├─ processed_clipboard_hashes.json
│  └─ sync_state.json
│
├─ logs/
│  ├─ watcher_YYYYMMDD.log
│  ├─ sync_YYYYMMDD.log
│  ├─ session_YYYYMMDD.log
│  └─ error_YYYYMMDD.log
│
├─ inputs/
│  └─ manual_fallback_input.json
│
└─ src/
   ├─ main.py
   ├─ cli.py
   │
   ├─ session_manager.py
   ├─ shutdown_handler.py
   ├─ scheduler.py
   │
   ├─ clipboard_watcher.py
   ├─ clipboard_detector.py
   ├─ clipboard_parser.py
   ├─ queue_writer.py
   │
   ├─ queue_sync_worker.py
   ├─ queue_reader.py
   ├─ queue_locker.py
   │
   ├─ config_loader.py
   ├─ schema_reader.py
   ├─ validators.py
   ├─ field_mapper.py
   ├─ sync_engine.py
   ├─ notion_client.py
   │
   ├─ field_adapters/
   │  ├─ title_adapter.py
   │  ├─ rich_text_adapter.py
   │  ├─ select_adapter.py
   │  ├─ multi_select_adapter.py
   │  ├─ date_adapter.py
   │  ├─ relation_adapter.py
   │  └─ path_text_adapter.py
   │
   └─ resolvers/
      └─ relation_resolver.py
   

建议**分 5 次生成**，不要一次性生成完整脚本。

原因不是代码量本身，而是这个系统有明确的职责边界：

```text
剪贴板监听层
文件队列层
同步调度层
Notion 写入层
配置与字段适配层
```

如果一次性生成，最容易出现的问题是：
**clipboard_watcher 直接 import notion_client，或者同步器和监听器职责混在一起。**
这会破坏我们刚才确定的核心架构。

---

# 推荐分 5 次生成

## 第 1 次：项目骨架 + 配置 + 日志 + session 生命周期

生成内容：

```text
notion_sync/
├─ configs/internal_evidence_assets.yaml
├─ src/main.py
├─ src/cli.py
├─ src/config_loader.py
├─ src/session_manager.py
├─ src/shutdown_handler.py
├─ src/logger_setup.py
```

这一部分只解决：

```text
如何启动长期 session
如何加载配置
如何创建目录
如何创建 session.lock
如何 Ctrl+C 安全退出
```

不写剪贴板，不写 Notion。

判断标准：

```text
先保证程序能启动、保持运行、空闲不退出、Ctrl+C 能安全结束。
```

---

## 第 2 次：剪贴板监听 + 合法内容检测 + 队列落盘

生成内容：

```text
src/clipboard_watcher.py
src/clipboard_detector.py
src/clipboard_parser.py
src/queue_writer.py
```

这一部分只做：

```text
持续监听剪贴板
识别 sync_marker
识别 sync_target
解析 JSON
计算 hash 去重
写入 queue/pending/
```

硬边界：

```text
这一批代码绝对不能 import notion_client
这一批代码绝对不能写 Notion
```

判断标准：

```text
你复制一段合法 JSON 后，系统能生成 pending 队列文件。
复制无关内容时，系统忽略。
重复复制同一段内容时，系统跳过。
```

---

## 第 3 次：文件队列同步 worker，但先不接 Notion

生成内容：

```text
src/queue_sync_worker.py
src/queue_reader.py
src/queue_locker.py
src/validators.py
```

这一部分只做：

```text
持续扫描 queue/pending/
把文件移动到 processing/
读取 JSON
校验字段结构
成功后暂时移动到 done/
失败后移动到 error/
```

暂时不调用 Notion。

判断标准：

```text
队列状态机可以独立工作：
pending → processing → done
pending → processing → error
```

这一阶段的意义是先验证文件队列可靠，不让 Notion API 问题干扰基础流程。

---

## 第 4 次：Notion client + 字段适配器 + sync_engine

生成内容：

```text
src/notion_client.py
src/schema_reader.py
src/sync_engine.py
src/field_mapper.py

src/field_adapters/
├─ title_adapter.py
├─ rich_text_adapter.py
├─ select_adapter.py
├─ multi_select_adapter.py
├─ date_adapter.py
├─ relation_adapter.py
└─ path_text_adapter.py

src/resolvers/
└─ relation_resolver.py
```

这一部分才开始处理：

```text
读取 Notion schema
检查字段类型
根据 evidence_id 查找 page
新增或更新 page
字段 payload 转换
relation 解析
files_and_media 只作为路径文本
```

判断标准：

```text
sync_engine 是唯一业务同步入口；
notion_client 是唯一 Notion API 访问模块；
files_and_media 不存在任何上传路径。
```

---

## 第 5 次：集成测试脚本 + README + 示例输入 + 故障恢复

生成内容：

```text
README.md
examples/sample_clipboard_payload.json
examples/sample_error_payload.json
scripts/check_config.py
scripts/replay_queue_file.py
scripts/inspect_queue.py
```

这一部分用于实际使用和排错：

```text
如何启动 session
如何测试 preview
如何切到 confirm
如何切到 auto
如何查看 pending / done / error
如何 replay 某个 error 文件
如何检查配置
```

判断标准：

```text
你不需要读源码，也能知道如何运行、如何测试、如何恢复错误。
```

---


# 推荐执行顺序

我建议按这个顺序生成：

```text
第 1 次：基础项目骨架 + 长期 session
第 2 次：clipboard watcher → queue/pending
第 3 次：queue worker 状态机
第 4 次：Notion 同步核心
第 5 次：测试、README、replay、status 工具
```

这能最大程度保护我们刚才定下的核心原则：

```text
剪贴板监听器不写 Notion；
文件队列是唯一中间层；
队列同步器是唯一 Notion writer；
脚本长期运行直到你手动关闭。
```


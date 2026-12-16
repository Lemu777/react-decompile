---
name: "react-decompile"
description: "ReAct × REA × LLM4Decompile 三层逆向引擎。Invoke for reverse engineering binaries/apps/websites, decompile to source, understand control flow, or recreate features."
---

# ReAct × REA × LLM4Decompile — 三层逆向引擎

> **ReAct 驱动推理 → REA 42工具调度 → LLM4Decompile LLM 反编译**，完整覆盖 Decompile → Understand → Recreate 全链路。

---

## §0 三层架构

```
┌─────────────────────────────────────────────────────────┐
│  Layer 1: ReAct Agent Loop（驱动层·与平台无关）             │
│  Thought → Action → Observation → ... → finish            │
│  · 显式推理 · 死循环检测 · 编译验证硬门禁                    │
└────────────────────────┬────────────────────────────────┘
                         │ 路由
         ┌───────────────┴───────────────┐
         ▼                               ▼
┌────────────────────────┐   ┌──────────────────────────┐
│ Layer 2: REA            │   │ Layer 3: LLM4Decompile    │
│（42工具·Hopper MCP）     │   │（专用反编译LLM）            │
│                         │   │                          │
│ · open_binary           │   │ · End: 汇编→C            │
│ · binary_overview       │   │ · Ref:  伪代码→润色C       │
│ · procedures/pseudocode │   │ · 1.3B→33B 全系列         │
│ · callers/callees/xrefs │   │ · HuggingFace / Ollama   │
│ · get_call_graph        │   │                          │
│ · strings/symbols/...   │   │ 触发条件：                │
│                         │   │ · REA 不可用时（非macOS）   │
│ 触发条件：                │   │ · 需要LLM语义润色时        │
│ · macOS + Hopper 已就绪  │   │ · 纯汇编输入无二进制上下文  │
└────────────────────────┘   └──────────────────────────┘
```

**职责分离**：
| 层 | 回答什么问题 | 依赖 |
|----|-------------|------|
| **ReAct** | "下一步做什么？" | 无 |
| **REA** | "这个函数的调用关系/伪代码/字符串是什么？" | macOS + Hopper |
| **LLM4Decompile** | "这段汇编对应的C代码怎么写？" | GPU 或 Ollama |

---

## §1 ReAct 循环协议（驱动层）

每轮迭代**必须显式输出 Thought**：

```
Thought: <我现在知道什么、还缺什么、下一步为什么选这个动作>
Action: <tool_name>        # REA 42工具 / LLM4Decompile / verify / finish
Action Input: { ... }
--- (执行) ---
Observation: <工具返回>
```

### 终止条件（满足任一即 finish）
1. **verify 通过**：`compile_ok=true` 且 `exec_ok=true`（硬门禁）
2. **decompile→understand→recreate 全链路走完**且交付 C 源码
3. `max_steps=20` 硬停
4. 连续 3 轮 Observation 签名无变化（死循环检测）

### 状态追踪
```json
{
  "target": "路径或URL",
  "stage": "decompile | understand | recreate",
  "engine": "rea | llm4decompile | fallback",
  "candidate_c": "",
  "compile_ok": false,
  "exec_ok": false,
  "iteration": 0,
  "history": []
}
```

---

## §2 REA 42 工具调度层

### 2.1 快速接入
```bash
# 一次性 setup
npx -y @morluto/rea setup --yes

# 检查健康
npx -y @morluto/rea doctor --target /path/to/binary

# CLI 直接用
npx -y @morluto/rea analyze /path/to/binary
npx -y @morluto/rea decompile /path/to/binary 0x100003f20

# MCP server（stdio，供 Agent 调用）
npx -y @morluto/rea mcp
```

### 2.2 MCP 注册到 TRAE
在 `.trae/mcp.json` 或等效位置加入：
```json
{
  "mcpServers": {
    "rea": {
      "command": "npx",
      "args": ["-y", "@morluto/rea", "mcp"]
    }
  }
}
```

### 2.3 42 工具分类速查

**Session（3个）**
| 工具 | 作用 |
|------|------|
| `open_binary` | 打开 Mach-O/ELF/PE/.hop 数据库 |
| `binary_session` | 查询当前 session 状态 |
| `close_binary` | 关闭 session |

**Binary Inspection（31个·常用子集）**
| 工具 | 作用 |
|------|------|
| `procedure_pseudo_code` | 指定地址的伪代码 |
| `procedure_assembly` | 指定地址的汇编 |
| `search_procedures` | 按关键词搜函数 |
| `search_strings` | 按关键词搜字符串 |
| `list_names` | 列所有符号名 |
| `xrefs` | 交叉引用 |
| `procedure_callers` | 谁调用了它 |
| `procedure_callees` | 它调用了谁 |
| `procedure_info` | 函数元数据 |
| `segments` | 段/节信息 |

**Composed Analysis（8个·高层封装）**
| 工具 | 作用 |
|------|------|
| `binary_overview` | 整个二进制概览（入口/段/主要函数） |
| `batch_decompile` | 批量反编译一组函数 |
| `get_call_graph` | 生成调用图 |
| `find_xrefs_to_name` | 按符号名反查引用 |

### 2.4 Decompile→Understand→Recreate 三阶段映射

```
Stage 1: Decompile
  open_binary → binary_overview → search_strings("auth")
  → search_procedures("login") → procedure_pseudo_code(addr)
  → procedure_assembly(addr)

Stage 2: Understand
  find_xrefs_to_name("auth_token") → procedure_callers(login_func)
  → procedure_callees(login_func) → get_call_graph(subtree)
  目标：能解释"这个功能是怎么跑的"

Stage 3: Recreate
  把 Understand 阶段收集的伪代码/汇编/调用关系
  → 喂给 LLM4Decompile 做跨函数整合 + 润色
  → verify 验证每个函数
  → 交付可编译的 C / TypeScript / Python 实现
```

---

## §3 LLM4Decompile 引擎（LLM 反编译层）

### 3.1 两种模式
- **End**：直接 x86_64 汇编 → C（无二进制上下文时的唯一选项）
- **Ref**：已有伪代码（REA/Ghidra/IDA 输出）→ 润色为干净 C

### 3.2 模型家族
| 模型 | HF/Ollama ID | 上下文 | 适用场景 |
|------|-------------|--------|---------|
| 1.3B-v1.5 | `LLM4Decompile/llm4decompile-1.3b-v1.5` | 2048 | 简单函数、token受限 |
| 7B-v1.5 | `LLM4Decompile/llm4decompile-7b-v1.5` | 2048 | 日常反编译 |
| 13B-v1.5 | `LLM4Decompile/llm4decompile-13b-v1.5` | 2048 | 高精度 |
| **22B-v2** | `MHKetbi/llm4decompile-22b-v2` | **4096** | V2架构 +100%性能 |
| 33B | `LLM4Decompile/llm4decompile-33b` | 2048 | SOTA |

### 3.3 推理接入
```python
from transformers import AutoTokenizer, AutoModelForCausalLM
import torch
repo = "MHKetbi/llm4decompile-22b-v2"
tok  = AutoTokenizer.from_pretrained(repo)
model = AutoModelForCausalLM.from_pretrained(
    repo, torch_dtype=torch.bfloat16, device_map="auto"
)
inputs = tok(asm, return_tensors="pt").cuda()
out = model.generate(**inputs, max_new_tokens=4000)
c = tok.decode(out[0], skip_special_tokens=True)
```

Ollama（免GPU）：
```bash
ollama run MHKetbi/llm4decompile-22b-v2 "// asm here"
```

---

## §4 路由策略（ReAct 决定用哪个引擎）

```
用户请求
  │
  ▼
[1] 识别输入类型
  │ binary路径 → 检查 REA 可用性（macOS + Hopper？）
  │   ├─ 是 → REA 主引擎，LLM4Decompile 做 Ref 润色
  │   └─ 否 → LLM4Decompile End 模式，objdump 先抽汇编
  │ 汇编文本 → 直接 LLM4Decompile End
  │ Ghidra/IDA 伪代码 → LLM4Decompile Ref
  │ URL / Electron / APK / .NET → REA（如果可用），否则走专用工具

[2] 迭代中引擎切换
  REA 伪代码质量差（类型错/分支缺）→ 把 REA 输出喂给 LLM4Decompile Ref
  LLM4Decompile End 编译反复失败 → 先 objdump 重抽汇编、或升级模型
  多函数理解 → REA get_call_graph → LLM4Decompile 按图批量反编译

[3] 兜底
  双引擎都不可用 → 明确告知用户"需要安装 REA 或配置 LLM4Decompile"
```

---

## §5 verify 硬门禁

**未经 gcc 编译通过的反编译结果一律标注「未验证」，不得作为最终交付。**

```python
def verify(c_code, opt="O0"):
    # 1. 写临时文件 → gcc -Wall -Wextra
    # 2. 编译失败 → 分类：
    #    type_mismatch | stack_frame | branch_logic | missing_symbol | syntax
    # 3. 编译通过 → 运行（超时5s）→ exec_ok
    # 4. 返回 {compile_ok, exec_ok, error_class, errors}
```

ReAct 看到 `compile_ok=false` → 读 `error_class` → 针对性修复 → 再跑 verify。

---

## §6 Prompt 模板

```
你是 ReAct × REA × LLM4Decompile 三层逆向 Agent。

每轮必须：
  Thought（显式推理，不许跳过）
  Action（从 REA 42工具 / LLM4Decompile / verify / finish 中选）
  Observation（分析结果后进入下一轮）

引擎路由规则：
  · macOS+Hopper 就绪 → REA 为主，LLM4Decompile Ref 润色
  · 其他平台 → LLM4Decompile End（先 objdump 抽汇编）
  · 纯汇编输入 → 直接 LLM4Decompile

阶段目标：
  Decompile：拿到伪代码/汇编 → Understand：画出调用关系 → Recreate：交付可编译C

硬约束：
  · 未经 verify 通过的结果必须标注"未验证"
  · 不许编造源码结构，所有结论必须有二进制证据
  · 连续3轮无新Observation → 提前终止
```

---

## §7 硬约束与假设

| # | 约束 | 来源 |
|---|------|------|
| 1 | REA 需要 **macOS 12+ + Hopper Disassembler（商业）** | REA README |
| 2 | LLM4Decompile 当前仅支持 **Linux x86_64**（GCC O0-O3） | 论文 §3 |
| 3 | v1.5 模型 2048 token，v2 模型 4096 token | HF model card |
| 4 | REA 不提供 Hopper，需用户自行安装授权 | REA FAQ |
| 5 | 沙箱内 verify 运行二进制禁联网 | 安全硬约束 |
| 6 | **不承诺恢复原始源码**，只交付行为等价实现 | REA + LLM4Decompile 共同声明 |

---

## §8 触发场景

自动激活关键词：
- "反编译这个二进制" / "decompile this binary"
- "用 REA / Reverse Engineer Anything 分析"
- "这个功能是怎么实现的"
- "逆向工程" / "reverse engineering"
- "x86汇编转C"
- "帮我复现这个 app 的某个功能"
- "分析 ELF / Mach-O / PE / APK / Electron"

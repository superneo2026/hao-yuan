# Python 契约与路径类型一致性（补丁类任务）

适用范围：无法在本地运行完整测试、只能交付源码补丁（patch-only / reference-graded）的任务。

## 核心原则

1. **先读测试，推导契约**：在不修改测试的前提下，打开与缺陷相关的现存测试，逐条读出它断言的**精确类型与结构**（key 的类型、返回值类型、异常类型、数值精度）。补丁要满足测试字面期望，而不是"看起来更合理"。
2. **容器 key 的类型必须与断言一致**：`assert x in mapping` 要求 `x` 与 `mapping` 的 key **类型完全相同**。常见坑：
   - `pathlib.Path` vs `py.path.local`：测试用 `Path(...)` 就必须用 `Path` 作 key，反之亦然。
   - `str` vs `bytes`、`str` vs `os.PathLike`、`int` vs `bool`、tuple vs list。
   - 归一化（`realpath`/`normcase`/`resolve`）会改变 key，**归一化后要保证类型不变**。
3. **最小类型一致的改动**：优先修正"key/返回值的类型来源"，而不是大范围重写。删除某个函数调用前，确认为什么要删；如果测试仍期望被删函数的行为，应改用该函数但转换其返回类型。
4. **不要伪造验证**：本地没有项目运行时/测试依赖时，不要声称"已运行测试通过"；说明"静态推导，未执行"，并给出推理依据（命中的断言行、类型来源）。

## 排查清单（Python）

- 失败断言形如 `assert A in B` / `assert A == B`：打印/推断 `type(A)` 与 `type(key)`。
- `KeyError`/查不到项：多为 key 类型或归一化差异；沿"写入 key 的位置"向上追。
- 路径相关：区分 `py.path.local`（pytest 旧 API）与 `pathlib.Path`（新 API）；两者 `==` 与 `hash` 不互通。
- 大小写/符号链接：`realpath()` 解析符号链接，`normcase()` 改大小写；测试若用真实路径，别用会被小写化的版本。
- 版本兼容：改动要兼容目标分支的 Python 版本与依赖 API。

## 交付

- 只改源码，不动测试/测试配置。
- 补丁聚焦、可 `git apply`。
- 结尾说明：根因、改了哪些文件、为何能满足测试断言、哪些部分未实际执行。

## 测试驱动 + 历史检索（强烈推荐）

1. **必须阅读相关测试**：定位并打开引用了你所改符号的现存测试（`grep -rn '<symbol>' testing/ tests/`，**不要**用 `-v` 排除 `test_*`）。测试可以读、不能改；从最近的断言里恢复精确的期望类型与值。
2. **检索仓库历史找上游模式**：`git log -S '<symbol>' -- <file>`、`git log -p -- <file>`、`git log --all --grep '<issue>'`。若历史/相邻代码已有同类修复，按测试期望复用其模式，而不是自创方案。
3. **路径/映射 key 迁移**：若某个 mapping 以路径为 key，且测试或消费方用 `pathlib.Path` 断言成员关系，则在**写入与读取两侧统一**使用 `pathlib.Path`，例如 `key = Path(str(p)).resolve()`；保留 `realpath` 语义，不要丢归一化，也不要一侧 `Path`、另一侧 `py.path.local`。
4. **最小可复现**：能构造最小片段/断言就先跑，用真实报错驱动修复；跑不了就静态推导并说明未执行。

### 反模式（本次评测的真实教训）

- 为"避免改测试"而干脆**跳过阅读测试**（如 `grep ... | grep -v test_conftest`）——会漏掉关键契约。
- 只改归一化函数却**不改 key 的类型**，导致 `assert Path(x) in mapping` 失败。


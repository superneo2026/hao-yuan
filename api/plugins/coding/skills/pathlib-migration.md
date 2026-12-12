# 路径 API 现代化（pathlib 迁移）

用于修复"路径归一化/去重"类缺陷，尤其是 `py.path.local` 与 `pathlib.Path` 混用导致
`assert Path(...) in mapping` 失败的情况。

## 触发信号（出现任一条就应做迁移）

- 函数名/用途是路径归一化（`unique_path`、`normalize`、`realpath`、`resolve`）。
- 该函数**自己的 docstring** 写着"pathlib.Path 用 resolve() 原生处理"之类，但实现仍返回 `py.path.local`。
- 附近的现代代码已用 `pathlib.Path(...).resolve()`（例如 `dir=Path().resolve()`）。
- 某 mapping 以路径为 key，测试/消费方用 `pathlib.Path` 做成员断言。

## 迁移契约（关键）

- 统一 key 类型为 `pathlib.Path`：`key = Path(str(p)).resolve()`。
- **写入与读取两侧都用同一类型**，不允许一侧 `Path`、另一侧 `py.path.local`。
- 保留 `realpath` 语义（解析符号链接），不要丢归一化；不要用会在 Windows 小写化的 `normcase` 作为去重 key。
- 迁移后 `_conftestpath2mod`、`_dirpath2confmods` 等所有以路径为 key 的容器都要一致。
- 逐处更新 producer（写入 key 的地方）与 consumer（`mapping[key]`、`key in mapping`）。
- 校验：`python -m py_compile`；能读到的相关测试尽量跑一遍做回归。

## 反面案例（本次评测真实教训）

只把 `normcase` 从归一化里删掉，却仍返回 `py.path.local`；于是 `assert PosixPath(x) in {local(x): ...}`
依然失败。**必须迁移 key 的类型，而不仅是去掉大小写归一化。**

# Smooth 上游追踪、补丁移植与云端编译规范（Cloud Agent Runbook）

本规范用于指导具备云电脑环境的个人智能体（如 Hark 等），在 `https://github.com/fursonek/smooth` 每次发布新版本时，自动拉取最新公开源码、检查并合入本地修复补丁、在云电脑上交叉编译（或原生编译）Windows x64 `smooth.exe` 并交付给用户。

---

## 1. 任务目标与状态追踪

- **上游公开仓库**：`https://github.com/fursonek/smooth`
- **基线补丁版本**：`v0.6.0`（commit `f8599a83c7216d11eca02cb884f4af203839281f`）
- **参考补丁文件**：同目录下的 `smooth-v0.6.0-tray-and-protected-window-fix.patch`（已在 `v0.6.0` 通过 `cargo fmt --all --check`、`RUSTFLAGS=-Dwarnings cargo clippy --workspace --all-targets --locked`、`cargo test --workspace` 全量 278 项测试与 Release 编译验证）。
- **状态记录**：在云电脑持久化目录保存 `last_built_tag.txt`（初始值 `v0.6.0`）。每次巡检调用 GitHub API：
  ```bash
  curl -fsSL https://api.github.com/repos/fursonek/smooth/releases/latest
  ```
  读取 `tag_name`。若与 `last_built_tag.txt` 一致则无需构建；若发现新 Tag（例如 `v0.6.1`、`v0.7.0`），启动以下完整流程。

---

## 2. 每次上游更新的执行步骤

### 步骤 1：拉取新版本并检查上游是否已原生修复
```bash
git clone --branch "$NEW_TAG" --depth 1 https://github.com/fursonek/smooth.git smooth-build
cd smooth-build
```
在应用补丁前，先对照上游 Release Notes 与下列关键文件，判断上游是否已原生解决其中某项问题：
1. `crates/platform/src/tray.rs`：上游是否已加入 Windows 11 Explorer XAML UIA 托盘补充、`NotifyIconSettings` PNG 读取、`NIM_MODIFY`/`NIM_SETVERSION` 收编、`EnumWindows`+`HWND_MESSAGE` 广播？
2. `crates/platform/src/image.rs`：上游 `from_hicon` 是否已支持 `hbmColor == NULL` 的单色图标 AND+XOR 解码？
3. `crates/shell/src/views/quick.rs` 与 `crates/shell/src/views/bar.rs`：是否仍使用 `i.available()` 过滤掉隐藏或暂未加载图标的托盘项？是否已有托盘刷新按钮与多图标防底部裁切滚动？
4. `crates/shell/src/app.rs` (`windows()`) 与 `crates/shell/src/icons.rs`：当高权限/受保护窗口的 `w.exe` 与 `w.aumid` 均为空时，是否仍会落入空字符串 `""` 导致窗口合并成 `?` 占位项？

> **原则**：若上游已原生修复其中某一项，则**保留上游实现**，只移植上游尚未修复的部分；绝不回退或破坏上游新特性。

### 步骤 2：优先尝试标准补丁自动应用
```bash
git apply --3way --reject /path/to/smooth-v0.6.0-tray-and-protected-window-fix.patch
```
- 如果返回 0 且无 `.rej` 文件：直接进入 **步骤 4（校验与编译）**。
- 如果有冲突或 `.rej` 文件：清理 `.rej` 文件，严格按照下面 **第 3 节的逐文件移植规范** 手工解决冲突并完成移植。
- 每次成功移植到新版本后，将最新的 `git diff` 覆盖保存为新版参考 `.patch`，方便下一版本增量演进。

---

## 3. 完整修复内容与架构红线（冲突时手工移植依据）

### 必须遵守的 Smooth 核心红线
1. **零空闲轮询**：绝不在 `WM_TIMER` 中周期性扫描 UIA COM；UIA 同步仅在启动 800ms `SETTLE` 定时器、Explorer 重启、打开快捷设置/固定图标页、手动点击刷新按钮，或点击到已失效的 UIA 图标时按需触发。
2. **零 DLL 注入 / 进程 Hook**：绝不向 Explorer 或其他进程注入 DLL 或安装远程钩子。
3. **禁止在 `WM_COPYDATA` 内阻塞发送消息**：在 `tray.rs` 的 `WM_COPYDATA` 处理过程中，调用方正同步阻塞在 `Shell_NotifyIconW` 里，**严禁**调用会发送 `WM_GETICON` 的 `wins::icon()`（会卡死 300ms）。只能用纯内核属性读取 `GetClassLongPtrW(GCLP_HICONSM / GCLP_HICON)` 的非阻塞 `window_class_icon`。
4. **完整保留上游 v0.6.0+ 特性**：保留 `whereabouts`（`Shell_NotifyIconGetRect` / `dwData == 3`）、`click(..., place: RECT)`、`Restart` 重启追踪器、`START_TASKBAR` (`0x574`) 异步转发、`forward_appbar` (`dwData == 0`) 共享内存重封送。
5. **多语言同步**：`crates/shell/src` 中所有 `tr("...")` 都必须在 `crates/core/src/lang/*.txt` 全部 16 种语言中存在。本补丁复用上游已有文案（`Refresh`、`Pin icons`、`In the background`、`App in the background`、`Close`、`Close all windows`、`End task`），不新增未翻译键；若未来上游删除了某个键，需同步补全全部语言文件。

### 逐文件改动说明（共 11 个文件）

1. **`crates/platform/src/image.rs`**
   - 新增 `monochrome(mask: &Pixels) -> Option<Pixels>`，按 Win32 双倍高度 AND+XOR 掩码解码单色图标（`hbmColor` 为无效句柄时）。
   - 在 `from_hicon` 中当 `color` 为 `None` 时回退到 `mask.as_ref().and_then(monochrome)`。
   - 单测：`monochrome_icon_uses_and_and_xor_masks`。

2. **`crates/platform/src/tray.rs`**
   - **`Icon` 结构与方法**：
     - 新增 `pub exe: String`（进程路径兜底）、`uia_bridge: isize`、`uia_rid: Vec<i32>`。
     - 新增 `pub fn has_callback(&self) -> bool { self.callback != 0 || self.uia_bridge != 0 }`。
   - **原生 `Shell_TrayWnd` 拦截增强**：
     - `parse(b: &[u8])`：字符串切片长度夹紧到 `b.len()` 并 2 字节对齐，支持旧版短 `NOTIFYICONDATAW`（V1 64-WCHAR `szTip`）不丢提示词。
     - `find_icon`：按 GUID 或 `(hwnd, uid)` 兜底匹配，使半途收编的图标与后续完整 `NIM_ADD` 自动合并而不重复。
     - `apply(..., known_to_explorer, ...)`：当 `forward` 返回非 0（Explorer 确认该图标已存在）时，允许在 `NIM_MODIFY` / `NIM_SETVERSION` 上收编此前漏掉的图标；首次收编且 `callback == 0` 时对目标窗口定向发送一次 `TaskbarCreated`（通过 `Host.probed` 去重），并用非阻塞 `window_class_icon` 兜底图标像素。
     - 子窗口结构：注册并创建 `TrayNotifyWnd` → `SysPager`（使用 `default_proc` 包装 `DefWindowProcW`），替代原来的 `"Static"`。
     - `announce_taskbar_created(me)`：用 `EnumWindows` + `FindWindowExW(Some(HWND_MESSAGE), ...)` 向普通顶层、隐藏拥有者窗口与 `HWND_MESSAGE` 窗口发送 `TaskbarCreated`，跳过自身 PID 与 Explorer 的 `Shell_TrayWnd`/`Shell_SecondaryTrayWnd`。
     - `WM_TIMER`：增加 800ms 一次性 `SETTLE` 定时器（启动稳定后再次通告并同步一次 UIA）；`RAISE` 定时器在 Explorer 抢回 Z 序置顶时（限流 10s）重新通告；清理已销毁窗口时保留 `guid != 0` 的纯 GUID 图标；保留上游 `Restart::tick` 逻辑。
   - **Windows 11 Explorer XAML 托盘桥 UIA 补充**（解决高权限 / SYSTEM 服务 / `HWND_MESSAGE` / 忽略 `TaskbarCreated` 应用，如 NVIDIA 容器、锐捷 SSLVPN、联想拦截弹窗等）：
     - `explorer_bridges()`：从 `taskbar::explorer_bars()` 与 Explorer 拥有的 `TopLevelWindowForOverflowXamlIsland` 下查找子窗口 `Windows.UI.Composition.DesktopWindowContentBridge`（即使 Explorer 任务栏被隐藏，桥内 UIA 树依然在线）。
     - `collect_explorer_uia()`：查询 `AutomationId == "NotifyItemIcon"` 后代元素，读取 `CurrentName` 与 `RuntimeId`；再读取 `HKCU\Control Panel\NotifyIconSettings\*` 的 `InitialTooltip`、`Publisher`、`ExecutablePath`（含 `{KnownFolderGUID}\...` 解析为真实路径）与 `IconSnapshot`（PNG 字节用 `image::decode(&b, 32)` 解码），按精确 tooltip → 前缀 tooltip → exe 词干/特征词 → 发布商品牌四级匹配，生成稳定的 `pin_key`（`reg:<key>` 或 `uia:<tip>`）。
     - `merge_icons(native, uia)`：用规范化 tooltip（`tips_match`）去重合并。
     - 公开 `refresh()`（向托盘线程发 `REFRESH_MSG`，强制重新通告 + 强制 UIA 同步）与 `sync()`（发 `SYNC_MSG`，2 秒节流 UIA 同步）。
     - `click(i, c, x, y, place) -> bool`：
       - 若 `i.uia_bridge != 0`，在后台线程 `tray-uia` 查找 UIA 元素，左键/双击调 `IUIAutomationInvokePattern::Invoke`，右键调 `IUIAutomationElement3::ShowContextMenu`（配合 `AllowSetForegroundWindow(ASFW_ANY)`）；若元素已消失则立即触发 `sync()` 清理过期项。
       - 若原生图标且 `i.callback == 0`，定向发 `TaskbarCreated` 并返回 `false`；否则按上游逻辑记录 `CLICKED`（带 `place: RECT`）并派发 Win32 回调消息，返回 `true`。
   - 单测：`pre_existing_icon_is_adopted_on_modify_when_explorer_knows_it`、`uia_supplement_deduplicates_and_matches_registry_metadata` 与短缓冲 `rubbish_is_refused` 断言，同时完整保留上游全部单测。

3. **`crates/shell/src/icons.rs`**
   - 在 `load(key, window)` 中识别 `window:<hwnd>` 前缀并直接调用 `wins::icon(h)` 提取受保护窗口图标。

4. **`crates/shell/src/state.rs`**
   - `Act` 枚举新增 `TrayRefresh`。

5. **`crates/shell/src/app.rs`**
   - `Tick` 新增 `TrayRefresh`；`Ev::Explorer` 后 600ms 调度 `Tick::TrayRefresh` 调用 `tray::refresh()`。
   - `prepare` 打开 `What::Quick(Quick::Main | Quick::Tray)` 时（非 trial 且启用替换任务栏）调用 `tray::sync()`。
   - `windows()` 中使用 `fallback_window_id(w.hwnd, &w.exe, &w.aumid)`：当 `exe` 与 `aumid` 均为空时返回 `format!("window:{}", w.hwnd)`；把对应窗口标题写入 `st.names` 并清理已关闭窗口的 `window:` 缓存。
   - 单测：`protected_windows_keep_distinct_window_ids`。

6. **`crates/shell/src/acts.rs`**
   - 处理 `Act::TrayRefresh => tray::refresh()`。
   - `tray_icon`：保留 `place: RECT` 计算；当 `t.has_callback()` 为 `true` 时按上游逻辑调用 `begin_tray_menu` + `tray::click`；否则调用 `tray::click` 试探并给出兜底交互（右键弹出 Smooth 的 `Menu::Tray`，左键/双击尝试激活该进程窗口）。

7. **`crates/shell/src/views/mod.rs`**
   - `key()` 中区分 `What::Quick(Quick::Main)` 的 `content`（`"mixer"` vs `"tray"`），防止切换混音器与可滚动托盘区时滚动位置串扰。

8. **`crates/shell/src/views/quick.rs`**
   - `tray(st)` 保留全部 `!i.of_windows()` 项（不丢弃隐藏或暂缺图标项）。
   - `tray_label` 依次回退 `tip` → `app:` 名称 → `exe` 文件名 → `class:` → `tr("App in the background")`。
   - `tray_picture` 依次回退 `tray:{i}` → `exe` 图标 → 首字图标（同时用于主网格与 `Quick::Tray` 固定列表）。
   - 标题栏“固定图标”按钮左侧新增刷新图标按钮（`g::REFRESH`、`tr("Refresh")`、`Act::TrayRefresh`）。
   - 新增 `base_height` 与 `tray_layout`，当托盘图标过多超过屏幕可用高度时转为可滚动 `ui.out.body`（在 `body()` 中绘制），避免底部电量/锁屏/设置/电源栏被裁切。
   - 单测：`many_tray_icons_scroll_instead_of_clipping_footer`。

9. **`crates/shell/src/views/bar.rs`**
   - `pinned_tray` 改为 `!t.of_windows() && t.pin_key == *key`，与快捷设置面板一致。

10. **`crates/shell/src/views/menu.rs`**
    - `Menu::App(id)` 对 `id.starts_with("window:")` 的受保护窗口隐藏无法执行的“新建窗口 / 以管理员身份运行 / 固定到栏 / 更改图标 / 隐藏”，仅保留有效的“所有窗口 / 关闭 / 结束任务”。

11. **`crates/shell/src/layout.rs`**
    - 更新 `tray_only_takes_space_for_visible_pins` 断言：已固定且运行中的隐藏托盘图标仍保持显示，未运行时托盘岛折叠。

---

## 4. 云电脑编译与校验流程

### 方案 A：Linux 云电脑交叉编译 Windows x64（最推荐：`cargo-xwin`，纯 MSVC ABI + 带图标）

**一次性环境安装（仅首次）：**
```bash
rustup target add x86_64-pc-windows-msvc
rustup component add rustfmt clippy llvm-tools
cargo install --locked cargo-xwin
# 可选：安装 clang/llvm 与 mingw-w64-tools（若需要 llvm-rc / windres 嵌入 smooth.ico 图标；即使不装也能编译出完整可用的 smooth.exe）
```

**每次新版本构建与验证：**
```bash
# 1. 格式检查
cargo fmt --all --check

# 2. 跨平台纯逻辑单测（smooth-core / smooth-motion / smooth-shapes 可直接在 Linux 上运行）
cargo test --locked -p smooth-core -p smooth-motion -p smooth-shapes

# 3. 校验全部 16 种语言翻译完整性（替代仅限 Windows 运行的 shell 单测）
python3 - <<'PY'
import pathlib, re, sys
root = pathlib.Path(".")
keys = set()
for p in (root / "crates/shell/src").rglob("*.rs"):
    text = p.read_text("utf-8")
    keys.update(re.findall(r'\btr\("((?:[^"\\]|\\.)+)"\)', text))
missing = []
for lang in sorted((root / "crates/core/src/lang").glob("*.txt")):
    if lang.name == "en.txt":
        continue
    defined = {line.split(" = ", 1)[0] for line in lang.read_text("utf-8").splitlines() if " = " in line and not line.startswith("@")}
    for k in sorted(keys):
        if k not in defined:
            missing.append((lang.name, k))
if missing:
    print("Missing translations:", missing[:20])
    sys.exit(1)
print(f"All {len(keys)} tr() keys verified across all language files.")
PY

# 4. Clippy 零告警检查（模拟上游 Windows CI）
RUSTFLAGS="-Dwarnings" cargo xwin clippy --workspace --all-targets --locked --target x86_64-pc-windows-msvc

# 5. 编译 Windows x64 Release 产物
cargo xwin build --release --locked -p smooth-shell --target x86_64-pc-windows-msvc
```
产物路径：`target/x86_64-pc-windows-msvc/release/smooth.exe`

> **Linux 备选（无 `cargo-xwin` 时用 `x86_64-pc-windows-gnu`）**：
> 必须安装 `lld` 和 `llvm-tools`（并将 `llvm-ar` 软链为 `llvm-dlltool`），并设置：
> `RUSTFLAGS="-C dlltool=/path/to/llvm-dlltool -C linker=rust-lld -C linker-flavor=ld.lld"`
> **切勿使用默认 GNU `ld`**，否则多 crate `raw-dylib` 导入表会损坏导致 Windows 启动即闪退（`0xc0000005`）。

### 方案 B：Windows 云电脑原生编译（MSVC）
```powershell
$env:RUSTFLAGS = "-Dwarnings"
cargo fmt --all --check
cargo clippy --workspace --all-targets --locked
cargo test --workspace --locked
cargo build --release --locked -p smooth-shell
target\release\smooth.exe --version
target\release\smooth.exe --render tray-quick verify-tray-zh.png light zh-cn
```
产物路径：`target\release\smooth.exe`

### 产物交付前必检项
1. **文件存在且体积正常**：通常在 2.8 MB ~ 4.0 MB 之间。
2. **仅依赖 Windows 系统 DLL**（不能出现 `libgcc_*`、`libstdc++*`、`libwinpthread*` 等 MinGW DLL）：
   ```bash
   llvm-readobj --coff-imports target/.../release/smooth.exe | grep "Name:"
   # 或 objdump -p target/.../release/smooth.exe | grep "DLL Name:"
   ```
3. **输出校验信息**：计算 `sha256sum smooth.exe`，连同本次上游版本号、上游主要更新日志摘要、补丁应用情况（自动应用还是冲突手工适配）以及编译好的 `smooth.exe` 一起交付给用户。

---

## 5. 可选提示：关于 Smooth 内置自更新

Smooth 内置会自动检查 `fursonek/smooth` 的官方 Release（定义在 `crates/core/src/release.rs` 的 `REPO` 常量）。若用户在 Smooth 内直接点官方更新弹窗，官方原版 `smooth.exe` 会覆盖掉本补丁。建议在交付时提醒用户：
- 在 Smooth 设置中关闭自动更新提示，统一等待云端 Agent 编译推送新版含补丁的 `smooth.exe`；
- 或告知 Agent 是否需要在补丁中把 `crates/core/src/config.rs` 的默认 `updates` 设为 `false`。

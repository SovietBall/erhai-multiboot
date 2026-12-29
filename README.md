<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# erhai-multiboot

一加平板 2 Pro（`erhai` / OPD2413）**平板端多系统启动项管理器**与底层多槽引导工具集。

## 项目初衷

社区项目 [yzddmr6/onepluspad-2pro-macos](https://github.com/yzddmr6/onepluspad-2pro-macos) 为一加平板 2 Pro 带来了强大的 `UniXNU` 触控启动菜单与多系统底盘。但在实际折腾更多系统时（例如再装一个 Windows on ARM、或者测试任意第三方 ARM64 `boot.img` 与 `.efi` 工具），往往需要反复连电脑手动编辑 `unixnu.toml`、手动重封 `boot_a`。

**`erhai-multiboot`** 作为一个独立伴侣项目（**不 Fork 上游内核、驱动或 `UniXNU.efi`**），核心亮点与目标就是：
- **突破限制，直接从开机菜单引导第三方 `boot.img`（原版不带）**：原版 `UniXNU.efi` 仅支持 XNU、Linux 内核与 `.efi` 应用；本项目通过自研多槽 `Stage 0`（`stage0-multi.bin`）+ 跳板应用（`slotboot.efi`），在不破坏原有 Android 与 `UniXNU` 的前提下，让你在开机菜单直接引导最多 **4 个第三方 ARM64 `boot.img`**（如 Windows on ARM UEFI 或任意自定义内核）；
- **直接在平板屏幕上可视化管理开机启动项**：增删、排序、改默认、调倒计时、管理 `.efi` 与 `boot.img` 文件，不再反复切电脑；
- 后续逐步完善本机分区管理与 [Windows on ARM (WoA)](https://github.com/zlj857857-alt/onepluspad-2pro-woa) 安装辅助流程。

---

## 核心功能：平板端触控启动管理器（MultiBoot Manager）

运行在平板 RAM 环境中的独立 LVGL 触控管理器，基于上游 1.0.1 `installer.img` 的 Linux 运行时叠加构建：

| 主界面（4 大卡排序 / 默认项 / 倒计时） | 高级启动项管理（固有系统 / boot.img / EFI） | USB 免驱网页传文件 |
| :---: | :---: | :---: |
| ![主界面](docs/screenshots/home.png) | ![高级启动项管理](docs/screenshots/manage.png) | ![USB 网页传文件](docs/screenshots/web.png) |

- **直接引导第三方 `boot.img`（原版不带）**：上传 `.img` 后在平板上点选槽位（`0–3`），自动重封 `boot_a`（保留 AVB + SHA-256 回读校验 + 标记 A 槽启动成功）并接入 `UniXNU` 启动菜单；

- **开机菜单总览与排序**：
  - 查看 `EFI/UniXNU/unixnu.toml` 启动项，支持 **`↑` / `↓` 调整顺序**、一键切换 **默认启动系统** 与 **菜单倒计时**（点选即生效并原子落盘）；
  - 安全 **「移除」** 弹窗确认：仅从菜单移除（槽位项同时释放 `boot_a` 槽位），保留 `macos_esp` 中的原镜像/EFI 文件；
  - 内置 4 大卡配额提示：截至 `onepluspad-2pro-macos` Release 1.0.1，`UniXNU` 图形美化卡片最多支持 4 个系统大卡，超过 4 项会自动退回列表菜单（不影响正常启动）。
- **一键常驻启动菜单**：
  - 在平板主页点 **「安装本工具到启动菜单」** 即可自安装到 `macos_esp/EFI/MultiBoot/manager/` 并注册启动项；后续也可在高级管理里随时隐藏或长按 3 秒卸载。
- **USB 电脑免驱网页传文件**：
  - 仅在打开 **「USB 电脑传文件」** 页面时临时挂载 USB CDC-NCM 网卡，**退出即关闭释放 USB**；
  - 内置极简 DHCP 仅下发局域网直连地址（`172.16.42.2/24`），**不下发默认网关与 DNS，绝不抢占电脑 Wi-Fi / 以太网 / 代理路由**；
  - Windows / macOS / Linux 免驱识别，浏览器打开 `http://172.16.42.1` 即可拖拽上传 `.img` 与 `.efi` 到 `macos_esp`。
- **高级启动项管理（三分类工作台）**：
  - **`固有系统`**：修改启动名称，支持按需隐藏/找回 `Android`、`Install and update`、`MultiBoot Manager` 与 `Ubuntu`（方便腾出 4 张美化大卡名额）；
  - **`boot.img 镜像`**：列出 `/EFI/MultiBoot/slots/` 内全部镜像，开关菜单显示、自定义名称、分配 `boot_a` 扩展槽位（`0–3`，自动重封保留 AVB + SHA-256 回读校验 + 标记 A 槽启动成功）；
  - **`EFI 应用`**：列出 `/EFI/` 内用户 `.efi` 文件，开关显示、设置启动参数（附带 6 KiB 测试程序 `efi-demo.efi` 可用于零键盘验证）；
  - 本机支持 **长按 3 秒彻底删除** ESP 内的镜像或 EFI 文件。
- **重建开机引导**：
  - 首次运行自动备份 `boot_a` 与 `Primary UEFI`；若系统更新覆盖了 `boot_a`，点一下即可恢复 `UniXNU` 启动菜单并把所有已配置槽位重新缝回。

---

## 快速上手

### 方式一：直接用 Release 成品（推荐）

从 GitHub Releases 下载 `multiboot-manager.img`，平板进 Fastboot 连上电脑后直接内存试跑（不刷任何分区，零风险）：

```bash
fastboot boot multiboot-manager.img
```

进入平板界面后：
1. 点击 **「安装本工具到启动菜单」**，以后开机即可直接从菜单进入，无需再连电脑；
2. 点击 **「USB 电脑传文件」**，电脑浏览器打开 `http://172.16.42.1` 上传你的 `.img` 或 `.efi`；
3. 进入 **「高级启动项管理」** 启用对应启动项并保存即可。

### 方式二：从源码构建与自测

```bash
# 1. 构建多槽 Stage 0、slotboot.efi、静态 ARM64 LVGL UI
make

# 2. 运行全套主机测试（C ASan/UBSan + Python + PersistOverlay C++ + 无头 LVGL UI）
make test

# 3. 叠加基础 1.0.1 installer.img，输出 out/multiboot-manager.img 与 out/esp-manager/
python3 tools/manager-build.py \
  --base-installer /path/to/installer.img \
  --outdir out
```

---

## 进阶工具：电脑端 CLI 与 `SHNGDATA` / APFS 无损缩容

如果你希望从电脑端批量操作，或在不重装 macOS 的前提下无损腾出 UFS 尾部空间给 Windows / Ubuntu，仓库同时提供了独立命令行工具：

### 1. 多槽 `boot_a` 打包与菜单管理（`tools/boot-pack.py` / `tools/menu-ctl.py`）

原理：通过多槽 `Stage 0`（`stage0-multi.bin`）+ 零依赖跳板应用（`slotboot.efi`），把最多 4 个第三方 ARM64 `boot.img` 挂进 96 MiB 的 `boot_a`，经 PMIC SDAM2 一次性标志位冷重启进入干净硬件环境启动。

```bash
# 挂载第三方 boot.img 到槽位 0，保留原 Android 内核、UniXNU 与 AVB 元数据
python3 tools/boot-pack.py pack \
  --base-boot boot_a.img \
  --slot 0=/path/to/custom-uefi.img \
  -o out/boot_a_multi.img

# 写入 slotboot.efi 并在 unixnu.toml 添加启动项
python3 tools/menu-ctl.py --esp /mnt/macos_esp \
  add-slot --id windows --title "Windows 11" --slot 0

# 添加任意 .efi 应用
python3 tools/menu-ctl.py --esp /mnt/macos_esp \
  add-efi --id demo --title "EFI Demo" --path /EFI/MultiBoot/efi/efi-demo.efi --args "hello=erhai"
```

### 2. 无损缩容 `SHNGDATA` / APFS 与原地修补 `BOOT.BIN`（`tools/shng-shrink.py`）

1. 在 macOS 终端先使用系统自带 `diskutil` 安全收缩 APFS 容器（示例缩到 106G，预留尾部空间）：
   ```bash
   diskutil list
   sudo diskutil apfs resizeContainer diskXs2 106g
   ```
   完成后正常关机，确保 APFS 检查点干净落盘。
2. 在平板 Linux RAM 环境或主机中先干跑检查，确认无误后加 `--execute` 原地紧缩 `SHNGDATA` 位图与数据页，并同步更新 `EFI/DARWIN/BOOT.BIN`、`BOOT.PREV.BIN`、`VERSION` 与 `scan/disk.json`：
   ```bash
   python3 tools/shng-shrink.py inspect /dev/disk/by-partlabel/macos --esp /mnt/macos_esp
   python3 tools/shng-shrink.py shrink /dev/disk/by-partlabel/macos \
     --new-size-mib 102400 --esp /mnt/macos_esp --journal /mnt/macos_esp/EFI/MultiBoot/backups/shng-journal
   # 核对计划无误后加上 --execute 执行
   ```
3. 按工具输出的 4K 扇区数用 `sgdisk` 缩小 UFS `macos` 分区末尾 LBA，在释放出的尾部空间创建新分区即可。

---

## 实战参考：Android + macOS + Windows on ARM 三系统共存案例

> 后续计划将分区管理与 WoA 辅助部署逐步集成进平板管理器；现阶段贴出我们已经在一加平板 2 Pro（512 GB，基于 `onepluspad-2pro-macos` 1.0.1 `android-macos` 布局）真机验证通过的完整案例供参考。
>
> Windows on ARM UEFI 与驱动请前往社区项目获取：[zlj857857-alt/onepluspad-2pro-woa](https://github.com/zlj857857-alt/onepluspad-2pro-woa)

1. **用本工具挂载 WoA UEFI**：
   - 将 `onepluspad-2pro-woa` 提供的 `erhai-uefi-*.img` 通过 MultiBoot Manager 网页上传到平板，在 **「高级启动项管理 → boot.img 镜像」** 分配到 `槽位 0`（命名 `Windows 11`），测试从 `UniXNU` 菜单能顺利进入 WoA UEFI。
2. **无损收缩 macOS 腾出尾部空间**：
   - 在 macOS 中执行 `sudo diskutil apfs resizeContainer disk2s2 106g` 关机；
   - 使用 `tools/shng-shrink.py shrink --new-size-mib 102400 --execute` 紧缩 `SHNGDATA` 并修补 ESP；
   - 用 `sgdisk` 将 UFS `macos` 分区缩小到 `100.0 GiB`（重启验证 macOS 正常进入且数据完好）。
3. **在尾部空闲空间创建 Windows 分区（4K 扇区）**：
   - 使用 `sgdisk` 在尾部新建 `esp`（512 MiB，GPT 类型 `EF00`，4K FAT32）和 `win`（剩余空间，GPT 类型 `0700`，4K NTFS）。
4. **部署 Windows 11 ARM64 与驱动**：
   - 若 Linux 下 WoA Mass Storage 识别不稳定，可在尾部临时划出 `winpe`（1 GiB FAT32）+ `winsetup`（约 8.5 GiB NTFS，放入 `install.wim`、WoA 驱动包和 [tools/install-win.bat](tools/install-win.bat)）通过 USB 3.0 `fastboot -S 256M flash` 极速写入；
   - 从 `UniXNU` 选 `Windows 11` 进 WinPE，在命令行运行 `D:\install-win.bat` 一键完成 `dism /Apply-Image`、驱动注入与 `bcdboot` 引导写入；
   - 装完后删除临时 `winpe`/`winsetup` 分区（或重命名 `winpe` 内的 `bootaa64.efi`），重启即可在 `UniXNU` 菜单实现 **Android / macOS / Windows 11** 三系统自由切换！

---

## 致谢、作者与开源协议

- **作者与协作**：本项目由 [@SovietBall](https://github.com/SovietBall) 发起、设计与真机测试，并与 **Google Gemini（Antigravity）** 协作完成。
- **社区致谢**：
  - [yzddmr6/onepluspad-2pro-macos](https://github.com/yzddmr6/onepluspad-2pro-macos) — 提供核心引导底盘、LVGL UI 风格框架与 RAM 运行环境设计；
  - [zlj857857-alt/onepluspad-2pro-woa](https://github.com/zlj857857-alt/onepluspad-2pro-woa) — 提供一加平板 2 Pro Windows on ARM UEFI 与驱动支持。
- **开源协议**：本项目主体采用 [BSD-2-Clause-Patent](LICENSE) 协议；独立脚本 [manager/init](manager/init) 沿用上游 `GPL-2.0-only` 协议。完整版权与第三方组件声明见 [NOTICE](NOTICE)。

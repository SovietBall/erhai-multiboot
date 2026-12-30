<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# erhai-multiboot

一加平板 2 Pro（`erhai` / OPD2413）**平板端多系统启动与存储管理器（Erhai MultiBoot Manager）**、**macOS APFS 扩缩容向导（SHNGDATA Wizard）**及底层多槽引导工具集。

## 项目初衷

社区项目 [yzddmr6/onepluspad-2pro-macos](https://github.com/yzddmr6/onepluspad-2pro-macos) 为一加平板 2 Pro 带来了强大的 `UniXNU` 触控启动菜单与多系统底盘。但在实际折腾多系统共存时（例如在已有 `Android + macOS` 上无损再装一个 Windows on ARM，或者引导任意第三方 ARM64 `boot.img` 与 `.efi` 工具），往往需要反复连电脑手动编辑 `unixnu.toml`、手敲 `diskutil` / `sgdisk`、手动重封 `boot_a` 或折腾容易卡死的 WinPE。

**`erhai-multiboot`** 作为独立伴侣项目（**不 Fork 上游内核、驱动或 `UniXNU.efi`**），核心能力包括：
- **直接从开机菜单引导第三方 `boot.img`（原版不带）**：通过自研多槽 `Stage 0`（`stage0-multi.bin`）+ 跳板应用（`slotboot.efi`），在不破坏原有 Android 与 `UniXNU` 的前提下，在开机菜单直接引导最多 **4 个第三方 ARM64 `boot.img`**（如 Windows on ARM UEFI 或任意自定义内核）；
- **平板端触控启动项 + 分区与存储管理**：在平板屏幕上可视化管理开机菜单、无损扩缩 `SHNGDATA`、增删改名/格式化尾部自由分区（FAT32 / 4K NTFS / EXT4 / exFAT）、经 USB 虚拟磁盘（NBD / iSCSI）暴露指定分区给电脑；
- **多分区免驱网页文件管理器（USB + Wi-Fi）**：无需驱动即可经 USB 或局域网 Wi-Fi 直接浏览与上传 8 GB+ 大文件到 `macos_esp` 与尾部 FAT32 / 4K NTFS / EXT4 分区；
- **免 WinPE 全自动 Windows 11 ARM64 直写部署**：直接从平板上的标准 Windows 11 ARM64 `.iso` 流式直写 4K NTFS 目标分区并生成直启 System Store BCD，首启全自动校准时钟、导入证书并静默注入 [zlj857857-alt/onepluspad-2pro-woa](https://github.com/zlj857857-alt/onepluspad-2pro-woa) 驱动包，直达带触控的 OOBE；
- **macOS 原生伴侣应用（`SHNGDATA Wizard`）**：位于 [macos/SHNGDATAWizard/](macos/SHNGDATAWizard/) 的原生 ARM64 SwiftUI 应用，在 macOS 内图形化安全收缩或扩展 APFS 容器，彻底告别手敲 `diskutil`。

---

## 核心功能一览

### 1. 平板端触控管理器（Erhai MultiBoot Manager v0.4.4）

运行在平板 RAM 环境中的独立 LVGL 触控管理器，基于上游 1.0.1 `installer.img` 的 Linux 运行时叠加构建：

| 主界面（启动菜单与功能入口） | 分区与存储管理（SHNGDATA 扩缩 / 尾部 CRUD） | 免 WinPE Windows 11 全自动部署 |
| :---: | :---: | :---: |
| ![主界面](docs/screenshots/home.png) | ![分区管理](docs/screenshots/partitions.png) | ![Windows 全自动部署](docs/screenshots/windeploy.png) |

| 高级启动项管理（固有系统 / boot.img / EFI） | USB / Wi-Fi 网页传文件 |
| :---: | :---: |
| ![高级启动项管理](docs/screenshots/manage.png) | ![网页传文件](docs/screenshots/web.png) |

- **直接引导第三方 `boot.img`（原版不带）**：上传 `.img` 后在平板上点选槽位（`0–3`），自动重封 `boot_a`（保留 AVB + SHA-256 回读校验 + 标记 A 槽启动成功）并接入 `UniXNU` 启动菜单；
- **开机菜单总览与高级管理**：
  - 支持 **`↑` / `↓` 调整顺序**、一键切换 **默认启动系统** 与 **菜单倒计时**（原子落盘）；
  - 三分类工作台（`固有系统` / `boot.img 镜像` / `EFI 应用`），支持按需隐藏固有项（腾出 `UniXNU` 美化界面 4 大卡配额）与长按 3 秒彻底删除 ESP 内文件；
  - 一键 **「安装本工具到启动菜单」** 常驻 `macos_esp/EFI/MultiBoot/manager/`，以及 **「重建开机引导」** 在系统更新覆盖 `boot_a` 后一键恢复菜单与槽位。
- **分区与存储管理**：
  - 严格只读保护 Android 与系统底层分区（`#1` 至 `macos_esp`），仅对 `SHNGDATA`（`macos`）与尾部自由分区开放操作；
  - **无损缩容 / 向后扩容 `SHNGDATA`**：自动校验内部 APFS 收缩后剩余空间，原地紧缩/偏移 `SHNGDATA` 位图与数据页，同步修补 `EFI/DARWIN/{BOOT.BIN,BOOT.PREV.BIN,VERSION,scan/disk.json}` 并调整 GPT 分区边界；
  - **尾部自由分区管理**：支持新建（支持触控键盘直接输入容量）、删除、重命名与格式化（4K 扇区 FAT32 / NTFS / EXT4 / exFAT）；
  - **USB 挂载分区给电脑**：将选中的尾部自由分区（豁免支持 `macos_esp`）组合成虚拟 GPT 磁盘，通过 USB 网卡同时提供 **NBD**（Linux）与 **iSCSI**（Windows 内置发起程序，附一键 PowerShell 脚本），带退出锁防止热拔损坏数据。
- **多分区免驱网页文件管理（USB + Wi-Fi）**：
  - 打开页面才临时启用 USB CDC-NCM 网卡（`172.16.42.1`，内置极简 DHCP **不下发网关与 DNS，绝不抢占电脑网络**），退出即释放；
  - 同步支持平板连接 Wi-Fi 无线传文件，电脑/手机浏览器直接上传 8 GB+ Windows ISO 与驱动包到 4K NTFS / FAT32 / EXT4 分区。
- **免 WinPE Windows 11 ARM64 全自动部署向导**：
  - 采用三分区架构（目标 `esp` FAT32 + 目标 `win` 4K NTFS + 存放 ISO/驱动包的第三分区 NTFS/EXT4），无需制作或启动 WinPE；
  - 内置纯 Python UDF/ISO9660 解析器 + 静态链接 `libntfs-3g` 的定制版 `wimlib-imagex`，直接从 ISO 切片流式解压 `install.wim` / `install.esd` 到 4K NTFS 分区；
  - 自动提取匹配版本的 `bootmgfw.efi` / `bootaa64.efi` / 字体与策略，并原地构造合法 Microsoft System Store 直启 `BCD`；
  - 自动注入 `Unattend.xml` + `SetupComplete.cmd` + `sync_clock.ps1`：首启自动启用 `BypassNRO`（免联网本地账号）、将平板默认 `2024` RTC 时钟校准至证书有效期内、依次导入 `Root` CA 与 `TrustedPublisher` 证书；若 `specialize` 阶段受 `Code Integrity` 拦截（`0xE0000243`），自动在首次重启前临时开启 `testsigning`，重启进入 `SetupComplete.cmd` 一口气装完 `01_qcom_smmu` 与全部 21 套驱动并执行 `pnputil /scan-devices`，随后自动恢复 `testsigning=off` 保持后续无“测试模式”水印的 `RootDSE` 启动，直接进入**触控可用**的 OOBE。

### 2. macOS 伴侣应用：`SHNGDATA Wizard`

<p align="center">
  <img src="docs/screenshots/shngdata-wizard.png" alt="SHNGDATA Wizard" width="680">
</p>

源码位于 [macos/SHNGDATAWizard/](macos/SHNGDATAWizard/)（原生 ARM64 SwiftUI，支持 macOS 14+），用于配合平板端完成 `SHNGDATA` 扩缩容的 macOS 侧步骤：
- 自动识别平板内部的 `SHNGDATA` 逻辑磁盘与 APFS 容器，可视化展示已用空间、最小可收缩边界与可回收/可扩展空间；
- **收缩模式（腾出尾部空间）**：图形化滑动或输入目标容量，一键调用系统 `diskutil apfs resizeContainer` 安全收缩容器并提示关机回到平板端缩容；
- **扩容模式（吃进新增空间）**：当平板端已把尾部空闲空间扩给 `SHNGDATA` 后，一键将 APFS 容器无损扩满整块逻辑盘；
- 仓库已内置 GitHub Actions（[.github/workflows/macos-wizard.yml](.github/workflows/macos-wizard.yml)），同时 Releases 直接提供预编译 `SHNGDATA-Wizard-*-arm64.dmg`。

---

## 实战案例：在 `Android + macOS` 基础上无损新增 `Windows 11 ARM64`

以下流程已在一加平板 2 Pro（512 GB，原 `onepluspad-2pro-macos` 1.0.1 `android-macos` 布局）完整真机跑通，全程**免命令行、免 WinPE**：

### 准备工作
1. 从本仓库 [GitHub Releases](https://github.com/SovietBall/erhai-multiboot/releases) 下载：
   - `multiboot-manager.img`（平板端管理器）
   - `SHNGDATA-Wizard-0.3.3-arm64.dmg`（macOS 侧 APFS 扩缩向导）
2. 从社区项目 [zlj857857-alt/onepluspad-2pro-woa](https://github.com/zlj857857-alt/onepluspad-2pro-woa) 下载：
   - 通用免测试模式 UEFI 镜像（如 `erhai-uefi-20261223-rootdse-universal.img`）
   - 21 合 1 标准驱动包（如 `Erhai-WoA-Drivers-Standard-*.zip`）
3. 准备一份标准 **Windows 11 ARM64 `.iso`** 镜像（请务必先阅读下方「实测镜像反馈」）。

### 完整步骤

1. **在 macOS 中用 `SHNGDATA Wizard` 收缩 APFS 容器**
   - 在平板 macOS 中打开 `SHNGDATA-Wizard-0.3.3-arm64.dmg`，运行 `SHNGDATA Wizard.app`；
   - 选择收缩容器，将 macOS 逻辑容量缩到目标大小（例如留 `106 GB` 给 macOS，其余留给 Windows）；
   - 等待 `diskutil` 校验与收缩完成，**正常关机**（确保 APFS 检查点干净落盘）。

2. **启动平板端 `Erhai MultiBoot Manager` 并安装常驻**
   - 平板进 Fastboot 连接电脑，内存试跑管理器（不改动任何分区）：
     ```bash
     fastboot boot multiboot-manager.img
     ```
   - 进入主界面后，点击 **「安装本工具到启动菜单」**，以后开机即可直接从 `UniXNU` 菜单进入。

3. **在平板端无损缩容 `SHNGDATA` 并划分 Windows 三分区**
   - 点击 **「分区与存储管理」** → 选中 `#18 macos (SHNGDATA)` → 点击 **「无损缩容」** 释放尾部空闲空间；
   - 选中底部的 **「尾部空闲空间」**，依次新建三个分区：
     1. **`esp`**：`512 MiB`，格式化为 **FAT32**（GPT 类型自动设为 EFI System / `EF00`）；
     2. **`win`**：建议 `≥ 60 GiB`（按剩余空间自由分配），格式化为 **4K NTFS**；
     3. **`winstore`**（临时安装包分区）：`12–16 GiB`，格式化为 **4K NTFS**（用来放 ISO 和驱动包，装完 Windows 后可随时删掉并把空间回收）。

4. **通过网页文件管理器上传 UEFI、ISO 与驱动包**
   - 返回主页点击 **「多分区文件管理 (USB/Wi-Fi)」**，电脑连 USB 打开 `http://172.16.42.1`（或连接同一 Wi-Fi 打开屏幕显示的局域网地址）：
     - 切换到 **`macos_esp`**：将 `erhai-uefi-*.img` 上传到 `/EFI/MultiBoot/slots/`；
     - 切换到 **`winstore`**：将 Windows 11 ARM64 `.iso` 与 `Erhai-WoA-Drivers-Standard-*.zip` 上传到根目录。
   - 退出文件管理，进入 **「高级启动项管理 → boot.img 镜像」**，选中 `erhai-uefi-*.img`，启用菜单显示、命名为 `Windows 11`、分配到 **`槽位 0`** 并保存。

5. **一键免 WinPE 直写部署 Windows 11 ARM64**
   - 返回主页点击 **「Windows 全自动部署」**；
   - 依次选定：目标 EFI（`esp`）、目标系统分区（`win`）、安装包所在分区（`winstore`）、扫描到的 `.iso` 与目标 Windows 版本、驱动包 `.zip`；
   - 保持默认勾选（跳过联网账号 `BypassNRO` / 自动注入驱动与证书 / 桌面保留 ErhaiWoA 工具箱 / 部署前快速格式化目标 Win 分区），点击 **「开始免 WinPE 直写部署」**；
   - 等待进度走到 `100%`（全程约数分钟），点击重启。

6. **首次开机全自动装驱动进入 OOBE**
   - 开机在 `UniXNU` 菜单选择 **`Windows 11`**；
   - 首次启动会自动完成系统准备、校准时钟、导入证书并自动重启一次完成两段式 21 套驱动静默安装，随后自动恢复无水印 `RootDSE` 状态，直接进入 **触控立即可用** 的 Windows 11 OOBE 界面（支持离线本地账号）；
   - 安装全部完成后，可按需回到 MultiBoot Manager 删除临时 `winstore` 分区并回收空间。

---

## 实测镜像反馈与已知现象

> 以下为真机实测记录，供选镜像时避坑参考：

1. **Windows 11 26H1（Build 28000.3782 / 2026 年 12 月版本）卡蓝 Logo**：
   - 实测 UUP Dump 自行合成的 `26H1` 镜像，以及从 [massgrave.dev/windows_arm_links](https://massgrave.dev/windows_arm_links) 下载的 **`Windows 11 Consumer 26H1 Build - 28000.3782 (December 2026)`**，在当前 WoA UEFI 下均会在首次启动时卡在蓝色 Windows Logo（不转圈），疑似该批次累积更新补丁与当前 UEFI / 启动链不兼容所致。
2. **Windows 11 26H2（微软下载页镜像）可完整跑通，但 GPU 暂不可用**：
   - 从微软下载页 [microsoft.com/en-us/software-download/windows11](https://www.microsoft.com/en-us/software-download/windows11) 获取的 Windows 11 ARM64 `26H2` 镜像可以无卡顿完整跑通本工具的免 WinPE 直写部署、自动证书/驱动注入与 OOBE（触控、Wi-Fi、音频、背光等正常）；
   - **已知限制**：在 `26H2` 下 `Adreno 830` 显卡会直接“消失”——设备管理器中根本找不到 `Qualcomm Adreno 830` 显卡节点（连黄色叹号设备都没有，显示适配器下仅剩 `Microsoft Basic Display Driver`，手动安装 GPU 驱动也无法匹配到硬件）；此为系统版本与上游 WoA 驱动/UEFI 适配问题，需等待 [zlj857857-alt/onepluspad-2pro-woa](https://github.com/zlj857857-alt/onepluspad-2pro-woa) 后续更新。

---

## 从源码构建与测试

### 1. 构建平板端管理器（Linux 主机，需 `aarch64-linux-gnu-gcc`、`clang`、`lld`、`python3`）

```bash
# 构建多槽 Stage 0、slotboot.efi、静态 ARM64 LVGL UI、erhai-ntfs/mkntfs 与 wimlib-imagex
make

# 运行全套主机集成测试（C ASan/UBSan + Python + PersistOverlay C++ + 4K NTFS + 直启 BCD + 无头 LVGL UI）
make test

# 叠加基础 1.0.1 installer.img，输出 out/multiboot-manager.img 与 out/esp-manager/
python3 tools/manager-build.py \
  --base-installer /path/to/installer.img \
  --outdir out
```

### 2. 构建 macOS 伴侣应用 `SHNGDATA Wizard`（macOS ARM64）

```bash
BUILD_DMG=1 macos/SHNGDATAWizard/build.sh out
# 输出 out/SHNGDATA Wizard.app 与 out/SHNGDATA-Wizard-0.3.3-arm64.dmg
```

### 3. 独立电脑端 CLI 工具

仓库同时保留了完整的独立 CLI 工具链供高级玩家批量操作：
- [`tools/boot-pack.py`](tools/boot-pack.py)：多槽 `boot_a` 打包与解析（保留原 Android 内核、`UniXNU` 与 AVB 元数据）；
- [`tools/menu-ctl.py`](tools/menu-ctl.py)：命令行管理 `EFI/UniXNU/unixnu.toml` 与 `slotboot.efi`；
- [`tools/shng-shrink.py`](tools/shng-shrink.py)：离线干跑检查与原地扩缩 `SHNGDATA` 位图、同步修补 `EFI/DARWIN/` 启动元数据。

---

## 致谢、作者与开源协议

- **作者与协作**：本项目由 [@SovietBall](https://github.com/SovietBall) 发起、设计与真机测试，并与 **Google Gemini（Antigravity）** 协作完成。
- **社区致谢**：
  - [yzddmr6/onepluspad-2pro-macos](https://github.com/yzddmr6/onepluspad-2pro-macos) — 提供核心引导底盘、LVGL UI 风格框架与 RAM 运行环境设计；
  - [zlj857857-alt/onepluspad-2pro-woa](https://github.com/zlj857857-alt/onepluspad-2pro-woa) — 提供一加平板 2 Pro Windows on ARM UEFI 与 21 合 1 驱动包支持。
- **开源协议**：本项目主体采用 [BSD-2-Clause-Patent](LICENSE) 协议；独立脚本 [manager/init](manager/init) 沿用上游 `GPL-2.0-only` 协议，[manager/ntfs/erhai-ntfs.c](manager/ntfs/erhai-ntfs.c) 采用 `GPL-2.0-or-later` 协议。完整版权与第三方静态链接组件（LVGL、cJSON、NTFS-3G、wimlib、7-Zip）声明见 [NOTICE](NOTICE)。

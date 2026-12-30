/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Copyright (c) 2026 yzddmr6
 * Copyright (c) 2026 Erhai MultiBoot contributors
 * Origin: https://github.com/yzddmr6/onepluspad-2pro-macos (boot/installer/ui/ui.c, adapted)
 *
 * Touch screens of Erhai MultiBoot Manager v0.2.1 (3392x2400 landscape, dark minimalist palette &
 * Noto Sans CJK SC typography, touch targets >= 120 px).
 */
#include <ctype.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "ui.h"

#define W 3392
#define H 2400
#define M 160

#define C_BG      0x0A0B0E
#define C_IDLE    0x14161B
#define C_SEL     0x20242D
#define C_BDR     0x262A33
#define C_BDR_SEL 0xE8ECF4
#define C_WELL    0x1B1E26
#define C_FG      0xF2F4F8
#define C_MUTED   0x8E94A0
#define C_AMBER   0xF5B971
#define C_PRESSED 0xC9CED8

#define C_BLUE_BG 0x1B283D
#define C_BLUE_FG 0x9CBEFF
#define C_OK_BG   0x132A1F
#define C_OK_FG   0x82DAA4
#define C_ERR_BG  0x2D1618
#define C_ERR_FG  0xF87171
#define C_WARN_BG 0x2B2112

/* ---- localized strings ---- */

enum {
    S_HEADER, S_FOOTER, S_PLUGGED, S_OTHER_LANG,
    S_ENTRIES_TITLE, S_ENTRIES_QUOTA, S_AUTO_SAVE, S_SAVED, S_NO_ENTRIES,
    S_OVERFLOW_WARN, S_REPAIR_NOW,
    S_BADGE_DEFAULT, S_SET_DEFAULT, S_REMOVE,
    S_MODAL_RM_TITLE, S_MODAL_RM_BODY, S_CANCEL, S_CONFIRM_RM,
    S_ACTIONS_TITLE, S_ADV_MANAGE, S_PART_MANAGE, S_PART_SUB, S_WINDEPLOY_BTN, S_WINDEPLOY_SUB, S_USB_TRANSFER, S_USB_SUB, S_WIFI_BTN, S_WIFI_SUB,
    S_INSTALL_SELF, S_UPDATE_SELF, S_SELF_INSTALLED,
    S_REBUILD_BOOT, S_REBUILD_SUB, S_REBUILD_NEEDED,
    S_TIMEOUT_TITLE, S_TIMEOUT_MANUAL,
    S_REBOOT, S_FASTBOOT, S_POWEROFF,

    S_MGR_TITLE, S_BACK_HOME, S_TAB_BUILTIN, S_TAB_SLOT, S_TAB_EFI,
    S_IN_MENU, S_IN_MENU_SLOT, S_NOT_IN_MENU,
    S_EMPTY_BUILTIN, S_EMPTY_SLOT, S_EMPTY_EFI, S_PICK_LEFT,
    S_SHOW_IN_MENU, S_TOGGLE_ON, S_TOGGLE_OFF, S_CORE_LOCKED,
    S_FIELD_TITLE, S_FIELD_TITLE_HINT, S_ASCII_HINT, S_FIELD_ARGS, S_FIELD_ARGS_HINT,
    S_PICK_SLOT_NUM, S_SLOT_N, S_SLOT_OCCUPIED,
    S_SAVE_ITEM, S_SAVING, S_DELETE_FILE, S_UNINSTALL_MGR, S_HIDE_KB,
    S_MODAL_DEL_TITLE, S_MODAL_DEL_WARN, S_MODAL_UNINST_TITLE, S_MODAL_UNINST_WARN, S_HOLD_3S, S_DELETING,
    S_SPLASH_SUB, S_SPLASH_DEFAULT,

    S_WEB_TITLE, S_WEB_SUB, S_WEB_STEP1, S_WEB_STEP2, S_WEB_STEP3,
    S_WEB_WAIT, S_WEB_UPLOADED, S_WEB_DONE_HOME, S_WEB_DONE_MGR, S_WEB_GO_WIFI,

    S_WIFI_TITLE, S_WIFI_SCAN, S_WIFI_SCANNING, S_WIFI_EMPTY, S_WIFI_PSK, S_WIFI_PSK_HINT,
    S_WIFI_CONNECT, S_WIFI_DISCONNECT, S_WIFI_GO_WEB, S_WIFI_OPEN_NET,

    S_PM_TITLE, S_PM_READONLY_BADGE, S_PM_TAIL_BADGE, S_PM_FREE_BADGE, S_PM_ESP_EXEMPT_BADGE,
    S_PM_LOCKED_DESC, S_PM_ESP_EXEMPT_DESC,
    S_PM_GROW_TITLE, S_PM_GROW_BTN, S_PM_SHRINK_TITLE, S_PM_SHRINK_BTN, S_PM_KB_SIZE_HINT,
    S_PM_TAIL_RENAME_TITLE, S_PM_TAIL_RENAME_BTN,
    S_PM_TAIL_FMT_TITLE, S_PM_TAIL_FMT_BTN, S_PM_TAIL_DEL_BTN,
    S_PM_NEW_TITLE, S_PM_NEW_NAME, S_PM_NEW_SIZE, S_PM_NEW_FS, S_PM_NEW_BTN,
    S_PM_USB_EXPORT_BTN, S_PM_USB_SEL_TITLE, S_PM_USB_SEL_WARN, S_PM_USB_SEL_EMPTY, S_PM_USB_HOLD_START,
    S_USB_EXP_TITLE, S_USB_EXP_LOCKED_BADGE, S_USB_EXP_RISK_BANNER,
    S_USB_EXP_STOP_OK, S_USB_EXP_STOP_LOCKED, S_USB_EXP_FORCE_BTN, S_USB_EXP_REFRESH,
    S_PM_HOLD_CONFIRM, S_PM_WORKING, S_PM_BUSY_WARN,
    S_WD_TITLE, S_WD_GO_PARTS, S_WD_GO_WEB, S_WD_RESCAN, S_WD_START_BTN, S_WD_REBOOT_NOW,
    S_COUNT
};

static const char *const STR[S_COUNT][2] = {
    [S_HEADER]           = { "一加平板 2 Pro · MultiBoot 启动管理", "OnePlus Pad 2 Pro · MultiBoot Manager" },
    [S_FOOTER]           = { "© SovietBall · Co-built with Gemini (Antigravity) · 致谢 yzddmr6/onepluspad-2pro-macos",
                             "© SovietBall · Co-built with Gemini (Antigravity) · Credits: yzddmr6/onepluspad-2pro-macos" },
    [S_PLUGGED]          = { "已接电源", "charging" },
    [S_OTHER_LANG]       = { "English", "中文" },

    [S_ENTRIES_TITLE]    = { "启动菜单项", "Boot Menu Entries" },
    [S_ENTRIES_QUOTA]    = { "共 %d 项 · 美化菜单上限 %d 大卡（上下箭头可调顺序）", "%d entries · Graphical picker max %d cards (use arrows to reorder)" },
    [S_AUTO_SAVE]        = { "点选即生效", "Tap to save" },
    [S_SAVED]            = { "✓ 已保存", "✓ Saved" },
    [S_NO_ENTRIES]       = { "未找到启动项（请检查 macos_esp/EFI/UniXNU/unixnu.toml）", "No boot entries found in EFI/UniXNU/unixnu.toml" },
    [S_OVERFLOW_WARN]    = { "提示：截至 macOS Release 1.0.1，美化菜单暂不支持超过 4 个大卡，超出将退回列表菜单（不影响启动）",
                             "Note: Up to macOS Release 1.0.1, graphical picker supports max 4 cards; >4 falls back to list mode." },
    [S_REPAIR_NOW]       = { "立即修复", "Repair Now" },

    [S_BADGE_DEFAULT]    = { "默认", "Default" },
    [S_SET_DEFAULT]      = { "设为默认", "Set Default" },
    [S_REMOVE]           = { "移除", "Remove" },
    [S_MODAL_RM_TITLE]   = { "移除启动项「%s」？", "Remove \"%s\" from boot menu?" },
    [S_MODAL_RM_BODY]    = { "此操作仅从开机启动菜单移除该项目（若为 boot.img 槽位会同时释放 boot_a 槽位），不会修改或删除保存在 macos_esp 中的原启动文件。",
                             "Removes this entry from the boot menu (and clears its boot_a slot if applicable). The original file in macos_esp is NOT modified or deleted." },
    [S_CANCEL]           = { "取消", "Cancel" },
    [S_CONFIRM_RM]       = { "确认移除", "Remove" },

    [S_ACTIONS_TITLE]    = { "管理与操作", "Actions" },
    [S_ADV_MANAGE]       = { "高级启动项管理", "Advanced Boot Manager" },
    [S_PART_MANAGE]      = { "分区与存储管理", "Partition & Storage Manager" },
    [S_PART_SUB]         = { "SHNGDATA 扩/缩容 · 尾部分区增删格式化", "SHNGDATA resize · tail partition CRUD" },
    [S_WINDEPLOY_BTN]    = { "Windows 全自动部署", "Windows 11 Auto-Deploy" },
    [S_WINDEPLOY_SUB]    = { "平板免键盘一键装 Win11 ARM64 · 自动注驱动与证书", "Zero-keyboard Win11 ARM64 installer · auto drivers & certs" },
    [S_USB_TRANSFER]     = { "多分区文件管理 (USB/Wi-Fi)", "Web File Manager (USB/Wi-Fi)" },
    [S_USB_SUB]          = { "支持 macos_esp / FAT32 / EXT4 / NTFS（8GB+ 大文件）", "macos_esp / FAT32 / EXT4 / NTFS (8GB+ streaming)" },
    [S_WIFI_BTN]         = { "Wi-Fi 无线网络", "Wi-Fi Network" },
    [S_WIFI_SUB]         = { "连接后支持手机扫码无线传文件（脱离数据线）", "Connect for QR-code wireless file transfer" },
    [S_INSTALL_SELF]     = { "安装本工具到启动菜单", "Install Manager to Boot Menu" },
    [S_UPDATE_SELF]      = { "更新本工具到启动菜单", "Update Manager in Boot Menu" },
    [S_SELF_INSTALLED]   = { "✓ 本工具已常驻启动菜单", "✓ Installed in Boot Menu" },
    [S_REBUILD_BOOT]     = { "重建开机引导", "Rebuild Boot Loader" },
    [S_REBUILD_SUB]      = { "安卓/macOS 更新覆盖 boot_a 后恢复菜单与槽位", "Restore menu & slots after OS updates" },
    [S_REBUILD_NEEDED]   = { "检测到引导缺失，点此一键恢复", "Boot loader modified — tap to restore" },
    [S_TIMEOUT_TITLE]    = { "启动菜单倒计时", "Boot Menu Timeout" },
    [S_TIMEOUT_MANUAL]   = { "不自动", "Manual" },
    [S_REBOOT]           = { "重启", "Reboot" },
    [S_FASTBOOT]         = { "Fastboot", "Fastboot" },
    [S_POWEROFF]         = { "关机", "Power Off" },

    [S_MGR_TITLE]        = { "高级启动项管理", "Advanced Boot Manager" },
    [S_BACK_HOME]        = { "返回主页", "Back" },
    [S_TAB_BUILTIN]      = { "固有系统", "Built-in Systems" },
    [S_TAB_SLOT]         = { "boot.img 镜像", "boot.img Images" },
    [S_TAB_EFI]          = { "EFI 应用", "EFI Apps" },
    [S_IN_MENU]          = { "已在菜单", "In Menu" },
    [S_IN_MENU_SLOT]     = { "已在菜单 · 槽位 %d", "In Menu · Slot %d" },
    [S_NOT_IN_MENU]      = { "未加入菜单", "Hidden" },
    [S_EMPTY_BUILTIN]    = { "未检测到固有系统", "No built-in systems found" },
    [S_EMPTY_SLOT]       = { "还没有 .img 文件\n请点右上角「USB 电脑传文件」从电脑拖拽上传", "No .img files yet.\nTap \"USB Web File Transfer\" above to upload." },
    [S_EMPTY_EFI]        = { "还没有自定义 .efi 文件\n请点右上角「USB 电脑传文件」从电脑拖拽上传", "No custom .efi files yet.\nTap \"USB Web File Transfer\" above to upload." },
    [S_PICK_LEFT]        = { "请在左侧列表选择一项进行配置", "Select an item on the left to configure" },
    [S_SHOW_IN_MENU]     = { "显示在开机启动菜单", "Show in Boot Menu" },
    [S_TOGGLE_ON]        = { "显示（已启用）", "Shown (Enabled)" },
    [S_TOGGLE_OFF]       = { "隐藏（不显示）", "Hidden (Off)" },
    [S_CORE_LOCKED]      = { "核心系统 · 始终显示在开机菜单（仅允许修改名称）", "Core system · Always shown in boot menu (rename only)" },
    [S_FIELD_TITLE]      = { "开机菜单显示名称", "Boot Menu Display Name" },
    [S_FIELD_TITLE_HINT] = { "点击输入英文/数字名称，如 Windows 11", "Tap to enter ASCII name, e.g. Windows 11" },
    [S_ASCII_HINT]       = { "仅支持英文、数字及常用符号（受 UniXNU 启动菜单字体限制）", "Printable ASCII only (required by UniXNU boot menu font)" },
    [S_FIELD_ARGS]       = { "启动参数（可选）", "Launch Arguments (optional)" },
    [S_FIELD_ARGS_HINT]  = { "留空即可", "Optional" },
    [S_PICK_SLOT_NUM]    = { "写入 boot_a 槽位 (0–3)", "Target boot_a Slot (0–3)" },
    [S_SLOT_N]           = { "槽位 %d", "Slot %d" },
    [S_SLOT_OCCUPIED]    = { "槽位 %d · 已占", "Slot %d · Used" },
    [S_SAVE_ITEM]        = { "保存此项设置", "Save Settings" },
    [S_SAVING]           = { "正在写入…", "Writing…" },
    [S_DELETE_FILE]      = { "删除文件", "Delete File" },
    [S_UNINSTALL_MGR]    = { "卸载本工具", "Uninstall" },
    [S_HIDE_KB]          = { "收起键盘", "Hide Keyboard" },
    [S_MODAL_DEL_TITLE]  = { "彻底删除本地文件？", "Permanently Delete File?" },
    [S_MODAL_DEL_WARN]   = { "此操作将从 macos_esp 永久删除该文件（若已加入启动菜单也会一并移除并释放槽位），删除后无法恢复！",
                             "This permanently deletes the file from macos_esp (and removes any boot entry/slot referencing it). Cannot be undone!" },
    [S_MODAL_UNINST_TITLE] = { "卸载常驻 MultiBoot Manager？", "Uninstall MultiBoot Manager?" },
    [S_MODAL_UNINST_WARN]  = { "此操作将删除 macos_esp/EFI/MultiBoot/manager/ 并从开机菜单移除本工具；不会影响你已添加的系统和镜像，随时可用 fastboot boot 重新安装。",
                               "Deletes /EFI/MultiBoot/manager/ and removes the menu entry. Your installed OS entries and images stay untouched." },
    [S_HOLD_3S]          = { "按住 3 秒彻底删除", "Hold 3 s to Delete" },
    [S_DELETING]         = { "正在删除…", "Deleting…" },
    [S_SPLASH_SUB]       = { "一加平板 2 Pro · 多系统启动管理", "OnePlus Pad 2 Pro · MultiBoot Manager" },
    [S_SPLASH_DEFAULT]   = { "正在初始化存储与启动项，请稍候…", "Initializing storage and boot entries…" },

    [S_WEB_TITLE]        = { "USB / Wi-Fi 多分区文件管理", "USB / Wi-Fi File Manager" },
    [S_WEB_SUB]          = { "支持 macos_esp 与尾部分区（FAT32 / EXT4 / NTFS 8GB+ 大镜像直写），退出后自动卸载释放",
                             "Supports macos_esp & tail partitions (FAT32 / EXT4 / NTFS 8GB+ streaming); unmounts on exit" },
    [S_WEB_STEP1]        = { "1. 有线：USB-C 直连电脑，打开上方 USB 地址（不接管电脑上网路由）", "1. USB: Connect USB-C and open USB URL (never hijacks PC routing)" },
    [S_WEB_STEP2]        = { "2. 无线：连接 Wi-Fi 后手机/电脑扫码或打开局域网地址即可传文件", "2. Wi-Fi: Scan QR code or open LAN URL from any phone/PC" },
    [S_WEB_STEP3]        = { "3. 顶部可切「快速上传(.img/.efi)」或「多分区文件管理(含 NTFS)」", "3. Switch between Quick Upload and Multi-Partition Browser (incl. NTFS)" },
    [S_WEB_WAIT]         = { "等待上传文件…", "Waiting for file uploads…" },
    [S_WEB_UPLOADED]     = { "已上传 %d 个文件 · 最新：%s", "Uploaded %d file(s) · Latest: %s" },
    [S_WEB_DONE_HOME]    = { "完成并返回主页", "Done · Home" },
    [S_WEB_DONE_MGR]     = { "去高级启动项管理", "Advanced Boot Manager" },
    [S_WEB_GO_WIFI]      = { "连接 Wi-Fi 开启扫码无线传文件", "Connect Wi-Fi for QR Transfer" },

    [S_WIFI_TITLE]       = { "Wi-Fi 无线网络", "Wi-Fi Network" },
    [S_WIFI_SCAN]        = { "重新扫描", "Rescan" },
    [S_WIFI_SCANNING]    = { "正在扫描附近 Wi-Fi 热点…", "Scanning nearby Wi-Fi networks…" },
    [S_WIFI_EMPTY]       = { "未扫描到 Wi-Fi 热点，请点右上角「重新扫描」", "No Wi-Fi networks found. Tap Rescan." },
    [S_WIFI_PSK]         = { "Wi-Fi 密码", "Wi-Fi Password" },
    [S_WIFI_PSK_HINT]    = { "点击输入密码", "Tap to enter password" },
    [S_WIFI_CONNECT]     = { "连接此 Wi-Fi", "Connect" },
    [S_WIFI_DISCONNECT]  = { "断开 Wi-Fi", "Disconnect" },
    [S_WIFI_GO_WEB]      = { "去扫码无线文件管理", "Open Wireless File Manager" },
    [S_WIFI_OPEN_NET]    = { "此热点无密码，可直接点击连接", "Open network (no password required)" },

    [S_PM_TITLE]          = { "分区与存储管理", "Partition & Storage Manager" },
    [S_PM_READONLY_BADGE] = { "只读保护", "Read-Only" },
    [S_PM_TAIL_BADGE]     = { "尾部分区", "Tail Part" },
    [S_PM_FREE_BADGE]     = { "空闲空间", "Free Space" },
    [S_PM_ESP_EXEMPT_BADGE] = { "豁免挂载", "USB OK" },
    [S_PM_LOCKED_DESC]    = { "安全保护区域：从系统底层分区一直到 macos_nvram 全部锁定为只读，本工具不允许对其进行修改、删除或格式化操作。",
                              "Protected region: All stock partitions up to macos_nvram are strictly read-only and cannot be modified, formatted, or deleted." },
    [S_PM_ESP_EXEMPT_DESC]= { "macos_esp 分区表本身只读保护（禁止删除/格式化），但额外豁免支持「USB 挂载分区给电脑」。勾选挂载时平板会自动卸载它，断开后自动检查修复并重挂。",
                              "macos_esp is read-only for GPT edits, but exempted for USB Block Export. The tablet unmounts it while exported and runs fsck + remount on exit." },
    [S_PM_GROW_TITLE]     = { "向后无损扩容（吃掉后方空闲空间）", "Expand SHNGDATA into Trailing Free Space" },
    [S_PM_GROW_BTN]       = { "向后无损扩容 SHNGDATA", "Grow SHNGDATA" },
    [S_PM_SHRINK_TITLE]   = { "无损缩容（释放尾部空闲空间）", "Shrink SHNGDATA to Free Tail Space" },
    [S_PM_SHRINK_BTN]     = { "无损缩容 SHNGDATA", "Shrink SHNGDATA" },
    [S_PM_KB_SIZE_HINT]   = { "点击输入数值（默认 GiB，如 64 或 512M）", "Tap to enter size (GiB, e.g. 64 or 512M)" },
    [S_PM_TAIL_RENAME_TITLE] = { "重命名此尾部分区（仅限英文/数字）", "Rename Tail Partition (ASCII)" },
    [S_PM_TAIL_RENAME_BTN]   = { "保存名称", "Rename" },
    [S_PM_TAIL_FMT_TITLE] = { "格式化此尾部分区", "Format Tail Partition" },
    [S_PM_TAIL_FMT_BTN]   = { "格式化分区", "Format Partition" },
    [S_PM_TAIL_DEL_BTN]   = { "删除尾部分区", "Delete Partition" },
    [S_PM_NEW_TITLE]      = { "在空闲空间新建尾部分区", "Create New Tail Partition" },
    [S_PM_NEW_NAME]       = { "分区名称（点击可自定义英文名）", "Partition Name (tap to edit)" },
    [S_PM_NEW_SIZE]       = { "分配容量（可点击输入框直接手输）", "Partition Size (tap input or pills)" },
    [S_PM_NEW_FS]         = { "文件系统格式", "Filesystem" },
    [S_PM_NEW_BTN]        = { "创建并格式化分区", "Create & Format Partition" },
    [S_PM_USB_EXPORT_BTN] = { "USB 挂载分区给电脑", "USB Mount to PC" },
    [S_PM_USB_SEL_TITLE]  = { "选择要挂载到电脑的分区（可多选）", "Select Partitions to Expose via USB" },
    [S_PM_USB_SEL_WARN]   = { "风险自担警告：电脑将直接读写下方所选分区的原始块设备（支持多分区打包成一块虚拟 4K GPT 硬盘，Android / macOS 已物理隔离）。挂载期间平板禁止退出，操作失误导致数据损坏请自行承担后果！",
                              "USE AT YOUR OWN RISK: Selected partitions are exposed as raw block slices inside a virtual 4K GPT disk (Android/macOS physically isolated). You cannot leave this screen until disconnected on PC." },
    [S_PM_USB_SEL_EMPTY]  = { "当前没有可挂载的分区", "No exportable partitions available" },
    [S_PM_USB_HOLD_START] = { "按住 3 秒开启 USB 挂载", "Hold 3 s to Start USB Mount" },
    [S_USB_EXP_TITLE]     = { "USB 虚拟磁盘直通挂载", "USB Virtual Disk Export" },
    [S_USB_EXP_LOCKED_BADGE] = { "已锁定退出 · 挂载进行中", "Exit Locked · Export Active" },
    [S_USB_EXP_RISK_BANNER]  = { "高危直通模式（风险自担）：平板已暂停读写所选分区。必须先在电脑端安全弹出并断开所有连接，才可结束挂载并退出！",
                                 "RAW PASSTHROUGH (AT YOUR OWN RISK): Tablet access is paused. Safely eject and disconnect on your PC before stopping and leaving." },
    [S_USB_EXP_STOP_OK]      = { "结束 USB 挂载并返回分区管理", "Stop USB Export & Return" },
    [S_USB_EXP_STOP_LOCKED]  = { "仍有 %d 个电脑连接，请先在电脑端断开后再退出", "%d PC connection(s) active — disconnect on PC first" },
    [S_USB_EXP_FORCE_BTN]    = { "强制断开（仅电脑死机时）", "Force Disconnect" },
    [S_USB_EXP_REFRESH]      = { "刷新状态", "Refresh" },
    [S_PM_HOLD_CONFIRM]   = { "按住 3 秒确认执行", "Hold 3 s to Execute" },
    [S_PM_WORKING]        = { "正在执行…", "Working…" },
    [S_PM_BUSY_WARN]      = { "磁盘操作进行中，请保持电量充足，切勿强制关机或重启！",
                              "Disk operation in progress. Keep power connected and do NOT force reboot or power off!" },
    [S_WD_TITLE]          = { "Windows 11 全自动部署向导", "Windows 11 ARM64 Deployment Wizard" },
    [S_WD_GO_PARTS]       = { "去分区管理", "Partitions" },
    [S_WD_GO_WEB]         = { "去传文件", "Upload Files" },
    [S_WD_RESCAN]         = { "重新扫描", "Rescan" },
    [S_WD_START_BTN]      = { "开始免 WinPE 直写部署", "Direct-Deploy Windows 11" },
    [S_WD_REBOOT_NOW]     = { "立即重启进入 Windows 11", "Reboot into Windows 11" },
};

static int lang;
#define T(s) STR[s][lang]

/* ---- JSON helpers ---- */

static const char *jstr(const cJSON *o, const char *k)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(o, k);
    return cJSON_IsString(v) ? v->valuestring : NULL;
}

static double jnum(const cJSON *o, const char *k, double def)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(o, k);
    return cJSON_IsNumber(v) ? v->valuedouble : def;
}

static int jbool(const cJSON *o, const char *k)
{
    return cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(o, k));
}

static void send_simple(const char *action)
{
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", action);
    ui_send(m);
}

/* ---- fonts & widget primitives ---- */

enum { F36, F44, F52, F64, F96, F_COUNT };
static const int FONT_PX[F_COUNT] = { 36, 44, 52, 64, 96 };
static lv_font_t *font[F_COUNT];
static lv_obj_t *root;

static lv_obj_t *bare(lv_obj_t *p)
{
    lv_obj_t *o = lv_obj_create(p);
    lv_obj_remove_style_all(o);
    lv_obj_set_scrollable(o, false);
    return o;
}

static lv_obj_t *box(lv_obj_t *p, int x, int y, int w, int h, int32_t bg, int32_t border, int bw, int radius)
{
    lv_obj_t *o = bare(p);
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, h);
    if (bg >= 0) {
        lv_obj_set_style_bg_color(o, lv_color_hex((uint32_t)bg), 0);
        lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    }
    if (border >= 0) {
        lv_obj_set_style_border_color(o, lv_color_hex((uint32_t)border), 0);
        lv_obj_set_style_border_width(o, bw, 0);
    }
    lv_obj_set_style_radius(o, radius, 0);
    return o;
}

static lv_obj_t *stack(lv_obj_t *p, lv_flex_flow_t flow, int gap)
{
    lv_obj_t *o = bare(p);
    lv_obj_set_size(o, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(o, flow);
    lv_obj_set_flex_align(o, LV_FLEX_ALIGN_START,
                          flow == LV_FLEX_FLOW_ROW ? LV_FLEX_ALIGN_CENTER : LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_START);
    lv_obj_set_style_pad_row(o, gap, 0);
    lv_obj_set_style_pad_column(o, gap, 0);
    return o;
}

static lv_obj_t *text(lv_obj_t *p, const char *s, int f, uint32_t color, int width)
{
    lv_obj_t *l = lv_label_create(p);
    lv_label_set_text(l, s ? s : "");
    lv_obj_set_style_text_font(l, font[f], 0);
    lv_obj_set_style_text_color(l, lv_color_hex(color), 0);
    if (width > 0) {
        lv_obj_set_width(l, width);
        lv_label_set_long_mode(l, LV_LABEL_LONG_MODE_WRAP);
    }
    return l;
}

static lv_obj_t *button_f(lv_obj_t *p, int w, int h, const char *s, int f, int primary, lv_event_cb_t cb, void *ud)
{
    lv_obj_t *b = box(p, 0, 0, w, h, primary ? C_FG : C_IDLE, primary ? -1 : C_BDR, 2, 24);
    lv_obj_set_clickable(b, true);
    lv_obj_set_style_bg_color(b, lv_color_hex(primary ? C_PRESSED : C_SEL), LV_STATE_PRESSED);
    lv_obj_t *l = text(b, s, f, primary ? C_BG : C_FG, 0);
    lv_obj_center(l);
    if (cb)
        lv_obj_add_event_cb(b, cb, LV_EVENT_CLICKED, ud);
    return b;
}

static lv_obj_t *button(lv_obj_t *p, int w, int h, const char *s, int primary, lv_event_cb_t cb, void *ud)
{
    return button_f(p, w, h, s, F52, primary, cb, ud);
}

static lv_obj_t *badge(lv_obj_t *p, const char *s, uint32_t bg, uint32_t fg, uint32_t bdr)
{
    lv_obj_t *b = box(p, 0, 0, LV_SIZE_CONTENT, 54, (int32_t)bg, (int32_t)bdr, bdr ? 2 : 0, 14);
    lv_obj_set_style_pad_hor(b, 18, 0);
    lv_obj_t *l = text(b, s, F36, fg, 0);
    lv_obj_center(l);
    return b;
}

/* ---- persistent UI state ---- */

#define FIELD_MAX   128
#define PATH_MAX_UI 256

static cJSON *cur;
static char cur_screen[32];
static int busy_writing;

/* Home remove confirmation modal */
static char modal_rm_id[64];
static char modal_rm_title[128];

/* Manage screen state */
static int mgr_cat;                  /* 0 = builtin, 1 = boot.img, 2 = .efi */
static char mgr_sel_key[PATH_MAX_UI];/* id (cat=0) or path (cat=1/2) */
static int mgr_in_menu;
static int mgr_slot;                 /* 0..3 */
static char mgr_title[FIELD_MAX];
static char mgr_args[FIELD_MAX];
static int kb_visible;
static int kb_mode;
enum {
    FLD_MGR_TITLE = 0,
    FLD_MGR_ARGS,
    FLD_PART_RENAME,
    FLD_PART_NEW_NAME,
    FLD_PART_CREATE_SIZE,
    FLD_SHNG_GROW_SIZE,
    FLD_SHNG_SHRINK_SIZE,
    FLD_WIFI_PSK,
};
static int active_field_id;
static char wifi_sel_ssid[FIELD_MAX];
static int wifi_sel_secure;
static char wifi_psk_buf[FIELD_MAX];
static lv_obj_t *title_ta, *args_ta, *focused_field, *save_btn;

/* 3-second hold confirmation modal (shared by manage file delete, partition ops & USB export) */
static char modal_del_kind[28];      /* "slot"|"efi"|"uninstall"|"part_delete"|"part_format"|"part_create"|"shng_shrink"|"shng_grow"|"usb_export_start"|"usb_export_force" */
static char modal_del_path[PATH_MAX_UI];
static char modal_del_warn[384];
static uint32_t hold_start;
static int hold_fired;
static lv_obj_t *hold_fill, *hold_label;

/* Partition manager screen state */
static char part_sel_key[64];
static int part_fs_idx;              /* 0=fat32_esp, 1=fat32, 2=ext4, 3=raw_ntfs */
static char part_new_name[FIELD_MAX];
static char part_rename_buf[FIELD_MAX];
static char part_size_buf[FIELD_MAX];
static char shng_grow_buf[FIELD_MAX];
static char shng_shrink_buf[FIELD_MAX];
static int64_t part_create_mib;      /* 0 = all available */
static int64_t shng_grow_mib;
static int64_t shng_shrink_mib;
static int part_modal_num;
static int64_t part_modal_lba;
static int usb_select_modal;
static int usb_sel_nums[32];
static int usb_sel_count;
static lv_obj_t *part_name_ta;
static lv_obj_t *busy_pct_lbl, *busy_bar_obj, *busy_msg_lbl;

static const char *const FS_KEYS[4] = { "fat32_esp", "fat32", "ext4", "raw_ntfs" };
static const char *const FS_LABELS[4][2] = {
    { "FAT32 (EFI)", "FAT32 (EFI)" },
    { "FAT32 (数据)", "FAT32 (Data)" },
    { "EXT4 (Linux)", "EXT4 (Linux)" },
    { "NTFS (Windows)", "NTFS (Windows)" },
};

static void redraw(void);

/* ---- shared header / footer ---- */

static void frame(const cJSON *m)
{
    lv_obj_t *l = text(root, T(S_HEADER), F44, C_MUTED, 0);
    lv_obj_set_pos(l, M, 38);

    if (m) {
        char right[128] = "";
        double bat = jnum(m, "battery", -1);
        int chg = jbool(m, "charging");
        const char *ver = jstr(m, "version");
        if (bat >= 0 && bat <= 100) {
            snprintf(right, sizeof right, "v%s  ·  %d%%%s%s",
                     ver ? ver : "0.2.0", (int)bat,
                     chg ? " · " : "", chg ? T(S_PLUGGED) : "");
        } else if (ver) {
            snprintf(right, sizeof right, "v%s", ver);
        }
        if (right[0]) {
            lv_obj_t *r = text(root, right, F44, C_MUTED, 0);
            lv_obj_align(r, LV_ALIGN_TOP_RIGHT, -M, 38);
        }
    }

    box(root, 0, 134, W, 2, C_BDR, -1, 0, 0);
    l = text(root, T(S_FOOTER), F36, C_MUTED, 0);
    lv_obj_align(l, LV_ALIGN_BOTTOM_MID, 0, -30);
}

/* ---- generic callbacks ---- */

static void on_simple_action(lv_event_t *e)
{
    if (busy_writing)
        return;
    const char *act = lv_event_get_user_data(e);
    if (!strcmp(act, "resync_boot_a") || !strcmp(act, "install_self"))
        busy_writing = 1;
    send_simple(act);
}

static void on_lang(lv_event_t *e)
{
    (void)e;
    lang ^= 1;
    redraw();
}

static void on_set_default(lv_event_t *e)
{
    if (busy_writing)
        return;
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "set_default");
    cJSON_AddStringToObject(m, "id", lv_event_get_user_data(e));
    ui_send(m);
}

static void on_timeout(lv_event_t *e)
{
    if (busy_writing)
        return;
    int sec = (int)(intptr_t)lv_event_get_user_data(e);
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "set_timeout");
    cJSON_AddNumberToObject(m, "seconds", sec);
    ui_send(m);
}

static void on_move_up(lv_event_t *e)
{
    if (busy_writing)
        return;
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "move_entry");
    cJSON_AddStringToObject(m, "id", lv_event_get_user_data(e));
    cJSON_AddNumberToObject(m, "dir", -1);
    ui_send(m);
}

static void on_move_down(lv_event_t *e)
{
    if (busy_writing)
        return;
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "move_entry");
    cJSON_AddStringToObject(m, "id", lv_event_get_user_data(e));
    cJSON_AddNumberToObject(m, "dir", 1);
    ui_send(m);
}

static void on_open_remove_modal(lv_event_t *e)
{
    if (busy_writing)
        return;
    const cJSON *entry = lv_event_get_user_data(e);
    const char *eid = jstr(entry, "id");
    const char *title = jstr(entry, "title");
    if (!eid)
        return;
    snprintf(modal_rm_id, sizeof modal_rm_id, "%s", eid);
    snprintf(modal_rm_title, sizeof modal_rm_title, "%s", title ? title : eid);
    redraw();
}

static void on_cancel_remove(lv_event_t *e)
{
    (void)e;
    modal_rm_id[0] = 0;
    redraw();
}

static void on_confirm_remove(lv_event_t *e)
{
    (void)e;
    if (busy_writing || !modal_rm_id[0])
        return;
    busy_writing = 1;
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "remove_entry");
    cJSON_AddStringToObject(m, "id", modal_rm_id);
    modal_rm_id[0] = 0;
    ui_send(m);
}

/* ---- screen 1: home ---- */

static const char *kind_label(const cJSON *entry, char *buf, size_t n)
{
    const char *kind = jstr(entry, "kind");
    if (!kind)
        return "EFI";
    if (!strcmp(kind, "slot")) {
        snprintf(buf, n, "Slot %d", (int)jnum(entry, "slot", 0));
        return buf;
    }
    if (!strcmp(kind, "macos") || !strcmp(kind, "xnu"))
        return "macOS";
    if (!strcmp(kind, "android"))
        return "Android";
    if (!strcmp(kind, "linux"))
        return "Linux";
    return "EFI";
}

static void build_home(const cJSON *m)
{
    char a[320], kbuf[32];
    const cJSON *entries = cJSON_GetObjectItemCaseSensitive(m, "entries");
    const cJSON *boot_a = cJSON_GetObjectItemCaseSensitive(m, "boot_a");
    const cJSON *self_inst = cJSON_GetObjectItemCaseSensitive(m, "self_install");
    int count = cJSON_GetArraySize(entries);
    int picker_max = (int)jnum(m, "picker_max", 4);
    int overflow = jbool(m, "picker_overflow") || count > picker_max;
    int cur_timeout = (int)jnum(m, "timeout", 5);
    int needs_repair = jbool(boot_a, "needs_repair");
    const char *repair_reason = jstr(boot_a, "repair_reason");
    const char *saved_tag = jstr(m, "saved_tag");
    const char *notice = jstr(m, "notice");
    const char *error = jstr(m, "error");

    /* Left column */
    int lx = M, lw = 1940;
    lv_obj_t *lhdr = box(root, lx, 170, lw, 76, -1, -1, 0, 0);
    lv_obj_align(text(lhdr, T(S_ENTRIES_TITLE), F64, C_FG, 0), LV_ALIGN_LEFT_MID, 0, 0);
    int saved_left = saved_tag && (!strcmp(saved_tag, "default") || !strcmp(saved_tag, "order"));
    lv_obj_align(text(lhdr, T(saved_left ? S_SAVED : S_AUTO_SAVE), F44, saved_left ? C_OK_FG : C_MUTED, 0), LV_ALIGN_RIGHT_MID, 0, 4);

    snprintf(a, sizeof a, T(S_ENTRIES_QUOTA), count, picker_max);
    lv_obj_set_pos(text(root, a, F36, overflow ? C_AMBER : C_MUTED, lw), lx, 254);

    int y = 316;

    if (needs_repair) {
        lv_obj_t *rb = box(root, lx, y, lw, 108, C_WARN_BG, C_AMBER, 2, 20);
        lv_obj_t *rl = text(rb, (repair_reason && *repair_reason) ? repair_reason : T(S_REBUILD_NEEDED), F36, C_AMBER, lw - 310);
        lv_label_set_long_mode(rl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_align(rl, LV_ALIGN_LEFT_MID, 28, 0);
        lv_obj_t *rbtn = button_f(rb, 230, 76, T(S_REPAIR_NOW), F36, 1, on_simple_action, "resync_boot_a");
        lv_obj_align(rbtn, LV_ALIGN_RIGHT_MID, -20, 0);
        y += 126;
    }

    if (overflow) {
        lv_obj_t *ob = box(root, lx, y, lw, 96, C_WARN_BG, C_AMBER, 2, 20);
        lv_obj_t *ol = text(ob, T(S_OVERFLOW_WARN), F36, C_AMBER, lw - 56);
        lv_obj_align(ol, LV_ALIGN_LEFT_MID, 28, 0);
        y += 114;
    }

    if ((error && *error) || (notice && *notice)) {
        int is_err = error && *error;
        lv_obj_t *banner = box(root, lx, y, lw, 88,
                               is_err ? C_ERR_BG : C_OK_BG,
                               is_err ? C_ERR_FG : C_OK_FG, 2, 20);
        lv_obj_t *bl = text(banner, is_err ? error : notice, F44, is_err ? C_ERR_FG : C_OK_FG, lw - 56);
        lv_label_set_long_mode(bl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_align(bl, LV_ALIGN_LEFT_MID, 28, 0);
        y += 106;
    }

    int list_h = 2270 - y;
    lv_obj_t *list = box(root, lx, y, lw, list_h, -1, -1, 0, 0);
    lv_obj_set_scrollable(list, true);
    lv_obj_set_scroll_dir(list, LV_DIR_VER);
    lv_obj_set_flex_flow(list, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(list, 22, 0);

    if (count == 0) {
        lv_obj_t *empty = box(list, 0, 0, lw, 220, C_IDLE, C_BDR, 2, 28);
        lv_obj_center(text(empty, T(S_NO_ENTRIES), F44, C_MUTED, lw - 80));
    }

    int idx = 0;
    const cJSON *e;
    cJSON_ArrayForEach(e, entries) {
        const char *eid = jstr(e, "id");
        const char *title = jstr(e, "title");
        const char *kind = jstr(e, "kind");
        const char *detail = jstr(e, "detail");
        int is_def = jbool(e, "is_default");
        int removable = jbool(e, "removable");
        int is_slot = kind && !strcmp(kind, "slot");

        lv_obj_t *card = box(list, 0, 0, lw, 220,
                             is_def ? C_SEL : C_IDLE,
                             is_def ? C_BLUE_FG : C_BDR,
                             is_def ? 3 : 2, 28);

        /* Far-left Up/Down reorder buttons */
        lv_obj_t *up_b = button_f(card, 84, 80, "↑", F44, 0, (idx > 0 && eid) ? on_move_up : NULL, (void *)eid);
        lv_obj_set_pos(up_b, 26, 22);
        if (idx == 0) {
            lv_obj_set_clickable(up_b, false);
            lv_obj_set_style_opa(up_b, LV_OPA_30, 0);
        }
        lv_obj_t *dn_b = button_f(card, 84, 80, "↓", F44, 0, (idx + 1 < count && eid) ? on_move_down : NULL, (void *)eid);
        lv_obj_set_pos(dn_b, 26, 118);
        if (idx + 1 >= count) {
            lv_obj_set_clickable(dn_b, false);
            lv_obj_set_style_opa(dn_b, LV_OPA_30, 0);
        }

        /* Title + badges */
        lv_obj_t *top = stack(card, LV_FLEX_FLOW_ROW, 18);
        lv_obj_set_pos(top, 140, 32);
        lv_obj_t *tl = text(top, title ? title : (eid ? eid : "?"), F64, C_FG, 0);
        lv_label_set_long_mode(tl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_set_style_max_width(tl, 820, 0);

        if (is_def)
            badge(top, T(S_BADGE_DEFAULT), C_BLUE_BG, C_BLUE_FG, C_BLUE_FG);
        badge(top, kind_label(e, kbuf, sizeof kbuf), C_WELL, is_slot ? C_AMBER : C_MUTED, C_BDR);

        /* Human-friendly detail line */
        lv_obj_t *dl = text(card, detail ? detail : "", F36, C_MUTED, 1160);
        lv_label_set_long_mode(dl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_set_pos(dl, 140, 134);

        /* Right action buttons */
        lv_obj_t *btns = stack(card, LV_FLEX_FLOW_ROW, 18);
        lv_obj_align(btns, LV_ALIGN_RIGHT_MID, -32, 0);
        if (!is_def && eid)
            button_f(btns, 250, 118, T(S_SET_DEFAULT), F44, 0, on_set_default, (void *)eid);
        if (removable && eid) {
            lv_obj_t *rb = button_f(btns, 180, 118, T(S_REMOVE), F44, 0, on_open_remove_modal, (void *)e);
            lv_obj_set_style_text_color(lv_obj_get_child(rb, 0), lv_color_hex(C_AMBER), 0);
        }
        idx++;
    }

    /* Right column */
    int rx = 2180, rw = W - M - rx; /* 1052 px */
    int iw = rw - 80;                /* 972 px */

    lv_obj_t *rcol = stack(root, LV_FLEX_FLOW_COLUMN, 28);
    lv_obj_set_pos(rcol, rx, 170);

    /* Card 1: Actions */
    lv_obj_t *act_card = box(rcol, 0, 0, rw, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 32);
    lv_obj_set_style_pad_all(act_card, 36, 0);
    lv_obj_set_flex_flow(act_card, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(act_card, 20, 0);

    text(act_card, T(S_ACTIONS_TITLE), F44, C_MUTED, 0);
    button(act_card, iw, 136, T(S_ADV_MANAGE), 1, on_simple_action, "open_manage");

    lv_obj_t *part_btn = box(act_card, 0, 0, iw, 138, C_BLUE_BG, C_BLUE_FG, 2, 24);
    lv_obj_set_clickable(part_btn, true);
    lv_obj_set_style_bg_color(part_btn, lv_color_hex(C_SEL), LV_STATE_PRESSED);
    lv_obj_add_event_cb(part_btn, on_simple_action, LV_EVENT_CLICKED, "open_partitions");
    lv_obj_set_pos(text(part_btn, T(S_PART_MANAGE), F52, C_BLUE_FG, 0), 32, 14);
    lv_obj_set_pos(text(part_btn, T(S_PART_SUB), F36, C_MUTED, iw - 64), 32, 82);

    lv_obj_t *wd_btn = box(act_card, 0, 0, iw, 138, C_OK_BG, C_OK_FG, 2, 24);
    lv_obj_set_clickable(wd_btn, true);
    lv_obj_set_style_bg_color(wd_btn, lv_color_hex(C_SEL), LV_STATE_PRESSED);
    lv_obj_add_event_cb(wd_btn, on_simple_action, LV_EVENT_CLICKED, "open_windeploy");
    lv_obj_set_pos(text(wd_btn, T(S_WINDEPLOY_BTN), F52, C_OK_FG, 0), 32, 14);
    lv_obj_set_pos(text(wd_btn, T(S_WINDEPLOY_SUB), F36, C_MUTED, iw - 64), 32, 82);

    lv_obj_t *web_btn = box(act_card, 0, 0, iw, 130, C_WELL, C_BDR, 2, 24);
    lv_obj_set_clickable(web_btn, true);
    lv_obj_set_style_bg_color(web_btn, lv_color_hex(C_SEL), LV_STATE_PRESSED);
    lv_obj_add_event_cb(web_btn, on_simple_action, LV_EVENT_CLICKED, "open_web");
    lv_obj_set_pos(text(web_btn, T(S_USB_TRANSFER), F44, C_FG, 0), 32, 16);
    lv_obj_set_pos(text(web_btn, T(S_USB_SUB), F36, C_MUTED, iw - 64), 32, 76);

    const cJSON *wst = cJSON_GetObjectItemCaseSensitive(m, "wifi_status");
    const char *wssid = jstr(wst, "ssid");
    const char *wip = jstr(wst, "ip");
    int wifi_ok = wip && *wip;
    lv_obj_t *wf_btn = box(act_card, 0, 0, iw, 122, wifi_ok ? C_OK_BG : C_WELL, wifi_ok ? C_OK_FG : C_BDR, 2, 24);
    lv_obj_set_clickable(wf_btn, true);
    lv_obj_set_style_bg_color(wf_btn, lv_color_hex(C_SEL), LV_STATE_PRESSED);
    lv_obj_add_event_cb(wf_btn, on_simple_action, LV_EVENT_CLICKED, "open_wifi");
    if (wifi_ok) {
        snprintf(a, sizeof a, "Wi-Fi：%s  ·  %s", wssid ? wssid : "", wip);
        lv_obj_set_pos(text(wf_btn, a, F44, C_OK_FG, iw - 64), 32, 14);
        lv_obj_set_pos(text(wf_btn, "已连接 · 点此管理或直接进文件管理扫码传文件", F36, C_MUTED, iw - 64), 32, 68);
    } else {
        lv_obj_set_pos(text(wf_btn, T(S_WIFI_BTN), F44, C_FG, 0), 32, 14);
        lv_obj_set_pos(text(wf_btn, T(S_WIFI_SUB), F36, C_MUTED, iw - 64), 32, 68);
    }

    /* Self-install / update into ESP */
    const char *si_st = jstr(self_inst, "status");
    int can_inst = jbool(self_inst, "can_install");
    if (si_st && (!strcmp(si_st, "not_installed") || !strcmp(si_st, "outdated")) && can_inst) {
        lv_obj_t *ib = button_f(act_card, iw, 120,
                                T(!strcmp(si_st, "outdated") ? S_UPDATE_SELF : S_INSTALL_SELF),
                                F44, 0, on_simple_action, "install_self");
        lv_obj_set_style_bg_color(ib, lv_color_hex(C_BLUE_BG), 0);
        lv_obj_set_style_border_color(ib, lv_color_hex(C_BLUE_FG), 0);
        lv_obj_set_style_text_color(lv_obj_get_child(ib, 0), lv_color_hex(C_BLUE_FG), 0);
    } else if (si_st && !strcmp(si_st, "installed")) {
        lv_obj_t *ip = box(act_card, 0, 0, iw, 76, C_OK_BG, C_OK_FG, 1, 20);
        lv_obj_center(text(ip, T(S_SELF_INSTALLED), F36, C_OK_FG, 0));
    }

    lv_obj_t *sync_btn = box(act_card, 0, 0, iw, 144, needs_repair ? C_WARN_BG : C_WELL, needs_repair ? C_AMBER : C_BDR, 2, 24);
    lv_obj_set_clickable(sync_btn, true);
    lv_obj_set_style_bg_color(sync_btn, lv_color_hex(C_SEL), LV_STATE_PRESSED);
    lv_obj_add_event_cb(sync_btn, on_simple_action, LV_EVENT_CLICKED, "resync_boot_a");
    lv_obj_set_pos(text(sync_btn, T(S_REBUILD_BOOT), F52, needs_repair ? C_AMBER : C_FG, 0), 32, 16);
    lv_obj_set_pos(text(sync_btn, T(needs_repair ? S_REBUILD_NEEDED : S_REBUILD_SUB), F36, needs_repair ? C_AMBER : C_MUTED, iw - 64), 32, 86);

    /* Card 2: Timeout */
    lv_obj_t *tm_card = box(rcol, 0, 0, rw, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 32);
    lv_obj_set_style_pad_all(tm_card, 40, 0);
    lv_obj_set_flex_flow(tm_card, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(tm_card, 24, 0);

    lv_obj_t *thdr = box(tm_card, 0, 0, iw, 56, -1, -1, 0, 0);
    lv_obj_align(text(thdr, T(S_TIMEOUT_TITLE), F44, C_MUTED, 0), LV_ALIGN_LEFT_MID, 0, 0);
    int tm_saved = saved_tag && !strcmp(saved_tag, "timeout");
    lv_obj_align(text(thdr, T(tm_saved ? S_SAVED : S_AUTO_SAVE), F36, tm_saved ? C_OK_FG : C_MUTED, 0), LV_ALIGN_RIGHT_MID, 0, 0);

    static const int TIMEOUTS[5] = { 0, 3, 5, 10, -1 };
    lv_obj_t *trow = stack(tm_card, LV_FLEX_FLOW_ROW, 16);
    int tw = (iw - 4 * 16) / 5;
    for (int i = 0; i < 5; i++) {
        int val = TIMEOUTS[i];
        int active = (cur_timeout == val) || (val == -1 && cur_timeout < 0);
        if (val < 0)
            snprintf(a, sizeof a, "%s", T(S_TIMEOUT_MANUAL));
        else
            snprintf(a, sizeof a, "%ds", val);
        lv_obj_t *tb = button_f(trow, tw, 124, a, F44, 0, on_timeout, (void *)(intptr_t)val);
        if (active) {
            lv_obj_set_style_bg_color(tb, lv_color_hex(C_BLUE_BG), 0);
            lv_obj_set_style_border_color(tb, lv_color_hex(C_BLUE_FG), 0);
            lv_obj_set_style_border_width(tb, 3, 0);
            lv_obj_set_style_text_color(lv_obj_get_child(tb, 0), lv_color_hex(C_BLUE_FG), 0);
        }
    }

    /* Card 3: Power & language */
    lv_obj_t *sys_card = box(rcol, 0, 0, rw, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 32);
    lv_obj_set_style_pad_all(sys_card, 40, 0);
    lv_obj_set_flex_flow(sys_card, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(sys_card, 22, 0);

    int hw = (iw - 22) / 2;
    lv_obj_t *prow1 = stack(sys_card, LV_FLEX_FLOW_ROW, 22);
    button_f(prow1, hw, 124, T(S_REBOOT), F44, 0, on_simple_action, "reboot");
    button_f(prow1, hw, 124, T(S_FASTBOOT), F44, 0, on_simple_action, "reboot_fastboot");

    lv_obj_t *prow2 = stack(sys_card, LV_FLEX_FLOW_ROW, 22);
    button_f(prow2, hw, 124, T(S_POWEROFF), F44, 0, on_simple_action, "poweroff");
    button_f(prow2, hw, 124, T(S_OTHER_LANG), F44, 0, on_lang, NULL);

    /* Remove confirmation modal overlay */
    if (modal_rm_id[0]) {
        lv_obj_t *mask = box(root, 0, 0, W, H, 0x000000, -1, 0, 0);
        lv_obj_set_style_bg_opa(mask, LV_OPA_70, 0);
        lv_obj_set_clickable(mask, true);

        lv_obj_t *mc = box(mask, 0, 0, 1860, LV_SIZE_CONTENT, C_IDLE, C_BDR_SEL, 3, 36);
        lv_obj_set_style_pad_all(mc, 80, 0);
        lv_obj_set_flex_flow(mc, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(mc, 36, 0);
        lv_obj_center(mc);

        snprintf(a, sizeof a, T(S_MODAL_RM_TITLE), modal_rm_title);
        text(mc, a, F64, C_FG, 1700);
        text(mc, T(S_MODAL_RM_BODY), F44, C_MUTED, 1700);

        lv_obj_t *mrow = box(mc, 0, 0, 1700, 148, -1, -1, 0, 0);
        lv_obj_align(button(mrow, 440, 144, T(S_CANCEL), 0, on_cancel_remove, NULL), LV_ALIGN_LEFT_MID, 0, 0);
        lv_obj_t *ok = button(mrow, 540, 144, T(S_CONFIRM_RM), 1, on_confirm_remove, NULL);
        lv_obj_set_style_bg_color(ok, lv_color_hex(C_AMBER), 0);
        lv_obj_align(ok, LV_ALIGN_RIGHT_MID, 0, 0);
    }
}

/* ---- on-screen keyboard ---- */

#define KB_LOWER  0
#define KB_UPPER  1
#define KB_SYMBOL 2

static const char *const KB_MAP[3][50] = {
    { "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "\n",
      "q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "\n",
      "a", "s", "d", "f", "g", "h", "j", "k", "l", "\n",
      "⇧", "z", "x", "c", "v", "b", "n", "m", "←", "\n",
      "#+=", " ", ".", "-", "_", "" },
    { "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "\n",
      "Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "\n",
      "A", "S", "D", "F", "G", "H", "J", "K", "L", "\n",
      "⇧", "Z", "X", "C", "V", "B", "N", "M", "←", "\n",
      "#+=", " ", ".", "-", "_", "" },
    { "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "\n",
      "!", "@", "#", "$", "%", "^", "&", "*", "(", ")", "\n",
      "-", "_", "=", "+", "[", "]", "{", "}", ";", ":", "\n",
      "'", "\"", ",", ".", "/", "?", "\\", "|", "~", "←", "\n",
      "ABC", " ", "<", ">", "`", "" },
};
#define WD(n) ((lv_buttonmatrix_ctrl_t)(n))
static const lv_buttonmatrix_ctrl_t KB_CTRL[3][45] = {
    { WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1),
      WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1),
      WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1),
      WD(3), WD(2), WD(2), WD(2), WD(2), WD(2), WD(2), WD(2), WD(3),
      WD(2), WD(7), WD(1), WD(1), WD(1) },
    { WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1),
      WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1),
      WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1),
      WD(3) | LV_BUTTONMATRIX_CTRL_CHECKED, WD(2), WD(2), WD(2), WD(2), WD(2), WD(2), WD(2), WD(3),
      WD(2), WD(7), WD(1), WD(1), WD(1) },
    { WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1),
      WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1),
      WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1),
      WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1), WD(1),
      WD(2), WD(7), WD(1), WD(1), WD(1) },
};

static void on_key(lv_event_t *e)
{
    if (!focused_field)
        return;
    lv_obj_t *bm = lv_event_get_target(e);
    uint32_t id = lv_buttonmatrix_get_selected_button(bm);
    if (id == LV_BUTTONMATRIX_BUTTON_NONE)
        return;
    const char *k = lv_buttonmatrix_get_button_text(bm, id);
    if (!k)
        return;
    if (!strcmp(k, "⇧"))
        kb_mode = kb_mode == KB_UPPER ? KB_LOWER : KB_UPPER;
    else if (!strcmp(k, "#+="))
        kb_mode = KB_SYMBOL;
    else if (!strcmp(k, "ABC"))
        kb_mode = KB_LOWER;
    else if (!strcmp(k, "←"))
        lv_textarea_delete_char(focused_field);
    else
        lv_textarea_add_text(focused_field, k);
    lv_buttonmatrix_set_map(bm, KB_MAP[kb_mode]);
    lv_buttonmatrix_set_ctrl_map(bm, KB_CTRL[kb_mode]);
}

static int64_t parse_size_to_mib(const char *s)
{
    if (!s)
        return -1;
    while (*s && isspace((unsigned char)*s))
        s++;
    if (!*s)
        return -1;
    char *end = NULL;
    double val = strtod(s, &end);
    if (end == s || val <= 0.0)
        return -1;
    while (*end && isspace((unsigned char)*end))
        end++;
    if (*end == 'm' || *end == 'M')
        return (int64_t)(val + 0.5);
    /* Default unit: GiB (accepts bare number like "64" or "64G" / "64GiB") */
    return (int64_t)(val * 1024.0 + 0.5);
}

static void fmt_mib_input(int64_t mib, char *buf, size_t n)
{
    if (mib > 0 && mib < 1024)
        snprintf(buf, n, "%lldM", (long long)mib);
    else if (mib > 0 && (mib % 1024) == 0)
        snprintf(buf, n, "%lld", (long long)(mib / 1024));
    else
        snprintf(buf, n, "%.1f", mib / 1024.0);
}

static const cJSON *find_selected_part(const cJSON *m);

static void commit_size_fields(void)
{
    if (!cur || strcmp(cur_screen, "partitions") != 0)
        return;
    const cJSON *it = find_selected_part(cur);
    if (!it)
        return;
    const char *kind = jstr(it, "kind");
    if (!kind)
        return;
    if (!strcmp(kind, "free")) {
        int64_t max_mib = (int64_t)jnum(it, "size_mib", 0);
        int64_t parsed = parse_size_to_mib(part_size_buf);
        if (parsed > 0) {
            if (parsed < 64) parsed = 64;
            if (max_mib > 0 && parsed > max_mib) parsed = max_mib;
            part_create_mib = parsed;
        }
        fmt_mib_input(part_create_mib, part_size_buf, sizeof part_size_buf);
    } else if (!strcmp(kind, "macos")) {
        const cJSON *sh = cJSON_GetObjectItemCaseSensitive(it, "shng");
        int64_t cur_mib = (int64_t)jnum(it, "size_mib", 0);
        if (jbool(sh, "can_grow")) {
            int64_t max_mib = (int64_t)jnum(sh, "max_grow_part_mib", cur_mib);
            int64_t min_mib = cur_mib + 1024;
            int64_t parsed = parse_size_to_mib(shng_grow_buf);
            if (parsed > 0) {
                if (parsed < min_mib) parsed = min_mib;
                if (parsed > max_mib) parsed = max_mib;
                shng_grow_mib = parsed;
            }
            fmt_mib_input(shng_grow_mib, shng_grow_buf, sizeof shng_grow_buf);
        }
        if (jbool(sh, "can_shrink")) {
            int64_t log_mib = (int64_t)jnum(sh, "logical_mib", 0);
            int64_t min_mib = (int64_t)jnum(sh, "min_logical_mib", 0);
            int64_t max_mib = log_mib - 1024;
            int64_t parsed = parse_size_to_mib(shng_shrink_buf);
            if (parsed > 0) {
                if (parsed < min_mib) parsed = min_mib;
                if (parsed > max_mib) parsed = max_mib;
                shng_shrink_mib = parsed;
            }
            fmt_mib_input(shng_shrink_mib, shng_shrink_buf, sizeof shng_shrink_buf);
        }
    }
}

static void on_field_text(lv_event_t *e)
{
    snprintf(lv_event_get_user_data(e), FIELD_MAX, "%s", lv_textarea_get_text(lv_event_get_target(e)));
}

static void on_field_tap(lv_event_t *e)
{
    lv_obj_t *t = lv_event_get_target(e);
    active_field_id = (int)(intptr_t)lv_event_get_user_data(e);
    if (!kb_visible) {
        kb_visible = 1;
        redraw();
        return;
    }
    if (focused_field)
        lv_obj_remove_state(focused_field, LV_STATE_FOCUSED);
    focused_field = t;
    lv_obj_add_state(focused_field, LV_STATE_FOCUSED);
}

static void on_hide_kb(lv_event_t *e)
{
    (void)e;
    commit_size_fields();
    kb_visible = 0;
    redraw();
}

static lv_obj_t *field_ex(lv_obj_t *parent, int w, int h, char *buf, const char *placeholder, int fid)
{
    int focused = kb_visible && (active_field_id == fid);
    lv_obj_t *t = lv_textarea_create(parent);
    lv_obj_set_size(t, w, h);
    lv_textarea_set_one_line(t, true);
    lv_obj_remove_flag(t, LV_OBJ_FLAG_CLICK_FOCUSABLE);
    lv_obj_set_style_text_font(t, font[h >= 120 ? F52 : F44], 0);
    lv_obj_set_style_text_color(t, lv_color_hex(C_FG), 0);
    lv_obj_set_style_text_color(t, lv_color_hex(C_MUTED), LV_PART_TEXTAREA_PLACEHOLDER);
    lv_obj_set_style_bg_color(t, lv_color_hex(C_WELL), 0);
    lv_obj_set_style_bg_opa(t, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(t, lv_color_hex(focused ? C_BLUE_FG : C_BDR), 0);
    lv_obj_set_style_border_width(t, focused ? 3 : 2, 0);
    lv_obj_set_style_radius(t, 22, 0);
    lv_obj_set_style_pad_hor(t, 26, 0);
    lv_obj_set_style_pad_ver(t, h >= 120 ? 30 : 22, 0);
    lv_obj_set_style_border_color(t, lv_color_hex(C_FG), LV_PART_CURSOR | LV_STATE_FOCUSED);
    lv_obj_set_style_border_width(t, 4, LV_PART_CURSOR | LV_STATE_FOCUSED);
    lv_obj_set_style_border_side(t, LV_BORDER_SIDE_LEFT, LV_PART_CURSOR | LV_STATE_FOCUSED);
    lv_obj_set_style_anim_duration(t, 500, LV_PART_CURSOR);
    if (placeholder)
        lv_textarea_set_placeholder_text(t, placeholder);
    if (buf) {
        lv_textarea_set_text(t, buf);
        lv_obj_add_event_cb(t, on_field_text, LV_EVENT_VALUE_CHANGED, buf);
    }
    if (focused) {
        focused_field = t;
        lv_obj_add_state(t, LV_STATE_FOCUSED);
    }
    lv_obj_add_event_cb(t, on_field_tap, LV_EVENT_CLICKED, (void *)(intptr_t)fid);
    return t;
}

static lv_obj_t *field(lv_obj_t *parent, int w, char *buf, const char *placeholder, int fid)
{
    return field_ex(parent, w, 128, buf, placeholder, fid);
}

static void build_keyboard_overlay(void)
{
    lv_obj_t *panel = box(root, 0, 1260, W, H - 1260, C_BG, C_BDR, 2, 0);
    lv_obj_t *k = lv_buttonmatrix_create(panel);
    lv_obj_set_pos(k, M, 28);
    lv_obj_set_size(k, W - 2 * M, 940);
    lv_obj_set_style_pad_all(k, 0, 0);
    lv_obj_set_style_pad_row(k, 18, 0);
    lv_obj_set_style_pad_column(k, 18, 0);
    lv_obj_set_style_bg_opa(k, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_width(k, 0, 0);
    lv_obj_set_style_bg_color(k, lv_color_hex(C_IDLE), LV_PART_ITEMS);
    lv_obj_set_style_bg_opa(k, LV_OPA_COVER, LV_PART_ITEMS);
    lv_obj_set_style_border_color(k, lv_color_hex(C_BDR), LV_PART_ITEMS);
    lv_obj_set_style_border_width(k, 2, LV_PART_ITEMS);
    lv_obj_set_style_radius(k, 20, LV_PART_ITEMS);
    lv_obj_set_style_text_font(k, font[F64], LV_PART_ITEMS);
    lv_obj_set_style_text_color(k, lv_color_hex(C_FG), LV_PART_ITEMS);
    lv_obj_set_style_bg_color(k, lv_color_hex(C_SEL), LV_PART_ITEMS | LV_STATE_PRESSED);
    lv_obj_set_style_bg_color(k, lv_color_hex(C_FG), LV_PART_ITEMS | LV_STATE_CHECKED);
    lv_obj_set_style_text_color(k, lv_color_hex(C_BG), LV_PART_ITEMS | LV_STATE_CHECKED);
    lv_buttonmatrix_set_map(k, KB_MAP[kb_mode]);
    lv_buttonmatrix_set_ctrl_map(k, KB_CTRL[kb_mode]);
    lv_obj_add_event_cb(k, on_key, LV_EVENT_VALUE_CHANGED, NULL);

    lv_obj_t *done = button_f(panel, 360, 108, T(S_HIDE_KB), F44, 1, on_hide_kb, NULL);
    lv_obj_set_pos(done, W - M - 360, 992);
}

/* ---- 3-second hold delete logic ---- */

static void hold_tick(lv_timer_t *t)
{
    (void)t;
    if (!hold_fill || hold_fired || !hold_start)
        return;
    uint32_t e = lv_tick_elaps(hold_start);
    int32_t full = lv_obj_get_width(lv_obj_get_parent(hold_fill));
    lv_obj_set_width(hold_fill, (int32_t)((int64_t)full * (e > 3000 ? 3000 : e) / 3000));
    if (e >= 3000) {
        hold_fired = 1;
        busy_writing = 1;
        if (hold_label)
            lv_label_set_text(hold_label, T((!strcmp(modal_del_kind, "slot") || !strcmp(modal_del_kind, "efi") || !strcmp(modal_del_kind, "uninstall")) ? S_DELETING : S_PM_WORKING));
        cJSON *m = cJSON_CreateObject();
        if (!strcmp(modal_del_kind, "uninstall")) {
            cJSON_AddStringToObject(m, "action", "uninstall_self");
        } else if (!strcmp(modal_del_kind, "part_delete")) {
            cJSON_AddStringToObject(m, "action", "part_delete");
            cJSON_AddNumberToObject(m, "number", part_modal_num);
        } else if (!strcmp(modal_del_kind, "part_format")) {
            cJSON_AddStringToObject(m, "action", "part_format");
            cJSON_AddNumberToObject(m, "number", part_modal_num);
            cJSON_AddStringToObject(m, "fs", FS_KEYS[part_fs_idx]);
        } else if (!strcmp(modal_del_kind, "part_create")) {
            cJSON_AddStringToObject(m, "action", "part_create");
            cJSON_AddNumberToObject(m, "first_lba", (double)part_modal_lba);
            cJSON_AddNumberToObject(m, "size_mib", (double)part_create_mib);
            cJSON_AddStringToObject(m, "name", part_new_name);
            cJSON_AddStringToObject(m, "fs", FS_KEYS[part_fs_idx]);
        } else if (!strcmp(modal_del_kind, "shng_shrink")) {
            cJSON_AddStringToObject(m, "action", "shng_shrink");
            cJSON_AddNumberToObject(m, "new_size_mib", (double)shng_shrink_mib);
        } else if (!strcmp(modal_del_kind, "shng_grow")) {
            cJSON_AddStringToObject(m, "action", "shng_grow");
            cJSON_AddNumberToObject(m, "target_part_mib", (double)shng_grow_mib);
        } else if (!strcmp(modal_del_kind, "usb_export_start")) {
            cJSON_AddStringToObject(m, "action", "usb_export_start");
            cJSON *arr = cJSON_AddArrayToObject(m, "numbers");
            for (int i = 0; i < usb_sel_count; i++)
                cJSON_AddItemToArray(arr, cJSON_CreateNumber(usb_sel_nums[i]));
            usb_select_modal = 0;
        } else if (!strcmp(modal_del_kind, "usb_export_force")) {
            cJSON_AddStringToObject(m, "action", "usb_export_stop");
            cJSON_AddBoolToObject(m, "force", true);
        } else if (!strcmp(modal_del_kind, "windeploy_start")) {
            cJSON_AddStringToObject(m, "action", "windeploy_start");
        } else {
            cJSON_AddStringToObject(m, "action", "delete_file");
            cJSON_AddStringToObject(m, "kind", modal_del_kind);
            cJSON_AddStringToObject(m, "path", modal_del_path);
        }
        modal_del_path[0] = 0;
        ui_send(m);
    }
}

static void on_hold_delete(lv_event_t *e)
{
    lv_event_code_t c = lv_event_get_code(e);
    if (hold_fired)
        return;
    if (c == LV_EVENT_PRESSED) {
        hold_start = lv_tick_get();
        if (!hold_start)
            hold_start = 1;
    } else {
        hold_start = 0;
        if (hold_fill)
            lv_obj_set_width(hold_fill, 0);
    }
}

static void on_cancel_del_modal(lv_event_t *e)
{
    (void)e;
    modal_del_path[0] = 0;
    hold_start = 0;
    hold_fired = 0;
    redraw();
}

static void on_open_del_modal(lv_event_t *e)
{
    (void)e;
    if (busy_writing || !mgr_sel_key[0])
        return;
    if (mgr_cat == 0) {
        if (strcmp(mgr_sel_key, "multiboot") != 0)
            return;
        snprintf(modal_del_kind, sizeof modal_del_kind, "uninstall");
        snprintf(modal_del_path, sizeof modal_del_path, "/EFI/MultiBoot/manager/");
    } else {
        snprintf(modal_del_kind, sizeof modal_del_kind, "%s", mgr_cat == 1 ? "slot" : "efi");
        snprintf(modal_del_path, sizeof modal_del_path, "%s", mgr_sel_key);
    }
    hold_start = 0;
    hold_fired = 0;
    kb_visible = 0;
    redraw();
}

/* ---- screen 2: Advanced Boot Manager ---- */

static int slot_is_used(const cJSON *m, int idx)
{
    const cJSON *ba = cJSON_GetObjectItemCaseSensitive(m, "boot_a");
    const cJSON *slots = cJSON_GetObjectItemCaseSensitive(ba, "slots");
    const cJSON *it;
    cJSON_ArrayForEach(it, slots) {
        if ((int)jnum(it, "slot", -1) == idx)
            return 1;
    }
    return 0;
}

static void suggest_title(const char *path, char *out, size_t n)
{
    const char *base = strrchr(path, '/');
    base = base ? base + 1 : path;
    if (strstr(base, "uefi") || strstr(base, "woa") || strstr(base, "win")) {
        snprintf(out, n, "Windows 11");
        return;
    }
    char stem[64];
    snprintf(stem, sizeof stem, "%s", base);
    char *dot = strrchr(stem, '.');
    if (dot)
        *dot = 0;
    if (stem[0])
        stem[0] = (char)toupper((unsigned char)stem[0]);
    snprintf(out, n, "%.28s", stem);
}

static const cJSON *find_selected_item(const cJSON *m)
{
    const char *arr_key = mgr_cat == 0 ? "builtin_items" : mgr_cat == 1 ? "slot_files" : "efi_files";
    const char *id_key = mgr_cat == 0 ? "id" : "path";
    const cJSON *arr = cJSON_GetObjectItemCaseSensitive(m, arr_key);
    const cJSON *it;
    cJSON_ArrayForEach(it, arr) {
        const char *k = jstr(it, id_key);
        if (k && !strcmp(k, mgr_sel_key))
            return it;
    }
    return NULL;
}

static void load_item_into_form(const cJSON *m, const cJSON *it)
{
    if (!it) {
        mgr_sel_key[0] = 0;
        mgr_title[0] = 0;
        mgr_args[0] = 0;
        mgr_in_menu = 0;
        mgr_slot = 0;
        return;
    }
    const char *id_key = mgr_cat == 0 ? "id" : "path";
    const char *k = jstr(it, id_key);
    snprintf(mgr_sel_key, sizeof mgr_sel_key, "%s", k ? k : "");
    mgr_in_menu = jbool(it, "in_menu");
    const char *title = jstr(it, "title");
    if (title && *title)
        snprintf(mgr_title, sizeof mgr_title, "%s", title);
    else if (mgr_cat > 0 && k)
        suggest_title(k, mgr_title, sizeof mgr_title);
    else
        mgr_title[0] = 0;

    const char *args = jstr(it, "args");
    snprintf(mgr_args, sizeof mgr_args, "%s", args ? args : "");

    if (mgr_cat == 1) {
        const cJSON *sv = cJSON_GetObjectItemCaseSensitive(it, "slot");
        if (cJSON_IsNumber(sv)) {
            mgr_slot = sv->valueint;
        } else {
            mgr_slot = 0;
            for (int i = 0; i < 4; i++) {
                if (!slot_is_used(m, i)) {
                    mgr_slot = i;
                    break;
                }
            }
        }
    }
}

static void on_mgr_cat(lv_event_t *e)
{
    int c = (int)(intptr_t)lv_event_get_user_data(e);
    if (mgr_cat != c) {
        mgr_cat = c;
        kb_visible = 0;
        active_field_id = FLD_MGR_TITLE;
        const char *arr_key = mgr_cat == 0 ? "builtin_items" : mgr_cat == 1 ? "slot_files" : "efi_files";
        const cJSON *first = cJSON_GetArrayItem(cJSON_GetObjectItemCaseSensitive(cur, arr_key), 0);
        load_item_into_form(cur, first);
        redraw();
    }
}

static void on_mgr_pick(lv_event_t *e)
{
    const cJSON *it = lv_event_get_user_data(e);
    kb_visible = 0;
    active_field_id = FLD_MGR_TITLE;
    load_item_into_form(cur, it);
    redraw();
}

static void on_mgr_toggle(lv_event_t *e)
{
    mgr_in_menu = (int)(intptr_t)lv_event_get_user_data(e);
    redraw();
}

static void on_mgr_slot(lv_event_t *e)
{
    mgr_slot = (int)(intptr_t)lv_event_get_user_data(e);
    redraw();
}

static void on_mgr_save(lv_event_t *e)
{
    (void)e;
    if (busy_writing || !mgr_sel_key[0])
        return;
    if (mgr_in_menu && !mgr_title[0])
        return;
    busy_writing = 1;
    kb_visible = 0;
    if (save_btn)
        lv_label_set_text(lv_obj_get_child(save_btn, 0), T(S_SAVING));

    cJSON *m = cJSON_CreateObject();
    if (mgr_cat == 0) {
        cJSON_AddStringToObject(m, "action", "save_builtin");
        cJSON_AddStringToObject(m, "id", mgr_sel_key);
        cJSON_AddStringToObject(m, "title", mgr_title);
        cJSON_AddBoolToObject(m, "in_menu", mgr_in_menu ? true : false);
    } else if (mgr_cat == 1) {
        cJSON_AddStringToObject(m, "action", "save_slot_item");
        cJSON_AddStringToObject(m, "file", mgr_sel_key);
        cJSON_AddBoolToObject(m, "in_menu", mgr_in_menu ? true : false);
        cJSON_AddStringToObject(m, "title", mgr_title);
        cJSON_AddNumberToObject(m, "slot", mgr_slot);
    } else {
        cJSON_AddStringToObject(m, "action", "save_efi_item");
        cJSON_AddStringToObject(m, "path", mgr_sel_key);
        cJSON_AddBoolToObject(m, "in_menu", mgr_in_menu ? true : false);
        cJSON_AddStringToObject(m, "title", mgr_title);
        cJSON_AddStringToObject(m, "args", mgr_args);
    }
    ui_send(m);
}

static void build_manage(const cJSON *m)
{
    char a[256];
    const char *notice = jstr(m, "notice");
    const char *error = jstr(m, "error");
    int count = cJSON_GetArraySize(cJSON_GetObjectItemCaseSensitive(m, "entries"));
    int pmax = (int)jnum(m, "picker_max", 4);

    /* Header row */
    lv_obj_t *ht = text(root, T(S_MGR_TITLE), F64, C_FG, 0);
    lv_obj_set_pos(ht, M, 170);

    snprintf(a, sizeof a, "%d / %d", count, pmax);
    lv_obj_t *qb = badge(root, a, count > pmax ? C_WARN_BG : C_WELL, count > pmax ? C_AMBER : C_MUTED, count > pmax ? C_AMBER : C_BDR);
    lv_obj_set_pos(qb, M + 520, 186);

    lv_obj_t *top_btns = stack(root, LV_FLEX_FLOW_ROW, 22);
    lv_obj_align(top_btns, LV_ALIGN_TOP_RIGHT, -M, 162);
    button_f(top_btns, 440, 118, T(S_USB_TRANSFER), F44, 0, on_simple_action, "open_web");
    button_f(top_btns, 280, 118, T(S_BACK_HOME), F44, 0, on_simple_action, "home");

    /* 3 Category Tabs */
    lv_obj_t *tabs = stack(root, LV_FLEX_FLOW_ROW, 22);
    lv_obj_set_pos(tabs, M, 304);
    static const int TAB_STR[3] = { S_TAB_BUILTIN, S_TAB_SLOT, S_TAB_EFI };
    for (int i = 0; i < 3; i++) {
        int sel = (mgr_cat == i);
        lv_obj_t *tb = button_f(tabs, 520, 112, T(TAB_STR[i]), F44, 0, on_mgr_cat, (void *)(intptr_t)i);
        if (sel) {
            lv_obj_set_style_bg_color(tb, lv_color_hex(C_BLUE_BG), 0);
            lv_obj_set_style_border_color(tb, lv_color_hex(C_BLUE_FG), 0);
            lv_obj_set_style_border_width(tb, 3, 0);
            lv_obj_set_style_text_color(lv_obj_get_child(tb, 0), lv_color_hex(C_BLUE_FG), 0);
        }
    }

    int body_y = 442;
    if ((error && *error) || (notice && *notice)) {
        int is_err = error && *error;
        lv_obj_t *banner = box(root, M, body_y, W - 2 * M, 84,
                               is_err ? C_ERR_BG : C_OK_BG,
                               is_err ? C_ERR_FG : C_OK_FG, 2, 18);
        lv_obj_t *bl = text(banner, is_err ? error : notice, F44, is_err ? C_ERR_FG : C_OK_FG, W - 2 * M - 56);
        lv_label_set_long_mode(bl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_align(bl, LV_ALIGN_LEFT_MID, 28, 0);
        body_y += 102;
    }

    int panel_h = (kb_visible ? 1230 : 2270) - body_y;

    /* Left list */
    int lx = M, lw = 1480;
    lv_obj_t *flist = box(root, lx, body_y, lw, panel_h, C_IDLE, C_BDR, 2, 28);
    lv_obj_set_scrollable(flist, true);
    lv_obj_set_scroll_dir(flist, LV_DIR_VER);
    lv_obj_set_style_pad_all(flist, 20, 0);
    lv_obj_set_flex_flow(flist, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(flist, 16, 0);

    const char *arr_key = mgr_cat == 0 ? "builtin_items" : mgr_cat == 1 ? "slot_files" : "efi_files";
    const char *id_key = mgr_cat == 0 ? "id" : "path";
    const cJSON *arr = cJSON_GetObjectItemCaseSensitive(m, arr_key);

    if (cJSON_GetArraySize(arr) == 0) {
        int es = mgr_cat == 0 ? S_EMPTY_BUILTIN : mgr_cat == 1 ? S_EMPTY_SLOT : S_EMPTY_EFI;
        lv_obj_t *el = text(flist, T(es), F44, C_MUTED, lw - 80);
        lv_obj_set_style_text_align(el, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_center(el);
    }

    const cJSON *it;
    cJSON_ArrayForEach(it, arr) {
        const char *key = jstr(it, id_key);
        const char *label = mgr_cat == 0 ? jstr(it, "title") : jstr(it, "name");
        const char *sub = mgr_cat == 0 ? jstr(it, "detail") : jstr(it, "path");
        const char *szs = jstr(it, "size_str");
        int in_m = jbool(it, "in_menu");
        if (!key)
            continue;
        int sel = !strcmp(mgr_sel_key, key);
        lv_obj_t *row = box(flist, 0, 0, lw - 40, 148,
                            sel ? C_BLUE_BG : C_WELL,
                            sel ? C_BLUE_FG : C_BDR,
                            sel ? 3 : 1, 20);
        lv_obj_set_clickable(row, true);
        lv_obj_add_event_cb(row, on_mgr_pick, LV_EVENT_CLICKED, (void *)it);

        lv_obj_t *nl = text(row, label ? label : key, F44, sel ? C_BLUE_FG : C_FG, lw - 430);
        lv_label_set_long_mode(nl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_set_pos(nl, 28, 20);

        lv_obj_t *pl = text(row, sub ? sub : "", F36, C_MUTED, lw - 310);
        lv_label_set_long_mode(pl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_set_pos(pl, 28, 84);

        if (in_m) {
            const cJSON *sv = cJSON_GetObjectItemCaseSensitive(it, "slot");
            if (mgr_cat == 1 && cJSON_IsNumber(sv))
                snprintf(a, sizeof a, T(S_IN_MENU_SLOT), sv->valueint);
            else
                snprintf(a, sizeof a, "%s", T(S_IN_MENU));
            lv_obj_t *bg = badge(row, a, C_OK_BG, C_OK_FG, C_OK_FG);
            lv_obj_align(bg, LV_ALIGN_TOP_RIGHT, -24, 18);
        } else {
            lv_obj_t *bg = badge(row, T(S_NOT_IN_MENU), C_IDLE, C_MUTED, C_BDR);
            lv_obj_align(bg, LV_ALIGN_TOP_RIGHT, -24, 18);
        }
        if (szs && *szs) {
            lv_obj_t *sl = text(row, szs, F36, C_MUTED, 0);
            lv_obj_align(sl, LV_ALIGN_BOTTOM_RIGHT, -24, -18);
        }
    }

    /* Right detail / editor card */
    int rx = 1690, rw = W - M - rx; /* 1542 px */
    int iw = rw - 80;                /* 1462 px */
    lv_obj_t *rcard = box(root, rx, body_y, rw, panel_h, C_IDLE, C_BDR, 2, 28);
    lv_obj_set_style_pad_all(rcard, 40, 0);
    lv_obj_set_flex_flow(rcard, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(rcard, 26, 0);

    const cJSON *sel_it = find_selected_item(m);
    if (!sel_it) {
        lv_obj_center(text(rcard, T(S_PICK_LEFT), F44, C_MUTED, iw));
    } else {
        const char *hdr = mgr_cat == 0 ? jstr(sel_it, "title") : jstr(sel_it, "name");
        const char *sub = mgr_cat == 0 ? jstr(sel_it, "detail") : jstr(sel_it, "path");
        int can_hide = mgr_cat > 0 || jbool(sel_it, "can_hide");
        int deletable = jbool(sel_it, "deletable");

        if (!kb_visible) {
            lv_obj_t *hl = text(rcard, hdr ? hdr : mgr_sel_key, F52, C_FG, iw);
            lv_label_set_long_mode(hl, LV_LABEL_LONG_MODE_DOTS);
            lv_obj_t *sl = text(rcard, sub ? sub : "", F36, C_MUTED, iw);
            lv_label_set_long_mode(sl, LV_LABEL_LONG_MODE_DOTS);

            if (!can_hide) {
                lv_obj_t *lk = box(rcard, 0, 0, iw, 80, C_WELL, C_BDR, 1, 18);
                lv_obj_align(text(lk, T(S_CORE_LOCKED), F36, C_MUTED, iw - 48), LV_ALIGN_LEFT_MID, 24, 0);
            } else {
                text(rcard, T(S_SHOW_IN_MENU), F36, C_MUTED, 0);
                lv_obj_t *trow = stack(rcard, LV_FLEX_FLOW_ROW, 24);
                int tw = (iw - 24) / 2;
                lv_obj_t *b_on = button_f(trow, tw, 118, T(S_TOGGLE_ON), F44, 0, on_mgr_toggle, (void *)(intptr_t)1);
                lv_obj_t *b_off = button_f(trow, tw, 118, T(S_TOGGLE_OFF), F44, 0, on_mgr_toggle, (void *)(intptr_t)0);
                if (mgr_in_menu) {
                    lv_obj_set_style_bg_color(b_on, lv_color_hex(C_BLUE_BG), 0);
                    lv_obj_set_style_border_color(b_on, lv_color_hex(C_BLUE_FG), 0);
                    lv_obj_set_style_border_width(b_on, 3, 0);
                    lv_obj_set_style_text_color(lv_obj_get_child(b_on, 0), lv_color_hex(C_BLUE_FG), 0);
                } else {
                    lv_obj_set_style_bg_color(b_off, lv_color_hex(C_SEL), 0);
                    lv_obj_set_style_border_color(b_off, lv_color_hex(C_BDR_SEL), 0);
                    lv_obj_set_style_border_width(b_off, 3, 0);
                }
            }
        }

        if (mgr_in_menu || !can_hide) {
            text(rcard, T(S_FIELD_TITLE), F36, C_MUTED, 0);
            title_ta = field(rcard, iw, mgr_title, T(S_FIELD_TITLE_HINT), FLD_MGR_TITLE);
            text(rcard, T(S_ASCII_HINT), F36, C_MUTED, iw);

            if (mgr_cat == 1 && !kb_visible) {
                text(rcard, T(S_PICK_SLOT_NUM), F36, C_MUTED, 0);
                lv_obj_t *srow = stack(rcard, LV_FLEX_FLOW_ROW, 18);
                int sw = (iw - 3 * 18) / 4;
                for (int i = 0; i < 4; i++) {
                    int used = slot_is_used(m, i);
                    int sel = (mgr_slot == i);
                    snprintf(a, sizeof a, T(used ? S_SLOT_OCCUPIED : S_SLOT_N), i);
                    lv_obj_t *sb = button_f(srow, sw, 124, a, F44, 0, on_mgr_slot, (void *)(intptr_t)i);
                    if (sel) {
                        lv_obj_set_style_bg_color(sb, lv_color_hex(C_BLUE_BG), 0);
                        lv_obj_set_style_border_color(sb, lv_color_hex(C_BLUE_FG), 0);
                        lv_obj_set_style_border_width(sb, 3, 0);
                        lv_obj_set_style_text_color(lv_obj_get_child(sb, 0), lv_color_hex(C_BLUE_FG), 0);
                    } else if (used) {
                        lv_obj_set_style_text_color(lv_obj_get_child(sb, 0), lv_color_hex(C_AMBER), 0);
                    }
                }
            } else if (mgr_cat == 2) {
                text(rcard, T(S_FIELD_ARGS), F36, C_MUTED, 0);
                args_ta = field(rcard, iw, mgr_args, T(S_FIELD_ARGS_HINT), FLD_MGR_ARGS);
            }
        }

        if (!kb_visible) {
            box(rcard, 0, 0, 1, 16, -1, -1, 0, 0);
            lv_obj_t *brow = stack(rcard, LV_FLEX_FLOW_ROW, 24);
            int save_w = deletable ? (iw - 380 - 24) : iw;
            save_btn = button(brow, save_w, 144, T(busy_writing ? S_SAVING : S_SAVE_ITEM), 1, on_mgr_save, NULL);
            if ((mgr_in_menu && !mgr_title[0]) || busy_writing)
                lv_obj_set_style_bg_opa(save_btn, LV_OPA_40, 0);
            if (deletable) {
                lv_obj_t *db = button_f(brow, 380, 144, T(mgr_cat == 0 ? S_UNINSTALL_MGR : S_DELETE_FILE), F44, 0, on_open_del_modal, NULL);
                lv_obj_set_style_bg_color(db, lv_color_hex(C_ERR_BG), 0);
                lv_obj_set_style_border_color(db, lv_color_hex(C_ERR_FG), 0);
                lv_obj_set_style_text_color(lv_obj_get_child(db, 0), lv_color_hex(C_ERR_FG), 0);
            }
        }
    }

    if (kb_visible)
        build_keyboard_overlay();

    /* 3-second hold permanent file delete modal */
    if (modal_del_path[0]) {
        lv_obj_t *mask = box(root, 0, 0, W, H, 0x000000, -1, 0, 0);
        lv_obj_set_style_bg_opa(mask, LV_OPA_70, 0);
        lv_obj_set_clickable(mask, true);

        lv_obj_t *mc = box(mask, 0, 0, 1920, LV_SIZE_CONTENT, C_IDLE, C_ERR_FG, 3, 36);
        lv_obj_set_style_pad_all(mc, 80, 0);
        lv_obj_set_flex_flow(mc, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(mc, 32, 0);
        lv_obj_center(mc);

        int is_uninst = !strcmp(modal_del_kind, "uninstall");
        text(mc, T(is_uninst ? S_MODAL_UNINST_TITLE : S_MODAL_DEL_TITLE), F64, C_ERR_FG, 1760);
        lv_obj_t *pb = box(mc, 0, 0, 1760, 100, C_WELL, C_BDR, 1, 20);
        lv_obj_t *pl = text(pb, modal_del_path, F44, C_FG, 1700);
        lv_label_set_long_mode(pl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_align(pl, LV_ALIGN_LEFT_MID, 30, 0);

        text(mc, T(is_uninst ? S_MODAL_UNINST_WARN : S_MODAL_DEL_WARN), F44, C_AMBER, 1760);

        lv_obj_t *mrow = box(mc, 0, 0, 1760, 152, -1, -1, 0, 0);
        lv_obj_align(button(mrow, 420, 150, T(S_CANCEL), 0, on_cancel_del_modal, NULL), LV_ALIGN_LEFT_MID, 0, 0);

        lv_obj_t *hold = box(mrow, 0, 0, 920, 150, C_FG, -1, 0, 24);
        lv_obj_align(hold, LV_ALIGN_RIGHT_MID, 0, 0);
        lv_obj_set_style_clip_corner(hold, true, 0);
        lv_obj_set_clickable(hold, true);
        hold_fill = box(hold, 0, 0, 0, 150, C_ERR_FG, -1, 0, 0);
        lv_obj_set_clickable(hold_fill, false);
        hold_label = text(hold, T(hold_fired ? S_DELETING : S_HOLD_3S), F52, C_BG, 0);
        lv_obj_center(hold_label);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_PRESSED, NULL);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_RELEASED, NULL);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_PRESS_LOST, NULL);
    }
}

/* ---- screen 3: USB / Wi-Fi Multi-Partition Web File Manager ---- */

static void build_web(const cJSON *m)
{
    char a[320];
    const char *url = jstr(m, "web_url");
    const char *wifi_url = jstr(m, "wifi_url");
    const cJSON *vols = cJSON_GetObjectItemCaseSensitive(m, "web_volumes");
    int uploads = (int)jnum(m, "web_uploads", 0);
    const char *last = jstr(m, "web_last");
    int has_wifi = wifi_url && *wifi_url;

    lv_obj_t *card = box(root, 0, 0, 2760, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 40);
    lv_obj_set_style_pad_all(card, 76, 0);
    lv_obj_set_flex_flow(card, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(card, 28, 0);
    lv_obj_align(card, LV_ALIGN_CENTER, 0, 10);

    int iw = 2760 - 152;
    text(card, T(S_WEB_TITLE), F64, C_FG, iw);
    text(card, T(S_WEB_SUB), F36, C_MUTED, iw);

    lv_obj_t *cols = stack(card, LV_FLEX_FLOW_ROW, 40);

    /* Left column: URLs + volumes + steps */
    int lw = 1860;
    lv_obj_t *lcol = stack(cols, LV_FLEX_FLOW_COLUMN, 22);

    lv_obj_t *url_box = box(lcol, 0, 0, lw, 134, C_WELL, C_BLUE_FG, 3, 24);
    lv_obj_align(text(url_box, "USB 直连地址", F36, C_MUTED, 0), LV_ALIGN_LEFT_MID, 34, 0);
    lv_obj_align(text(url_box, (url && *url) ? url : "http://172.16.42.1", F64, C_BLUE_FG, 0), LV_ALIGN_RIGHT_MID, -34, 0);

    if (has_wifi) {
        lv_obj_t *wbox = box(lcol, 0, 0, lw, 134, C_OK_BG, C_OK_FG, 3, 24);
        lv_obj_align(text(wbox, "Wi-Fi 无线地址", F36, C_OK_FG, 0), LV_ALIGN_LEFT_MID, 34, 0);
        lv_obj_align(text(wbox, wifi_url, F64, C_OK_FG, 0), LV_ALIGN_RIGHT_MID, -34, 0);
    } else {
        lv_obj_t *wbtn = button_f(lcol, lw, 114, T(S_WEB_GO_WIFI), F44, 0, on_simple_action, "open_wifi");
        lv_obj_set_style_bg_color(wbtn, lv_color_hex(C_WELL), 0);
        lv_obj_set_style_border_color(wbtn, lv_color_hex(C_BLUE_FG), 0);
        lv_obj_set_style_text_color(lv_obj_get_child(wbtn, 0), lv_color_hex(C_BLUE_FG), 0);
    }

    /* Accessible volumes strip */
    if (cJSON_GetArraySize(vols) > 0) {
        lv_obj_t *vrow = stack(lcol, LV_FLEX_FLOW_ROW, 14);
        text(vrow, "可读写分区：", F36, C_MUTED, 0);
        const cJSON *v;
        int vc = 0;
        cJSON_ArrayForEach(v, vols) {
            if (++vc > 4) break;
            const char *vl = jstr(v, "label");
            const char *vf = jstr(v, "fs");
            snprintf(a, sizeof a, "%s (%s)", vl ? vl : "", vf ? vf : "");
            badge(vrow, a, !strcmp(vf ? vf : "", "NTFS") ? C_WARN_BG : C_WELL,
                  !strcmp(vf ? vf : "", "NTFS") ? C_AMBER : C_FG, C_BDR);
        }
    }

    text(lcol, T(S_WEB_STEP1), F36, C_FG, lw);
    text(lcol, T(S_WEB_STEP2), F36, C_FG, lw);
    text(lcol, T(S_WEB_STEP3), F36, C_FG, lw);

    if (uploads > 0 && last && *last)
        snprintf(a, sizeof a, T(S_WEB_UPLOADED), uploads, last);
    else
        snprintf(a, sizeof a, "%s", T(S_WEB_WAIT));

    lv_obj_t *st_box = box(lcol, 0, 0, lw, 96,
                           uploads > 0 ? C_OK_BG : C_WELL,
                           uploads > 0 ? C_OK_FG : C_BDR, 2, 20);
    lv_obj_t *sl = text(st_box, a, F44, uploads > 0 ? C_OK_FG : C_AMBER, lw - 60);
    lv_label_set_long_mode(sl, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_align(sl, LV_ALIGN_LEFT_MID, 30, 0);

    /* Right column: QR code for Wi-Fi (or offline hint) */
    int rw = iw - lw - 40;
    lv_obj_t *rbox = box(cols, 0, 0, rw, 740, C_WELL, has_wifi ? C_OK_FG : C_BDR, 2, 28);
    lv_obj_set_flex_flow(rbox, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_flex_align(rbox, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_all(rbox, 32, 0);
    lv_obj_set_style_pad_row(rbox, 24, 0);
    if (has_wifi) {
        lv_obj_t *qwrap = box(rbox, 0, 0, 440, 440, 0xFFFFFF, -1, 0, 20);
        lv_obj_t *qr = lv_qrcode_create(qwrap);
        lv_qrcode_set_size(qr, 392);
        lv_qrcode_set_dark_color(qr, lv_color_hex(0x0A0B0E));
        lv_qrcode_set_light_color(qr, lv_color_hex(0xFFFFFF));
        lv_qrcode_set_quiet_zone(qr, true);
        lv_qrcode_update(qr, wifi_url, (uint32_t)strlen(wifi_url));
        lv_obj_center(qr);
        lv_obj_t *ql = text(rbox, "手机 / 电脑扫码无线上传", F44, C_OK_FG, rw - 64);
        lv_obj_set_style_text_align(ql, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_t *qs = text(rbox, "无需数据线，支持 8GB+ 镜像直写 NTFS / EXT4 分区", F36, C_MUTED, rw - 64);
        lv_obj_set_style_text_align(qs, LV_TEXT_ALIGN_CENTER, 0);
    } else {
        lv_obj_t *ql = text(rbox, "未连接 Wi-Fi", F52, C_MUTED, rw - 64);
        lv_obj_set_style_text_align(ql, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_t *qs = text(rbox, "当前可通过 USB-C 数据线在电脑浏览器访问 172.16.42.1。\n\n如需手机扫码无线传文件，点左侧连接 Wi-Fi 即可生成二维码。", F36, C_MUTED, rw - 64);
        lv_obj_set_style_text_align(qs, LV_TEXT_ALIGN_CENTER, 0);
    }

    lv_obj_t *brow = stack(card, LV_FLEX_FLOW_ROW, 32);
    button(brow, 740, 138, T(S_WEB_DONE_MGR), 1, on_simple_action, "close_web_to_manage");
    button(brow, 620, 138, T(S_WEB_DONE_HOME), 0, on_simple_action, "close_web");
}

/* ---- screen 3b: Wi-Fi Network Manager ---- */

static void on_wifi_pick(lv_event_t *e)
{
    const cJSON *net = lv_event_get_user_data(e);
    const char *ssid = jstr(net, "ssid");
    if (!ssid) return;
    snprintf(wifi_sel_ssid, sizeof wifi_sel_ssid, "%s", ssid);
    wifi_sel_secure = jbool(net, "secure");
    wifi_psk_buf[0] = 0;
    kb_visible = 0;
    redraw();
}

static void on_wifi_connect(lv_event_t *e)
{
    (void)e;
    if (busy_writing || !wifi_sel_ssid[0])
        return;
    busy_writing = 1;
    kb_visible = 0;
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "wifi_connect");
    cJSON_AddStringToObject(m, "ssid", wifi_sel_ssid);
    cJSON_AddStringToObject(m, "psk", wifi_sel_secure ? wifi_psk_buf : "");
    ui_send(m);
}

static const char *sig_bars(int sig)
{
    if (sig >= 4) return "信号极强 (4/4)";
    if (sig == 3) return "信号较强 (3/4)";
    if (sig == 2) return "信号一般 (2/4)";
    return "信号较弱 (1/4)";
}

static void build_wifi(const cJSON *m)
{
    char a[256];
    const cJSON *wst = cJSON_GetObjectItemCaseSensitive(m, "wifi_status");
    const cJSON *nets = cJSON_GetObjectItemCaseSensitive(m, "wifi_networks");
    int wbusy = jbool(m, "wifi_busy");
    const char *wmsg = jstr(m, "wifi_busy_msg");
    const char *cur_ssid = jstr(wst, "ssid");
    const char *cur_ip = jstr(wst, "ip");
    const char *notice = jstr(m, "notice");
    const char *error = jstr(m, "error");
    int connected = cur_ip && *cur_ip;

    lv_obj_set_pos(text(root, T(S_WIFI_TITLE), F64, C_FG, 0), M, 166);
    lv_obj_t *tbtns = stack(root, LV_FLEX_FLOW_ROW, 22);
    lv_obj_align(tbtns, LV_ALIGN_TOP_RIGHT, -M, 160);
    button_f(tbtns, 320, 114, T(S_WIFI_SCAN), F44, 0, on_simple_action, "wifi_scan");
    button_f(tbtns, 280, 114, T(S_BACK_HOME), F44, 0, on_simple_action, "home");

    int body_y = 304;
    if (wbusy && wmsg && *wmsg) {
        lv_obj_t *bb = box(root, M, body_y, W - 2 * M, 84, C_BLUE_BG, C_BLUE_FG, 2, 18);
        lv_obj_align(text(bb, wmsg, F44, C_BLUE_FG, W - 2 * M - 56), LV_ALIGN_LEFT_MID, 28, 0);
        body_y += 100;
    } else if ((error && *error) || (notice && *notice)) {
        int is_err = error && *error;
        lv_obj_t *banner = box(root, M, body_y, W - 2 * M, 84,
                               is_err ? C_ERR_BG : C_OK_BG,
                               is_err ? C_ERR_FG : C_OK_FG, 2, 18);
        lv_obj_t *bl = text(banner, is_err ? error : notice, F44, is_err ? C_ERR_FG : C_OK_FG, W - 2 * M - 56);
        lv_label_set_long_mode(bl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_align(bl, LV_ALIGN_LEFT_MID, 28, 0);
        body_y += 100;
    }

    int panel_h = (kb_visible ? 1230 : 2270) - body_y;

    /* Left: network list */
    int lx = M, lw = 1480;
    lv_obj_t *nlist = box(root, lx, body_y, lw, panel_h, C_IDLE, C_BDR, 2, 28);
    lv_obj_set_scrollable(nlist, true);
    lv_obj_set_scroll_dir(nlist, LV_DIR_VER);
    lv_obj_set_style_pad_all(nlist, 20, 0);
    lv_obj_set_flex_flow(nlist, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(nlist, 16, 0);

    if (cJSON_GetArraySize(nets) == 0) {
        lv_obj_center(text(nlist, T(wbusy ? S_WIFI_SCANNING : S_WIFI_EMPTY), F44, C_MUTED, lw - 80));
    }

    const cJSON *n;
    cJSON_ArrayForEach(n, nets) {
        const char *ssid = jstr(n, "ssid");
        int sig = (int)jnum(n, "signal", 2);
        int sec = jbool(n, "secure");
        if (!ssid || !*ssid) continue;
        int sel = !strcmp(wifi_sel_ssid, ssid);
        int is_cur = connected && cur_ssid && !strcmp(cur_ssid, ssid);

        lv_obj_t *row = box(nlist, 0, 0, lw - 40, 136,
                            sel ? C_BLUE_BG : C_WELL,
                            sel ? C_BLUE_FG : (is_cur ? C_OK_FG : C_BDR),
                            sel ? 3 : 1, 20);
        lv_obj_set_clickable(row, true);
        lv_obj_add_event_cb(row, on_wifi_pick, LV_EVENT_CLICKED, (void *)n);

        lv_obj_t *nl = text(row, ssid, F44, sel ? C_BLUE_FG : C_FG, lw - 460);
        lv_label_set_long_mode(nl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_set_pos(nl, 28, 22);

        snprintf(a, sizeof a, "%s  ·  %s", sig_bars(sig), sec ? "WPA2/WPA3 加密" : "开放网络");
        lv_obj_set_pos(text(row, a, F36, C_MUTED, lw - 420), 28, 80);

        if (is_cur)
            lv_obj_align(badge(row, "已连接", C_OK_BG, C_OK_FG, C_OK_FG), LV_ALIGN_RIGHT_MID, -24, 0);
    }

    /* Right: current status + connect form */
    int rx = 1690, rw = W - M - rx;
    int iw = rw - 80;
    lv_obj_t *rcard = box(root, rx, body_y, rw, panel_h, C_IDLE, C_BDR, 2, 28);
    lv_obj_set_scrollable(rcard, true);
    lv_obj_set_scroll_dir(rcard, LV_DIR_VER);
    lv_obj_set_style_pad_all(rcard, 40, 0);
    lv_obj_set_flex_flow(rcard, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(rcard, 26, 0);

    if (connected && !kb_visible) {
        lv_obj_t *cc = box(rcard, 0, 0, iw, LV_SIZE_CONTENT, C_OK_BG, C_OK_FG, 2, 24);
        lv_obj_set_style_pad_all(cc, 32, 0);
        lv_obj_set_flex_flow(cc, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(cc, 18, 0);
        snprintf(a, sizeof a, "已连接：%s", cur_ssid ? cur_ssid : "");
        text(cc, a, F52, C_OK_FG, iw - 64);
        snprintf(a, sizeof a, "局域网地址：http://%s", cur_ip);
        text(cc, a, F44, C_FG, iw - 64);
        lv_obj_t *crow = stack(cc, LV_FLEX_FLOW_ROW, 20);
        button_f(crow, iw - 64 - 340 - 20, 118, T(S_WIFI_GO_WEB), F44, 1, on_simple_action, "open_web");
        button_f(crow, 340, 118, T(S_WIFI_DISCONNECT), F44, 0, on_simple_action, "wifi_disconnect");
    }

    if (!wifi_sel_ssid[0]) {
        if (!connected)
            lv_obj_center(text(rcard, "请在左侧列表点选一个 Wi-Fi 热点", F44, C_MUTED, iw));
    } else {
        snprintf(a, sizeof a, "连接热点：%s", wifi_sel_ssid);
        text(rcard, a, F52, C_FG, iw);
        if (wifi_sel_secure) {
            text(rcard, T(S_WIFI_PSK), F36, C_MUTED, 0);
            field(rcard, iw, wifi_psk_buf, T(S_WIFI_PSK_HINT), FLD_WIFI_PSK);
        } else {
            text(rcard, T(S_WIFI_OPEN_NET), F44, C_MUTED, iw);
        }
        if (!kb_visible) {
            lv_obj_t *cb = button(rcard, iw, 138, T(wbusy ? S_PM_WORKING : S_WIFI_CONNECT), 1, on_wifi_connect, NULL);
            if (wbusy)
                lv_obj_set_style_bg_opa(cb, LV_OPA_40, 0);
        }
    }

    if (kb_visible)
        build_keyboard_overlay();
}

/* ---- screen 4: Partition & Storage Manager ---- */

static const cJSON *find_selected_part(const cJSON *m)
{
    const cJSON *st = cJSON_GetObjectItemCaseSensitive(m, "storage");
    const cJSON *items = cJSON_GetObjectItemCaseSensitive(st, "items");
    const cJSON *it;
    cJSON_ArrayForEach(it, items) {
        const char *k = jstr(it, "key");
        if (k && !strcmp(k, part_sel_key))
            return it;
    }
    return NULL;
}

static void init_part_selection_form(const cJSON *it)
{
    if (!it) {
        part_sel_key[0] = 0;
        return;
    }
    const char *k = jstr(it, "key");
    snprintf(part_sel_key, sizeof part_sel_key, "%s", k ? k : "");
    const char *kind = jstr(it, "kind");
    if (kind && !strcmp(kind, "macos")) {
        const cJSON *sh = cJSON_GetObjectItemCaseSensitive(it, "shng");
        shng_grow_mib = (int64_t)jnum(sh, "max_grow_part_mib", 0);
        shng_shrink_mib = (int64_t)jnum(sh, "min_logical_mib", 0);
        fmt_mib_input(shng_grow_mib, shng_grow_buf, sizeof shng_grow_buf);
        fmt_mib_input(shng_shrink_mib, shng_shrink_buf, sizeof shng_shrink_buf);
    } else if (kind && !strcmp(kind, "tail")) {
        const char *nm = jstr(it, "name");
        snprintf(part_rename_buf, sizeof part_rename_buf, "%s", nm ? nm : "");
    } else if (kind && !strcmp(kind, "free")) {
        part_create_mib = (int64_t)jnum(it, "size_mib", 0);
        fmt_mib_input(part_create_mib, part_size_buf, sizeof part_size_buf);
        if (!part_new_name[0])
            snprintf(part_new_name, sizeof part_new_name, "data");
    }
}

static int usb_is_selected(int num)
{
    for (int i = 0; i < usb_sel_count; i++)
        if (usb_sel_nums[i] == num)
            return 1;
    return 0;
}

static void on_usb_toggle_part(lv_event_t *e)
{
    int num = (int)(intptr_t)lv_event_get_user_data(e);
    for (int i = 0; i < usb_sel_count; i++) {
        if (usb_sel_nums[i] == num) {
            for (int j = i + 1; j < usb_sel_count; j++)
                usb_sel_nums[j - 1] = usb_sel_nums[j];
            usb_sel_count--;
            redraw();
            return;
        }
    }
    if (usb_sel_count < 32)
        usb_sel_nums[usb_sel_count++] = num;
    redraw();
}

static void on_open_usb_select(lv_event_t *e)
{
    (void)e;
    if (busy_writing)
        return;
    kb_visible = 0;
    usb_sel_count = 0;
    /* Default-select all tail partitions (fall back to macos_esp if none) */
    const cJSON *st = cJSON_GetObjectItemCaseSensitive(cur, "storage");
    const cJSON *items = cJSON_GetObjectItemCaseSensitive(st, "items");
    const cJSON *it;
    int esp_num = -1;
    cJSON_ArrayForEach(it, items) {
        if (!jbool(it, "exportable"))
            continue;
        int n = (int)jnum(it, "number", -1);
        if (n < 0) continue;
        if (jbool(it, "is_esp") && !strcmp(jstr(it, "kind") ? jstr(it, "kind") : "", "protected")) {
            esp_num = n;
        } else if (usb_sel_count < 32) {
            usb_sel_nums[usb_sel_count++] = n;
        }
    }
    if (usb_sel_count == 0 && esp_num >= 0)
        usb_sel_nums[usb_sel_count++] = esp_num;
    usb_select_modal = 1;
    hold_start = 0;
    hold_fired = 0;
    snprintf(modal_del_kind, sizeof modal_del_kind, "usb_export_start");
    redraw();
}

static void on_close_usb_select(lv_event_t *e)
{
    (void)e;
    usb_select_modal = 0;
    hold_start = 0;
    hold_fired = 0;
    redraw();
}

static void on_part_rename(lv_event_t *e)
{
    (void)e;
    const cJSON *it = find_selected_part(cur);
    if (!it || busy_writing || !part_rename_buf[0])
        return;
    busy_writing = 1;
    kb_visible = 0;
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "part_rename");
    cJSON_AddNumberToObject(m, "number", (int)jnum(it, "number", 0));
    cJSON_AddStringToObject(m, "name", part_rename_buf);
    ui_send(m);
}

static void on_part_pick(lv_event_t *e)
{
    const cJSON *it = lv_event_get_user_data(e);
    kb_visible = 0;
    init_part_selection_form(it);
    redraw();
}

static void on_part_fs(lv_event_t *e)
{
    part_fs_idx = (int)(intptr_t)lv_event_get_user_data(e);
    redraw();
}

static void on_part_name_preset(lv_event_t *e)
{
    const char *preset = lv_event_get_user_data(e);
    snprintf(part_new_name, sizeof part_new_name, "%s", preset);
    if (!strcmp(preset, "esp"))
        part_fs_idx = 0;
    else if (!strcmp(preset, "win"))
        part_fs_idx = 3;
    else if (!strcmp(preset, "ubuntu"))
        part_fs_idx = 2;
    else
        part_fs_idx = 1;
    redraw();
}

static void on_part_create_delta(lv_event_t *e)
{
    int64_t arg = (int64_t)(intptr_t)lv_event_get_user_data(e);
    const cJSON *it = find_selected_part(cur);
    int64_t max_mib = it ? (int64_t)jnum(it, "size_mib", 0) : 0;
    commit_size_fields();
    if (arg == 0)
        part_create_mib = max_mib;
    else if (arg == 512 || arg == 32768 || arg == 65536)
        part_create_mib = arg < max_mib ? arg : max_mib;
    else {
        part_create_mib += arg;
        if (part_create_mib < 64) part_create_mib = 64;
        if (part_create_mib > max_mib) part_create_mib = max_mib;
    }
    fmt_mib_input(part_create_mib, part_size_buf, sizeof part_size_buf);
    redraw();
}

static void on_shng_grow_delta(lv_event_t *e)
{
    int64_t delta = (int64_t)(intptr_t)lv_event_get_user_data(e);
    const cJSON *it = find_selected_part(cur);
    const cJSON *sh = it ? cJSON_GetObjectItemCaseSensitive(it, "shng") : NULL;
    int64_t cur_mib = it ? (int64_t)jnum(it, "size_mib", 0) : 0;
    int64_t max_mib = sh ? (int64_t)jnum(sh, "max_grow_part_mib", cur_mib) : cur_mib;
    int64_t min_mib = cur_mib + 1024;
    commit_size_fields();
    if (delta == 0)
        shng_grow_mib = max_mib;
    else {
        shng_grow_mib += delta;
        if (shng_grow_mib < min_mib) shng_grow_mib = min_mib;
        if (shng_grow_mib > max_mib) shng_grow_mib = max_mib;
    }
    fmt_mib_input(shng_grow_mib, shng_grow_buf, sizeof shng_grow_buf);
    redraw();
}

static void on_shng_shrink_delta(lv_event_t *e)
{
    int64_t delta = (int64_t)(intptr_t)lv_event_get_user_data(e);
    const cJSON *it = find_selected_part(cur);
    const cJSON *sh = it ? cJSON_GetObjectItemCaseSensitive(it, "shng") : NULL;
    int64_t log_mib = sh ? (int64_t)jnum(sh, "logical_mib", 0) : 0;
    int64_t min_mib = sh ? (int64_t)jnum(sh, "min_logical_mib", 0) : 0;
    int64_t max_mib = log_mib - 1024;
    commit_size_fields();
    if (delta == 0)
        shng_shrink_mib = min_mib;
    else {
        shng_shrink_mib += delta;
        if (shng_shrink_mib < min_mib) shng_shrink_mib = min_mib;
        if (shng_shrink_mib > max_mib) shng_shrink_mib = max_mib;
    }
    fmt_mib_input(shng_shrink_mib, shng_shrink_buf, sizeof shng_shrink_buf);
    redraw();
}

static void open_part_confirm(const char *kind, const char *summary, const char *warn)
{
    snprintf(modal_del_kind, sizeof modal_del_kind, "%s", kind);
    snprintf(modal_del_path, sizeof modal_del_path, "%s", summary);
    snprintf(modal_del_warn, sizeof modal_del_warn, "%s", warn);
    hold_start = 0;
    hold_fired = 0;
    kb_visible = 0;
    redraw();
}

static void on_req_part_delete(lv_event_t *e)
{
    (void)e;
    const cJSON *it = find_selected_part(cur);
    if (!it || busy_writing) return;
    part_modal_num = (int)jnum(it, "number", 0);
    char s[200];
    snprintf(s, sizeof s, "删除尾部分区 #%d %s (%s)", part_modal_num, jstr(it, "name") ? jstr(it, "name") : "", jstr(it, "size_str") ? jstr(it, "size_str") : "");
    open_part_confirm("part_delete", s, "此操作将从 GPT 分区表移除该尾部分区并释放空间，该分区内所有数据将无法恢复！（不影响 Android 与 macOS）");
}

static void on_req_part_format(lv_event_t *e)
{
    (void)e;
    const cJSON *it = find_selected_part(cur);
    if (!it || busy_writing) return;
    part_modal_num = (int)jnum(it, "number", 0);
    char s[200];
    snprintf(s, sizeof s, "格式化 #%d %s -> %s", part_modal_num, jstr(it, "name") ? jstr(it, "name") : "", FS_LABELS[part_fs_idx][lang]);
    open_part_confirm("part_format", s, "格式化将清空该尾部分区上的全部现有数据，确认无误后再按住 3 秒执行！");
}

static void on_req_part_create(lv_event_t *e)
{
    (void)e;
    const cJSON *it = find_selected_part(cur);
    if (!it || busy_writing || !part_new_name[0]) return;
    commit_size_fields();
    part_modal_lba = (int64_t)jnum(it, "first_lba", 0);
    char s[200];
    snprintf(s, sizeof s, "新建尾部分区 %s (%.1f GiB · %s)", part_new_name, part_create_mib / 1024.0, FS_LABELS[part_fs_idx][lang]);
    open_part_confirm("part_create", s, "将在选定的尾部空闲空间写入新 GPT 分区并格式化（不会触碰 Android 与 macOS 分区）。");
}

static void on_req_shng_grow(lv_event_t *e)
{
    (void)e;
    const cJSON *it = find_selected_part(cur);
    if (!it || busy_writing) return;
    commit_size_fields();
    char s[200];
    snprintf(s, sizeof s, "无损扩容 macOS (SHNGDATA) -> 扩容后容量 %.1f GiB", shng_grow_mib / 1024.0);
    open_part_confirm("shng_grow", s, "将先扩展 UFS macos 分区再后向迁移 SHNGDATA 并同步 BOOT.BIN（耗时约 30–120 秒）。完成后进入 macOS 执行 sudo diskutil apfs resizeContainer disk2s2 0 即可吃满新空间！");
}

static void on_req_shng_shrink(lv_event_t *e)
{
    (void)e;
    const cJSON *it = find_selected_part(cur);
    if (!it || busy_writing) return;
    commit_size_fields();
    char s[200];
    snprintf(s, sizeof s, "无损缩容 macOS (SHNGDATA) -> 缩容后容量 %.1f GiB", shng_shrink_mib / 1024.0);
    open_part_confirm("shng_shrink", s, "将前向紧缩 SHNGDATA、更新虚拟 GPT 与 BOOT.BIN，并缩小 UFS macos 分区释放尾部空间（耗时约 30–120 秒，请勿断电）。");
}

static uint32_t bar_color_for(const char *kind)
{
    if (!kind) return C_WELL;
    if (!strcmp(kind, "sys")) return 0x3A3F4A;
    if (!strcmp(kind, "android")) return 0x64748B;
    if (!strcmp(kind, "macos")) return C_BLUE_FG;
    if (!strcmp(kind, "tail")) return C_AMBER;
    return C_WELL;
}

static void build_partitions(const cJSON *m)
{
    char a[320];
    const cJSON *st = cJSON_GetObjectItemCaseSensitive(m, "storage");
    const cJSON *bars = cJSON_GetObjectItemCaseSensitive(st, "bars");
    const cJSON *items = cJSON_GetObjectItemCaseSensitive(st, "items");
    const char *disk_str = jstr(st, "disk_str");
    const char *notice = jstr(m, "notice");
    const char *error = jstr(m, "error");
    const char *st_err = jstr(st, "error");
    if ((!error || !*error) && st_err && *st_err)
        error = st_err;

    /* Header row */
    lv_obj_set_pos(text(root, T(S_PM_TITLE), F64, C_FG, 0), M, 166);
    if (disk_str && *disk_str) {
        snprintf(a, sizeof a, "UFS %s", disk_str);
        lv_obj_t *db = badge(root, a, C_WELL, C_MUTED, C_BDR);
        lv_obj_set_pos(db, M + 520, 182);
    }
    lv_obj_t *top_btns = stack(root, LV_FLEX_FLOW_ROW, 22);
    lv_obj_align(top_btns, LV_ALIGN_TOP_RIGHT, -M, 160);
    lv_obj_t *ub = button_f(top_btns, 520, 114, T(S_PM_USB_EXPORT_BTN), F44, 0, on_open_usb_select, NULL);
    lv_obj_set_style_bg_color(ub, lv_color_hex(C_WARN_BG), 0);
    lv_obj_set_style_border_color(ub, lv_color_hex(C_AMBER), 0);
    lv_obj_set_style_text_color(lv_obj_get_child(ub, 0), lv_color_hex(C_AMBER), 0);
    button_f(top_btns, 280, 114, T(S_BACK_HOME), F44, 0, on_simple_action, "home");

    /* Visual disk partition bar */
    int bw = W - 2 * M;
    lv_obj_t *bar = box(root, M, 286, bw, 68, C_WELL, C_BDR, 2, 18);
    lv_obj_set_style_clip_corner(bar, true, 0);
    int x = 0, nb = cJSON_GetArraySize(bars), bi = 0;
    const cJSON *b;
    cJSON_ArrayForEach(b, bars) {
        double pct = jnum(b, "pct", 0);
        int seg_w = (++bi == nb) ? (bw - x) : (int)(bw * pct / 100.0);
        if (seg_w < 8 && bi < nb) seg_w = 8;
        if (x + seg_w > bw) seg_w = bw - x;
        if (seg_w > 0)
            box(bar, x, 0, seg_w - (bi == nb ? 0 : 4), 68, (int32_t)bar_color_for(jstr(b, "kind")), -1, 0, 0);
        x += seg_w;
    }

    /* Compact legend row */
    lv_obj_t *leg = stack(root, LV_FLEX_FLOW_ROW, 40);
    lv_obj_set_pos(leg, M, 366);
    static const struct { const char *k, *zh, *en; } LEGS[5] = {
        { "sys", "系统底层", "System" }, { "android", "Android", "Android" },
        { "macos", "macOS (SHNGDATA)", "macOS (SHNGDATA)" }, { "tail", "尾部分区", "Tail Partitions" },
        { "free", "空闲空间", "Free Space" },
    };
    for (int i = 0; i < 5; i++) {
        lv_obj_t *item = stack(leg, LV_FLEX_FLOW_ROW, 12);
        box(item, 0, 0, 24, 24, (int32_t)bar_color_for(LEGS[i].k), C_BDR, 1, 6);
        text(item, lang ? LEGS[i].en : LEGS[i].zh, F36, C_MUTED, 0);
    }

    int body_y = 428;
    if ((error && *error) || (notice && *notice)) {
        int is_err = error && *error;
        lv_obj_t *banner = box(root, M, body_y, bw, 84,
                               is_err ? C_ERR_BG : C_OK_BG,
                               is_err ? C_ERR_FG : C_OK_FG, 2, 18);
        lv_obj_t *bl = text(banner, is_err ? error : notice, F44, is_err ? C_ERR_FG : C_OK_FG, bw - 56);
        lv_label_set_long_mode(bl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_align(bl, LV_ALIGN_LEFT_MID, 28, 0);
        body_y += 100;
    }

    int panel_h = (kb_visible ? 1230 : 2270) - body_y;

    /* Left list of partitions + free gaps */
    int lx = M, lw = 1480;
    lv_obj_t *plist = box(root, lx, body_y, lw, panel_h, C_IDLE, C_BDR, 2, 28);
    lv_obj_set_scrollable(plist, true);
    lv_obj_set_scroll_dir(plist, LV_DIR_VER);
    lv_obj_set_style_pad_all(plist, 20, 0);
    lv_obj_set_flex_flow(plist, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(plist, 14, 0);

    const cJSON *it;
    cJSON_ArrayForEach(it, items) {
        const char *key = jstr(it, "key");
        const char *kind = jstr(it, "kind");
        const char *title = jstr(it, "title");
        const char *szs = jstr(it, "size_str");
        const char *det = jstr(it, "detail");
        if (!key || !kind) continue;
        int sel = !strcmp(part_sel_key, key);
        lv_obj_t *row = box(plist, 0, 0, lw - 40, 144,
                            sel ? C_BLUE_BG : C_WELL,
                            sel ? C_BLUE_FG : C_BDR,
                            sel ? 3 : 1, 20);
        lv_obj_set_clickable(row, true);
        lv_obj_add_event_cb(row, on_part_pick, LV_EVENT_CLICKED, (void *)it);

        lv_obj_t *tl = text(row, title ? title : key, F44, sel ? C_BLUE_FG : C_FG, lw - 380);
        lv_label_set_long_mode(tl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_set_pos(tl, 28, 18);

        lv_obj_t *dl = text(row, det ? det : "", F36, C_MUTED, lw - 360);
        lv_label_set_long_mode(dl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_set_pos(dl, 28, 82);

        if (szs)
            lv_obj_align(text(row, szs, F44, C_FG, 0), LV_ALIGN_TOP_RIGHT, -24, 18);

        if (!strcmp(kind, "macos"))
            lv_obj_align(badge(row, "SHNGDATA", C_BLUE_BG, C_BLUE_FG, C_BLUE_FG), LV_ALIGN_BOTTOM_RIGHT, -24, -14);
        else if (!strcmp(kind, "tail"))
            lv_obj_align(badge(row, T(S_PM_TAIL_BADGE), C_WARN_BG, C_AMBER, C_AMBER), LV_ALIGN_BOTTOM_RIGHT, -24, -14);
        else if (!strcmp(kind, "free"))
            lv_obj_align(badge(row, T(S_PM_FREE_BADGE), C_OK_BG, C_OK_FG, C_OK_FG), LV_ALIGN_BOTTOM_RIGHT, -24, -14);
        else if (jbool(it, "exportable"))
            lv_obj_align(badge(row, T(S_PM_ESP_EXEMPT_BADGE), C_WARN_BG, C_AMBER, C_AMBER), LV_ALIGN_BOTTOM_RIGHT, -24, -14);
        else
            lv_obj_align(badge(row, T(S_PM_READONLY_BADGE), C_IDLE, C_MUTED, C_BDR), LV_ALIGN_BOTTOM_RIGHT, -24, -14);
    }

    /* Right inspector / action card */
    int rx = 1690, rw = W - M - rx; /* 1542 px */
    int iw = rw - 80;                /* 1462 px */
    lv_obj_t *rcard = box(root, rx, body_y, rw, panel_h, C_IDLE, C_BDR, 2, 28);
    lv_obj_set_scrollable(rcard, true);
    lv_obj_set_scroll_dir(rcard, LV_DIR_VER);
    lv_obj_set_style_pad_all(rcard, 38, 0);
    lv_obj_set_flex_flow(rcard, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(rcard, 24, 0);

    const cJSON *sel_it = find_selected_part(m);
    if (!sel_it) {
        lv_obj_center(text(rcard, T(S_PICK_LEFT), F44, C_MUTED, iw));
    } else {
        const char *kind = jstr(sel_it, "kind");
        const char *title = jstr(sel_it, "title");
        const char *szs = jstr(sel_it, "size_str");

        if (!kb_visible) {
            snprintf(a, sizeof a, "%s  ·  %s", title ? title : "", szs ? szs : "");
            text(rcard, a, F52, C_FG, iw);
        }

        if (!strcmp(kind, "protected_group") || !strcmp(kind, "protected")) {
            int is_exp = jbool(sel_it, "exportable");
            lv_obj_t *lk = box(rcard, 0, 0, iw, LV_SIZE_CONTENT, is_exp ? C_WARN_BG : C_WELL, is_exp ? C_AMBER : C_BDR, 2, 22);
            lv_obj_set_style_pad_all(lk, 36, 0);
            text(lk, T(is_exp ? S_PM_ESP_EXEMPT_DESC : S_PM_LOCKED_DESC), F44, is_exp ? C_AMBER : C_MUTED, iw - 72);
        } else if (!strcmp(kind, "macos")) {
            const cJSON *sh = cJSON_GetObjectItemCaseSensitive(sel_it, "shng");
            double log_g = jnum(sh, "logical_mib", 0) / 1024.0;
            double apfs_g = jnum(sh, "apfs_mib", 0) / 1024.0;
            double rec_g = jnum(sh, "reclaimable_mib", 0) / 1024.0;
            double grow_g = jnum(sh, "grow_free_mib", 0) / 1024.0;
            int can_grow = jbool(sh, "can_grow");
            int can_shrink = jbool(sh, "can_shrink");

            if (!kb_visible) {
                lv_obj_t *info = box(rcard, 0, 0, iw, LV_SIZE_CONTENT, C_WELL, C_BDR, 1, 20);
                lv_obj_set_style_pad_all(info, 28, 0);
                lv_obj_set_flex_flow(info, LV_FLEX_FLOW_COLUMN);
                lv_obj_set_style_pad_row(info, 12, 0);
                snprintf(a, sizeof a, "当前容量：%.1f GiB  ·  内部 APFS：%.1f GiB", log_g, apfs_g);
                text(info, a, F44, C_FG, iw - 56);
                snprintf(a, sizeof a, "APFS 可回收空闲：%.2f GiB  ·  后方连续空闲：%.1f GiB", rec_g, grow_g);
                text(info, a, F36, C_MUTED, iw - 56);
            }

            /* Grow section */
            if (!kb_visible || active_field_id == FLD_SHNG_GROW_SIZE) {
                lv_obj_t *gc = box(rcard, 0, 0, iw, LV_SIZE_CONTENT, C_WELL, can_grow ? C_BLUE_FG : C_BDR, can_grow ? 2 : 1, 22);
                lv_obj_set_style_pad_all(gc, 28, 0);
                lv_obj_set_flex_flow(gc, LV_FLEX_FLOW_COLUMN);
                lv_obj_set_style_pad_row(gc, 18, 0);
                text(gc, T(S_PM_GROW_TITLE), F44, can_grow ? C_BLUE_FG : C_MUTED, iw - 56);
                if (can_grow) {
                    double cur_g = jnum(sel_it, "size_mib", 0) / 1024.0;
                    lv_obj_t *inrow = stack(gc, LV_FLEX_FLOW_ROW, 20);
                    text(inrow, "扩容后容量 (GiB)：", F44, C_FG, 0);
                    field_ex(inrow, 340, 102, shng_grow_buf, "GiB", FLD_SHNG_GROW_SIZE);
                    snprintf(a, sizeof a, "（+%.1f GiB）", shng_grow_mib / 1024.0 - cur_g);
                    text(inrow, a, F44, C_BLUE_FG, 0);
                    if (!kb_visible) {
                        lv_obj_t *grow_row = stack(gc, LV_FLEX_FLOW_ROW, 16);
                        int pw = (iw - 56 - 4 * 16) / 5;
                        button_f(grow_row, pw, 102, "-10G", F44, 0, on_shng_grow_delta, (void *)(intptr_t)(-10240));
                        button_f(grow_row, pw, 102, "-1G", F44, 0, on_shng_grow_delta, (void *)(intptr_t)(-1024));
                        button_f(grow_row, pw, 102, "+1G", F44, 0, on_shng_grow_delta, (void *)(intptr_t)(1024));
                        button_f(grow_row, pw, 102, "+10G", F44, 0, on_shng_grow_delta, (void *)(intptr_t)(10240));
                        button_f(grow_row, pw, 102, "全部吃满", F36, 0, on_shng_grow_delta, (void *)(intptr_t)0);
                        button(gc, iw - 56, 128, T(S_PM_GROW_BTN), 1, on_req_shng_grow, NULL);
                    }
                } else {
                    const char *gr = jstr(sh, "grow_reason");
                    text(gc, gr ? gr : "", F36, C_MUTED, iw - 56);
                }
            }

            /* Shrink section */
            if (!kb_visible || active_field_id == FLD_SHNG_SHRINK_SIZE) {
                lv_obj_t *sc = box(rcard, 0, 0, iw, LV_SIZE_CONTENT, C_WELL, can_shrink ? C_AMBER : C_BDR, can_shrink ? 2 : 1, 22);
                lv_obj_set_style_pad_all(sc, 28, 0);
                lv_obj_set_flex_flow(sc, LV_FLEX_FLOW_COLUMN);
                lv_obj_set_style_pad_row(sc, 18, 0);
                text(sc, T(S_PM_SHRINK_TITLE), F44, can_shrink ? C_AMBER : C_MUTED, iw - 56);
                if (can_shrink) {
                    lv_obj_t *inrow = stack(sc, LV_FLEX_FLOW_ROW, 20);
                    text(inrow, "缩容后容量 (GiB)：", F44, C_FG, 0);
                    field_ex(inrow, 340, 102, shng_shrink_buf, "GiB", FLD_SHNG_SHRINK_SIZE);
                    snprintf(a, sizeof a, "（释放 %.1f GiB）", log_g - shng_shrink_mib / 1024.0);
                    text(inrow, a, F44, C_AMBER, 0);
                    if (!kb_visible) {
                        lv_obj_t *srow = stack(sc, LV_FLEX_FLOW_ROW, 16);
                        int pw = (iw - 56 - 4 * 16) / 5;
                        button_f(srow, pw, 102, "缩至最小", F36, 0, on_shng_shrink_delta, (void *)(intptr_t)0);
                        button_f(srow, pw, 102, "-10G", F44, 0, on_shng_shrink_delta, (void *)(intptr_t)(-10240));
                        button_f(srow, pw, 102, "-1G", F44, 0, on_shng_shrink_delta, (void *)(intptr_t)(-1024));
                        button_f(srow, pw, 102, "+1G", F44, 0, on_shng_shrink_delta, (void *)(intptr_t)(1024));
                        button_f(srow, pw, 102, "+10G", F44, 0, on_shng_shrink_delta, (void *)(intptr_t)(10240));
                        lv_obj_t *sb = button(sc, iw - 56, 128, T(S_PM_SHRINK_BTN), 1, on_req_shng_shrink, NULL);
                        lv_obj_set_style_bg_color(sb, lv_color_hex(C_AMBER), 0);
                    }
                } else {
                    const char *sr = jstr(sh, "shrink_reason");
                    text(sc, sr ? sr : "", F36, C_MUTED, iw - 56);
                }
            }
        } else if (!strcmp(kind, "tail")) {
            text(rcard, T(S_PM_TAIL_RENAME_TITLE), F36, C_MUTED, iw);
            lv_obj_t *rrow = stack(rcard, LV_FLEX_FLOW_ROW, 20);
            field_ex(rrow, iw - 300 - 20, 118, part_rename_buf, "e.g. win / ubuntu / data", FLD_PART_RENAME);
            button_f(rrow, 300, 118, T(S_PM_TAIL_RENAME_BTN), F44, 1, on_part_rename, NULL);

            if (!kb_visible) {
                snprintf(a, sizeof a, "当前文件系统：%s", jstr(sel_it, "fs") ? jstr(sel_it, "fs") : "未格式化");
                text(rcard, a, F44, C_MUTED, iw);

                text(rcard, T(S_PM_TAIL_FMT_TITLE), F44, C_FG, iw);
                int fw = (iw - 20) / 2;
                for (int r = 0; r < 2; r++) {
                    lv_obj_t *frow = stack(rcard, LV_FLEX_FLOW_ROW, 20);
                    for (int c = 0; c < 2; c++) {
                        int idx = r * 2 + c;
                        int sel = (part_fs_idx == idx);
                        lv_obj_t *fb = button_f(frow, fw, 114, FS_LABELS[idx][lang], F44, 0, on_part_fs, (void *)(intptr_t)idx);
                        if (sel) {
                            lv_obj_set_style_bg_color(fb, lv_color_hex(C_BLUE_BG), 0);
                            lv_obj_set_style_border_color(fb, lv_color_hex(C_BLUE_FG), 0);
                            lv_obj_set_style_border_width(fb, 3, 0);
                            lv_obj_set_style_text_color(lv_obj_get_child(fb, 0), lv_color_hex(C_BLUE_FG), 0);
                        }
                    }
                }
                button(rcard, iw, 132, T(S_PM_TAIL_FMT_BTN), 1, on_req_part_format, NULL);

                box(rcard, 0, 0, iw, 2, C_BDR, -1, 0, 0);
                lv_obj_t *db = button(rcard, iw, 132, T(S_PM_TAIL_DEL_BTN), 0, on_req_part_delete, NULL);
                lv_obj_set_style_bg_color(db, lv_color_hex(C_ERR_BG), 0);
                lv_obj_set_style_border_color(db, lv_color_hex(C_ERR_FG), 0);
                lv_obj_set_style_text_color(lv_obj_get_child(db, 0), lv_color_hex(C_ERR_FG), 0);
            }
        } else if (!strcmp(kind, "free")) {
            if (!kb_visible)
                text(rcard, T(S_PM_NEW_TITLE), F44, C_OK_FG, iw);

            if (!kb_visible || active_field_id == FLD_PART_NEW_NAME) {
                text(rcard, T(S_PM_NEW_NAME), F36, C_MUTED, 0);
                part_name_ta = field_ex(rcard, iw, 114, part_new_name, "e.g. win / ubuntu / esp / data", FLD_PART_NEW_NAME);
            }

            if (!kb_visible) {
                lv_obj_t *prow = stack(rcard, LV_FLEX_FLOW_ROW, 16);
                static const char *const PRESETS[4] = { "esp", "win", "ubuntu", "data" };
                int pw = (iw - 3 * 16) / 4;
                for (int i = 0; i < 4; i++)
                    button_f(prow, pw, 90, PRESETS[i], F44, 0, on_part_name_preset, (void *)PRESETS[i]);
            }

            if (!kb_visible || active_field_id == FLD_PART_CREATE_SIZE) {
                double max_g = jnum(sel_it, "size_mib", 0) / 1024.0;
                snprintf(a, sizeof a, "%s（可用 %.1f GiB）", T(S_PM_NEW_SIZE), max_g);
                text(rcard, a, F36, C_MUTED, iw);
                lv_obj_t *szin = stack(rcard, LV_FLEX_FLOW_ROW, 20);
                field_ex(szin, 540, 108, part_size_buf, T(S_PM_KB_SIZE_HINT), FLD_PART_CREATE_SIZE);
                snprintf(a, sizeof a, "当前：%.1f GiB（支持输入 GiB 或 512M）", part_create_mib / 1024.0);
                text(szin, a, F36, C_FG, iw - 560);
            }

            if (!kb_visible) {
                lv_obj_t *srow = stack(rcard, LV_FLEX_FLOW_ROW, 14);
                int sw = (iw - 5 * 14) / 6;
                button_f(srow, sw, 96, "512M", F36, 0, on_part_create_delta, (void *)(intptr_t)512);
                button_f(srow, sw, 96, "32G", F36, 0, on_part_create_delta, (void *)(intptr_t)32768);
                button_f(srow, sw, 96, "64G", F36, 0, on_part_create_delta, (void *)(intptr_t)65536);
                button_f(srow, sw, 96, "-10G", F36, 0, on_part_create_delta, (void *)(intptr_t)(-10240));
                button_f(srow, sw, 96, "+10G", F36, 0, on_part_create_delta, (void *)(intptr_t)(10240));
                button_f(srow, sw, 96, "全部", F36, 0, on_part_create_delta, (void *)(intptr_t)0);

                text(rcard, T(S_PM_NEW_FS), F36, C_MUTED, 0);
                int fw = (iw - 20) / 2;
                for (int r = 0; r < 2; r++) {
                    lv_obj_t *frow = stack(rcard, LV_FLEX_FLOW_ROW, 20);
                    for (int c = 0; c < 2; c++) {
                        int idx = r * 2 + c;
                        int sel = (part_fs_idx == idx);
                        lv_obj_t *fb = button_f(frow, fw, 102, FS_LABELS[idx][lang], F44, 0, on_part_fs, (void *)(intptr_t)idx);
                        if (sel) {
                            lv_obj_set_style_bg_color(fb, lv_color_hex(C_BLUE_BG), 0);
                            lv_obj_set_style_border_color(fb, lv_color_hex(C_BLUE_FG), 0);
                            lv_obj_set_style_border_width(fb, 3, 0);
                            lv_obj_set_style_text_color(lv_obj_get_child(fb, 0), lv_color_hex(C_BLUE_FG), 0);
                        }
                    }
                }
                button(rcard, iw, 130, T(S_PM_NEW_BTN), 1, on_req_part_create, NULL);
            }
        }
    }

    if (kb_visible)
        build_keyboard_overlay();

    /* USB Block Export multi-partition selection modal */
    if (usb_select_modal) {
        lv_obj_t *mask = box(root, 0, 0, W, H, 0x000000, -1, 0, 0);
        lv_obj_set_style_bg_opa(mask, LV_OPA_70, 0);
        lv_obj_set_clickable(mask, true);

        lv_obj_t *mc = box(mask, 0, 0, 2120, LV_SIZE_CONTENT, C_IDLE, C_AMBER, 3, 36);
        lv_obj_set_style_pad_all(mc, 72, 0);
        lv_obj_set_flex_flow(mc, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(mc, 26, 0);
        lv_obj_center(mc);

        int miw = 2120 - 144;
        text(mc, T(S_PM_USB_SEL_TITLE), F64, C_FG, miw);

        lv_obj_t *wb = box(mc, 0, 0, miw, LV_SIZE_CONTENT, C_WARN_BG, C_AMBER, 2, 20);
        lv_obj_set_style_pad_all(wb, 26, 0);
        text(wb, T(S_PM_USB_SEL_WARN), F36, C_AMBER, miw - 52);

        lv_obj_t *clist = box(mc, 0, 0, miw, 660, C_WELL, C_BDR, 1, 22);
        lv_obj_set_scrollable(clist, true);
        lv_obj_set_scroll_dir(clist, LV_DIR_VER);
        lv_obj_set_style_pad_all(clist, 20, 0);
        lv_obj_set_flex_flow(clist, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(clist, 16, 0);

        int exp_avail = 0;
        cJSON_ArrayForEach(it, items) {
            if (!jbool(it, "exportable"))
                continue;
            int num = (int)jnum(it, "number", -1);
            if (num < 0)
                continue;
            exp_avail++;
            int checked = usb_is_selected(num);
            int is_esp_ex = jbool(it, "is_esp") && !strcmp(jstr(it, "kind") ? jstr(it, "kind") : "", "protected");

            lv_obj_t *row = box(clist, 0, 0, miw - 40, 126,
                                checked ? C_BLUE_BG : C_IDLE,
                                checked ? C_BLUE_FG : C_BDR,
                                checked ? 3 : 1, 18);
            lv_obj_set_clickable(row, true);
            lv_obj_add_event_cb(row, on_usb_toggle_part, LV_EVENT_CLICKED, (void *)(intptr_t)num);

            lv_obj_t *chk = box(row, 26, 31, 64, 64, checked ? C_BLUE_FG : C_WELL, checked ? C_BLUE_FG : C_BDR, 2, 14);
            if (checked)
                lv_obj_center(text(chk, "✓", F44, C_BG, 0));

            const char *pt = jstr(it, "title");
            const char *ps = jstr(it, "size_str");
            const char *pfs = jstr(it, "fs");
            snprintf(a, sizeof a, "%s  (%s · %s)", pt ? pt : "", ps ? ps : "", pfs ? pfs : "");
            lv_obj_set_pos(text(row, a, F44, checked ? C_BLUE_FG : C_FG, miw - 440), 116, 36);

            if (is_esp_ex)
                lv_obj_align(badge(row, T(S_PM_ESP_EXEMPT_BADGE), C_WARN_BG, C_AMBER, C_AMBER), LV_ALIGN_RIGHT_MID, -24, 0);
            else
                lv_obj_align(badge(row, T(S_PM_TAIL_BADGE), C_WELL, C_MUTED, C_BDR), LV_ALIGN_RIGHT_MID, -24, 0);
        }
        if (exp_avail == 0)
            lv_obj_center(text(clist, T(S_PM_USB_SEL_EMPTY), F44, C_MUTED, miw - 80));

        lv_obj_t *mrow = box(mc, 0, 0, miw, 152, -1, -1, 0, 0);
        lv_obj_align(button(mrow, 420, 148, T(S_CANCEL), 0, on_close_usb_select, NULL), LV_ALIGN_LEFT_MID, 0, 0);

        lv_obj_t *hold = box(mrow, 0, 0, 1020, 148, C_FG, -1, 0, 24);
        lv_obj_align(hold, LV_ALIGN_RIGHT_MID, 0, 0);
        lv_obj_set_style_clip_corner(hold, true, 0);
        if (usb_sel_count > 0) {
            lv_obj_set_clickable(hold, true);
            hold_fill = box(hold, 0, 0, 0, 148, C_AMBER, -1, 0, 0);
            lv_obj_set_clickable(hold_fill, false);
            hold_label = text(hold, T(hold_fired ? S_PM_WORKING : S_PM_USB_HOLD_START), F52, C_BG, 0);
            lv_obj_center(hold_label);
            lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_PRESSED, NULL);
            lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_RELEASED, NULL);
            lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_PRESS_LOST, NULL);
        } else {
            lv_obj_set_style_bg_opa(hold, LV_OPA_30, 0);
            lv_obj_center(text(hold, T(S_PM_USB_HOLD_START), F52, C_BG, 0));
        }
    }

    /* 3-second hold confirmation modal for storage operations */
    if (modal_del_path[0]) {
        lv_obj_t *mask = box(root, 0, 0, W, H, 0x000000, -1, 0, 0);
        lv_obj_set_style_bg_opa(mask, LV_OPA_70, 0);
        lv_obj_set_clickable(mask, true);

        int is_danger = !strcmp(modal_del_kind, "part_delete") || !strcmp(modal_del_kind, "part_format");
        lv_obj_t *mc = box(mask, 0, 0, 1980, LV_SIZE_CONTENT, C_IDLE, is_danger ? C_ERR_FG : C_AMBER, 3, 36);
        lv_obj_set_style_pad_all(mc, 80, 0);
        lv_obj_set_flex_flow(mc, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(mc, 32, 0);
        lv_obj_center(mc);

        text(mc, modal_del_path, F64, is_danger ? C_ERR_FG : C_FG, 1820);
        text(mc, modal_del_warn, F44, C_AMBER, 1820);

        lv_obj_t *mrow = box(mc, 0, 0, 1820, 152, -1, -1, 0, 0);
        lv_obj_align(button(mrow, 420, 150, T(S_CANCEL), 0, on_cancel_del_modal, NULL), LV_ALIGN_LEFT_MID, 0, 0);

        lv_obj_t *hold = box(mrow, 0, 0, 960, 150, C_FG, -1, 0, 24);
        lv_obj_align(hold, LV_ALIGN_RIGHT_MID, 0, 0);
        lv_obj_set_style_clip_corner(hold, true, 0);
        lv_obj_set_clickable(hold, true);
        hold_fill = box(hold, 0, 0, 0, 150, is_danger ? C_ERR_FG : C_AMBER, -1, 0, 0);
        lv_obj_set_clickable(hold_fill, false);
        hold_label = text(hold, T(hold_fired ? S_PM_WORKING : S_PM_HOLD_CONFIRM), F52, C_BG, 0);
        lv_obj_center(hold_label);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_PRESSED, NULL);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_RELEASED, NULL);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_PRESS_LOST, NULL);
    }
}

/* ---- screen 5: Live Disk Progress Screen ---- */

static void update_part_busy(const cJSON *m)
{
    char a[32];
    int pct = (int)jnum(m, "busy_pct", 0);
    if (pct < 0) pct = 0;
    if (pct > 100) pct = 100;
    snprintf(a, sizeof a, "%d%%", pct);
    if (busy_pct_lbl)
        lv_label_set_text(busy_pct_lbl, a);
    if (busy_bar_obj)
        lv_bar_set_value(busy_bar_obj, pct, LV_ANIM_OFF);
    const char *msg = jstr(m, "busy_msg");
    if (busy_msg_lbl && msg)
        lv_label_set_text(busy_msg_lbl, msg);
}

static void build_part_busy(const cJSON *m)
{
    lv_obj_t *card = box(root, 0, 0, 2240, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 40);
    lv_obj_set_style_pad_all(card, 92, 0);
    lv_obj_set_flex_flow(card, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(card, 36, 0);
    lv_obj_align(card, LV_ALIGN_CENTER, 0, 10);

    int iw = 2240 - 184;
    const char *title = jstr(m, "busy_title");
    text(card, title ? title : T(S_PM_WORKING), F64, C_FG, iw);
    busy_pct_lbl = text(card, "0%", F96, C_BLUE_FG, 0);

    busy_bar_obj = lv_bar_create(card);
    lv_obj_set_size(busy_bar_obj, iw, 32);
    lv_bar_set_range(busy_bar_obj, 0, 100);
    lv_obj_set_style_radius(busy_bar_obj, 16, 0);
    lv_obj_set_style_radius(busy_bar_obj, 16, LV_PART_INDICATOR);
    lv_obj_set_style_bg_color(busy_bar_obj, lv_color_hex(C_WELL), 0);
    lv_obj_set_style_bg_opa(busy_bar_obj, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(busy_bar_obj, lv_color_hex(C_BLUE_FG), LV_PART_INDICATOR);
    lv_obj_set_style_bg_opa(busy_bar_obj, LV_OPA_COVER, LV_PART_INDICATOR);

    busy_msg_lbl = text(card, "", F44, C_FG, iw);

    lv_obj_t *warn = box(card, 0, 0, iw, LV_SIZE_CONTENT, C_WARN_BG, C_AMBER, 2, 20);
    lv_obj_set_style_pad_all(warn, 30, 0);
    text(warn, T(S_PM_BUSY_WARN), F44, C_AMBER, iw - 60);

    update_part_busy(m);
}

/* ---- screen 6: Locked USB Virtual Disk Export Screen ---- */

static void on_usb_export_stop(lv_event_t *e)
{
    (void)e;
    if (busy_writing)
        return;
    busy_writing = 1;
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "usb_export_stop");
    cJSON_AddBoolToObject(m, "force", false);
    ui_send(m);
}

static void on_usb_export_force_modal(lv_event_t *e)
{
    (void)e;
    if (busy_writing)
        return;
    open_part_confirm("usb_export_force", "强制断开 USB 磁盘挂载？",
                      "仅在电脑死机、卡死无法卸载时使用！强制断开可能导致电脑端尚未落盘的文件损坏，请确认后按住 3 秒执行。");
}

static void build_usb_export(const cJSON *m)
{
    char a[384];
    const cJSON *ux = cJSON_GetObjectItemCaseSensitive(m, "usb_export");
    const cJSON *parts = cJSON_GetObjectItemCaseSensitive(ux, "partitions");
    int active = (int)jnum(ux, "active_clients", 0);
    int nbd_c = (int)jnum(ux, "nbd_clients", 0);
    int iscsi_c = (int)jnum(ux, "iscsi_clients", 0);
    const char *portal_ip = jstr(ux, "portal_ip");
    const char *nbd_url = jstr(ux, "nbd_url");
    const char *iqn = jstr(ux, "iscsi_iqn");
    const char *helper_url = jstr(ux, "helper_url");
    const char *wifi_helper = jstr(ux, "wifi_helper_url");
    double r_mib = jnum(ux, "bytes_read", 0) / (1024.0 * 1024.0);
    double w_mib = jnum(ux, "bytes_written", 0) / (1024.0 * 1024.0);
    const char *notice = jstr(m, "notice");
    const char *error = jstr(m, "error");
    if (!portal_ip || !*portal_ip) portal_ip = "172.16.42.1";
    if (!nbd_url || !*nbd_url) nbd_url = "nbd://172.16.42.1:10809/erhai";
    if (!iqn || !*iqn) iqn = "iqn.2026-12.io.erhai:multiboot";

    /* Header row (NO Back-to-Home button while mounted!) */
    lv_obj_set_pos(text(root, T(S_USB_EXP_TITLE), F64, C_FG, 0), M, 166);
    lv_obj_t *lkb = badge(root, T(S_USB_EXP_LOCKED_BADGE), active > 0 ? C_ERR_BG : C_WARN_BG, active > 0 ? C_ERR_FG : C_AMBER, active > 0 ? C_ERR_FG : C_AMBER);
    lv_obj_align(lkb, LV_ALIGN_TOP_RIGHT, -M, 180);

    int bw = W - 2 * M;
    int y = 276;
    lv_obj_t *rb = box(root, M, y, bw, 152, C_WARN_BG, C_AMBER, 2, 22);
    lv_obj_set_style_pad_all(rb, 24, 0);
    lv_obj_align(text(rb, T(S_USB_EXP_RISK_BANNER), F44, C_AMBER, bw - 56), LV_ALIGN_LEFT_MID, 0, 0);
    y += 170;

    if ((error && *error) || (notice && *notice)) {
        int is_err = error && *error;
        lv_obj_t *banner = box(root, M, y, bw, 84,
                               is_err ? C_ERR_BG : C_OK_BG,
                               is_err ? C_ERR_FG : C_OK_FG, 2, 18);
        lv_obj_t *bl = text(banner, is_err ? error : notice, F44, is_err ? C_ERR_FG : C_OK_FG, bw - 56);
        lv_label_set_long_mode(bl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_align(bl, LV_ALIGN_LEFT_MID, 28, 0);
        y += 100;
    }

    int body_h = 2070 - y;

    /* Left column: Connection status + Exported partitions */
    int lx = M, lw = 1360;
    lv_obj_t *lcol = stack(root, LV_FLEX_FLOW_COLUMN, 24);
    lv_obj_set_pos(lcol, lx, y);

    lv_obj_t *st_card = box(lcol, 0, 0, lw, LV_SIZE_CONTENT,
                            active > 0 ? C_ERR_BG : C_OK_BG,
                            active > 0 ? C_ERR_FG : C_OK_FG, 3, 28);
    lv_obj_set_style_pad_all(st_card, 38, 0);
    lv_obj_set_flex_flow(st_card, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(st_card, 16, 0);
    if (active > 0) {
        snprintf(a, sizeof a, "电脑活跃连接：%d 个（NBD: %d · iSCSI: %d）", active, nbd_c, iscsi_c);
        text(st_card, a, F52, C_ERR_FG, lw - 76);
        text(st_card, "当前禁止退出！请先在电脑端安全卸载/弹出并断开连接。", F44, C_FG, lw - 76);
    } else {
        text(st_card, "当前无活跃连接（NBD: 0 · iSCSI: 0）", F52, C_OK_FG, lw - 76);
        text(st_card, "电脑尚未挂载或已安全断开，可放心点击底部按钮结束挂载。", F44, C_FG, lw - 76);
    }

    int pcard_h = body_h - 260;
    if (pcard_h < 420) pcard_h = 420;
    lv_obj_t *pcard = box(lcol, 0, 0, lw, pcard_h, C_IDLE, C_BDR, 2, 28);
    lv_obj_set_scrollable(pcard, true);
    lv_obj_set_scroll_dir(pcard, LV_DIR_VER);
    lv_obj_set_style_pad_all(pcard, 36, 0);
    lv_obj_set_flex_flow(pcard, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(pcard, 18, 0);

    lv_obj_t *phdr = box(pcard, 0, 0, lw - 72, 74, -1, -1, 0, 0);
    snprintf(a, sizeof a, "已暴露分区（共 %d 个）", cJSON_GetArraySize(parts));
    lv_obj_align(text(phdr, a, F44, C_FG, 0), LV_ALIGN_LEFT_MID, 0, 0);
    lv_obj_align(button_f(phdr, 240, 74, T(S_USB_EXP_REFRESH), F36, 0, on_simple_action, "usb_export_refresh"), LV_ALIGN_RIGHT_MID, 0, 0);

    const cJSON *p;
    cJSON_ArrayForEach(p, parts) {
        int num = (int)jnum(p, "number", 0);
        const char *pn = jstr(p, "name");
        double sz_g = jnum(p, "size_bytes", 0) / (1024.0 * 1024.0 * 1024.0);
        lv_obj_t *prow = box(pcard, 0, 0, lw - 72, 92, C_WELL, C_BDR, 1, 16);
        snprintf(a, sizeof a, "#%d  %s", num, pn ? pn : "");
        lv_obj_align(text(prow, a, F44, C_FG, 0), LV_ALIGN_LEFT_MID, 26, 0);
        snprintf(a, sizeof a, "%.2f GiB", sz_g);
        lv_obj_align(text(prow, a, F44, C_BLUE_FG, 0), LV_ALIGN_RIGHT_MID, -26, 0);
    }

    snprintf(a, sizeof a, "累计传输：读取 %.1f MiB  ·  写入 %.1f MiB", r_mib, w_mib);
    text(pcard, a, F36, C_MUTED, lw - 72);

    /* Right column: Linux NBD + Windows iSCSI connection guides */
    int rx = 1580, rw = W - M - rx;
    int riw = rw - 76;
    lv_obj_t *rcard = box(root, rx, y, rw, body_h, C_IDLE, C_BDR, 2, 28);
    lv_obj_set_scrollable(rcard, true);
    lv_obj_set_scroll_dir(rcard, LV_DIR_VER);
    lv_obj_set_style_pad_all(rcard, 38, 0);
    lv_obj_set_flex_flow(rcard, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(rcard, 22, 0);

    text(rcard, "电脑端连接方式（用 USB-C 线直连平板，不抢占电脑上网路由）", F44, C_FG, riw);

    if ((helper_url && *helper_url) || (wifi_helper && *wifi_helper)) {
        lv_obj_t *hbox = box(rcard, 0, 0, riw, LV_SIZE_CONTENT, C_BLUE_BG, C_BLUE_FG, 2, 20);
        lv_obj_set_style_pad_all(hbox, 22, 0);
        if (wifi_helper && *wifi_helper)
            snprintf(a, sizeof a, "一键复制助手页：电脑浏览器打开 %s（或 Wi-Fi %s）可直接复制命令与下载 Windows 一键脚本！",
                     (helper_url && *helper_url) ? helper_url : "http://172.16.42.1", wifi_helper);
        else
            snprintf(a, sizeof a, "一键复制助手页：电脑浏览器打开 %s 可直接一键复制下方命令 / 下载 Windows 一键脚本！",
                     helper_url);
        text(hbox, a, F36, C_BLUE_FG, riw - 44);
    }

    /* Linux / Ubuntu (NBD) */
    lv_obj_t *lbox = box(rcard, 0, 0, riw, LV_SIZE_CONTENT, C_WELL, C_BLUE_FG, 2, 22);
    lv_obj_set_style_pad_all(lbox, 28, 0);
    lv_obj_set_flex_flow(lbox, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(lbox, 14, 0);
    text(lbox, "Linux / Ubuntu（NBD · 推荐）", F44, C_BLUE_FG, riw - 56);
    snprintf(a, sizeof a, "连接命令：\nsudo modprobe nbd max_part=16\nsudo qemu-nbd -f raw -c /dev/nbd0 %s", nbd_url);
    text(lbox, a, F36, C_FG, riw - 56);
    text(lbox, "连接后在文件管理器中直接打开对应分区（或 lsblk /dev/nbd0 查看）。", F36, C_MUTED, riw - 56);
    text(lbox, "安全断开：\nsudo umount /dev/nbd0p* 2>/dev/null ; sudo qemu-nbd -d /dev/nbd0", F36, C_AMBER, riw - 56);

    /* Windows 10/11 (iSCSI) */
    lv_obj_t *wbox = box(rcard, 0, 0, riw, LV_SIZE_CONTENT, C_WELL, C_BDR, 2, 22);
    lv_obj_set_style_pad_all(wbox, 28, 0);
    lv_obj_set_flex_flow(wbox, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(wbox, 14, 0);
    text(wbox, "Windows 10 / 11（系统自带 iSCSI · 免驱）", F44, C_OK_FG, riw - 56);
    snprintf(a, sizeof a, "1. 按 Win+R 输入 iscsicpl 打开「iSCSI 发起程序」\n2. 目标栏输入 %s，点击「快速连接」\n   （目标名：%s）\n3. 打开「磁盘管理」即可看到虚拟磁盘与多分区（可分配盘符/读写/灌装）", portal_ip, iqn);
    text(wbox, a, F36, C_FG, riw - 56);
    text(wbox, "安全断开：先在磁盘管理脱机 → 回到 iSCSI 发起程序点击「断开连接」", F36, C_AMBER, riw - 56);

    /* Bottom locked / unlocked exit bar */
    lv_obj_t *brow = box(root, M, 2110, bw, 152, -1, -1, 0, 0);
    if (active == 0) {
        lv_obj_t *sb = button(brow, bw, 148, T(S_USB_EXP_STOP_OK), 1, on_usb_export_stop, NULL);
        lv_obj_set_style_bg_color(sb, lv_color_hex(C_OK_FG), 0);
    } else {
        snprintf(a, sizeof a, T(S_USB_EXP_STOP_LOCKED), active);
        lv_obj_t *sb = button_f(brow, bw - 560 - 28, 148, a, F44, 0, on_usb_export_stop, NULL);
        lv_obj_set_style_bg_color(sb, lv_color_hex(C_WELL), 0);
        lv_obj_set_style_text_color(lv_obj_get_child(sb, 0), lv_color_hex(C_MUTED), 0);

        lv_obj_t *fb = button_f(brow, 560, 148, T(S_USB_EXP_FORCE_BTN), F44, 0, on_usb_export_force_modal, NULL);
        lv_obj_align(fb, LV_ALIGN_RIGHT_MID, 0, 0);
        lv_obj_set_style_bg_color(fb, lv_color_hex(C_ERR_BG), 0);
        lv_obj_set_style_border_color(fb, lv_color_hex(C_ERR_FG), 0);
        lv_obj_set_style_text_color(lv_obj_get_child(fb, 0), lv_color_hex(C_ERR_FG), 0);
    }

    /* Emergency 3-second hold force disconnect modal */
    if (modal_del_path[0]) {
        lv_obj_t *mask = box(root, 0, 0, W, H, 0x000000, -1, 0, 0);
        lv_obj_set_style_bg_opa(mask, LV_OPA_70, 0);
        lv_obj_set_clickable(mask, true);

        lv_obj_t *mc = box(mask, 0, 0, 1960, LV_SIZE_CONTENT, C_IDLE, C_ERR_FG, 3, 36);
        lv_obj_set_style_pad_all(mc, 80, 0);
        lv_obj_set_flex_flow(mc, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(mc, 32, 0);
        lv_obj_center(mc);

        text(mc, modal_del_path, F64, C_ERR_FG, 1800);
        text(mc, modal_del_warn, F44, C_AMBER, 1800);

        lv_obj_t *mrow = box(mc, 0, 0, 1800, 152, -1, -1, 0, 0);
        lv_obj_align(button(mrow, 420, 150, T(S_CANCEL), 0, on_cancel_del_modal, NULL), LV_ALIGN_LEFT_MID, 0, 0);

        lv_obj_t *hold = box(mrow, 0, 0, 960, 150, C_FG, -1, 0, 24);
        lv_obj_align(hold, LV_ALIGN_RIGHT_MID, 0, 0);
        lv_obj_set_style_clip_corner(hold, true, 0);
        lv_obj_set_clickable(hold, true);
        hold_fill = box(hold, 0, 0, 0, 150, C_ERR_FG, -1, 0, 0);
        lv_obj_set_clickable(hold_fill, false);
        hold_label = text(hold, T(hold_fired ? S_PM_WORKING : S_PM_HOLD_CONFIRM), F52, C_BG, 0);
        lv_obj_center(hold_label);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_PRESSED, NULL);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_RELEASED, NULL);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_PRESS_LOST, NULL);
    }
}

/* ---- screen 6: Automated Windows 11 ARM64 Deployment Wizard ---- */

static void wd_send_int(const char *key, int val)
{
    if (busy_writing)
        return;
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "windeploy_select");
    cJSON_AddNumberToObject(m, key, val);
    ui_send(m);
}

static void wd_send_str(const char *key, const char *val)
{
    if (busy_writing)
        return;
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "windeploy_select");
    cJSON_AddStringToObject(m, key, val ? val : "");
    ui_send(m);
}

static void wd_send_bool(const char *key, int val)
{
    if (busy_writing)
        return;
    cJSON *m = cJSON_CreateObject();
    cJSON_AddStringToObject(m, "action", "windeploy_select");
    cJSON_AddBoolToObject(m, key, val ? true : false);
    ui_send(m);
}

static void on_wd_pick_esp(lv_event_t *e)     { wd_send_int("esp_num", (int)(intptr_t)lv_event_get_user_data(e)); }
static void on_wd_pick_win(lv_event_t *e)     { wd_send_int("win_num", (int)(intptr_t)lv_event_get_user_data(e)); }
static void on_wd_pick_src(lv_event_t *e)     { wd_send_int("src_num", (int)(intptr_t)lv_event_get_user_data(e)); }
static void on_wd_pick_edition(lv_event_t *e) { wd_send_int("edition_index", (int)(intptr_t)lv_event_get_user_data(e)); }
static void on_wd_pick_iso(lv_event_t *e)     { wd_send_str("iso_path", (const char *)lv_event_get_user_data(e)); }
static void on_wd_pick_zip(lv_event_t *e)     { wd_send_str("zip_path", (const char *)lv_event_get_user_data(e)); }
static void on_wd_pick_uefi(lv_event_t *e)    { wd_send_str("uefi_file", (const char *)lv_event_get_user_data(e)); }

static void on_wd_toggle(lv_event_t *e)
{
    const char *key = (const char *)lv_event_get_user_data(e);
    const cJSON *wd = cur ? cJSON_GetObjectItemCaseSensitive(cur, "windeploy") : NULL;
    if (!key || !wd)
        return;
    wd_send_bool(key, !jbool(wd, key));
}

static void on_wd_open_confirm(lv_event_t *e)
{
    (void)e;
    const cJSON *wd = cur ? cJSON_GetObjectItemCaseSensitive(cur, "windeploy") : NULL;
    if (!wd || !jbool(wd, "ready"))
        return;
    int fmt = jbool(wd, "format_win");
    snprintf(modal_del_kind, sizeof modal_del_kind, "windeploy_start");
    snprintf(modal_del_path, sizeof modal_del_path, "确认直写部署 Windows 11 ARM64？");
    snprintf(modal_del_warn, sizeof modal_del_warn,
             fmt
             ? "将直接把目标 Windows 分区快速格式化为 4K NTFS，从 Linux 直接展开整套 Windows 11 并向目标 ESP 写入直启 UEFI 引导（完全跳过 WinPE！），首启自动装完驱动与证书；暂存分区 ISO 保持完好，Android 与 macOS 分区全程只读不受影响。"
             : "将从 Linux 直接向目标 Windows 分区展开整套 Windows 11 并向目标 ESP 写入直启 UEFI 引导（完全跳过 WinPE！），首启自动装完驱动与证书；Android 与 macOS 分区全程只读不受影响。");
    hold_start = 0;
    hold_fired = 0;
    redraw();
}

static lv_obj_t *wd_chip(lv_obj_t *parent, int w, int h, const char *label, int active,
                         lv_event_cb_t cb, void *ud)
{
    lv_obj_t *b = box(parent, 0, 0, w, h,
                      active ? C_BLUE_BG : C_WELL,
                      active ? C_BLUE_FG : C_BDR,
                      active ? 3 : 2, 20);
    lv_obj_set_clickable(b, true);
    lv_obj_set_style_bg_color(b, lv_color_hex(C_SEL), LV_STATE_PRESSED);
    if (cb)
        lv_obj_add_event_cb(b, cb, LV_EVENT_CLICKED, ud);
    lv_obj_t *l = text(b, label, F36, active ? C_BLUE_FG : C_FG, w - 40);
    lv_label_set_long_mode(l, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_align(l, LV_ALIGN_LEFT_MID, 20, 0);
    return b;
}

static lv_obj_t *wd_toggle_chip(lv_obj_t *parent, int w, const char *label, int on, const char *key)
{
    char buf[160];
    snprintf(buf, sizeof buf, "%s  %s", on ? "✓" : "○", label);
    lv_obj_t *b = box(parent, 0, 0, w, 92,
                      on ? C_OK_BG : C_WELL,
                      on ? C_OK_FG : C_BDR,
                      2, 18);
    lv_obj_set_clickable(b, true);
    lv_obj_set_style_bg_color(b, lv_color_hex(C_SEL), LV_STATE_PRESSED);
    lv_obj_add_event_cb(b, on_wd_toggle, LV_EVENT_CLICKED, (void *)key);
    lv_obj_t *l = text(b, buf, F36, on ? C_OK_FG : C_MUTED, w - 36);
    lv_label_set_long_mode(l, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_align(l, LV_ALIGN_LEFT_MID, 18, 0);
    return b;
}

static void build_windeploy(const cJSON *m)
{
    char a[360];
    const cJSON *wd = cJSON_GetObjectItemCaseSensitive(m, "windeploy");
    const cJSON *esp_parts = cJSON_GetObjectItemCaseSensitive(wd, "esp_parts");
    const cJSON *win_parts = cJSON_GetObjectItemCaseSensitive(wd, "win_parts");
    const cJSON *src_parts = cJSON_GetObjectItemCaseSensitive(wd, "src_parts");
    const cJSON *isos = cJSON_GetObjectItemCaseSensitive(wd, "isos");
    const cJSON *zips = cJSON_GetObjectItemCaseSensitive(wd, "zips");
    const cJSON *editions = cJSON_GetObjectItemCaseSensitive(wd, "editions");
    const cJSON *uefi_files = cJSON_GetObjectItemCaseSensitive(wd, "uefi_files");
    const cJSON *done = cJSON_GetObjectItemCaseSensitive(wd, "done");

    int esp_num = (int)jnum(wd, "esp_num", 0);
    int win_num = (int)jnum(wd, "win_num", 0);
    int src_num = (int)jnum(wd, "src_num", 0);
    int same_stage = jbool(wd, "same_stage");
    int ed_idx = (int)jnum(wd, "edition_index", 1);
    int ready = jbool(wd, "ready");
    const char *iso_path = jstr(wd, "iso_path");
    const char *zip_path = jstr(wd, "zip_path");
    const char *uefi_file = jstr(wd, "uefi_file");
    const char *iso_err = jstr(wd, "iso_err");
    const char *notice = jstr(m, "notice");
    const char *error = jstr(m, "error");

    /* Top header */
    lv_obj_set_pos(text(root, T(S_WD_TITLE), F64, C_FG, 0), M, 166);
    lv_obj_t *tbtns = stack(root, LV_FLEX_FLOW_ROW, 18);
    lv_obj_align(tbtns, LV_ALIGN_TOP_RIGHT, -M, 160);
    button_f(tbtns, 280, 108, T(S_WD_GO_PARTS), F36, 0, on_simple_action, "open_partitions");
    button_f(tbtns, 250, 108, T(S_WD_GO_WEB), F36, 0, on_simple_action, "open_web");
    button_f(tbtns, 250, 108, T(S_WD_RESCAN), F36, 0, on_simple_action, "windeploy_rescan");
    button_f(tbtns, 250, 108, T(S_BACK_HOME), F36, 0, on_simple_action, "home");

    int body_y = 296;

    /* Celebratory completion card with 1-tap reboot when staging succeeded */
    if (done && cJSON_IsObject(done)) {
        lv_obj_t *dc = box(root, M, body_y, W - 2 * M, 188, C_OK_BG, C_OK_FG, 3, 24);
        lv_obj_set_pos(text(dc, "✓ Windows 11 全自动部署环境已准备就绪！", F52, C_OK_FG, 2200), 34, 22);
        const char *d_iso = jstr(done, "iso");
        const char *d_esp = jstr(done, "esp");
        const char *d_win = jstr(done, "win");
        const char *d_uefi = jstr(done, "uefi_wired");
        int d_inf = (int)jnum(done, "inf_count", 0);
        int d_cer = (int)jnum(done, "cer_count", 0);
        snprintf(a, sizeof a, "目标：%s + %s  ·  镜像：%s  ·  驱动 %d INF / %d 证书%s%s",
                 d_esp ? d_esp : "", d_win ? d_win : "", d_iso ? d_iso : "",
                 d_inf, d_cer, (d_uefi && *d_uefi) ? "  ·  " : "", d_uefi ? d_uefi : "");
        lv_obj_t *dl = text(dc, a, F36, C_FG, 2240);
        lv_label_set_long_mode(dl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_set_pos(dl, 34, 96);
        lv_obj_t *rb = button_f(dc, 620, 128, T(S_WD_REBOOT_NOW), F44, 1, on_simple_action, "reboot");
        lv_obj_align(rb, LV_ALIGN_RIGHT_MID, -30, 0);
        body_y += 206;
    } else if ((error && *error) || (notice && *notice)) {
        int is_err = error && *error;
        lv_obj_t *banner = box(root, M, body_y, W - 2 * M, 84,
                               is_err ? C_ERR_BG : C_OK_BG,
                               is_err ? C_ERR_FG : C_OK_FG, 2, 18);
        lv_obj_t *bl = text(banner, is_err ? error : notice, F44, is_err ? C_ERR_FG : C_OK_FG, W - 2 * M - 56);
        lv_label_set_long_mode(bl, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_align(bl, LV_ALIGN_LEFT_MID, 28, 0);
        body_y += 100;
    }

    int panel_h = 2270 - body_y;
    int lx = M, lw = 1440;
    int rx = lx + lw + 48, rw = W - M - rx; /* 1584 px */

    /* ---- Left Column: Target Partitions (1. ESP / 2. Windows / 3. Staging) ---- */
    lv_obj_t *lcol = box(root, lx, body_y, lw, panel_h, -1, -1, 0, 0);
    lv_obj_set_scrollable(lcol, true);
    lv_obj_set_scroll_dir(lcol, LV_DIR_VER);
    lv_obj_set_flex_flow(lcol, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(lcol, 24, 0);

    int liw = lw - 72;

    /* Card 1: Target ESP (FAT32) */
    lv_obj_t *c_esp = box(lcol, 0, 0, lw, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 26);
    lv_obj_set_style_pad_all(c_esp, 36, 0);
    lv_obj_set_flex_flow(c_esp, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(c_esp, 18, 0);
    text(c_esp, "1. 目标 Windows EFI 分区（FAT32，仅限 macOS 尾部）", F44, C_FG, liw);
    if (cJSON_GetArraySize(esp_parts) == 0) {
        text(c_esp, "未发现尾部分区 FAT32。请先点右上角「去分区管理」新建一个 ≥ 512 MiB 的 FAT32 (EFI) 分区。", F36, C_AMBER, liw);
    } else {
        const cJSON *p;
        cJSON_ArrayForEach(p, esp_parts) {
            int pnum = (int)jnum(p, "number", 0);
            snprintf(a, sizeof a, "#%d  %s  ·  %s  ·  %s", pnum, jstr(p, "name") ? jstr(p, "name") : "",
                     jstr(p, "size_str") ? jstr(p, "size_str") : "", jstr(p, "fs") ? jstr(p, "fs") : "");
            wd_chip(c_esp, liw, 96, a, pnum == esp_num, on_wd_pick_esp, (void *)(intptr_t)pnum);
        }
    }

    /* Card 2: Target Windows (NTFS) */
    lv_obj_t *c_win = box(lcol, 0, 0, lw, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 26);
    lv_obj_set_style_pad_all(c_win, 36, 0);
    lv_obj_set_flex_flow(c_win, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(c_win, 18, 0);
    text(c_win, "2. 目标 Windows 系统分区（NTFS，建议 ≥ 40 GiB）", F44, C_FG, liw);
    if (cJSON_GetArraySize(win_parts) == 0) {
        text(c_win, "未发现尾部分区 NTFS。请先点右上角「去分区管理」新建并格式化一个 NTFS 分区。", F36, C_AMBER, liw);
    } else {
        const cJSON *p;
        cJSON_ArrayForEach(p, win_parts) {
            int pnum = (int)jnum(p, "number", 0);
            snprintf(a, sizeof a, "#%d  %s  ·  %s  ·  %s", pnum, jstr(p, "name") ? jstr(p, "name") : "",
                     jstr(p, "size_str") ? jstr(p, "size_str") : "", jstr(p, "fs") ? jstr(p, "fs") : "");
            wd_chip(c_win, liw, 96, a, pnum == win_num, on_wd_pick_win, (void *)(intptr_t)pnum);
        }
    }

    /* Card 3: Source / Staging Partition (Zero-WinPE 3-part direct apply) */
    lv_obj_t *c_src = box(lcol, 0, 0, lw, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 26);
    lv_obj_set_style_pad_all(c_src, 36, 0);
    lv_obj_set_flex_flow(c_src, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(c_src, 18, 0);
    lv_obj_t *shdr = stack(c_src, LV_FLEX_FLOW_ROW, 18);
    text(shdr, "3. 安装包所在分区（NTFS / EXT4）", F44, C_FG, 0);
    badge(shdr, same_stage ? "需选独立分区" : "免 WinPE 直写模式",
          same_stage ? C_WARN_BG : C_OK_BG,
          same_stage ? C_AMBER : C_OK_FG,
          same_stage ? C_AMBER : C_OK_FG);
    text(c_src,
         same_stage
         ? "免 WinPE 直写要求「安装包分区」与「目标 Windows 分区」分开（三分区模式）。请先去分区管理建一个 ≥ 15 GiB 的独立 NTFS/EXT4 分区存放 ISO 与驱动包！"
         : "直接从该分区的 ISO 流式写入 Windows 11 到目标分区，跳过容易卡 Logo 的 WinPE，通用 24H2/25H2/26H1/26H2！",
         F36, same_stage ? C_AMBER : C_MUTED, liw);
    const cJSON *sp;
    cJSON_ArrayForEach(sp, src_parts) {
        int pnum = (int)jnum(sp, "number", 0);
        snprintf(a, sizeof a, "#%d  %s  ·  %s  ·  %s%s",
                 pnum, jstr(sp, "name") ? jstr(sp, "name") : "",
                 jstr(sp, "size_str") ? jstr(sp, "size_str") : "",
                 jstr(sp, "fs") ? jstr(sp, "fs") : "",
                 (pnum == win_num) ? "  [与目标系统同分区]" : "");
        wd_chip(c_src, liw, 96, a, pnum == src_num, on_wd_pick_src, (void *)(intptr_t)pnum);
    }

    /* ---- Right Column: ISO / Edition / Drivers / Options / Launch ---- */
    lv_obj_t *rcol = box(root, rx, body_y, rw, panel_h, -1, -1, 0, 0);
    lv_obj_set_scrollable(rcol, true);
    lv_obj_set_scroll_dir(rcol, LV_DIR_VER);
    lv_obj_set_flex_flow(rcol, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(rcol, 24, 0);

    int riw = rw - 72;

    /* Card 4: ISO & Edition */
    lv_obj_t *c_iso = box(rcol, 0, 0, rw, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 26);
    lv_obj_set_style_pad_all(c_iso, 36, 0);
    lv_obj_set_flex_flow(c_iso, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(c_iso, 16, 0);
    text(c_iso, "4. Windows 11 ARM64 镜像 (.iso) 与版本", F44, C_FG, riw);
    if (cJSON_GetArraySize(isos) == 0) {
        text(c_iso, "暂存分区根目录（或 /ISO）未找到 .iso 文件。请先点右上角「去传文件」将 ARM64 ISO 上传到该分区。", F36, C_AMBER, riw);
    } else {
        const cJSON *it;
        cJSON_ArrayForEach(it, isos) {
            const char *ipath = jstr(it, "path");
            int act = ipath && iso_path && !strcmp(ipath, iso_path);
            snprintf(a, sizeof a, "%s  (%s)", jstr(it, "name") ? jstr(it, "name") : "",
                     jstr(it, "size_str") ? jstr(it, "size_str") : "");
            wd_chip(c_iso, riw, 92, a, act, on_wd_pick_iso, (void *)ipath);
        }
    }
    if (iso_err && *iso_err) {
        lv_obj_t *eb = box(c_iso, 0, 0, riw, LV_SIZE_CONTENT, C_ERR_BG, C_ERR_FG, 2, 16);
        lv_obj_set_style_pad_all(eb, 20, 0);
        text(eb, iso_err, F36, C_ERR_FG, riw - 40);
    } else if (cJSON_GetArraySize(editions) > 0) {
        text(c_iso, "选择要安装的 Windows 版本：", F36, C_MUTED, riw);
        const cJSON *ed;
        cJSON_ArrayForEach(ed, editions) {
            int idx = (int)jnum(ed, "index", 1);
            const char *ename = jstr(ed, "name");
            const char *earch = jstr(ed, "arch");
            const char *ebld = jstr(ed, "build");
            double sg = jnum(ed, "size_gib", 0);
            snprintf(a, sizeof a, "[%d]  %s  ·  %s  ·  %s  (展开 %.1f GiB)",
                     idx, ename ? ename : "Windows", earch ? earch : "ARM64", ebld ? ebld : "", sg);
            wd_chip(c_iso, riw, 88, a, idx == ed_idx, on_wd_pick_edition, (void *)(intptr_t)idx);
        }
    }

    /* Card 5: Driver Pack (.zip) & Optional WoA UEFI .img */
    lv_obj_t *c_drv = box(rcol, 0, 0, rw, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 26);
    lv_obj_set_style_pad_all(c_drv, 36, 0);
    lv_obj_set_flex_flow(c_drv, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(c_drv, 16, 0);
    text(c_drv, "5. 硬件驱动与证书包 (.zip) · 推荐 Erhai-WoA-Drivers", F44, C_FG, riw);
    if (cJSON_GetArraySize(zips) == 0) {
        text(c_drv, "未在暂存分区检测到 .zip 驱动包（仍可纯安装系统，但首次进入将缺少触控与显卡驱动）。", F36, C_MUTED, riw);
    } else {
        const cJSON *zp;
        cJSON_ArrayForEach(zp, zips) {
            const char *zpath = jstr(zp, "path");
            int act = zpath && zip_path && !strcmp(zpath, zip_path);
            snprintf(a, sizeof a, "%s  (%s)", jstr(zp, "name") ? jstr(zp, "name") : "",
                     jstr(zp, "size_str") ? jstr(zp, "size_str") : "");
            wd_chip(c_drv, riw, 88, a, act, on_wd_pick_zip, (void *)zpath);
        }
        wd_chip(c_drv, riw, 82, "不注入驱动包（仅部署纯净 Windows）", !(zip_path && *zip_path), on_wd_pick_zip, "");
    }

    if (cJSON_GetArraySize(uefi_files) > 0) {
        text(c_drv, "联动写入 WoA UEFI 引导镜像到 boot_a（可选）：", F36, C_MUTED, riw);
        wd_chip(c_drv, riw, 82, "跳过（开机菜单已配置 Windows 11 槽位）", !(uefi_file && *uefi_file), on_wd_pick_uefi, "");
        const cJSON *uf;
        cJSON_ArrayForEach(uf, uefi_files) {
            const char *upath = jstr(uf, "path");
            int act = upath && uefi_file && !strcmp(upath, uefi_file);
            snprintf(a, sizeof a, "%s%s", jstr(uf, "name") ? jstr(uf, "name") : "",
                     jbool(uf, "in_menu") ? "  [已在开机菜单]" : "");
            wd_chip(c_drv, riw, 82, a, act, on_wd_pick_uefi, (void *)upath);
        }
    }

    /* Card 6: Automation options + Launch button */
    lv_obj_t *c_opt = box(rcol, 0, 0, rw, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 26);
    lv_obj_set_style_pad_all(c_opt, 36, 0);
    lv_obj_set_flex_flow(c_opt, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(c_opt, 18, 0);
    text(c_opt, "6. 自动化选项与启动部署", F44, C_FG, riw);

    int hw = (riw - 20) / 2;
    lv_obj_t *orow1 = stack(c_opt, LV_FLEX_FLOW_ROW, 20);
    wd_toggle_chip(orow1, hw, "跳过联网账号 (BypassNRO)", jbool(wd, "bypass_nro"), "bypass_nro");
    wd_toggle_chip(orow1, hw, "自动注入驱动与证书", jbool(wd, "inject_drivers"), "inject_drivers");

    lv_obj_t *orow2 = stack(c_opt, LV_FLEX_FLOW_ROW, 20);
    wd_toggle_chip(orow2, hw, "桌面保留 ErhaiWoA 工具箱", jbool(wd, "desktop_tools"), "desktop_tools");
    wd_toggle_chip(orow2, hw, "部署前快速格式化目标 Win 分区", jbool(wd, "format_win"), "format_win");

    lv_obj_t *sbtn = button_f(c_opt, riw, 134, T(S_WD_START_BTN), F52, 1, ready ? on_wd_open_confirm : NULL, NULL);
    if (!ready) {
        lv_obj_set_clickable(sbtn, false);
        lv_obj_set_style_opa(sbtn, LV_OPA_40, 0);
    }

    /* 3-second hold confirmation modal */
    if (modal_del_path[0]) {
        lv_obj_t *mask = box(root, 0, 0, W, H, 0x000000, -1, 0, 0);
        lv_obj_set_style_bg_opa(mask, LV_OPA_70, 0);
        lv_obj_set_clickable(mask, true);

        lv_obj_t *mc = box(mask, 0, 0, 1960, LV_SIZE_CONTENT, C_IDLE, C_OK_FG, 3, 36);
        lv_obj_set_style_pad_all(mc, 80, 0);
        lv_obj_set_flex_flow(mc, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(mc, 32, 0);
        lv_obj_center(mc);

        text(mc, modal_del_path, F64, C_OK_FG, 1800);
        text(mc, modal_del_warn, F44, C_FG, 1800);

        lv_obj_t *mrow = box(mc, 0, 0, 1800, 152, -1, -1, 0, 0);
        lv_obj_align(button(mrow, 420, 150, T(S_CANCEL), 0, on_cancel_del_modal, NULL), LV_ALIGN_LEFT_MID, 0, 0);

        lv_obj_t *hold = box(mrow, 0, 0, 960, 150, C_FG, -1, 0, 24);
        lv_obj_align(hold, LV_ALIGN_RIGHT_MID, 0, 0);
        lv_obj_set_style_clip_corner(hold, true, 0);
        lv_obj_set_clickable(hold, true);
        hold_fill = box(hold, 0, 0, 0, 150, C_OK_FG, -1, 0, 0);
        lv_obj_set_clickable(hold_fill, false);
        hold_label = text(hold, T(hold_fired ? S_PM_WORKING : S_PM_HOLD_CONFIRM), F52, C_BG, 0);
        lv_obj_center(hold_label);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_PRESSED, NULL);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_RELEASED, NULL);
        lv_obj_add_event_cb(hold, on_hold_delete, LV_EVENT_PRESS_LOST, NULL);
    }
}

/* ---- screen 0: instant startup splash (eliminates black-screen wait!) ---- */

static void build_splash(const cJSON *m)
{
    const char *status = m ? jstr(m, "status") : NULL;
    lv_obj_t *col = stack(root, LV_FLEX_FLOW_COLUMN, 36);
    lv_obj_set_flex_align(col, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_center(col);

    text(col, "Erhai MultiBoot Manager", F96, C_FG, 0);
    text(col, T(S_SPLASH_SUB), F52, C_MUTED, 0);
    box(col, 0, 0, 480, 4, C_BLUE_FG, -1, 0, 2);
    text(col, (status && *status) ? status : T(S_SPLASH_DEFAULT), F44, C_BLUE_FG, 0);
}

/* ---- dispatch ---- */

static void draw(const cJSON *m)
{
    const char *s = jstr(m, "screen");
    if (!s)
        return;
    lv_obj_clean(root);
    title_ta = args_ta = part_name_ta = focused_field = save_btn = NULL;
    hold_fill = hold_label = NULL;
    busy_pct_lbl = busy_bar_obj = busy_msg_lbl = NULL;
    frame(m);
    if (!strcmp(s, "splash"))
        build_splash(m);
    else if (!strcmp(s, "manage"))
        build_manage(m);
    else if (!strcmp(s, "partitions"))
        build_partitions(m);
    else if (!strcmp(s, "part_busy"))
        build_part_busy(m);
    else if (!strcmp(s, "usb_export"))
        build_usb_export(m);
    else if (!strcmp(s, "windeploy"))
        build_windeploy(m);
    else if (!strcmp(s, "wifi"))
        build_wifi(m);
    else if (!strcmp(s, "web"))
        build_web(m);
    else
        build_home(m);
}

static void redraw_now(void *unused)
{
    (void)unused;
    if (cur)
        draw(cur);
}

static void redraw(void)
{
    lv_async_call_cancel(redraw_now, NULL);
    lv_async_call(redraw_now, NULL);
}

void ui_show(cJSON *m)
{
    const char *s = jstr(m, "screen");
    if (!s) {
        cJSON_Delete(m);
        return;
    }
    int entering = strcmp(s, cur_screen) != 0;
    if (!entering && !strcmp(s, "part_busy") && busy_bar_obj) {
        cJSON *old = cur;
        cur = m;
        update_part_busy(m);
        cJSON_Delete(old);
        return;
    }
    busy_writing = 0;
    hold_start = 0;
    hold_fired = 0;
    modal_rm_id[0] = 0;
    modal_del_path[0] = 0;
    usb_select_modal = 0;

    if (!strcmp(s, "partitions")) {
        if (entering) {
            kb_visible = 0;
            kb_mode = KB_LOWER;
        }
        const cJSON *sel = find_selected_part(m);
        if (!sel) {
            const cJSON *st = cJSON_GetObjectItemCaseSensitive(m, "storage");
            const cJSON *items = cJSON_GetObjectItemCaseSensitive(st, "items");
            /* Default to selecting `macos` (SHNGDATA) when entering Partition Manager */
            const cJSON *it;
            cJSON_ArrayForEach(it, items) {
                const char *k = jstr(it, "kind");
                if (k && !strcmp(k, "macos")) {
                    sel = it;
                    break;
                }
            }
            if (!sel)
                sel = cJSON_GetArrayItem(items, 0);
        }
        init_part_selection_form(sel);
    }

    if (!strcmp(s, "manage")) {
        if (entering) {
            kb_visible = 0;
            active_field_id = FLD_MGR_TITLE;
            kb_mode = KB_LOWER;
            if (strcmp(cur_screen, "web") == 0) {
                /* Coming back from web upload: default to boot.img tab if any exist */
                const cJSON *sf = cJSON_GetObjectItemCaseSensitive(m, "slot_files");
                if (cJSON_GetArraySize(sf) > 0)
                    mgr_cat = 1;
            }
        }
        /* Keep selection in sync with refreshed backend data */
        const cJSON *sel = find_selected_item(m);
        if (!sel) {
            const char *arr_key = mgr_cat == 0 ? "builtin_items" : mgr_cat == 1 ? "slot_files" : "efi_files";
            sel = cJSON_GetArrayItem(cJSON_GetObjectItemCaseSensitive(m, arr_key), 0);
        }
        load_item_into_form(m, sel);
    }

    cJSON *old = cur;
    cur = m;
    snprintf(cur_screen, sizeof cur_screen, "%s", s);
    draw(m);
    cJSON_Delete(old);
}

static int locate(lv_obj_t *o, const char *s, lv_point_t *pt)
{
    if (lv_obj_check_type(o, &lv_label_class) && !strcmp(lv_label_get_text(o), s)) {
        lv_area_t a;
        lv_obj_get_coords(o, &a);
        pt->x = (a.x1 + a.x2) / 2;
        pt->y = (a.y1 + a.y2) / 2;
        return 1;
    }
    for (uint32_t i = 0; i < lv_obj_get_child_count(o); i++)
        if (locate(lv_obj_get_child(o, (int32_t)i), s, pt))
            return 1;
    return 0;
}

int ui_locate(const char *s, lv_point_t *pt)
{
    lv_obj_update_layout(root);
    return locate(root, s, pt);
}

static unsigned char *read_file(const char *path, size_t *size)
{
    FILE *f = fopen(path, "rb");
    if (!f)
        return NULL;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *d = n > 0 ? malloc((size_t)n) : NULL;
    if (d && fread(d, 1, (size_t)n, f) != (size_t)n) {
        free(d);
        d = NULL;
    }
    fclose(f);
    *size = (size_t)n;
    return d;
}

int ui_init(lv_display_t *disp, const char *font_path, int english)
{
    char path[4096];
    lang = english ? 1 : 0;
    if (!font_path)
        font_path = getenv("ERHAI_UI_FONT");
    if (!font_path && access("/opt/erhai/ui/NotoSansCJKsc-Regular.otf", R_OK) == 0)
        font_path = "/opt/erhai/ui/NotoSansCJKsc-Regular.otf";
    if (!font_path) {
        ssize_t n = readlink("/proc/self/exe", path, sizeof path - 64);
        if (n > 0) {
            path[n] = 0;
            char *slash = strrchr(path, '/');
            strcpy(slash ? slash + 1 : path, "NotoSansCJKsc-Regular.otf");
            font_path = path;
        }
    }
    size_t size = 0;
    unsigned char *data = font_path ? read_file(font_path, &size) : NULL;
    if (!data) {
        fprintf(stderr, "cannot read font %s\n", font_path ? font_path : "(none)");
        return -1;
    }
    for (int i = 0; i < F_COUNT; i++)
        font[i] = lv_tiny_ttf_create_data_ex(data, size, FONT_PX[i], LV_FONT_KERNING_NORMAL, 256);

    root = lv_display_get_screen_active(disp);
    lv_obj_set_scrollable(root, false);
    lv_obj_set_style_bg_color(root, lv_color_hex(C_BG), 0);
    lv_obj_set_style_bg_opa(root, LV_OPA_COVER, 0);
    lv_obj_set_style_text_font(root, font[F52], 0);
    lv_obj_set_style_text_color(root, lv_color_hex(C_FG), 0);
    lv_timer_create(hold_tick, 30, NULL);
    frame(NULL);
    build_splash(NULL);
    lv_refr_now(disp);
    return 0;
}

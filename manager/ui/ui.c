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
    S_ACTIONS_TITLE, S_ADV_MANAGE, S_USB_TRANSFER, S_USB_SUB,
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
    S_WEB_WAIT, S_WEB_UPLOADED, S_WEB_DONE_HOME, S_WEB_DONE_MGR,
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
    [S_USB_TRANSFER]     = { "USB 电脑传文件", "USB Web File Transfer" },
    [S_USB_SUB]          = { "进入后临时启用 USB 网卡，退出自动关闭", "Enables USB NIC only while open" },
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

    [S_WEB_TITLE]        = { "USB 浏览器传文件", "USB Web File Transfer" },
    [S_WEB_SUB]          = { "已临时启用 USB 网卡（不接管电脑上网与代理路由），退出本页后将自动关闭释放 USB",
                             "USB NIC enabled temporarily (never hijacks PC default gateway); turns off on exit" },
    [S_WEB_STEP1]        = { "1. 用 USB-C 数据线将平板连接电脑（Windows / macOS / Linux 免驱识别）", "1. Connect tablet to PC via USB-C (driverless on Windows / macOS / Linux)" },
    [S_WEB_STEP2]        = { "2. 在电脑浏览器中打开上方地址（电脑原有网络不受影响）", "2. Open the address above in your PC browser (existing internet stays active)" },
    [S_WEB_STEP3]        = { "3. 拖拽上传 .img（如 WoA UEFI）或 .efi 文件，完成后点击下方按钮", "3. Drag & drop .img or .efi files, then tap Done below" },
    [S_WEB_WAIT]         = { "等待电脑上传文件…", "Waiting for uploads from computer…" },
    [S_WEB_UPLOADED]     = { "已上传 %d 个文件 · 最新：%s", "Uploaded %d file(s) · Latest: %s" },
    [S_WEB_DONE_HOME]    = { "完成并返回主页", "Done · Back to Home" },
    [S_WEB_DONE_MGR]     = { "上传完成 · 去高级启动项管理", "Done · Advanced Boot Manager" },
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
static int typing_args;
static lv_obj_t *title_ta, *args_ta, *focused_field, *save_btn;

/* 3-second hold permanent delete modal */
static char modal_del_kind[16];      /* "slot" or "efi" */
static char modal_del_path[PATH_MAX_UI];
static uint32_t hold_start;
static int hold_fired;
static lv_obj_t *hold_fill, *hold_label;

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
    lv_obj_set_style_pad_all(act_card, 40, 0);
    lv_obj_set_flex_flow(act_card, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(act_card, 24, 0);

    text(act_card, T(S_ACTIONS_TITLE), F44, C_MUTED, 0);
    button(act_card, iw, 144, T(S_ADV_MANAGE), 1, on_simple_action, "open_manage");

    lv_obj_t *web_btn = box(act_card, 0, 0, iw, 156, C_WELL, C_BDR, 2, 24);
    lv_obj_set_clickable(web_btn, true);
    lv_obj_set_style_bg_color(web_btn, lv_color_hex(C_SEL), LV_STATE_PRESSED);
    lv_obj_add_event_cb(web_btn, on_simple_action, LV_EVENT_CLICKED, "open_web");
    lv_obj_set_pos(text(web_btn, T(S_USB_TRANSFER), F52, C_FG, 0), 34, 20);
    lv_obj_set_pos(text(web_btn, T(S_USB_SUB), F36, C_MUTED, iw - 68), 34, 92);

    /* Self-install / update into ESP */
    const char *si_st = jstr(self_inst, "status");
    int can_inst = jbool(self_inst, "can_install");
    if (si_st && (!strcmp(si_st, "not_installed") || !strcmp(si_st, "outdated")) && can_inst) {
        lv_obj_t *ib = button_f(act_card, iw, 128,
                                T(!strcmp(si_st, "outdated") ? S_UPDATE_SELF : S_INSTALL_SELF),
                                F44, 0, on_simple_action, "install_self");
        lv_obj_set_style_bg_color(ib, lv_color_hex(C_BLUE_BG), 0);
        lv_obj_set_style_border_color(ib, lv_color_hex(C_BLUE_FG), 0);
        lv_obj_set_style_text_color(lv_obj_get_child(ib, 0), lv_color_hex(C_BLUE_FG), 0);
    } else if (si_st && !strcmp(si_st, "installed")) {
        lv_obj_t *ip = box(act_card, 0, 0, iw, 84, C_OK_BG, C_OK_FG, 1, 20);
        lv_obj_center(text(ip, T(S_SELF_INSTALLED), F36, C_OK_FG, 0));
    }

    lv_obj_t *sync_btn = box(act_card, 0, 0, iw, 156, needs_repair ? C_WARN_BG : C_WELL, needs_repair ? C_AMBER : C_BDR, 2, 24);
    lv_obj_set_clickable(sync_btn, true);
    lv_obj_set_style_bg_color(sync_btn, lv_color_hex(C_SEL), LV_STATE_PRESSED);
    lv_obj_add_event_cb(sync_btn, on_simple_action, LV_EVENT_CLICKED, "resync_boot_a");
    lv_obj_set_pos(text(sync_btn, T(S_REBUILD_BOOT), F52, needs_repair ? C_AMBER : C_FG, 0), 34, 20);
    lv_obj_set_pos(text(sync_btn, T(needs_repair ? S_REBUILD_NEEDED : S_REBUILD_SUB), F36, needs_repair ? C_AMBER : C_MUTED, iw - 68), 34, 92);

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

static void on_field_text(lv_event_t *e)
{
    snprintf(lv_event_get_user_data(e), FIELD_MAX, "%s", lv_textarea_get_text(lv_event_get_target(e)));
}

static void on_field_tap(lv_event_t *e)
{
    lv_obj_t *t = lv_event_get_target(e);
    typing_args = (t == args_ta);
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
    kb_visible = 0;
    redraw();
}

static lv_obj_t *field(lv_obj_t *parent, int w, char *buf, const char *placeholder, int focused)
{
    lv_obj_t *t = lv_textarea_create(parent);
    lv_obj_set_size(t, w, 128);
    lv_textarea_set_one_line(t, true);
    lv_obj_remove_flag(t, LV_OBJ_FLAG_CLICK_FOCUSABLE);
    lv_obj_set_style_text_font(t, font[F52], 0);
    lv_obj_set_style_text_color(t, lv_color_hex(C_FG), 0);
    lv_obj_set_style_text_color(t, lv_color_hex(C_MUTED), LV_PART_TEXTAREA_PLACEHOLDER);
    lv_obj_set_style_bg_color(t, lv_color_hex(C_WELL), 0);
    lv_obj_set_style_bg_opa(t, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(t, lv_color_hex(focused ? C_BLUE_FG : C_BDR), 0);
    lv_obj_set_style_border_width(t, focused ? 3 : 2, 0);
    lv_obj_set_style_radius(t, 22, 0);
    lv_obj_set_style_pad_hor(t, 30, 0);
    lv_obj_set_style_pad_ver(t, 30, 0);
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
    lv_obj_add_event_cb(t, on_field_tap, LV_EVENT_CLICKED, NULL);
    return t;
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
            lv_label_set_text(hold_label, T(S_DELETING));
        cJSON *m = cJSON_CreateObject();
        if (!strcmp(modal_del_kind, "uninstall")) {
            cJSON_AddStringToObject(m, "action", "uninstall_self");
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
        typing_args = 0;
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
    typing_args = 0;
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
            title_ta = field(rcard, iw, mgr_title, T(S_FIELD_TITLE_HINT), kb_visible && !typing_args);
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
                args_ta = field(rcard, iw, mgr_args, T(S_FIELD_ARGS_HINT), kb_visible && typing_args);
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

/* ---- screen 3: USB Web File Transfer ---- */

static void build_web(const cJSON *m)
{
    char a[256];
    const char *url = jstr(m, "web_url");
    int uploads = (int)jnum(m, "web_uploads", 0);
    const char *last = jstr(m, "web_last");

    lv_obj_t *card = box(root, 0, 0, 2380, LV_SIZE_CONTENT, C_IDLE, C_BDR, 2, 40);
    lv_obj_set_style_pad_all(card, 88, 0);
    lv_obj_set_flex_flow(card, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(card, 32, 0);
    lv_obj_align(card, LV_ALIGN_CENTER, 0, 10);

    int iw = 2380 - 176;
    text(card, T(S_WEB_TITLE), F96, C_FG, 0);
    text(card, T(S_WEB_SUB), F44, C_MUTED, iw);

    lv_obj_t *url_box = box(card, 0, 0, iw, 200, C_WELL, C_BLUE_FG, 3, 28);
    lv_obj_center(text(url_box, (url && *url) ? url : "http://172.16.42.1", F96, C_BLUE_FG, 0));

    text(card, T(S_WEB_STEP1), F44, C_FG, iw);
    text(card, T(S_WEB_STEP2), F44, C_FG, iw);
    text(card, T(S_WEB_STEP3), F44, C_FG, iw);

    if (uploads > 0 && last && *last)
        snprintf(a, sizeof a, T(S_WEB_UPLOADED), uploads, last);
    else
        snprintf(a, sizeof a, "%s", T(S_WEB_WAIT));

    lv_obj_t *st_box = box(card, 0, 0, iw, 108,
                           uploads > 0 ? C_OK_BG : C_WELL,
                           uploads > 0 ? C_OK_FG : C_BDR, 2, 20);
    lv_obj_t *sl = text(st_box, a, F44, uploads > 0 ? C_OK_FG : C_AMBER, iw - 64);
    lv_obj_align(sl, LV_ALIGN_LEFT_MID, 32, 0);

    box(card, 0, 0, 1, 12, -1, -1, 0, 0);
    lv_obj_t *brow = stack(card, LV_FLEX_FLOW_ROW, 36);
    button(brow, 820, 148, T(S_WEB_DONE_MGR), 1, on_simple_action, "close_web_to_manage");
    button(brow, 640, 148, T(S_WEB_DONE_HOME), 0, on_simple_action, "close_web");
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
    title_ta = args_ta = focused_field = save_btn = NULL;
    hold_fill = hold_label = NULL;
    frame(m);
    if (!strcmp(s, "splash"))
        build_splash(m);
    else if (!strcmp(s, "manage"))
        build_manage(m);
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
    busy_writing = 0;
    hold_start = 0;
    hold_fired = 0;
    modal_rm_id[0] = 0;
    modal_del_path[0] = 0;

    if (!strcmp(s, "manage")) {
        if (entering) {
            kb_visible = 0;
            typing_args = 0;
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

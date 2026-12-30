// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2026 Erhai MultiBoot contributors
import Combine
import SwiftUI

final class WizardViewModel: ObservableObject {
    @Published var lang: AppLang = .zh
    @Published var stores: [APFSStoreInfo] = []
    @Published var selectedId: String = ""
    @Published var targetShrinkGB: Double = 100
    @Published var shrinkInputText: String = "100"
    @Published var isLoading = false
    @Published var isWorking = false
    @Published var workLabel = ""
    @Published var noticeText = ""
    @Published var errorText = ""
    @Published var showNextStepAfterShrink = false
    @Published var showLog = false
    @Published var lastLog = ""
    @Published var confirmShrink = false
    @Published var confirmExpand = false

    var l: L10n { L10n(lang: lang) }

    var selected: APFSStoreInfo? {
        stores.first(where: { $0.id == selectedId }) ?? stores.first
    }

    func syncSliderToSelected() {
        guard let st = selected else { return }
        let minGB = ceil(Double(st.safeMinBytes) / 1_000_000_000.0)
        let maxGB = max(minGB, floor(Double(st.currentBytes) / 1_000_000_000.0) - 2.0)
        let defVal = (106.0 >= minGB && 106.0 <= maxGB) ? 106.0 : ((minGB + maxGB) / 2.0).rounded()
        targetShrinkGB = defVal
        shrinkInputText = "\(Int(defVal))"
    }

    func refresh() {
        isLoading = true
        errorText = ""
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                let res = try DiskService.shared.inspectStores()
                DispatchQueue.main.async {
                    self.stores = res
                    if self.selectedId.isEmpty || !res.contains(where: { $0.id == self.selectedId }) {
                        self.selectedId = res.first?.id ?? ""
                    }
                    self.syncSliderToSelected()
                    self.isLoading = false
                }
            } catch {
                DispatchQueue.main.async {
                    self.errorText = error.localizedDescription
                    self.isLoading = false
                }
            }
        }
    }

    func performExpand() {
        guard let st = selected else { return }
        isWorking = true
        errorText = ""
        noticeText = ""
        showNextStepAfterShrink = false
        workLabel = l.t("正在扩容 APFS 容器 \(st.id)…", "Expanding APFS container \(st.id)…")
        let prompt = l.t("SHNGDATA Wizard 需要管理员权限以扩展 APFS 容器",
                         "SHNGDATA Wizard needs administrator privileges to expand APFS")
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                let log = try DiskService.shared.resizeContainer(storeId: st.id, sizeSpec: "0", prompt: prompt)
                DispatchQueue.main.async {
                    self.lastLog = log
                    self.isWorking = false
                    self.noticeText = self.l.t("APFS 已成功吃满全部扩容空间！", "APFS expanded to full capacity!")
                    self.refresh()
                }
            } catch {
                DispatchQueue.main.async {
                    self.isWorking = false
                    self.errorText = error.localizedDescription
                    self.showLog = !self.lastLog.isEmpty
                }
            }
        }
    }

    func performShrink() {
        guard let st = selected else { return }
        let targetGB = Int(targetShrinkGB.rounded())
        isWorking = true
        errorText = ""
        noticeText = ""
        showNextStepAfterShrink = false
        workLabel = l.t("正在无损收缩 \(st.id) 至 \(targetGB) GB…", "Shrinking \(st.id) to \(targetGB) GB…")
        let prompt = l.t("SHNGDATA Wizard 需要管理员权限以无损收缩 APFS 容器",
                         "SHNGDATA Wizard needs administrator privileges to shrink APFS")
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                let log = try DiskService.shared.resizeContainer(storeId: st.id, sizeSpec: "\(targetGB)g", prompt: prompt)
                DispatchQueue.main.async {
                    self.lastLog = log
                    self.isWorking = false
                    self.noticeText = self.l.t("APFS 已成功无损收缩至 \(targetGB) GB！", "APFS shrunk to \(targetGB) GB!")
                    self.showNextStepAfterShrink = true
                    self.refresh()
                }
            } catch {
                DispatchQueue.main.async {
                    self.isWorking = false
                    self.errorText = error.localizedDescription
                    self.showLog = !self.lastLog.isEmpty
                }
            }
        }
    }
}

struct ContentView: View {
    @ObservedObject var vm: WizardViewModel

    private var l: L10n { vm.l }

    var body: some View {
        ZStack {
            Color(red: 0.04, green: 0.045, blue: 0.055).ignoresSafeArea()

            VStack(spacing: 0) {
                headerBar
                Divider().overlay(Color.white.opacity(0.10))

                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        if !vm.errorText.isEmpty {
                            bannerCard(text: vm.errorText, isError: true)
                        } else if !vm.noticeText.isEmpty {
                            bannerCard(text: vm.noticeText, isError: false)
                        }

                        if vm.showNextStepAfterShrink {
                            nextStepCard
                        }

                        if vm.isLoading && vm.stores.isEmpty {
                            ProgressView(l.t("正在读取磁盘与 APFS 边界…", "Inspecting disk & APFS limits…"))
                                .frame(maxWidth: .infinity, minHeight: 220)
                        } else if let st = vm.selected {
                            overviewCard(st)
                            expandCard(st)
                            shrinkCard(st)
                        } else {
                            emptyCard
                        }

                        if !vm.lastLog.isEmpty {
                            logSection
                        }
                    }
                    .padding(22)
                }

                Divider().overlay(Color.white.opacity(0.08))
                footerBar
            }

            if vm.isWorking {
                busyOverlay
            }
        }
        .preferredColorScheme(.dark)
        .onAppear { vm.refresh() }
        .alert(l.t("确认无损收缩 APFS？", "Confirm APFS Shrink?"), isPresented: $vm.confirmShrink) {
            Button(l.t("取消", "Cancel"), role: .cancel) {}
            Button(l.t("授权并执行", "Authorize & Shrink"), role: .destructive) {
                vm.performShrink()
            }
        } message: {
            if let st = vm.selected {
                let target = Int(vm.targetShrinkGB.rounded())
                let freed = max(0, Int((Double(st.currentBytes) / 1_000_000_000.0).rounded()) - target)
                Text(l.t(
                    "将把 \(st.id) 无损收缩至 \(target) GB（释放约 \(freed) GB）。接下来会弹出系统管理员密码框，执行期间请勿强制关机。",
                    "Will shrink \(st.id) to \(target) GB (freeing ~\(freed) GB). macOS will prompt for administrator authorization."
                ))
            }
        }
        .alert(l.t("确认一键吃满扩容空间？", "Confirm APFS Expansion?"), isPresented: $vm.confirmExpand) {
            Button(l.t("取消", "Cancel"), role: .cancel) {}
            Button(l.t("授权并吃满", "Authorize & Expand")) {
                vm.performExpand()
            }
        } message: {
            if let st = vm.selected {
                Text(l.t(
                    "将把 \(st.id) 扩展至 \(fmtGB(st.maximumBytes))（新增 +\(fmtGB(st.expandableBytes))），接下来会弹出系统管理员密码框。",
                    "Will expand \(st.id) to \(fmtGB(st.maximumBytes)) (+\(fmtGB(st.expandableBytes))). macOS will prompt for administrator authorization."
                ))
            }
        }
    }

    // MARK: - Header & Footer

    private var headerBar: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 8) {
                    Text("SHNGDATA Wizard")
                        .font(.system(size: 20, weight: .bold))
                        .foregroundColor(.white)
                    Text("v0.3.3")
                        .font(.system(size: 11, weight: .semibold, design: .monospaced))
                        .padding(.horizontal, 7).padding(.vertical, 2)
                        .background(Color.blue.opacity(0.22))
                        .foregroundColor(Color(red: 0.61, green: 0.75, blue: 1.0))
                        .cornerRadius(6)
                }
                Text(l.t("APFS 空间扩缩容向导 · 配合 Erhai MultiBoot Manager 使用",
                         "APFS Shrink & Expand Assistant for Erhai MultiBoot Manager"))
                    .font(.system(size: 12))
                    .foregroundColor(.secondary)
            }

            Spacer()

            if vm.stores.count > 1 {
                Picker("", selection: $vm.selectedId) {
                    ForEach(vm.stores) { st in
                        Text("\(st.id) (\(fmtGB(st.currentBytes)))").tag(st.id)
                    }
                }
                .labelsHidden()
                .frame(width: 170)
                .onChange(of: vm.selectedId) { _, _ in vm.syncSliderToSelected() }
            }

            Button(action: { vm.refresh() }) {
                Label(l.t("刷新", "Refresh"), systemImage: "arrow.clockwise")
            }
            .buttonStyle(.bordered)
            .disabled(vm.isLoading || vm.isWorking)

            Button(vm.lang == .zh ? "English" : "中文") {
                vm.lang = (vm.lang == .zh) ? .en : .zh
            }
            .buttonStyle(.bordered)
        }
        .padding(.horizontal, 22)
        .padding(.vertical, 14)
        .background(Color(red: 0.065, green: 0.072, blue: 0.09))
    }

    private var footerBar: some View {
        HStack {
            Text("© SovietBall · Co-built with Gemini (Antigravity) · Erhai MultiBoot")
                .font(.system(size: 11))
                .foregroundColor(.secondary)
            Spacer()
            if let st = vm.selected {
                Text("\(st.wholeDiskId) → \(st.id)")
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundColor(.secondary)
            }
        }
        .padding(.horizontal, 22)
        .padding(.vertical, 9)
        .background(Color(red: 0.055, green: 0.06, blue: 0.075))
    }

    // MARK: - Cards

    private func bannerCard(text: String, isError: Bool) -> some View {
        HStack(spacing: 10) {
            Image(systemName: isError ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
                .foregroundColor(isError ? .red : .green)
            Text(text)
                .font(.system(size: 13))
                .foregroundColor(isError ? Color(red: 1.0, green: 0.55, blue: 0.55) : Color(red: 0.51, green: 0.86, blue: 0.64))
                .textSelection(.enabled)
            Spacer()
        }
        .padding(14)
        .background((isError ? Color.red : Color.green).opacity(0.14))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke((isError ? Color.red : Color.green).opacity(0.45), lineWidth: 1))
        .cornerRadius(12)
    }

    private var nextStepCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Image(systemName: "arrow.right.circle.fill").foregroundColor(.orange)
                Text(l.t("下一步：回到平板 MultiBoot Manager 释放尾部空间", "Next Step: Shrink SHNGDATA in MultiBoot Manager"))
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundColor(.orange)
            }
            Text(l.t(
                "1. 正常重启平板，在开机菜单进入「MultiBoot Manager」\n2. 打开「分区与存储管理」→ 选中「#18 macos (SHNGDATA)」\n3. 点击「无损缩容 SHNGDATA」即可把刚刚腾出来的空间正式释放到尾部给 Windows / Ubuntu！",
                "1. Reboot into MultiBoot Manager from the boot picker.\n2. Open Partition & Storage Manager → select #18 macos (SHNGDATA).\n3. Run Shrink SHNGDATA to release the freed tail space for Windows / Ubuntu."
            ))
            .font(.system(size: 12.5))
            .foregroundColor(.white.opacity(0.88))
            .lineSpacing(4)
        }
        .padding(14)
        .background(Color.orange.opacity(0.12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color.orange.opacity(0.5), lineWidth: 1))
        .cornerRadius(12)
    }

    private func overviewCard(_ st: APFSStoreInfo) -> some View {
        let total = max(1.0, Double(st.wholeDiskBytes))
        let usedFrac = min(1.0, Double(st.minHardBytes) / total)
        let apfsFreeFrac = min(1.0 - usedFrac, max(0.0, Double(st.currentBytes - st.minHardBytes) / total))
        let tailFrac = max(0.0, 1.0 - usedFrac - apfsFreeFrac)

        return VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text(l.t("当前磁盘与 APFS 状态", "Current Disk & APFS Overview"))
                    .font(.system(size: 15, weight: .semibold))
                Spacer()
                if st.hasISC {
                    Text("SHNGDATA · \(st.id)")
                        .font(.system(size: 11, weight: .semibold, design: .monospaced))
                        .padding(.horizontal, 8).padding(.vertical, 3)
                        .background(Color.blue.opacity(0.2))
                        .foregroundColor(Color(red: 0.61, green: 0.75, blue: 1.0))
                        .cornerRadius(6)
                }
            }

            GeometryReader { geo in
                HStack(spacing: 2) {
                    Rectangle()
                        .fill(Color(red: 0.38, green: 0.62, blue: 1.0))
                        .frame(width: max(8, geo.size.width * usedFrac))
                    if apfsFreeFrac > 0.005 {
                        Rectangle()
                            .fill(Color(red: 0.22, green: 0.34, blue: 0.56))
                            .frame(width: max(6, geo.size.width * apfsFreeFrac))
                    }
                    if tailFrac > 0.005 {
                        Rectangle()
                            .fill(Color(red: 0.35, green: 0.80, blue: 0.55))
                            .frame(maxWidth: .infinity)
                    }
                }
                .cornerRadius(7)
                .overlay(RoundedRectangle(cornerRadius: 7).stroke(Color.white.opacity(0.14), lineWidth: 1))
            }
            .frame(height: 22)

            HStack(spacing: 16) {
                legendDot(Color(red: 0.38, green: 0.62, blue: 1.0), l.t("系统与文件下限", "Used / Min Floor"))
                legendDot(Color(red: 0.22, green: 0.34, blue: 0.56), l.t("APFS 内部可用", "APFS Free"))
                legendDot(Color(red: 0.35, green: 0.80, blue: 0.55), l.t("尾部未分配空闲", "Trailing Free"))
            }
            .font(.system(size: 11.5))
            .foregroundColor(.secondary)

            HStack(spacing: 12) {
                statTile(l.t("虚拟盘总容量", "Virtual Disk"), fmtGB(st.wholeDiskBytes), fmtGiB(st.wholeDiskBytes))
                statTile(l.t("当前 APFS 容量", "Current APFS"), fmtGB(st.currentBytes), fmtGiB(st.currentBytes))
                statTile(l.t("安全缩容下限", "Safe Minimum"), fmtGB(st.safeMinBytes), l.t("含系统缓冲", "incl. margin"))
                statTile(l.t("可立即吃满", "Expandable"),
                         st.canExpand ? "+\(fmtGB(st.expandableBytes))" : "0 GB",
                         st.canExpand ? l.t("可一键扩容", "Ready to grow") : l.t("已吃满", "Full"))
            }
        }
        .padding(18)
        .background(Color(red: 0.085, green: 0.095, blue: 0.115))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(Color.white.opacity(0.10), lineWidth: 1))
        .cornerRadius(14)
    }

    private func expandCard(_ st: APFSStoreInfo) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Image(systemName: "arrow.up.left.and.arrow.down.right")
                    .foregroundColor(st.canExpand ? Color(red: 0.45, green: 0.88, blue: 0.62) : .secondary)
                Text(l.t("模式一：吃满扩容空间（扩容 APFS）", "Mode 1: Expand APFS into Free Space"))
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundColor(st.canExpand ? .white : .secondary)
                Spacer()
            }

            if st.canExpand {
                Text(l.t(
                    "检测到 \(st.wholeDiskId) 尾部有 \(fmtGB(st.expandableBytes)) 未分配空间（通常来自 MultiBoot Manager 的 SHNGDATA 扩容）。点击下方按钮即可一键让 macOS 吃满至 \(fmtGB(st.maximumBytes))！",
                    "Detected \(fmtGB(st.expandableBytes)) of trailing free space on \(st.wholeDiskId). Click below to expand macOS to \(fmtGB(st.maximumBytes))."
                ))
                .font(.system(size: 13))
                .foregroundColor(.white.opacity(0.86))

                Button(action: { vm.confirmExpand = true }) {
                    HStack {
                        Image(systemName: "bolt.fill")
                        Text(l.t("一键吃满全部空闲空间 (+\(fmtGB(st.expandableBytes)))",
                                 "Expand APFS to Full Capacity (+\(fmtGB(st.expandableBytes)))"))
                            .fontWeight(.semibold)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 10)
                }
                .buttonStyle(.borderedProminent)
                .tint(Color(red: 0.18, green: 0.68, blue: 0.42))
                .disabled(vm.isWorking)
            } else {
                Text(l.t(
                    "当前 APFS 已占满整个虚拟磁盘（\(fmtGB(st.maximumBytes))），没有待吃满的尾部空间。如需扩大 macOS，请先在平板 MultiBoot Manager 的「分区与存储管理」中执行「向后无损扩容 SHNGDATA」，重启后再来点此按钮。",
                    "APFS already fills the entire virtual disk (\(fmtGB(st.maximumBytes))). To grow macOS, first run Grow SHNGDATA in MultiBoot Manager, then reboot and click here."
                ))
                .font(.system(size: 12.5))
                .foregroundColor(.secondary)
            }
        }
        .padding(18)
        .background(Color(red: 0.085, green: 0.095, blue: 0.115))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(
            st.canExpand ? Color(red: 0.35, green: 0.80, blue: 0.55).opacity(0.55) : Color.white.opacity(0.08),
            lineWidth: st.canExpand ? 1.5 : 1
        ))
        .cornerRadius(14)
    }

    private func shrinkCard(_ st: APFSStoreInfo) -> some View {
        let minGB = ceil(Double(st.safeMinBytes) / 1_000_000_000.0)
        let maxGB = floor(Double(st.currentBytes) / 1_000_000_000.0) - 2.0
        let curGB = Double(st.currentBytes) / 1_000_000_000.0
        let clampedTarget = min(max(vm.targetShrinkGB, minGB), max(minGB, maxGB))
        let freedGB = max(0.0, curGB - clampedTarget)

        return VStack(alignment: .leading, spacing: 14) {
            HStack {
                Image(systemName: "arrow.down.right.and.arrow.up.left")
                    .foregroundColor(st.canShrink ? .orange : .secondary)
                Text(l.t("模式二：无损收缩 APFS（为 Windows / Ubuntu 腾出空间）",
                         "Mode 2: Shrink APFS for Windows / Ubuntu"))
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundColor(st.canShrink ? .white : .secondary)
                Spacer()
            }

            if st.canShrink && maxGB > minGB {
                Text(l.t(
                    "拖动滑块或直接输入收缩后保留给 macOS 的容量（已自动锁定不低于安全下限 \(Int(minGB)) GB）。",
                    "Drag the slider or type how much space to keep for macOS (safely clamped above \(Int(minGB)) GB)."
                ))
                .font(.system(size: 12.5))
                .foregroundColor(.secondary)

                HStack(spacing: 12) {
                    Text(l.t("收缩后保留容量：", "Keep for macOS:"))
                        .font(.system(size: 13.5, weight: .medium))

                    TextField("GB", text: $vm.shrinkInputText)
                        .textFieldStyle(.roundedBorder)
                        .frame(width: 90)
                        .onChange(of: vm.shrinkInputText) { _, val in
                            if let parsed = Double(val.trimmingCharacters(in: .whitespaces)) {
                                let c = min(max(parsed, minGB), maxGB)
                                if abs(c - vm.targetShrinkGB) >= 0.5 {
                                    vm.targetShrinkGB = c
                                }
                            }
                        }

                    Text("GB")
                        .font(.system(size: 13, weight: .semibold))

                    Spacer()

                    Text(l.t(String(format: "将腾出约 %.0f GB", freedGB),
                             String(format: "Frees ~%.0f GB", freedGB)))
                        .font(.system(size: 14, weight: .bold))
                        .foregroundColor(.orange)
                }

                Slider(value: Binding(
                    get: { clampedTarget },
                    set: { newVal in
                        let r = newVal.rounded()
                        vm.targetShrinkGB = r
                        vm.shrinkInputText = "\(Int(r))"
                    }
                ), in: minGB...maxGB, step: 1)
                .tint(.orange)

                HStack(spacing: 10) {
                    quickShrinkPill(label: l.t("最小安全线 (\(Int(minGB)) GB)", "Min (\(Int(minGB)) GB)"), value: minGB)
                    if 100 >= minGB && 100 <= maxGB {
                        quickShrinkPill(label: "100 GB", value: 100)
                    }
                    if 128 >= minGB && 128 <= maxGB {
                        quickShrinkPill(label: "128 GB", value: 128)
                    }
                    if 160 >= minGB && 160 <= maxGB {
                        quickShrinkPill(label: "160 GB", value: 160)
                    }
                    Spacer()
                }

                Button(action: {
                    vm.targetShrinkGB = clampedTarget.rounded()
                    vm.shrinkInputText = "\(Int(vm.targetShrinkGB))"
                    vm.confirmShrink = true
                }) {
                    HStack {
                        Image(systemName: "scissors")
                        Text(l.t("无损收缩 APFS 至 \(Int(clampedTarget.rounded())) GB（释放约 \(Int(freedGB.rounded())) GB）",
                                 "Shrink APFS to \(Int(clampedTarget.rounded())) GB (Free ~\(Int(freedGB.rounded())) GB)"))
                            .fontWeight(.semibold)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 10)
                }
                .buttonStyle(.borderedProminent)
                .tint(.orange)
                .disabled(vm.isWorking)
            } else {
                Text(l.t(
                    "当前 APFS 剩余可回收空间不足 2 GB（当前 \(fmtGB(st.currentBytes))，安全下限 \(fmtGB(st.safeMinBytes))），请先清理 macOS 内大文件或本地快照后再收缩。",
                    "Less than 2 GB is safely reclaimable right now. Free up disk space or local snapshots first."
                ))
                .font(.system(size: 12.5))
                .foregroundColor(.secondary)
            }
        }
        .padding(18)
        .background(Color(red: 0.085, green: 0.095, blue: 0.115))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(
            st.canShrink ? Color.orange.opacity(0.45) : Color.white.opacity(0.08),
            lineWidth: 1
        ))
        .cornerRadius(14)
    }

    private func quickShrinkPill(label: String, value: Double) -> some View {
        Button(label) {
            vm.targetShrinkGB = value
            vm.shrinkInputText = "\(Int(value))"
        }
        .buttonStyle(.bordered)
        .controlSize(.small)
    }

    private var emptyCard: some View {
        VStack(spacing: 10) {
            Image(systemName: "internaldrive").font(.system(size: 36)).foregroundColor(.secondary)
            Text(l.t("未检测到可调整大小的 APFS 物理分区", "No resizable APFS physical store detected"))
                .font(.system(size: 15, weight: .medium))
            Text(l.t("请点击右上角「刷新」重试", "Click Refresh above to try again"))
                .font(.system(size: 12.5)).foregroundColor(.secondary)
        }
        .frame(maxWidth: .infinity, minHeight: 200)
        .padding(20)
        .background(Color(red: 0.085, green: 0.095, blue: 0.115))
        .cornerRadius(14)
    }

    private var logSection: some View {
        DisclosureGroup(l.t("查看 diskutil 执行日志", "Show diskutil Log"), isExpanded: $vm.showLog) {
            ScrollView {
                Text(vm.lastLog)
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundColor(.white.opacity(0.82))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .textSelection(.enabled)
                    .padding(10)
            }
            .frame(maxHeight: 170)
            .background(Color.black.opacity(0.45))
            .cornerRadius(8)
        }
        .padding(14)
        .background(Color(red: 0.08, green: 0.088, blue: 0.105))
        .cornerRadius(12)
    }

    private var busyOverlay: some View {
        ZStack {
            Color.black.opacity(0.65).ignoresSafeArea()
            VStack(spacing: 16) {
                ProgressView()
                    .scaleEffect(1.3)
                Text(vm.workLabel)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundColor(.white)
                Text(l.t("请在系统弹窗中输入管理员密码并耐心等待 APFS 校验完成，切勿强制断电！",
                         "Authorize when prompted and wait for APFS verification to complete."))
                    .font(.system(size: 12.5))
                    .foregroundColor(.secondary)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: 420)
            }
            .padding(28)
            .background(Color(red: 0.10, green: 0.11, blue: 0.135))
            .overlay(RoundedRectangle(cornerRadius: 16).stroke(Color.white.opacity(0.15), lineWidth: 1))
            .cornerRadius(16)
        }
    }

    private func legendDot(_ color: Color, _ label: String) -> some View {
        HStack(spacing: 5) {
            Circle().fill(color).frame(width: 8, height: 8)
            Text(label)
        }
    }

    private func statTile(_ title: String, _ value: String, _ sub: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title).font(.system(size: 11)).foregroundColor(.secondary)
            Text(value).font(.system(size: 15, weight: .bold)).foregroundColor(.white)
            Text(sub).font(.system(size: 10.5)).foregroundColor(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(11)
        .background(Color.white.opacity(0.04))
        .cornerRadius(10)
    }
}

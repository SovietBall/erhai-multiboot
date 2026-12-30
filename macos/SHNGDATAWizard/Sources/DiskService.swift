// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2026 Erhai MultiBoot contributors
import Foundation

struct APFSStoreInfo: Identifiable, Equatable {
    let id: String                 // e.g. "disk2s2"
    let wholeDiskId: String        // e.g. "disk2"
    let hasISC: Bool               // true for SHNGDATA virtual disk (disk2s1 ISC + disk2s2 APFS)
    let wholeDiskBytes: Int64
    let currentBytes: Int64
    let containerBytes: Int64
    let maximumBytes: Int64
    let minHardBytes: Int64
    let minPreferredBytes: Int64

    /// Free space inside the outer virtual disk that APFS can immediately expand into.
    var expandableBytes: Int64 {
        max(0, maximumBytes - currentBytes)
    }

    /// Trailing unallocated space after APFS on the whole virtual disk (either ready to expand APFS
    /// or already shrunk and waiting for MultiBoot Manager to shrink SHNGDATA).
    var trailingFreeBytes: Int64 {
        max(0, wholeDiskBytes - currentBytes - (hasISC ? 1_073_741_824 : 0))
    }

    /// Safe shrinkable bytes above recommended minimum (with a 2 GB comfort margin).
    var safeMinBytes: Int64 {
        let floorBytes = max(minPreferredBytes, minHardBytes + 2_000_000_000)
        return min(currentBytes, floorBytes)
    }

    var canExpand: Bool {
        expandableBytes >= 1_000_000_000
    }

    var canShrink: Bool {
        currentBytes - safeMinBytes >= 2_000_000_000
    }
}

enum DiskServiceError: LocalizedError {
    case invalidIdentifier(String)
    case commandFailed(String)
    case cancelled

    var errorDescription: String? {
        switch self {
        case .invalidIdentifier(let msg): return msg
        case .commandFailed(let msg): return msg
        case .cancelled: return "用户取消了管理员授权"
        }
    }
}

final class DiskService {
    static let shared = DiskService()
    private init() {}

    func inspectStores() throws -> [APFSStoreInfo] {
        let listData = try runCapture("/usr/sbin/diskutil", args: ["list", "-plist"])
        guard let root = try PropertyListSerialization.propertyList(from: listData, format: nil) as? [String: Any],
              let disks = root["AllDisksAndPartitions"] as? [[String: Any]] else {
            throw DiskServiceError.commandFailed("无法解析 diskutil list -plist 输出")
        }

        var found: [APFSStoreInfo] = []
        for disk in disks {
            guard let wholeId = disk["DeviceIdentifier"] as? String,
                  let content = disk["Content"] as? String,
                  content == "GUID_partition_scheme",
                  let wholeSize = (disk["Size"] as? NSNumber)?.int64Value,
                  let parts = disk["Partitions"] as? [[String: Any]] else {
                continue
            }

            let hasISC = parts.contains { ($0["Content"] as? String) == "Apple_APFS_ISC" }
            for part in parts {
                guard partContent(part) == "Apple_APFS",
                      let storeId = part["DeviceIdentifier"] as? String else {
                    continue
                }
                if let limits = try? queryLimits(storeId: storeId) {
                    found.append(APFSStoreInfo(
                        id: storeId,
                        wholeDiskId: wholeId,
                        hasISC: hasISC,
                        wholeDiskBytes: wholeSize,
                        currentBytes: limits.current,
                        containerBytes: limits.container,
                        maximumBytes: limits.maximum,
                        minHardBytes: limits.minHard,
                        minPreferredBytes: limits.minPreferred
                    ))
                }
            }
        }

        // Prefer SHNGDATA virtual disk (has Apple_APFS_ISC), then largest container
        found.sort { a, b in
            if a.hasISC != b.hasISC { return a.hasISC }
            return a.wholeDiskBytes > b.wholeDiskBytes
        }
        return found
    }

    private func partContent(_ part: [String: Any]) -> String {
        return (part["Content"] as? String) ?? ""
    }

    private func queryLimits(storeId: String) throws -> (current: Int64, container: Int64, maximum: Int64, minHard: Int64, minPreferred: Int64) {
        let data = try runCapture("/usr/sbin/diskutil", args: ["apfs", "resizeContainer", storeId, "limits", "-plist"])
        guard let dict = try PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any] else {
            throw DiskServiceError.commandFailed("无法解析 \(storeId) 的容量边界")
        }
        func val(_ k: String) -> Int64 { (dict[k] as? NSNumber)?.int64Value ?? 0 }
        return (
            current: val("CurrentSize"),
            container: val("ContainerCurrentSize"),
            maximum: val("MaximumSize"),
            minHard: val("MinimumSizeNoGuard"),
            minPreferred: val("MinimumSizePreferred")
        )
    }

    /// Execute `diskutil apfs resizeContainer <storeId> <sizeSpec>` via native macOS admin authorization dialog.
    func resizeContainer(storeId: String, sizeSpec: String, prompt: String) throws -> String {
        // Strict allowlist validation so shell metacharacters can never enter osascript
        let idRegex = try NSRegularExpression(pattern: "^disk[0-9]+s[0-9]+$")
        let szRegex = try NSRegularExpression(pattern: "^(0|[0-9]+g)$")
        let idRange = NSRange(location: 0, length: storeId.utf16.count)
        let szRange = NSRange(location: 0, length: sizeSpec.utf16.count)
        guard idRegex.firstMatch(in: storeId, range: idRange) != nil else {
            throw DiskServiceError.invalidIdentifier("非法分区标识符：\(storeId)")
        }
        guard szRegex.firstMatch(in: sizeSpec, range: szRange) != nil else {
            throw DiskServiceError.invalidIdentifier("非法目标容量参数：\(sizeSpec)")
        }

        let safePrompt = prompt.replacingOccurrences(of: "\"", with: "'")
        let shellCmd = "/usr/sbin/diskutil apfs resizeContainer \(storeId) \(sizeSpec) 2>&1"
        let script = "do shell script \"\(shellCmd)\" with administrator privileges with prompt \"\(safePrompt)\""

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        proc.arguments = ["-e", script]
        let outPipe = Pipe()
        let errPipe = Pipe()
        proc.standardOutput = outPipe
        proc.standardError = errPipe

        try proc.run()
        let outData = outPipe.fileHandleForReading.readDataToEndOfFile()
        let errData = errPipe.fileHandleForReading.readDataToEndOfFile()
        proc.waitUntilExit()

        let outStr = String(data: outData, encoding: .utf8) ?? ""
        let errStr = String(data: errData, encoding: .utf8) ?? ""

        if proc.terminationStatus != 0 {
            if errStr.contains("-128") || errStr.localizedCaseInsensitiveContains("canceled") {
                throw DiskServiceError.cancelled
            }
            let detail = [outStr, errStr].map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
                .filter { !$0.isEmpty }.joined(separator: "\n")
            throw DiskServiceError.commandFailed(detail.isEmpty ? "diskutil 执行失败 (exit \(proc.terminationStatus))" : detail)
        }
        return outStr
    }

    private func runCapture(_ path: String, args: [String]) throws -> Data {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: path)
        proc.arguments = args
        let outPipe = Pipe()
        let errPipe = Pipe()
        proc.standardOutput = outPipe
        proc.standardError = errPipe
        try proc.run()
        let data = outPipe.fileHandleForReading.readDataToEndOfFile()
        let errData = errPipe.fileHandleForReading.readDataToEndOfFile()
        proc.waitUntilExit()
        if proc.terminationStatus != 0 {
            let msg = String(data: errData, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? "exit \(proc.terminationStatus)"
            throw DiskServiceError.commandFailed(msg)
        }
        return data
    }
}

func fmtGB(_ bytes: Int64) -> String {
    let gb = Double(bytes) / 1_000_000_000.0
    return String(format: "%.1f GB", gb)
}

func fmtGiB(_ bytes: Int64) -> String {
    let gib = Double(bytes) / 1_073_741_824.0
    return String(format: "%.1f GiB", gib)
}

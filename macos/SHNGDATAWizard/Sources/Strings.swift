// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2026 Erhai MultiBoot contributors
import Foundation

enum AppLang: String, CaseIterable {
    case zh = "中文"
    case en = "English"
}

struct L10n {
    let lang: AppLang
    func t(_ zh: String, _ en: String) -> String {
        lang == .zh ? zh : en
    }
}

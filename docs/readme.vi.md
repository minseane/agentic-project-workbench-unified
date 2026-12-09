<div align="center">

# ArborGraft — Xưởng Dự Án AI Có Quản Trị & Tự Tiến Hóa (Tiếng Việt)

**ArborGraft — The Governed Self-Evolving Universal Agentic Project Workbench** *(tiền thân là `APWU`)*
*"Mượn cái tốt nhất. Xây phần còn thiếu. Cắt bỏ cái dư thừa. Tiến hóa bằng bằng chứng."*

*Biến mọi trợ lý AI lập trình bạn đang dùng thành một xưởng làm việc kỷ luật 5 chặng — thuần thư viện chuẩn Python (`0` gói ngoài, `0` khóa cứng công nghệ), kèm 5 bộ preset chuyên sâu, 89 skill OSS thuần giấy phép mở (`0` phụ thuộc MCP bắt buộc), định cỡ `Volume × Risk`, QA mù độc lập và Evolution Radar không daemon.*

[![CI](https://img.shields.io/github/actions/workflow/status/minseane/arborgraft/ci.yml?style=flat-square&label=CI)](https://github.com/minseane/arborgraft/actions/workflows/ci.yml)
![Python 3.11–3.15](https://img.shields.io/badge/Python-3.11%E2%80%933.15%20stdlib-3776AB?style=flat-square&logo=python&logoColor=white)
![0 Thư Viện Ngoài](https://img.shields.io/badge/Dependencies-Zero-2EA44F?style=flat-square)
![89 Skill OSS](https://img.shields.io/badge/Verified%20Skills-89%20OSS-6F42C1?style=flat-square)
![Giấy phép: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)

[Vì Sao Dùng ArborGraft](#-vì-sao-nên-dùng-arborgraft) · [Quy Trình 5 Chặng](#-5-chặng-quy-trình-chuẩn-pdl-5w) · [Tính Năng](#-tính-năng-nổi-bật) · [Chạy Nhanh](#-chạy-nhanh-trong-60-giây) · [5 Bộ Preset](#-5-bộ-quy-trình-mẫu-pdp-sâu) · [Cây Thành Phẩm](#-cấu-trúc-một-workspace-hoàn-chỉnh) · [Lệnh CLI](#-các-lệnh-cli-thiết-yếu) · [FAQ](#-câu-hỏi-thường-gặp) · [Hồ Sơ Dự Án](project-profile.md) · [English README](../README.md)

</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/workflow-hero-vi-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/workflow-hero-vi.svg" />
    <img alt="ArborGraft Kiến Trúc Quy Trình Thân Lõi &amp; Nhánh Ghép: Lõi Quản Trị Chung (Cổng Phê Duyệt, Không Gian Cô Lập, QA Độc Lập, Cắt Tỉa Chọn Lọc) ghép vào Nhánh Dự Án Cô Lập (Khởi tạo /arborgraft-new -> Gate 1 -> Gate 2 -> W1-W5), xuất ra Thành Phẩm Độc Lập và vòng Tự Tiến Hóa Có Quản Trị" src="assets/workflow-hero-vi.svg" width="100%" />
  </picture>
</p>

```bash
$ python -B wb.py --json verify-core --portable
# Ví dụ kết quả:
{ "status": "PASS", "mode": "portable", "verification_scope": "FULL", "tests_skipped": false, "stages": {
    "lint":     { "status": "PASS", "errors": [] },
    "validate": { "status": "PASS", "v01_canonical": 89 },
    "doctor":   { "status": "PASS", "catalog_mode": "OSS_STARTER_SKILLS" },
    "unittest": { "status": "PASS" } } }
```

---

## 💡 Vì Sao Nên Dùng ArborGraft?

Trợ lý AI viết code rất nhanh, nhưng khi làm dự án thực tế nhiều bước thường lặp lại đúng những điểm yếu quen thuộc: sửa file trước khi thống nhất phạm vi, đoán mò trên thư mục lớn thay vì đọc có hệ thống, tự ý đổi kế hoạch giữa chừng không qua phản biện, tự code rồi tự chấm đạt, hoặc khiến sản phẩm bị ràng buộc vào công cụ điều phối.

**ArborGraft** *(tiền thân là Agentic Project Workbench Unified / `APWU`)* không phải ứng dụng Chat UI hay dịch vụ SaaS trả phí. Đây là **xưởng làm việc thuần thư viện chuẩn Python 3.11–3.15** (`wb.py` / `workbench_core`, `0` gói cài ngoài, **giấy phép MIT**) gắn trực tiếp vào AI IDE hoặc CLI bạn đang dùng. Bạn chỉ cần trao đổi bằng ngôn ngữ tự nhiên; ArborGraft lặng lẽ giữ các lan can an toàn `Leaf & Tree` ở hậu trường — tách từng dự án vào không gian cô lập, dừng xin duyệt trước khi ghi đĩa hay đẩy dữ liệu lên cloud, kiểm băm skill, chạy QA mù, và bảo toàn **quyền sở hữu 100% thành phẩm (Output Ownership)** — mọi sản phẩm bạn tạo trong `deliverables/` thuộc toàn quyền của bạn (tự do đóng mã nguồn & thương mại hóa).

| Vấn Đề Khi Dùng AI Làm Dự Án | Cách ArborGraft Giải Quyết |
| :--- | :--- |
| Nhảy vào sửa file trước khi thống nhất mục tiêu & công cụ | **Step 0 Triage + 2 Cổng Duyệt (`/arborgraft-new`, giữ alias `/apwu-new`)** dừng trước khi ghi đĩa và chốt sẵn sàng nguyên tử (`project ready`) |
| Code trên bản thiết kế cạn, vừa làm vừa đoán | **Quy trình 5 chặng `PDL-5W` + Định cỡ `Volume × Risk` + Cổng Phản Biện (`project lock-plan`)** phản biện mù và khóa SHA-256 trước khi code |
| Code xong mới vướng chuẩn đăng GitHub / Web / Store | **Hướng Dẫn Nền Tảng Đích (`docs/publishing/INDEX.md`)** kiểm tra luật phát hành ngay từ chặng `W1` |
| Kéo cập nhật mới bị đè mất dự án hay tùy chỉnh cá nhân | **Cô lập `workspaces/` + `2-Way Update Preview`** tách sạch dữ liệu người dùng vào mục git-ignore và xem diff trước khi nâng cấp |
| AI tự làm rồi tự chấm qua loa khiến bug lọt ra bản cuối | **Phễu QA Mù 3 Tầng** chạy kiểm định Python 0-token (`Tier 0`) trước khi soát độc lập chỉ-đọc (`Tier 1/2`) |
| Thành phẩm bị trói vào bộ khung ban đầu | **Không khóa cứng sản phẩm** — ứng dụng, CLI, automation hay báo cáo khoa học chạy độc lập hoàn toàn sau khi xuất xưởng |

---

## 🔄 5 Chặng Quy Trình Chuẩn (`PDL-5W`)

Mỗi dự án tự co giãn theo 3 làn `Quick`, `Fast`, `Full` với ma trận trực giao `Volume (V1..V4) × Risk (R1..R3)` (xem [execution-rhythm.md](execution-rhythm.md)):

| Chặng | Mục Tiêu Dễ Hiểu | Lan Can An Toàn & Tạo Phẩm |
| :--- | :--- | :--- |
| **W1 — Khám Phá & Rà Nền Tảng Đích** | Làm rõ sự thật đầu vào (`Goal-Blind Research`), theo dõi khoảng đọc trên `50–300+` tài liệu, dò công cụ cục bộ và rà chuẩn phát hành | `research/00_onboarding_recon.md`, `Feasibility Probe`, chốt `W1` |
| **W2 — Thiết Kế & Phản Biện Kế Hoạch** | Chốt hợp đồng dữ liệu và chạy phản biện mù `steelman-then-break` trước khi viết code sản phẩm | Khóa mã băm kế hoạch ở `_project/plan_lock.json` (`project lock-plan`) |
| **W3 — Xây Dựng Cô Lập & Tích Hợp** | Code từng lát việc trong `work/staging/` theo phạm vi `JOB.json` và đẩy ra thành phẩm nguyên tử | Biên lai tích hợp băm SHA-256, checkpoint, bảo vệ đường dẫn `REVIEW` |
| **W4 — Kiểm Chứng Độc Lập & Đồng Bộ Tài Liệu** | Chạy cổng Python `Tier 0`, QA mù chỉ-đọc, và đồng bộ README, Hướng Dẫn & `CHANGELOG` | Bản dựng xanh CI, `0` link hỏng, README sạch telemetry |
| **W5 — Phát Hành, Nâng Cấp & Tiến Hóa** | Gắn tag + `.zip`/`.sha256`, bảo trì 3 tầng (`project reopen`, đóng băng `deliverables/v1`), và quét thay đổi `evolution-diff` | Release tag, `_project/w5_subloop.json`, sổ bài học `CSE`, `DECISION_LEDGER.md` |

---

## ✨ Tính Năng Nổi Bật

- **🛡️ Khởi Tạo An Toàn (`/arborgraft-new`, giữ `/apwu-new`) & Chốt Nguyên Tử (`project ready`)**
  `0` ghi đĩa, `0` cài đặt và `0` đẩy dữ liệu lên cloud trước khi bạn duyệt Gate 1. Tự phân loại `NEW_PROJECT`, `RECONFIGURE_EXISTING` (tiếp quản kho code có sẵn đúng chặng hiện tại không phải làm lại từ đầu), `AUDIT_ONLY`, `W5_EXISTING_DISPATCH`, hoặc `AMBIGUOUS_STOP` (gọi `/new` trống thì dừng hỏi bằng ngôn ngữ đời thường trước).
- **🎛️ Văn Phong 3 Mức (`vibe | balanced | expert`) & Giao Tiếp 7 Intent**
  Tự chỉnh độ sâu kỹ thuật theo từng dự án (`_project/state.md`) và nhớ thói quen cá nhân cục bộ (`user_preferences.local.json`), đổi nhanh bằng `/level` ([communication-protocol.md](communication-protocol.md)).
- **⚙️ Bộ Lõi Thuần Python 3.11–3.15 (`wb.py` / `arborgraft` / `workbench-core`)**
  Không cần `pip install` trên Windows, macOS và Linux; tích hợp 8 cổng kiểm tra cấu trúc & bảo mật (`L01–L08`, chặn lộ secret/đường dẫn cá nhân, giữ vệ sinh README), cấu hình `config/runtime_profiles.json` trung tính và hướng dẫn adapter tùy chọn như [adapters/antigravity.md](adapters/antigravity.md).
- **🧭 89 Skill OSS Thuần Permissive (`0` Phụ Thuộc MCP Bắt Buộc) + Bộ Định Tuyến & `skill-ablation`**
  Gói sẵn 3 skill lõi `MIT` và 86 skill cộng đồng từ 16 kho permissive (`MIT`, `Apache-2.0`) theo quy tắc **Zero-Orphan MCP-Skill** — gồm kiểm thử bất biến mô hình (`proptest-praxis`), kiểm tra độ mạnh test suite bằng đột biến (`mutation-challenger`), truy gốc & đóng lớp lỗi `Leaf & Tree` (`root-and-branch`), tối ưu thực nghiệm có ràng buộc (`benchmark-optimization-loop`), chuyển giao cấu trúc liên ngành (`cross-domain-analogy-finder`), làm sạch & đối soát dữ liệu thuần stdlib (`data-cleaning`), kiểm tra số học nhất quán (`quantitative-sanity-check`), và phân tích giả thuyết cạnh tranh (`analysis-of-competing-hypotheses`). Lệnh `route` chấm BM25 hiểu phủ định kết hợp phân xử hòa điểm `mechanisms.json` (`0` tốn API), `load` đối soát SHA-256, còn `skill-ablation` kiểm chứng giá trị định tuyến không ghi đĩa.
- **📡 Living Evolution Radar Tùy Chọn (`evolution-*`) & Tự Tinh Gọn Có Kiểm Soát**
  Không daemon, không gọi mạng ngầm. Theo dõi thay đổi Git (`<last_sha>..HEAD`, `--include-dirty`) và thư mục ZIP (`capsule_sha256`) có con trỏ đọc tiếp không mất dữ liệu `PARTIAL_CURSOR` (`8 KiB/file`, `32 KiB/workspace`), gộp nguồn đa xuất xứ, lan can tự tinh gọn 4 trục No-Loss và tự động gọn sổ `DECISION_LEDGER.md <= 150` dòng ([evolution-radar.md](evolution-radar.md)).
- **🔒 Khóa Kép Cloud Group `D`, `nlm` & Cầu Nối Web-AI**
  Dò tiện ích cục bộ trước (`rg`, `uv`, `ruff`, `ast-grep`, `pandoc`, `ffmpeg`, `yt-dlp`, tùy chọn `graphify` offline) và khóa mọi thao tác tải dữ liệu lên cloud — như `nlm` hoặc gói Web-AI (`pack-context` / `ingest-return`) — sau Khóa kép Group `D` và cách ly `UNTRUSTED_EXTERNAL_RETURN`.

---

## 🚀 Chạy Nhanh Trong 60 Giây

### 1. Clone kho mã nguồn và kiểm chứng trên máy sạch (`0` tốn token AI)

```bash
git clone https://github.com/minseane/arborgraft.git
cd arborgraft
python -B wb.py --json verify-core --portable
```

### 2. Mở trong AI IDE và khởi tạo dự án đầu tiên

| Host ADE / CLI | Lệnh Kích Hoạt Chính | Bí Danh Cũ & Dự Phòng |
| :--- | :--- | :--- |
| **Antigravity IDE / OpenCode / Claude Code** | `/arborgraft-new` | `/apwu-new` hoặc chat tự nhiên |
| **Codex CLI** | `$arborgraft-new` (vì `/` dành cho lệnh built-in CLI) | `$apwu-new` hoặc chat tự nhiên |
| **Cursor / VS Code / Windsurf / Cline / Roo** | `@arborgraft-new` / `@docs/new-onboarding.md` | `@apwu-new` hoặc chat tự nhiên |
| **Phổ quát (mọi ADE)** | Chat tự nhiên (*"Đọc `AGENTS.md` và `docs/new-onboarding.md`, bắt đầu ArborGraft onboarding"*) | Câu lệnh APWU cũ vẫn được hỗ trợ |

Hoặc dán thẳng câu này vào khung chat:

> *"Đọc `AGENTS.md` và `docs/new-onboarding.md`. Giúp tôi khởi tạo dự án bằng `/arborgraft-new` — hỏi rõ mục tiêu bằng ngôn ngữ dễ hiểu, gợi ý công cụ an toàn, và dừng xin duyệt Gate 1 trước khi ghi file."*

---

## 📦 5 Bộ Quy Trình Mẫu (`PDP`) Sâu

Cả 5 template (`templates/`) gắn sẵn với 5 bộ `PDP` đã kiểm băm SHA-256 ([presets/INDEX.md](../presets/INDEX.md)) cùng bí danh `build-project` và hỗ trợ mượn tối đa **2 mixin liên-preset theo tác vụ** (`--mixin <preset>:<primitive>`):

| Nhóm Preset | Phù Hợp Cho | Bảo Chứng & Công Cụ Đi Kèm |
| :--- | :--- | :--- |
| **`domain-workflow`** | Quy trình chuyên ngành nhiều công đoạn, tiếp quản hệ thống có sẵn | Tách 3 lớp, hợp đồng nhánh chặt, khóa ranh giới thuật ngữ, cổng nghiệm thu |
| **`research`** | Đọc PDF dài, tổng hợp sách/bài báo (`50–300+` tài liệu) | `Goal-Blind Research`, ACH & kiểm tra số liệu, bảng ablation, `sqlite3 FTS5`, `nlm` & Web-AI Opt-in |
| **`software-tool`** | Tiện ích CLI, công cụ Python/Rust/Go/Node, thư viện lập trình | Luồng `staging -> deliverables`, `proptest-praxis` / `mutation-challenger` / `root-and-branch`, `v1 -> v2`, QA mù |
| **`desktop-web-app`** | Ứng dụng web full-stack, SaaS, app desktop Tauri/Electron | Khóa hợp đồng API/UI, test Playwright/`axe-core` + Chrome DevTools `LCP`/a11y/cookie |
| **`automation`** | Script lịch trình, xử lý dữ liệu lô, công cụ văn phòng | Khóa idempotency SQLite, chạy thử `--dry-run`, kiểm tra lịch OS & cảnh báo |

---

## 📂 Cấu Trúc Một Workspace Hoàn Chỉnh

Thành phẩm cuối cùng nằm gọn trong `deliverables/` (có thể copy hoặc xuất bản thành repo/gói độc lập bất kỳ lúc nào), tách bạch hoàn toàn khỏi hồ sơ vận hành:

```text
workspaces/invoice-cli/
├── deliverables/              # <-- Thành phẩm độc lập 100% (chạy/xuất bản riêng không cần ArborGraft)
│   ├── src/invoice_cli/
│   ├── tests/
│   └── README.md
├── _project/                  # Trạng thái, preset ghim (pdp.json), plan_lock.json & sổ tay registers
├── research/                  # 00_onboarding_recon.md & ghi chú đọc nguồn
├── work/staging/              # Đầu ra tạm cô lập của worker (chờ Integrator nghiệm thu & tích hợp)
└── state/                     # Lịch sử vòng đời băm chuỗi, checkpoint & biên lai tích hợp
```

---

## 💻 Các Lệnh CLI Thiết Yếu

> [!TIP]
> **Bạn không cần nhớ cờ lệnh hay tự viết tay tệp `<JOB.json>`.** Người dùng thông thường chỉ cần chat (`/arborgraft-new`, duyệt Gate 1/2) hoặc chạy `doctor` / `verify-core`; trợ lý AI sẽ tự sinh hợp đồng `<JOB.json>` và chạy đúng các lệnh có giới hạn phạm vi dưới đây thay bạn.

| Lệnh | Tác Dụng |
| :--- | :--- |
| `python -B wb.py --json verify-core --portable [--test-pattern <glob>]` | Chạy cổng kiểm chứng (`lint -> validate -> doctor -> unittest`), báo `verification_scope` (`FULL` bắt buộc khi chứng nhận release/export; `--test-pattern` đánh dấu `TARGETED_SUBSET`) |
| `python -B wb.py --json doctor [--check-update] [--check-workspaces]` | Kiểm tra Python, AI IDE, lint, vệ sinh workspace và kiểm bản phát hành mới (`0` token) |
| `python -B wb.py --json sync-capabilities --dry-run --include-utilities` | Xem trước AI CLI và tiện ích cục bộ (`rg`, `uv`, `ruff`, `ast-grep`, `pandoc`, `ffmpeg`, `yt-dlp`, `nlm`, `graphify`) |
| `python -B wb.py --json route "<từ khóa tiếng Anh>"` | Tìm skill phù hợp cục bộ bằng BM25 hiểu phủ định & cụm phân xử hòa điểm |
| `python -B wb.py --json load <skill_id> --job <JOB.json>` | Nạp skill đã kiểm băm SHA-256 cùng tài liệu tham chiếu trong phạm vi `JOB` |
| `python -B wb.py --json skill-ablation <skill_id>` | Kiểm tra giá trị định tuyến riêng, mức trùng lắp và chi phí token (`0` ghi đĩa) |
| `python -B wb.py --json project ready <id> --job <JOB.json> --approve-gate2` | Duyệt Gate 2 nguyên tử, kiểm state/recon, ghi checkpoint & receipt Chặng 3 |
| `python -B wb.py --json project lock-plan <id> ... --approve-plan` | Khóa mã băm SHA-256 bản kế hoạch (tự động kiểm ở `W3` hoặc `--require-plan-lock`) |
| `python -B wb.py --json project reopen <id> --mode <micro_fix\|mini_loop\|sub_w1_recon\|sub_w4_audit\|full_v2_upgrade>` | Mở chu trình bảo trì `W5` 3 tầng hoặc hồi quy nhân quả `v1 -> v2` có đóng băng `deliverables/v1` |
| `python -B wb.py --json pack-context --project <id> ...` / `ingest-return --project <id> ...` | Đóng gói ngữ cảnh Web-AI (khóa kép Group `D`) và cách ly kết quả trả về |
| `python -B wb.py --json skills-sync --list` / `--source <id> --dry-run` | Liệt kê 19 nguồn skill OSS hoặc xem trước/đồng bộ có kiểm giấy phép vào `skills/local_catalog/` |
| `python -B wb.py --json evolution-status` / `evolution-toggle` | Kiểm tra chu kỳ Evolution Radar không mạng (`DUE/FRESH/SNOOZED/DISABLED`) hoặc tạm hoãn/tắt nhắc |
| `python -B wb.py --json evolution-diff [--include-dirty]` / `evolution-record` | Quét delta `PARTIAL_CURSOR` không mất dữ liệu (`<= 8 KiB/file`) và ghi quyết định vào `DECISION_LEDGER.md` |

---

## 📚 Trao Đổi 2 Chiều, Tài Liệu & Lộ Trình

ArborGraft hỗ trợ đồng bộ 2 chiều an toàn — `git pull --ff-only` hoặc giải nén Release ZIP sang thư mục cùng cấp bảo toàn trọn vẹn `workspaces/`, `config/*.local.json` và `skills/local_catalog/` ([UPGRADE.md](../UPGRADE.md) · [Cẩm Nang Tiếng Việt](publishing/two-way-exchange-guide.vi.md)):

| Chủ Đề | Tài Liệu |
| :--- | :--- |
| **Hồ Sơ & Hướng Dẫn Sử Dụng (VI / EN)** | [project-profile.md](project-profile.md) · [user-guide.vi.md](user-guide.vi.md) · [user-guide.md](user-guide.md) |
| **Đặc Tả Quy Trình & Evolution Radar** | [new-onboarding.md](new-onboarding.md) · [execution-rhythm.md](execution-rhythm.md) · [communication-protocol.md](communication-protocol.md) · [evolution-radar.md](evolution-radar.md) |
| **Đăng GitHub & Trao Đổi 2 Chiều** | [Hướng Dẫn Tiếng Việt](publishing/two-way-exchange-guide.vi.md) · [Platform Index](publishing/INDEX.md) · [GitHub Playbook](publishing/github-publishing-and-community.md) |
| **Kiến Trúc, Preset, Adapter & QA** | [presets/INDEX.md](../presets/INDEX.md) · [architecture.md](architecture.md) · [adapters/antigravity.md](adapters/antigravity.md) · [qa-funnel.md](qa-funnel.md) |
| **Nâng Cấp, Đóng Góp & Lịch Sử** | [UPGRADE.md](../UPGRADE.md) · [CONTRIBUTING.md](../CONTRIBUTING.md) · [extension-guide.md](extension-guide.md) · [SECURITY.md](../SECURITY.md) · [CHANGELOG.md](../CHANGELOG.md) |

- **Kế Hoạch Sắp Tới:** Bổ sung thêm các bộ skill cộng đồng đã kiểm duyệt, projection cho AI IDE mới, và tinh chỉnh công thái học từ phản hồi `CSE` thực chiến.

---

## 🤝 Cộng Đồng Đóng Góp

Mọi đóng góp gọn gàng, thực tế và không kéo thêm thư viện ngoài đều được trân trọng! Xem [CONTRIBUTING.md](../CONTRIBUTING.md), [extension-guide.md](extension-guide.md), [SECURITY.md](../SECURITY.md), và nhớ chạy xanh `python -B wb.py --json verify-core --portable` trước khi mở PR.

---

## ❓ Câu Hỏi Thường Gặp

<details>
<summary><strong>Ai sở hữu code, báo cáo hay sản phẩm tôi tạo bằng ArborGraft? Có được đóng mã nguồn & thương mại hóa không?</strong></summary>

**Bạn sở hữu `100%` thành phẩm của mình (`Output Ownership`).** ArborGraft dùng giấy phép **MIT** thoáng và chỉ đứng ở lớp xưởng thiết kế, xây dựng, kiểm chứng. Mọi ứng dụng, CLI, tự động hóa hay báo cáo khoa học bạn xuất xưởng trong `deliverables/` hoàn toàn thuộc quyền sở hữu của bạn — tự do đóng mã nguồn, thương mại hóa hoặc chạy độc lập `100%` không cần ArborGraft.
</details>

<details>
<summary><strong>Nâng cấp từ <code>APWU v1.4.x</code> hoặc kéo cập nhật từ <code>main</code> có làm mất dự án hay hỏng lệnh cũ không?</strong></summary>

Không. Toàn bộ `workspaces/`, `PROJECT.json`, `_project/pdp.json`, `JOB*.json` và `config/*.local.json` giữ nguyên tương thích `100%`; các lệnh cũ `wb.py`, `workbench-core`, `WORKBENCH_ROOT` và `/apwu-new` vẫn chạy bình thường, còn preset dùng cơ chế xem trước diff 2 chiều (`2-Way Update Preview`).
</details>

<details>
<summary><strong>Tôi có cần API key riêng, Docker hay <code>pip install</code> không?</strong></summary>

Không. Toàn bộ lõi chỉ dùng thư viện chuẩn Python 3.11–3.15 và dùng trực tiếp với trợ lý AI lập trình bạn đang có.
</details>

<details>
<summary><strong>Có áp dụng cho thư mục dự án đã có sẵn code từ trước không?</strong></summary>

Có. Chọn `RECONFIGURE_EXISTING` khi chạy `/arborgraft-new` (hoặc `/apwu-new`) để bọc thêm checkpoint, ranh giới `4-Surface` và chốt QA mà không phải viết lại từ đầu.
</details>

---

## 🙏 Ghi Nhận Nguồn Mở & Giấy Phép

- **86 skill từ 16 kho mã nguồn mở thuần permissive (`MIT` / `Apache-2.0`):** Xem danh sách chi tiết tại [README tiếng Anh](../README.md) và bản sao giấy phép đầy đủ trong `skills/third-party/*/` cùng [THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md).
- **Giấy phép gốc & Quyền Sở Hữu Thành Phẩm (`Output Ownership`):** **MIT License** (`Copyright (c) 2026 Minsea`) — xem [LICENSE](../LICENSE). Mọi thành phẩm tạo ra trong `deliverables/` thuộc `100%` quyền sở hữu của người dùng (tự do đóng mã nguồn & thương mại hóa).

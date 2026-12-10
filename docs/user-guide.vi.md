# Hướng Dẫn Sử Dụng ArborGraft (Tiếng Việt)

Chào mừng bạn đến với **ArborGraft** — *The Governed Self-Evolving Universal Agentic Project Workbench* *(tiền thân là `APWU`; `wb.py` / `workbench_core`)*. Tài liệu này hướng dẫn từ lúc clone repo mới, khởi tạo dự án qua `/arborgraft-new` (hỗ trợ alias `/apwu-new`), dùng bộ preset `PDP` 3 lớp đến vận hành hằng ngày cho cả người mới lẫn lập trình viên có kinh nghiệm. Xem thêm [Hồ Sơ Dự Án](project-profile.md).

### 3 Phần Cần Biết Trước Khi Bắt Đầu
- **ArborGraft Core:** Nền móng dùng chung đã kiểm chứng (`src/`, `skills/`, `presets/`, `templates/`).
- **Nhánh dự án (`workspaces/<id>/`):** Công trường riêng lưu mục tiêu, quyết định, sổ tay bài học và tệp ghim `_project/pdp.json` (nếu dùng).
- **Thành phẩm cuối cùng (`Output Ownership`):** Ứng dụng, tool, báo cáo nghiên cứu hay pipeline bạn xuất xưởng trong `deliverables/` thuộc `100%` quyền sở hữu của bạn (giấy phép MIT, tự do đóng mã nguồn & thương mại hóa, hoàn toàn độc lập không cần Core khi chạy).
- **Không cần nhớ cú pháp `JOB` JSON:** Bạn cứ nói bằng ngôn ngữ tự nhiên; agent sẽ tự dựng và kiểm hợp đồng `JOB` sau Gate 1.

---

## 1. Cài Đặt & Kiểm Tra Trên Bản Clone Mới

Yêu cầu duy nhất: **Python 3.11–3.15** (`0` thư viện ngoài cho phần lõi).

```bash
git clone https://github.com/minseane/arborgraft.git
cd arborgraft
python -B wb.py --json doctor
python -B wb.py --json verify-core --portable
```

- `doctor` kiểm tra Python, cảnh báo đường dẫn dài trên Windows, tự nhận diện ADE hiện tại (`detected_host` / `detected_host_source`), lint, trạng thái chu kỳ Evolution Radar (`evolution_radar`), chuỗi QA dự phòng và phân lớp sự cố 5 tầng (`incidents` / `recovery_summary`: `LOCAL_AUTO_SAFE | LOCAL_OWNER_ACTION | UPSTREAM_BUG`) mà không tốn token LLM. Truyền `--check-update` (`python -B wb.py --json doctor --check-update`) để kiểm tra chỉ-đọc bản phát hành mới (`0` gọi mạng ngầm; xem [UPGRADE.md](../UPGRADE.md)), hoặc `--check-workspaces` để soi thư mục `work/staging/` dở dang, `FileLease` hết hạn và git worktree phụ. Nếu môi trường hoặc Python lỗi ngay từ trước `/new`, `wb.py` tự chặn lỗi khởi động Class 0 gọn gàng (`exit 2`, không đổ raw traceback) mà vẫn bảo toàn `workspaces/` và `config/*.local.json`.
- `verify-core --portable` chạy trọn cổng `lint (L01–L08) -> validate (89 skills, 0 phụ thuộc MCP bắt buộc) -> doctor -> unittest` (chỉ chạy `lint()` 1 lần và phát `verification_scope: "FULL"`). Khi kiểm nhanh cục bộ, dùng `--test-pattern <glob>` (`verification_scope: "TARGETED_SUBSET"`); các cổng release/export luôn fail-closed từ chối mọi bản chạy thiếu (`TARGETED_SUBSET` / `PARTIAL_SKIP_TESTS`).
- Tùy chọn: chạy `python -B wb.py --json sync-capabilities --dry-run --include-utilities` để xem trước ADE CLI và các Utility CLI phi-AI đã kiểm chứng (`nlm`, `pandoc`, `rg`, `uv`, `ffmpeg`, `yt-dlp`, `graphify`, `ruff`, `ast-grep`).

---

## 2. Bắt Đầu Dự Án Với `/arborgraft-new` (Hỗ Trợ Alias `/apwu-new`)

Kích hoạt onboarding theo cú pháp chuẩn của ADE bạn đang dùng (đặc tả đầy đủ ở [docs/new-onboarding.md](new-onboarding.md)):

| Host ADE / CLI | Lệnh kích hoạt Onboarding |
|---|---|
| **Antigravity IDE / OpenCode / Claude Code** | `/arborgraft-new` (alias `/apwu-new` hoặc chat tự nhiên) |
| **Codex CLI** | `$arborgraft-new` (vì `/` dành cho lệnh built-in CLI; alias `$apwu-new` hoặc chat tự nhiên) |
| **Cursor** | `@arborgraft-new` / `@docs/new-onboarding.md` (alias `@apwu-new` hoặc chat tự nhiên) |
| **Phổ quát (mọi ADE)** | Chat tự nhiên (*"Đọc `AGENTS.md` và `docs/new-onboarding.md`, bắt đầu ArborGraft onboarding"*) |

### 2 Ví Dụ Nhanh (Copy Dùng Ngay)
- **Bắt đầu từ ý tưởng thô:**
  > `/arborgraft-new` Tôi muốn làm tool nhỏ chạy offline trên Windows để sắp xếp hóa đơn PDF. Ưu tiên gọn nhẹ, dễ dùng và bảo mật dữ liệu.
- **Tiếp quản repo + bản kế hoạch sẵn có:**
  > `/arborgraft-new` Tiếp quản repo ở `<path>` kèm bản kế hoạch tại `docs/plan.md`. Chạy trên Windows, giữ dữ liệu riêng tư, tiết kiệm quota và QA kỹ trước khi build.

### Vì sao quy trình dừng 2 lần (Gate 1 & Gate 2)?
Onboarding **không** nhảy vào code sản phẩm ngay trong cùng lượt chat mà tách rạch ròi 3 chặng:
1. **Chặng 1 — Step 0 Intent Triage & Khám phá (0 ghi đĩa trước Gate 1):**
   - **Phân loại Step 0 vào 5 nhóm (`NEW_PROJECT`, `RECONFIGURE_EXISTING`, `AUDIT_ONLY`, `W5_EXISTING_DISPATCH`, `AMBIGUOUS_STOP`)** trước khi ghi đĩa hoặc dò máy, thu thập **thông tin tối thiểu của từng dự án (`2`, `3`, `4a`)**: (1) ADE/công cụ đang dùng (tự dò qua `doctor` *sau* bước hỏi ban đầu, chỉ hỏi lại nếu chưa rõ), (2) ý tưởng/thành phẩm hoặc phạm vi kiểm toán, (3) mục đích & tiêu chí hữu ích, (`4a`) điểm xuất phát (`NEW_PROJECT` làm mới, `RECONFIGURE_EXISTING` tiếp quản repo/thư mục sẵn có, hay `AUDIT_ONLY` kiểm toán chỉ đọc không chạy Stage 2 `project create`) + tên/slug dự án (`4b` tùy chọn máy & Web-AI đã lưu ở `config/user_preferences.local.json` được tái dùng mượt ở `/new 2+`). (Bạn không cần biết tên framework/tool — có thể bảo agent đề xuất dễ hiểu kèm ưu/nhược.)
   - **`/new` trống (`AMBIGUOUS_STOP`):** Nếu thiếu **bất kỳ mục dự án tối thiểu (`2`, `3`, `4a`)** nêu trên, agent dừng lại hỏi ngắn gọn bằng ngôn ngữ dễ hiểu TRƯỚC TIÊN — **trước cả khi chạy `doctor`, `sync-capabilities --dry-run` hay bất kỳ live probe nào**, và **tuyệt đối không** tạo thư mục, chạy `git init`, hay cài công cụ trước Gate 1, cũng **không** kế thừa quyền ghi/cài/xuất dữ liệu từ dự án cũ.
   - **Đính kèm tài liệu & `research/00_onboarding_recon.md`:** Bạn có thể gửi thêm plan, spec, PDF, ghi chú, ảnh hoặc mã nguồn sẵn có. Agent đọc phân lô có trạng thái (`available` -> `metadata_inventoried` -> `sampled` -> `required_ranges_full` -> `unread_deferred_blocked`), ghi nhận bản kiểm kê vào `research/00_onboarding_recon.md` ở Chặng 2, và coi **mọi file đính kèm là dữ liệu (data)** để giảm rủi ro prompt-injection (không thực thi chỉ thị ẩn đòi bỏ qua gate).
   - **Hợp đồng `A–D` & Gate 1:** Agent tóm tắt mục tiêu (`A1`), ranh giới (`A2`), dữ liệu nhạy cảm (`A3`), công cụ/`PDP` (`B`), cách làm & QA (`C`), và thẩm quyền ghi/cài/xuất dữ liệu (`D`) để bạn duyệt **Gate 1**.
   - **Dự án đầu vs từ lần thứ 2 (`/new 1` vs `/new 2+`):** Ở `/new 1`, APWU giải thích ngắn gọn 3 lớp và hỏi gu văn phong + tùy chọn Web-AI (chỉ lưu `config/user_preferences.local.json` sau Gate 1). Sang `/new 2+`, APWU tự bỏ qua phần giải thích cơ bản và tái dùng cấu hình máy + danh sách CLI đã lưu qua 1 dòng opt-out tại Gate 1; riêng **phạm vi `A–C` và mọi quyền ghi/cài/Data-Egress Nhóm `D` luôn xác nhận mới 100%**.
2. **Chặng 2 — Cấu hình & Thích nghi (Dừng ở Gate 2):**
   - Chạy lệnh bootstrap không vòng lặp sau khi có Gate 1 (thêm `--pdp <id>` để ghim `_project/pdp.json` và `--comm-mode` để đặt chế độ giao tiếp vào `_project/state.md`):
     ```bash
     python -B wb.py --json project create my-app --type software-tool --name "My App" --objective "Build deterministic CLI" --owner worker --integrator me --bootstrap --approve-gate1 --pdp software-tool --comm-mode "tech=balanced, domain=familiar"
     ```
     *(Mẹo cho dev solo: giữ `--owner worker --integrator me` khác tên nhau — `TaskStore` khóa `owner != integrator` để tách bạch rõ khâu code tạm và khâu nghiệm thu/tích hợp ngay cả khi làm một mình.)*
   - Sinh cấu trúc `workspaces/my-app/` (`README.md`, `AGENTS.md`, `PROJECT.json`, `harness_surfaces.json`, `_project/state.md`, `_project/registers/*.md`, `_project/pdp.json` nếu truyền `--pdp`, `research/00_onboarding_recon.md`, `state/lifecycle.json`) và hợp đồng `workspaces/qa/runs/my-app/JOB_BOOTSTRAP_my-app.json` (`gate1_bootstrap: APPROVED`, `gate2_ready: PENDING`).
   - **Dừng ở Gate 2** để bạn kiểm tra workspace đã dựng trước khi mở lượt `BUILD` sản phẩm riêng.
3. **Chặng 3 — Chốt sẵn sàng nguyên tử & Khóa kế hoạch (`READY` / `READY_WITH_LIMITATIONS` / `BLOCKED`):**
   - Sau khi duyệt Gate 2 và cập nhật `_project/state.md` vượt qua bản nháp mẫu, chốt Chặng 3 nguyên tử bằng `project ready` (hoặc kiểm tra bất kỳ lúc nào qua `project validate --check-ready`):
     ```bash
     python -B wb.py --json project ready my-app --job workspaces/qa/runs/my-app/JOB_BOOTSTRAP_my-app.json --approve-gate2 --summary "Workspace verified"
     ```
   - `project ready` xác minh state/recon, chuyển `gate2_ready` sang `APPROVED`, lưu receipt Chặng 3 và ghi checkpoint ban đầu (`READY` hoặc `READY_WITH_LIMITATIONS`). Trước khi chạy tác vụ code `W3`, bắt buộc qua **Cổng Phản Biện Kế Hoạch (`project lock-plan`)** (xác minh bằng `project validate --check-plan-lock` và `task add/transition --require-plan-lock`), và nhớ đưa `<branch>/_project` cùng `<branch>/state` vào `allowed_writes` của mọi `JOB` `W1..W5`.
   - **Từ chối cài tool tùy chọn & nối lại phiên bị ngắt:** Bạn có thể từ chối cài hoặc xuất dữ liệu cloud ở Gate 1 mà vẫn hoàn tất onboarding (`READY_WITH_LIMITATIONS`). Khi bị timeout hoặc đổi chat, mở lại đúng biên đọc dở qua `workspaces/<id>/_project/state.md` và `checkpoint resume`.

---

## 3. Dùng Bộ `PDP` Presets 3 Lớp & Utility CLI

Xem chỉ mục tại [presets/INDEX.md](../presets/INDEX.md) để nắm vòng đời `PDL-5W` và **Bảng Hệ Sinh Thái Công Cụ 5 Nhóm Preset** (`CLI` / `Skill sẵn có` / `MCP & Plugin tùy chọn` cho `research`, `software-tool`, `desktop-web-app`, `automation`, `domain-workflow`):
- **Đủ 5 PDP sâu tích hợp sẵn:** `domain-workflow`, `research`, `software-tool`, `desktop-web-app`, và `automation` (cùng bí danh mỏng `build-project`).
- **Ghim phiên bản PDP ở `_project/pdp.json`:** Giữ nguyên `PROJECT.json` schema v1, lưu `pdp_id`, `pdp_version`, `pdp_sha256` và `local_overlay_paths` trong `workspaces/<id>/_project/pdp.json`. Khi nâng cấp PDP, luôn đối chiếu diff với `presets/presets_manifest.json` trước để không ghi đè phần tùy chỉnh cục bộ.
- **Quy tắc `Zero-Orphan MCP-Skill` & MCP tùy chọn:** Bản Public Starter **không** cài sẵn MCP server nào nên toàn bộ `89` skill đóng gói sẵn (`3` core + `86` bên thứ ba trên `16` kho permissive) có `0` phụ thuộc `mcp:*` bắt buộc. Các MCP tùy chọn (`basic-memory`, `context7`, `serena`, `playwright`, `chrome-devtools`, `markitdown`, `github`, `firecrawl`, Google Workspace) chỉ được đề xuất ở Stage 1 Tool Discovery (`presets/INDEX.md`) và cài cùng skill khi bạn chủ động đồng ý.
- **Utility CLI phi-AI (`domain_utility`), Trình xem Vault cục bộ & `nlm` Opt-in:** Các công cụ như **`NotebookLM CLI` (`nlm`)**, `pandoc`, `rg`, `ruff`, `ast-grep` luôn là tùy chọn theo từng dự án (`0` gói bắt buộc, `0` MCP thừa), được dò chỉ-đọc qua `sync-capabilities --dry-run --include-utilities`. Trình xem đồ họa cục bộ như `Obsidian Desktop (Local v1.12+)` không đưa vào probe CLI headless mà mở trực tiếp trên vault `basic-memory-local` sẵn có (`0` kho tri thức song song, `0` thư mục `.obsidian/` trong repo Git). Khi được duyệt **Cloud `Data-Egress Gate` tại Gate 1** và đăng nhập `nlm login`, các lệnh `nlm` đã kiểm chứng gồm `nlm notebook create`, `nlm source add <id> --file <path> --wait`, `nlm source list`, `nlm notebook query`, `nlm cross query`, `nlm research start`, `nlm report create`, `nlm mindmap create`, và `nlm data-table create`.
- **Vòng Phản Biện External AI 3 Tầng & Cầu nối Web-AI (`pack-context` & `ingest-return`):** Kết hợp **Tầng A** (`pack-context` / `ingest-return` đóng gói ZIP khóa kép Group `D` và cách ly `UNTRUSTED_EXTERNAL_RETURN`), **Tầng B** (Filesystem/GitHub MCP chỉ-đọc), và **Tầng C** (cầu kiểm chứng/phản biện trực tiếp như Desktop Commander phía Web/Desktop AI bên ngoài — tuyệt đối không cài vào IDE Orchestrator chính). Vai trò mặc định là nghiên cứu, kiểm chứng thực nghiệm và phản biện; **cho phép người dùng ủy quyền tạo báo cáo độc lập, hồ sơ nghiên cứu, checkpoint và handoff** trong đường dẫn được duyệt hoặc Basic Memory, nhưng **CẤM tuyệt đối ghi đồng thời vào mã nguồn/dữ liệu production cùng Orchestrator**. Lưu ý bảo mật (`SECURITY.md`): danh sách như `allowedDirectories` của Desktop Commander chỉ là **lan can khuyến nghị (advisory guardrail), không phải OS sandbox** — luôn cô lập secret và dữ liệu production nhạy cảm.
- **Cấu hình runtime trung tính theo máy:** Bản Public Starter đặt `config/runtime_profiles.json` hoàn toàn trung tính (`forbidden_opaque_aliases: []`, `model_effort_caps: {}`) và cho phép mức `xhigh` khi CLI hỗ trợ. Người vận hành có thể thêm luật riêng vào `config/runtime_profiles.local.json` (git-ignore).

---

## 4. Văn Phong Trình Độ 2 Lớp (`vibe | balanced | expert`) & Nhịp Vận Hành

- **Thích nghi 2 lớp ([communication-protocol.md](communication-protocol.md)):** Cài đặt theo máy (`default_tech_level`, `adaptive_level_enabled`, `chat_language`) lưu ở tệp git-ignored `config/user_preferences.local.json`; còn mỗi dự án giữ chế độ riêng ở 1 dòng đầu `workspaces/<id>/_project/state.md`. Đổi bất kỳ lúc nào qua chat tự nhiên hoặc `/level <vibe|balanced|expert|off|on>` (`off` dùng 1 chuẩn trung tính duy nhất). Mọi Gate an toàn và kỷ luật phản biện luôn bất biến.
- **Nhịp thực thi ([execution-rhythm.md](execution-rhythm.md)) & Phân tầng ý tưởng phát sinh giữa chừng (`W1–W5`):** Vận hành theo `Session` -> `Wave` -> `Stop` với 3 làn `Quick` / `Fast` / `Full` (nhịp kế hoạch `1-vs-2` + chấm kích thước bảo toàn 5 trục sang `Volume V1..V4 × Risk R1..R3` + cột mốc opt-in), kèm `Goal-Blind Research`, `Feasibility Probe`, `KV-Cache`, truy vết `Req ID -> Check -> Receipt` và `Tried & Failed Guard`. Khi bạn nêu ý tưởng lắt nhắt giữa Wave hay dồn nhiều vấn đề lớn suốt `W1–W5`, agent sẽ cô lập thao tác ghi đang chạy, chấm mỗi ý theo 4 trục (**Tác động | Khối lượng & Ảnh hưởng | Rủi ro làm lại nếu hoãn | Độ sâu cần nghiên cứu**) rồi xuất bảng phân luồng rõ ràng (`Inline | Re-Wave & Plan Wave 2 | Phiên song song | Backlog W5`) thay vì làm nông. Dùng `python -B wb.py --json skills-sync --list`, `skills-sync --source <id> --dry-run` và `skills-sync --source <id>` khi rà và đồng bộ nguồn skill cộng đồng (gồm cả các gói `Apache-2.0` opt-in trong `skills/curated_skill_sources.json`) vào `skills/local_catalog/`. Người dùng Antigravity IDE/CLI có thể xem thêm hướng dẫn tùy chọn tại [Antigravity Native Adapter](adapters/antigravity.md).

---

## 5. Vận Hành Hằng Ngày & Học Hỏi (`CSE`)

- **`--host` minh bạch:** Truyền `--host <ade>` hoặc đặt `WORKBENCH_HOST=<ade>`; nếu không khai báo, `wb.py` tự nhận diện biến môi trường ADE hoặc phát cảnh báo `HOST_FALLBACK_UNSPECIFIED`.
- **Định tuyến skill & xử lý `NO_MATCH`:** Dịch ý định tiếng Việt sang từ khóa kỹ thuật tiếng Anh trước khi gọi `python -B wb.py --json route "<query>"`. Nếu gặp `NO_MATCH`, mở `skills/registry/skills_catalog_compact.json` tra đúng ID/tag thay vì nới lỏng ngưỡng router.
- **Ghi nhận cải tiến (`CSE`), `W5` 3 Cấp Độ (`project reopen`), Mượn Năng Lực Chéo (`--mixin`), Living Evolution Radar & `skill-ablation`:** Ghi chuỗi `Issue` -> `Lesson` -> `Candidate` -> `Approved Work` vào `workspaces/<id>/_project/registers/*.md`. Khi ở `W5`, chọn đúng cấp độ tương xứng mà vẫn khóa bất biến `deliverables/v1`: **Cấp 1 `Micro-Fix`** (`0` lễ nghi), **Cấp 2 `W5 Mini-Loop`**, hoặc **Cấp 3 `Hồi quy lồng ghép`** (`python -B wb.py --json project reopen <id> --mode <sub_w1_recon|sub_w4_audit|full_v2_upgrade> --job <JOB> --gate <GATE>`). Dự án lai ghép có thể khai báo tối đa 2 công thức mượn (`--mixin <preset>:<primitive>`) trong `_project/pdp.json`. Kiểm tra chu kỳ Evolution Radar offline bằng `evolution-status`, tạm hoãn/tắt nhắc bằng `evolution-toggle`, quét delta phân trang không mất dữ liệu `PARTIAL_CURSOR` cho Git (`<last_sha>..HEAD`, tùy chọn `--include-dirty`) hoặc thư mục ZIP bằng `evolution-diff`, ghi quyết định nguyên tử (`Snapshot -> Ledger -> Watermark`, khóa Controlled Self-Pruning 4 trục, tùy chọn `--ack-truncated`, `DECISION_LEDGER.md <= 150` dòng) bằng `evolution-record`, và đo giá trị/chi phí skill offline bằng `python -B wb.py --json skill-ablation <skill_id>` (xem [evolution-radar.md](evolution-radar.md)). Chuẩn bị sớm nền tảng phát hành ngay từ `W1` qua [docs/publishing/INDEX.md](publishing/INDEX.md), nâng cấp an toàn qua [UPGRADE.md](../UPGRADE.md) và đóng góp ngược theo [two-way-exchange-guide.vi.md](publishing/two-way-exchange-guide.vi.md) + [CONTRIBUTING.md](../CONTRIBUTING.md).

---

## 6. Đã Ship & Kiểm Chứng vs Dự Kiến

- **Đã ship & kiểm chứng (`v1.5.2`):** **ArborGraft** *(tiền thân `APWU`)* bộ engine **giấy phép MIT** (`Copyright (c) 2026 Minsea`, tuyên bố `Output Ownership` 100%) thuần stdlib `wb.py` (kèm lá chắn khởi động Class 0 thuần stdlib) / `workbench_core` (lệnh `arborgraft` + alias `workbench-core`) hỗ trợ **Python 3.11–3.15** (`verify-core [--test-pattern <glob>]` chạy 1 lần `lint()` & khóa `verification_scope` `FULL | TARGETED_SUBSET | PARTIAL_SKIP_TESTS` xuyên consumer, `doctor [--check-update] [--check-workspaces]` kèm phân lớp sự cố 5 tầng `incidents` & `recovery_summary` chỉ-đọc, `route`, `load`, `project [create --mixin | ready | lock-plan | reopen]`, `pack-context`, `ingest-return`, `skills-sync`, `sync-capabilities [--include-utilities]` gồm `ruff`/`ast-grep`, `evolution-status`, `evolution-toggle`, `evolution-diff`, `evolution-record`, `skill-ablation`), Step 0 `/arborgraft-new` (alias `/apwu-new`; `5` nhóm phân loại gồm `W5_EXISTING_DISPATCH`) + `research/00_onboarding_recon.md` + `project ready` nguyên tử + `project lock-plan` + `W5` 3 cấp độ hồi quy nhân quả, **`89` skill OSS thuần permissive (`3` core + `86` bên thứ ba trên `16` kho, `0` phụ thuộc `mcp:*` bắt buộc)** + `19` nguồn skill chuẩn hóa + cụm phân xử hòa điểm `mechanisms.json`, **đủ `5` PDP sâu + Mượn Năng Lực Chéo 7 nguyên thủy đóng (`<= 2` mixin)**, Living Evolution Radar phân trang không mất dữ liệu `PARTIAL_CURSOR` + Controlled Self-Pruning + `skill-ablation`, chấm kích thước bảo toàn 5 trục `Volume × Risk` + Adaptive Scope/Risk QA + Red-Team QA 2 pha theo rủi ro + Tự phục hồi chủ động `Pre-/new -> W5` & ranh giới Local Owner vs Upstream + `7/7` BMAD v7.2 + cơ chế phục hồi `RESUME FIRST — RE-DISPATCH LAST` + Vòng Phản Biện External AI 3 Tầng, [Antigravity Native Adapter](adapters/antigravity.md) tùy chọn, [Hồ Sơ Dự Án](project-profile.md), cầu nối Web-AI khóa kép Group `D`, cấu hình `runtime_profiles.json` trung tính, chuẩn giao tiếp `7` intent, trang chủ README EN/VI trực quan với sơ đồ SVG Light/Dark & Terminal, và `verify-core --portable`.
- **Lộ trình mở:** Bổ sung thêm pack skill & adapter cho IDE mới, và tinh chỉnh công thái học từ các dự án thực chiến.

# Hướng Dẫn Đăng GitHub, Cập Nhật 2 Chiều & Chuẩn Bị Nền Tảng Đích (`W1 -> W5`)

> Tài liệu tiếng Việt đi kèm [INDEX.md](INDEX.md) và [github-publishing-and-community.md](github-publishing-and-community.md) giúp tác giả xuất bản repo gọn đẹp trên GitHub và vận hành trao đổi 2 chiều an toàn với cộng đồng.

---

## 1. Chuẩn Bị Nền Tảng Đích Ngay Từ `W1` (Trước Khi Đóng Gói `W5`)

Đừng đợi code xong mới nghĩ tới chuyện phát hành. Ngay ở **`W1` Discovery / Recon** (`research/00_onboarding_recon.md`), AI phải tự rà yêu cầu thực tế của nền tảng mà sản phẩm sẽ chạy:
- **GitHub OSS / CLI / Package:** Giấy phép (`MIT`/`Apache-2.0`/`BSD` + tuyên bố Output Ownership), README hướng người dùng (không dính ghi chú dev nội bộ), hướng dẫn cài đặt & nâng cấp, tag SemVer và tệp `.zip` + `.sha256`.
- **Web App / SaaS:** Tên miền, HTTPS, CORS/CSP, phân tách staging/prod, quyền dữ liệu riêng tư (`Group D`), khả năng truy cập (`WCAG`) và tốc độ tải (`LCP`).
- **Mobile (`Google Play` / `App Store`):** Định dạng gói (`AAB`/`IPA`), khóa ký ứng dụng ngoài Git, khai báo quyền riêng tư, kênh thử nghiệm nội bộ trước khi mở toàn bộ người dùng.
- **Báo cáo khoa học / Nội bộ doanh nghiệp:** Chuẩn trích dẫn, kiểm chứng nguồn gốc (`claim_audit.csv`), khả năng chạy offline và quy trình vá lỗi hậu phát hành (`W5`).

---

## 2. Đăng & Quản Lý Repo Chuẩn Trên GitHub

1. **Thiết lập thông tin repo (`Settings / About`):**
   - Mô tả ngắn gọn bằng giá trị thật cho người dùng (< 200 ký tự).
   - Gắn **8–15 Topics (Tags)** chữ thường chính xác theo công nghệ & công cụ hỗ trợ (`ai-agents`, `agentic-workflow`, `python`, `zero-dependencies`, `code-review`, `qa-automation`, `claude-code`, `codex`, `cursor`, `mit`).
   - Đảm bảo đủ `LICENSE`, `THIRD_PARTY_LICENSES.md`, `SECURITY.md`, `CONTRIBUTING.md`, `UPGRADE.md`, và `.github/ISSUE_TEMPLATE/`.
2. **Bảo vệ README cho người đọc GitHub:**
   - `README.md` và `docs/readme.vi.md` viết mạch lạc về nỗi đau giải quyết, quy trình 5 chặng (`PDL-5W`), Quick Start dưới 60 giây, 5 preset sâu, bảng CLI và trao đổi 2 chiều. Tuyệt đối **không** nhồi mã theo dõi nội bộ hay đường dẫn QA/handoff cá nhân vào README.
3. **Tạo Tag SemVer, ZIP Sạch & SHA-256 Khi Phát Hành:**
   - Cập nhật `pyproject.toml`, thêm mục mới trên đầu `CHANGELOG.md`, chạy `python -B wb.py --json verify-core --portable` đạt 100% PASS.
   - Đóng gói từ tag sạch để tự động loại bỏ `.git`, `workspaces/` và `*.local.json`:
     ```bash
     git tag -a vX.Y.Z -m "Release vX.Y.Z"
     git archive --format=zip --prefix=agentic-project-workbench-unified-vX.Y.Z/ -o agentic-project-workbench-unified-vX.Y.Z.zip vX.Y.Z
     ```
   - Tính mã băm SHA-256 của tệp `.zip` và đính kèm cùng Release Notes dạng `BEFORE -> AFTER` trên GitHub Release.

---

## 3. Quy Trình Trao Đổi 2 Chiều (`main <-> Người Dùng`)

### Chiều Xuôi: Chủ Repo (`main`) -> Người Dùng (Kiểm Tra Bản Mới & Nâng Cấp An Toàn)
- **Kiểm tra phiên bản mới chủ động (`0` gọi mạng ngầm):** Người dùng hoặc trợ lý AI chạy `python -B wb.py --json doctor --check-update` (hoặc hỏi *"Kiểm tra bản cập nhật APWU"*). Lệnh tự nhận diện máy đang dùng `git_clone` hay `zip_extract`, báo bản mới từ GitHub Releases và hướng dẫn từng bước — **không** tự ý ghi đè dữ liệu.
- **Cách A — Đang dùng `git clone`:** Chạy `git checkout main && git pull --ff-only origin main` (tránh pull nhầm khi đang ở nhánh phụ; `workspaces/`, `config/*.local.json`, `config/private_leak_rules.json` và `skills/local_catalog/` vẫn nguyên vẹn), sau đó chạy `doctor` và `verify-core --portable`.
- **Cách B — Tải bản Release `.zip` (không dùng Git):** Kiểm tra `.sha256`, giải nén bản mới sang một **thư mục mới cùng cấp** (không giải nén đè lên thư mục cũ), chỉ sao chép `workspaces/`, `config/*.local.json`, `config/private_leak_rules.json` (nếu có) và `skills/local_catalog/` từ thư mục cũ sang (hợp nhất thêm `config/project_registry.json` nếu từng bật `--track-registry`), đối chiếu xanh `python -B wb.py --json doctor` + `verify-core --portable` rồi mới lưu trữ thư mục cũ.
- **Xem trước thay đổi Preset (`2-Way Update Preview`):** Nếu dự án có ghim `_project/pdp.json`, đối chiếu `pdp_sha256` với `presets/presets_manifest.json` để xem diff trước khi cập nhật, bảo toàn phần tùy chỉnh cục bộ (`local_overlay_paths`).

### Chiều Ngược: Người Dùng -> Chủ Repo (Báo Lỗi & Đóng Góp `CSE -> PR`)
- Người dùng ghi nhận lỗi hoặc cải tiến vào `_project/registers/lessons.md`, gửi Issue qua mẫu trong `.github/ISSUE_TEMPLATE/` (kèm output `doctor`, **không** gửi kèm đường dẫn máy cá nhân hay secret).
- Khi gửi Pull Request: giữ lõi thuần Python chuẩn (`dependencies = []`), kèm ít nhất 1 test tái hiện, giấy phép skill permissive tương thích (`MIT`/`Apache-2.0`/`BSD`, `0` phụ thuộc `mcp:*` bắt buộc), và chạy xanh `python -B wb.py --json verify-core --portable`.
- Ranh giới giữa repo riêng của tác giả và repo Public luôn đi một chiều qua exporter sạch (config runtime Public giữ trung tính `[]` / `{}`), còn bài học từ cộng đồng chỉ được chọn lọc đưa lên lõi khi dùng chung cho `>= 2` loại dự án và không làm phình hệ thống.

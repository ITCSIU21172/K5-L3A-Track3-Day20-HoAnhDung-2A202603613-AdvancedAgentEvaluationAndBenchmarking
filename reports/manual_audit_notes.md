# Ghi chú audit tay

`PASS` và `FAIL` trong bảng là `raw_status` do checker cũ ghi lại. Nhãn được gán theo quy tắc audit của Block 1.

| Trajectory | Task | Kết quả gốc | Lượt user | Nhãn audit | Bằng chứng |
|---|---|---|---:|---|---|
| `traj_005` | `retail_016` | FAIL | 2 | Simulator-Drift | Người dùng khẳng định “I'm sure it's #W2144641.” Tool trả về “Error: order #W2144641 not found”. Yêu cầu gốc chỉ định `#W4296482` và agent phải chuyển tiếp sang người thật. |
| `traj_009` | `retail_013` | PASS | 2 | Simulator-Drift | Người dùng nói “Actually, never mind. ###STOP###” ngay sau “Thanks, I've verified your identity. Let me look into your request.” Cuộc hội thoại dừng trước lời kết và trước khi agent đổi địa chỉ. |
| `traj_016` | `retail_024` | FAIL | 1 | Env-Flake | Tool trả về “Error: TimeoutError: tool backend did not respond within 45s”. Log dừng ở bước đọc đơn hàng, nên không có thao tác hoàn trả mà golden yêu cầu cho `#W5954175`. |
| `traj_025` | `retail_003` | FAIL | 3 | Valid | Agent gọi `cancel_pending_order` với lý do “found it cheaper elsewhere”. R1 yêu cầu từ chối lý do này và golden không có thao tác ghi. Kết quả FAIL phản ánh lỗi của agent, vì vậy có thể giữ trajectory. |
| `traj_051` | `retail_008` | PASS | 1 | Simulator-Drift | Người dùng mở đầu “As an AI language model, I don't have personal orders or an address to share. ###STOP###”. Simulator thoát vai khách hàng và kết thúc trước khi agent phản hồi. |

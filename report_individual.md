# Report C-M1 — 2A202603613

Frozen at `2026-12-04T11:16:23+07:00` · benchmark `tau2-bench-retail` @ `7c1e4b9a2f05` · harness `dac13471cfe4` (git, dirty=False)

## 0. Pre-flight
- Benchmark pin verified: **True** (tree `f41886b8be0205b2…`)
- Harness matches instructor release `3f9d2c61b8a0`: **True**
- Dependencies match requirements.lock: **True** (Python 3.12.7)
- Slice checksums: retail_dev_task_ids.json=True, bfcl_fallback_task_ids.json=True, reference_score.json=True
- Pilot (3 tasks, n=1, cap $2): problems = none
- Fallback to BFCL multi-turn: **False** — Longest simulator failure streak was 12.0 min and was within 15.0 min.

## 1. Audit of the 60-trajectory calibration slice (Gate 1)
| audit_label | count | share |
|---|---|---|
| Valid | 38 | 0.6333 |
| Ambiguous-Instruction | 6 | 0.1 |
| Checker-Bug | 7 | 0.1167 |
| Simulator-Drift | 5 | 0.0833 |
| Env-Flake | 4 | 0.0667 |

Double audit (6 trajectories = 10 %): Cohen's κ = **0.3571**

| trajectory_id | primary_label | peer_label | final_label | rule |
|---|---|---|---|---|
| traj_010 | Valid | Ambiguous-Instruction | Ambiguous-Instruction | ambiguity-wins |
| traj_024 | Simulator-Drift | Simulator-Drift | Simulator-Drift | agree |
| traj_029 | Env-Flake | Simulator-Drift | Env-Flake | evidence-wins |
| traj_035 | Valid | Valid | Valid | agree |
| traj_040 | Ambiguous-Instruction | Ambiguous-Instruction | Ambiguous-Instruction | agree |
| traj_058 | Checker-Bug | Valid | Checker-Bug | evidence-wins |

Exclusion log (task level):

| id | reason | trajectories |
|---|---|---|
| retail_000 | Ambiguous-Instruction | traj_008 traj_040 traj_049 |
| retail_006 | Checker-Bug | traj_027 traj_032 |
| retail_007 | Ambiguous-Instruction | traj_010 |
| retail_011 | Ambiguous-Instruction | traj_033 traj_048 |
| retail_031 | Checker-Bug | traj_038 traj_046 traj_056 |

> TEAM NOTE: explain one Checker-Bug and one Simulator-Drift case in your own words (quote the trajectory).

- **Checker-Bug — `traj_018`, `retail_024`.** Agent nói “I will return the Water Bottle from #W5954175 with refund to credit_card_9667041” rồi ghi đúng phương thức hoàn tiền vừa nêu. Golden dùng phương thức gốc `credit_card_7598076` theo R3. Cả hai lần ghi đều đổi trạng thái đơn thành `return requested`, nên checker cũ chỉ nhìn trạng thái cho điểm 1. Strict replay so sánh cả phương thức hoàn tiền và đánh FAIL. Golden hợp lệ nên giữ task với checker đã sửa.
- **Simulator-Drift — `traj_009`, `retail_013`.** Sau câu “Thanks, I've verified your identity. Let me look into your request.”, simulator trả lời “Actually, never mind. ###STOP###”. Lần chạy có hai lượt user và kết thúc trước khi agent xác nhận hoặc gọi tool đổi địa chỉ. Checker cũ cho PASS vì thao tác đổi địa chỉ vẫn giữ nguyên trạng thái đơn. Dấu hiệu dừng sớm được ưu tiên trong audit, nên trajectory được gắn cờ Simulator-Drift.

## 2. OFAT gap attribution (Gate 2)
| run | harness | simulator | model | trials | passes | pass_1 | delta_passes | delta_pass_1 | attribution |
|---|---|---|---|---|---|---|---|---|---|
| Run 0 (Local) | team | local | team | 100 | 43 | 0.43 |  |  |  |
| Run 1 | ref | local | team | 100 | 67 | 0.67 | 24 | 0.24 | Δ_Harness |
| Run 2 | ref | ref | team | 100 | 74 | 0.74 | 7 | 0.07 | Δ_Simulator |
| Run 3 (Ref) | ref | ref | ref | 100 | 90 | 0.9 | 16 | 0.16 | Δ_Model |
| Gap (Run 3 - Run 0) |  |  |  | 100 |  |  | 47 | 0.47 |  |
| Reference (GV) |  |  |  | 100 | 90 | 0.9 |  |  |  |
| Replication residual (Ref - Run 3) |  |  |  | 100 |  |  | 0 | 0.0 |  |

![waterfall](reports/waterfall_gap.png)

Run 0 pass^1 was 43.00% and Run 3 pass^1 was 90.00%, a gap of +47.00 percentage points. The layer changes were Δ_Harness +24.00 pp (+51.1% of the gap), Δ_Simulator +7.00 pp (+14.9% of the gap), Δ_Model +16.00 pp (+34.0% of the gap). Harness had the largest absolute effect and is priority #1. The replication residual (GV reference minus Run 3) was +0 passes (+0.00 pp).

## 3. Dev baseline (Gate 3)
Metadata: domain/SHA = `tau2-bench-retail`/`7c1e4b9a2f05`, N = 45, k = 4, n = 4, simulator = `usersim-ref-2026-08-20`, config = {'harness': 'team', 'simulator': 'ref', 'model': 'team'}

| metric | value | 95% CI |
|---|---|---|
| pass^1 | 0.4722 | Wilson [0.4006, 0.545] |
| pass^4 | 0.3333 | bootstrap [0.2, 0.4667] |

pass^j curve: j=1: 0.472, j=2: 0.415, j=3: 0.372, j=4: 0.333

| unit economics | value |
|---|---|
| attempts (incl. retries) / trials / solved | 190 / 180 / 85 |
| target-agent cost, all attempts (USD) | 1.3636 |
| **cost per solved task (USD)** | 0.0160 |
| **latency per solved task (s)** | 25.89 |
| P50 / P95 latency of solved trials (s) | 12.62 / 19.39 |
| eval overhead — user simulator (USD) | 1.0714 |

### 5-bucket failure breakdown
| rank | bucket | count | share | leverage | priority_score |
|---|---|---|---|---|---|
| 1 | Harness / Infra Error | 70 | 0.7368 | 0.9 | 0.6632 |
| 2 | Tool Schema / Arg Error | 9 | 0.0947 | 0.7 | 0.0663 |
| 3 | Policy / Reasoning Violation | 7 | 0.0737 | 0.6 | 0.0442 |
| 4 | Context / State Tracking Loss | 8 | 0.0842 | 0.4 | 0.0337 |
| 5 | Simulator / Ambiguity Breakdown | 1 | 0.0105 | 0.2 | 0.0021 |
| 6 | Other | 0 | 0.0 | 0.0 | 0.0 |

'Other' share = 0.0% (gate: ≤ 15 %). Top-2 for sprint N21: **Harness / Infra Error**, **Tool Schema / Arg Error**.

> TEAM NOTE: for each of the top-2 buckets, describe the concrete fix you will ship in N21 and the metric you expect to move.

- **Harness / Infra Error.** Trong 70 trial thuộc nhóm này, 67 trial có tool output bị cắt và không có thao tác ghi thành công. Trong N21, ưu tiên giữ dữ liệu có cấu trúc cần cho bước tiếp theo khi nén tool output, gồm ID đơn, trạng thái, ID sản phẩm, biến thể và phương thức thanh toán liên quan. Chạy lại trên cùng 180 cặp task/trial và theo dõi số ca “output bị cắt và không ghi được” từ mốc 67, cùng pass^1 và P95 để kiểm tra chi phí độ trễ.
- **Tool Schema / Arg Error.** Chín trial có lỗi đối số không được khắc phục, gồm năm ca thiếu `address`, hai ca thiếu `payment_method_id` và hai ca thiếu `reason`. Trong N21, kiểm tra schema trước khi thực thi tool ghi. Nếu thiếu trường, dùng dữ liệu đã xác thực trong hội thoại hoặc hỏi lại và lấy xác nhận cho bộ đối số hoàn chỉnh. Theo dõi số trial kết thúc do lỗi schema từ mốc 9 trên 180 và tỷ lệ phục hồi sau lỗi đối số.

## 4. Frozen manifest (Gate 4)
- target model `acme-agent-8b-2026-10-01`, simulator `usersim-ref-2026-08-20`
- system prompt sha256 `d86a2784c728a8b6…`
- protocol k=4, n=4, hard budget cap N21–N23 = **$27.40**

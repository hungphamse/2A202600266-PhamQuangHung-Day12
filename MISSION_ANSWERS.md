# Day 12 Lab - Mission Answers

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns found
1. Hard-coded config
2. Secrets exposed
3. No health check endpoint
4. Using print() instead of proper logger
5. No safety shutdown
...

### Exercise 1.3: Comparison table
| Feature | Develop | Production | Why Important? |
|---------|---------|------------|----------------|
| Config  | Hard-code | Env vars | Flexibility of config when move to prouction |
| Health Check | No health check | health check endpoint | Validate running server in production
| Logging | print() | Logger | Logger support persistent logging to storage files |
| Shutdown | Interrupt | Graceful | Support clean up, landing safety |

## Part 2: Docker

### Exercise 2.1: Dockerfile questions
1. Base image: File image gốc config sẵn theo platform
2. Working directory: Nơi chứa package, file thực thi của ứng dụng
3. Copy requirement.txt trước để cài đặt, vì đây là phase tốn nhiều thời gian nhất (phụ thuộc network, thời gian lâu)
4. CMD chạy cả chuỗi ký tự được truyền như là một lệnh hoàn chỉnh, ENTRYPOINT cho phép một lệnh LUÔN LUÔN chạy, không cần để tham số truyền (args) trong Dockerfile, có thể truyền ở bên ngoài thông qua `docker run`
...

### Exercise 2.3: Image size comparison
- Develop: 1.17 GB
- Production: 166 MB
- Difference: 621,7 %

## Part 3: Cloud Deployment

### Exercise 3.1: Railway deployment
- URL: https://ai-agent-production-a432.up.railway.app/
- Screenshot: ![railway screenshot](screenshots/image.png)

## Part 4: API Security

### Exercise 4.1-4.3: Test results

```bash
# Không có key
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

# Có key
{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

### Exercise 4.4: Cost guard implementation
- Limit each user for $10 per month
- Track each user usage in Redis
- Reset at the beginning of next month

## Part 5: Scaling & Reliability

### Exercise 5.1-5.5: Implementation notes
- Health checks: `/health` trả 200 (uptime, checks); `/ready` trả 200 khi `_is_ready=True`, 503 khi không sẵn sàng.
- Graceful shutdown: gửi `SIGTERM` → `_is_ready=False`, chờ in-flight request hoàn thành (≤30s), ghi log "Graceful shutdown".
- Stateless design: history lưu trong Redis (`history:{user_id}`); kill/restart instance không mất conversation.
- Load balancing: `docker compose up --scale agent=3` → requests phân phối giữa replicas; LB loại replica khi `/ready` trả 503.
- Test stateless: `test_stateless.py` tạo convo, kill 1 replica, tiếp tục gọi → history còn, response hợp lệ.

Tóm tắt kết quả kiểm thử:
- `/health`: 200 OK và trả thông tin uptime/checks.
- `/ready`: 200 khi ready, 503 trong startup/shutdown.
- Graceful shutdown: in-flight request hoàn tất và shutdown được log, không có lỗi 5xx do kill.
- Stateless: conversation vẫn tồn tại sau khi kill instance (Redis giữ data).
- Load balancing: requests phân phối across 3 replicas, hệ thống chịu được kill 1 replica.

## Part 6:
- URL: https://ai-agent-production-a432.up.railway.app/
- Screenshot: ![railway screenshot](screenshots/image.png)
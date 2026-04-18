# Lab 12 — Complete Production Agent

Kết hợp TẤT CẢ những gì đã học trong 1 project hoàn chỉnh.

## Checklist Deliverable

- [x] Dockerfile (multi-stage, < 500 MB)
- [x] docker-compose.yml (agent + redis)
- [x] .dockerignore
- [x] Health check endpoint (`GET /api/health`)
- [x] Readiness endpoint (`GET /api/ready`)
- [x] JWT authentication (username/password)
- [x] Register endpoint (username + email + password)
- [x] Rate limiting
- [x] Cost guard
- [x] Config từ environment variables
- [x] Structured logging
- [x] Graceful shutdown
- [x] Public URL ready (Railway / Render config)

---

## Cấu Trúc

```
06-lab-complete/
├── utils/
│   └── mock_llm.py      # Mock response khi chưa có OPENAI_API_KEY
├── app/
│   ├── main.py         # Entry point — kết hợp tất cả
│   ├── config.py       # 12-factor config
│   └── static/
│       ├── index.html  # Frontend login + chat
│       ├── styles.css
│       └── app.js
├── Dockerfile          # Multi-stage, production-ready
├── docker-compose.yml  # Full stack
├── railway.toml        # Deploy Railway
├── render.yaml         # Deploy Render
├── .env.example        # Template
├── .dockerignore
└── requirements.txt
```

---

## Chạy Local

```bash
# 1. Setup
cp .env.example .env

# 2. Chạy với Docker Compose
docker compose up

# 3. Test
curl http://localhost:8000/api/health

# 4. Register user -> lấy JWT token
curl -X POST http://localhost:8000/auth/register \
     -H "Content-Type: application/json" \
     -d '{"username":"demo_user","email":"demo@example.com","password":"secret123"}'

# 5. Login để lấy token
TOKEN=$(curl -s -X POST http://localhost:8000/auth \
  -H "Content-Type: application/json" \
  -d '{"username":"demo_user","password":"secret123"}' \
  | python -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')

# 6. Gọi endpoint chat có bảo vệ bằng JWT
curl -H "Authorization: Bearer $TOKEN" \
     -X POST http://localhost:8000/api/ask \
     -H "Content-Type: application/json" \
     -d '{"question": "What is deployment?"}'

# 7. Mở frontend chat
# http://localhost:8000/chat
```

---

## Frontend Chat (Login)

- UI route: `GET /chat`
- Login bằng:
     - Username
     - Password
     - Register mode có thêm email
- Sau khi login, frontend sẽ gọi:
     - `GET /auth/me` để verify token
     - `POST /api/ask` để gửi câu hỏi chat
- Session login được lưu local trong browser (`localStorage`).

---

## Deploy Railway (< 5 phút)

```bash
# Cài Railway CLI
npm i -g @railway/cli

# Login và deploy
railway login
railway init
railway variables set OPENAI_API_KEY=sk-...
railway variables set JWT_SECRET=your-strong-jwt-secret
railway up

# Nhận public URL và mở chat UI!
railway domain
# https://<your-domain>/chat
```

---

## Deploy Render

1. Push repo lên GitHub
2. Render Dashboard → New → Blueprint
3. Connect repo → Render đọc `render.yaml`
4. Set secrets: `OPENAI_API_KEY`, `JWT_SECRET`
5. Deploy → Nhận URL!

---

## Kiểm Tra Production Readiness

```bash
python check_production_ready.py
```

Script này kiểm tra tất cả items trong checklist và báo cáo những gì còn thiếu.

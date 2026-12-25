
START POSTGRES:

docker compose -f infra/docker-compose.yml up -d

START API:

cd backend

pip install -r requirements.txt

uvicorn app.main:app --reload --port 8001

TEST:

curl http://127.0.0.1:8001/health

curl -X POST http://127.0.0.1:8001/auth/signup \

-H "Content-Type: application/json" \

-d '{"email":"test@test.com","password":"123456"}'

curl -X POST http://127.0.0.1:8001/auth/login \

-H "Content-Type: application/json" \

-d '{"email":"test@test.com","password":"123456"}'


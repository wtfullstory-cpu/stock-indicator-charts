#!/usr/bin/env bash
# 서버(8000)와 화면(5173)을 함께 띄우고, Ctrl+C로 둘 다 끝낸다.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="$HOME/.local/bin:$PATH"

for cmd in uv npm; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "오류: '$cmd' 명령을 찾을 수 없습니다. README.md의 준비물을 먼저 설치하세요." >&2
    exit 1
  fi
done

if [ ! -f "$ROOT/.env" ]; then
  echo "안내: 저장소 루트에 .env 파일이 없습니다. 재무 지표(PER, PBR, EPS 등)를 쓰려면" >&2
  echo "      .env.example을 .env로 복사해 값을 채우세요. 일단 계속 실행합니다." >&2
fi

if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "frontend 의존성을 설치합니다 (npm install)..."
  (cd "$ROOT/frontend" && npm install)
fi

PIDS=()
cleanup() {
  trap - INT TERM EXIT
  echo
  echo "서버와 화면을 종료합니다..."
  for pid in "${PIDS[@]:-}"; do
    [ -n "$pid" ] && kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap 'cleanup; exit 130' INT TERM
trap cleanup EXIT

(cd "$ROOT/backend" && exec uv run uvicorn app.main:app --host 127.0.0.1 --port 8000) &
PIDS+=("$!")
(cd "$ROOT/frontend" && exec npm run dev -- --host 127.0.0.1 --port 5173 --strictPort) &
PIDS+=("$!")

echo
echo "브라우저에서 http://localhost:5173 을 여세요. 끝내려면 Ctrl+C."
echo

# 둘 중 하나라도 끝나면 나머지도 정리하고 끝낸다.
while kill -0 "${PIDS[0]}" 2>/dev/null && kill -0 "${PIDS[1]}" 2>/dev/null; do
  sleep 1
done
echo "프로세스 하나가 종료되었습니다." >&2
exit 1

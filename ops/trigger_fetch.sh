#!/bin/bash
# ---------------------------------------------------------------
# /opt/we-mp-rss/trigger_fetch.sh
# 作用：用 GitHub API 触发 robot-news-board 的 fetch.yml（workflow_dispatch）
# 适配：CentOS 7 自带 bash 4.2 + curl 7.x + python3.6（不依赖 jq）
# 依赖文件：
#   /opt/we-mp-rss/.gh_token        600 权限，单行 fine-grained PAT（需 Actions: read and write）
#   /var/log/we-mp-rss/            日志目录
#   /var/lib/we-mp-rss/            状态目录（当日调用计数）
# 退出码：0 成功或按规则跳过；2 token 缺失；3 API 调用失败；4 curl 不可用
# ---------------------------------------------------------------
set -u

REPO="finn-tf/robot-news-board"
WORKFLOW="fetch.yml"
REF="main"
API_BASE="${API_BASE:-https://api.github.com}"
TOKEN_FILE="${TOKEN_FILE:-/opt/we-mp-rss/.gh_token}"
LOG_DIR="${LOG_DIR:-/var/log/we-mp-rss}"
LOG_FILE="$LOG_DIR/trigger_fetch.log"
STATE_DIR="${STATE_DIR:-/var/lib/we-mp-rss}"
COUNT_FILE="$STATE_DIR/trigger_count"
LOCK_FILE="$STATE_DIR/trigger_fetch.lock"
MAX_PER_DAY="${MAX_PER_DAY:-44}"      # 30 分钟一次约 48 次/天，留一点余量
DRY_RUN="${DRY_RUN:-0}"               # 1 = 只判断不真正触发

mkdir -p "$LOG_DIR" "$STATE_DIR" 2>/dev/null || true
# /var/log、/var/lib 通常要 root 才能建；若当前用户不可写，自动退回 $HOME/we-mp-rss，
# 避免日志/计数静默丢失（此时需在脚本里或 crontab 里保持一致路径）
if ! ( : >> "$LOG_FILE" ) 2>/dev/null; then
  LOG_DIR="$HOME/we-mp-rss"; LOG_FILE="$LOG_DIR/trigger_fetch.log"
  mkdir -p "$LOG_DIR" 2>/dev/null || true
fi
if ! ( : >> "$COUNT_FILE" ) 2>/dev/null; then
  STATE_DIR="$HOME/we-mp-rss"; COUNT_FILE="$STATE_DIR/trigger_count"
  LOCK_FILE="$STATE_DIR/trigger_fetch.lock"
  mkdir -p "$STATE_DIR" 2>/dev/null || true
fi

log() { echo "$(date '+%F %T') $*" >> "$LOG_FILE"; }

# 日志自轮转：超过 5MB 切一份（配合 logrotate 也可以，二者不冲突）
if [ -f "$LOG_FILE" ] && [ "$(stat -c%s "$LOG_FILE" 2>/dev/null || echo 0)" -gt 5242880 ]; then
  mv -f "$LOG_FILE" "$LOG_FILE.1"
  : > "$LOG_FILE"
fi

command -v curl >/dev/null 2>&1 || { log "ERROR 找不到 curl"; exit 4; }
command -v python3 >/dev/null 2>&1 || { log "ERROR 找不到 python3"; exit 4; }

if [ ! -r "$TOKEN_FILE" ]; then
  log "ERROR token 文件不存在或不可读：$TOKEN_FILE"
  exit 2
fi
TOKEN=$(tr -d ' \t\r\n' < "$TOKEN_FILE" 2>/dev/null || true)
if [ -z "${TOKEN:-}" ]; then
  log "ERROR token 文件为空：$TOKEN_FILE"
  exit 2
fi

# 单实例锁，避免 cron 重叠执行
if ! mkdir "$LOCK_FILE" 2>/dev/null; then
  log "SKIP 上一次触发脚本仍在运行（锁 $LOCK_FILE）"
  exit 0
fi
trap 'rmdir "$LOCK_FILE" 2>/dev/null' EXIT

AUTH=(-H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28")

# ---------- 1. 当日调用次数上限 ----------
TODAY=$(date +%F)
CNT_DAY=""; CNT_N=0
if [ -f "$COUNT_FILE" ]; then
  read -r CNT_DAY CNT_N < "$COUNT_FILE" || true
fi
[ "${CNT_DAY:-}" = "$TODAY" ] || { CNT_DAY="$TODAY"; CNT_N=0; }
case "${CNT_N:-0}" in ''|*[!0-9]*) CNT_N=0 ;; esac
if [ "$CNT_N" -ge "$MAX_PER_DAY" ]; then
  log "SKIP 今日已触发 $CNT_N 次，达到上限 $MAX_PER_DAY"
  exit 0
fi

# ---------- 2. 已有运行中/排队中则跳过 ----------
RUNS_JSON=$(curl -sS -m 25 "${AUTH[@]}" "$API_BASE/repos/$REPO/actions/workflows/$WORKFLOW/runs?per_page=1" 2>&1) || {
  log "ERROR 查询运行状态失败（curl）"
  exit 3
}
PARSED=$(printf '%s' "$RUNS_JSON" | python3 -c '
import sys, json
try:
    d = json.load(sys.stdin)
    runs = d.get("workflow_runs") or []
    r = runs[0] if runs else {}
    print("%s|%s|%s" % (r.get("status") or "-", r.get("event") or "-", r.get("created_at") or "-"))
except Exception as e:
    print("PARSE_ERROR|%s|-" % e.__class__.__name__)
' 2>/dev/null)

LAST_STATUS="${PARSED%%|*}"
REST="${PARSED#*|}"
LAST_EVENT="${REST%%|*}"
LAST_AT="${REST#*|}"

ERR_MSG=$(printf '%s' "$RUNS_JSON" | tr '\n' ' ' | cut -c1-200)

case "$LAST_STATUS" in
  PARSE_ERROR|"")
    log "ERROR 解析运行状态失败：$ERR_MSG"
    exit 3
    ;;
  "-")
    # 正常返回里 workflow_runs 为空数组时是 "-"；但 token 无效/无权限时是带 message 的错误体
    case "$RUNS_JSON" in
      *'"message"'*)
        log "ERROR 查询运行状态被拒（token 无效或无权限）：$ERR_MSG"
        exit 3
        ;;
    esac
    ;;
  queued|in_progress|pending|waiting|requested)
    log "SKIP 已有运行中任务（status=$LAST_STATUS event=$LAST_EVENT at=$LAST_AT）"
    exit 0
    ;;
esac

# ---------- 3. 触发 ----------
if [ "$DRY_RUN" = "1" ]; then
  log "DRY-RUN 条件满足，将触发 $WORKFLOW（上次运行 status=$LAST_STATUS event=$LAST_EVENT at=$LAST_AT）"
  exit 0
fi

BODY_FILE="/tmp/trigger_fetch_body.$$"
HTTP_CODE=$(curl -sS -m 25 -o "$BODY_FILE" -w '%{http_code}' \
  "${AUTH[@]}" -X POST \
  "$API_BASE/repos/$REPO/actions/workflows/$WORKFLOW/dispatches" \
  -d "{\"ref\":\"$REF\"}" 2>/dev/null) || HTTP_CODE="000"

if [ "$HTTP_CODE" = "204" ]; then
  echo "$TODAY $((CNT_N + 1))" > "$COUNT_FILE"
  sleep 6
  # 触发后回查一次，确认最新一条 run 来自 workflow_dispatch
  VERIFY=$(curl -sS -m 25 "${AUTH[@]}" "$API_BASE/repos/$REPO/actions/workflows/$WORKFLOW/runs?per_page=1" 2>/dev/null \
    | python3 -c '
import sys, json
try:
    d = json.load(sys.stdin); r = (d.get("workflow_runs") or [{}])[0]
    print("%s %s %s" % (r.get("event") or "-", r.get("status") or "-", r.get("created_at") or "-"))
except Exception:
    print("verify_failed - -")
' 2>/dev/null)
  log "OK 触发成功（今日第 $((CNT_N + 1)) 次）；最新 run：event/status/at = $VERIFY"
  rm -f "$BODY_FILE"
  exit 0
fi

DETAIL=$(head -c 300 "$BODY_FILE" 2>/dev/null | tr '\n' ' ')
rm -f "$BODY_FILE"
case "$HTTP_CODE" in
  401) log "ERROR HTTP 401 token 无效或已过期：$DETAIL" ;;
  403) log "ERROR HTTP 403 token 权限不足（需 Actions: read and write）或触发频率受限：$DETAIL" ;;
  404) log "ERROR HTTP 404 仓库/工作流不存在，或 token 无权访问该仓库：$DETAIL" ;;
  422) log "ERROR HTTP 422 ref 不对或工作流缺少 workflow_dispatch：$DETAIL" ;;
  000) log "ERROR curl 连接失败（网络/超时）" ;;
  *)   log "ERROR HTTP $HTTP_CODE：$DETAIL" ;;
esac
exit 3

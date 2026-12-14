#!/bin/bash
# weekly_run.sh — 本地生成 weekly-ai-report 周报，供审阅后手动发布
# 触发: Windows Task Scheduler "WeeklyAIReportLocal" 每周一 08:00（可手动执行）
set -uo pipefail
cd /home/loanne/weekly-ai-report || exit 1
mkdir -p logs
TS=$(date +%Y%m%d-%H%M%S)
LOG="logs/local_run_${TS}.log"
export HF_HUB_OFFLINE=1   # 聚类用本地 fastembed 模型，禁止访问 HF

echo "=== [$(date '+%F %T')] 本地周报管线启动，日志: $LOG ===" | tee -a "$LOG"

# ---- 1. 跑全管线 ----
venv/bin/python main.py >> "$LOG" 2>&1
RC=$?
if [ $RC -ne 0 ]; then
  echo "=== 管线失败 exit=$RC。详见 $LOG ===" | tee -a "$LOG"
  exit $RC
fi

# ---- 2. 计算本周标签（与 main.py 一致: UTC isocalendar）----
WEEK=$(venv/bin/python -c "from datetime import datetime,timezone; y,w,_=datetime.now(timezone.utc).isocalendar(); print(f'{y}-W{w:02d}')" 2>>"$LOG")
if [ -z "$WEEK" ] || [ ! -d "output/$WEEK" ]; then
  echo "=== 未找到 output/$WEEK。详见 $LOG ===" | tee -a "$LOG"
  exit 0
fi

echo "=== 完成: output/$WEEK 已生成，等待本地审阅 ===" | tee -a "$LOG"

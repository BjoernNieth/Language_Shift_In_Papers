#!/bin/bash -l
#SBATCH --job-name=lsp-tag
#SBATCH --partition=a40
#SBATCH --gres=gpu:a40:1
#SBATCH --time=06:00:00
#SBATCH --output=/home/woody/iwso/iwso106h/language_shift/logs/%x-%A_%a.out
# Biber-tag the sample on Alex (language_shift.tag, whole papers). Array task k of n takes every n-th paper of
# data/sample_ids.txt not tagged yet; P processes share the GPU (tagging is partly CPU-bound; an A40 share has 16
# cores). Rerunning only does what is missing.
#   hpc run scripts/tag.slurm -- --array=0-3          # the sample on 4 GPUs
#   hpc run scripts/tag.slurm -- --array=0 --job-name=lsp-tag-smoke   # smoke test: 4 papers per process
# (not --export: it would replace the HPC_COMMIT that hpc passes)
set -euo pipefail
cd ~/projects/Language_Shift_In_Papers
echo "code ${HPC_COMMIT:-?} dirty=${HPC_DIRTY:-?}"
nvidia-smi --query-gpu=name,driver_version --format=csv,noheader
N=${SLURM_ARRAY_TASK_COUNT:-1}; K=${SLURM_ARRAY_TASK_ID:-0}; P=5
LIMIT=1000000; [[ $SLURM_JOB_NAME == *smoke ]] && LIMIT=4
OUT=data/features/biber
TODO=$(awk -v n="$N" -v k="$K" 'NR % n == k' data/sample_ids.txt |
       while read -r id; do [ -e "$OUT/$id.parquet" ] || echo "$id"; done)
echo "$(echo "$TODO" | grep -c . || true) papers left, $P processes"
pids=()
for p in $(seq 0 $((P - 1))); do
  IDS=$(echo "$TODO" | awk -v n="$P" -v k="$p" -v lim="$LIMIT" 'NR % n == k && c++ < lim')
  [ -z "$IDS" ] && continue
  PYTHONPATH=src OMP_NUM_THREADS=3 $WORK/envs/language_shift/bin/python -m language_shift.tag --gpu $IDS \
    > "$WORK/language_shift/logs/lsp-tag-${SLURM_JOB_ID}-$p.log" 2>&1 &
  pids+=($!)
done
failed=0
for pid in "${pids[@]}"; do wait "$pid" || failed=$((failed + 1)); done
echo "DONE, $failed of ${#pids[@]} processes failed"
exit $failed

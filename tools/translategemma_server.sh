#!/bin/bash
# Local translation engine for 粤提示: TranslateGemma 12B (4-bit, MLX) on http://127.0.0.1:8090.
# First run downloads the model (~6.7 GB) to ~/.cache/huggingface. Needs Apple Silicon + uv.
# Keep it running in a terminal (or with `nohup ... &`); 粤提示 uses it automatically when it answers.
exec uvx --from mlx-lm mlx_lm.server --model mlx-community/translategemma-12b-it-4bit \
  --host 127.0.0.1 --port 8090 --temp 0 --max-tokens 1024 \
  --prompt-cache-size 4 --prompt-cache-bytes 512M

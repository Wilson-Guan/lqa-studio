#!/bin/bash
# 全量同步 LQA Studio 代码到 Mac 验收环境（避免漏传文件导致 ImportError）
MAC="wilsonguan@172.26.165.11"
DIR="~/lqa-studio"

scp -q lqa_studio.py theme.py utils.py widgets.py audio.py \
       i18n.py index.py osutil.py terminology.py build.py \
       annotate.py build_mac.py requirements.txt \
       "$MAC:$DIR/"

echo "全量同步完成 -> $MAC:$DIR"

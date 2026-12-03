# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""テストの共通の下ごしらえ。

この PC だけの上書き(studio.local.toml)のうち、テストの結果を変えるものを既定に戻す: 顔照合の計算役の Python([facecheck] python)が
設定されていると、制作が完成するたびに本物の insightface が走ってテストが遅くなる・失敗する(2026-12-02)。テストは道具が無い前提で書き、
使うテストは facecheck を個別に差し替える。"""
from studio import config

config.settings.facecheck = dict(config.FACECHECK_DEFAULTS)
